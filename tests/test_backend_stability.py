"""Actual HTTP/process interruption plus deterministic Worker boundary regressions.

Synthetic solver/provider data are NOT real Fluent scientific acceptance.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from types import SimpleNamespace as NS
from uuid import uuid4

import httpx
import pytest
from test_development_upload import dev,upload,create
from dsh_simulation_agent.store import Store
from dsh_fluent.history import atomic_json
from dsh_fluent_worker.job_store import JobSpec,JobStore
from dsh_fluent_worker.job_service import SingleWorkerJobService
from fluent.test_job_service import RecordingExecutor,job_spec,wait_terminal
from fluent.test_validity import optimization_spec

ROOT=Path(__file__).resolve().parents[1]


def test_extension_windows_recover_without_freezing_first_temperature(dev,tmp_path,monkeypatch):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id']);tid=task['id']
    controller=app.state.capability;fake_root=tmp_path/'install'/'source';fake_root.mkdir(parents=True)
    jobs_root=tmp_path/'jobs';atomic_json(fake_root.parent/'runtime-assets.json',{'primary_jobs_root':str(jobs_root)})
    monkeypatch.setattr(controller,'root',fake_root)
    store=JobStore(jobs_root);document,_=store.create_or_get(JobSpec.from_dict(job_spec()));jid=document['job_id']
    document['job_spec']['experiment_spec']={'solver':{'thermal_guard':{'temperature_reports':['heater']}}}
    atomic_json(store.job_dir(jid)/'job.json',document)
    output=controller.workspace/'outputs'/'OFFLINE';ledger=output/'trial_ledger'/'campaign';ledger.mkdir(parents=True)
    atomic_json(ledger/'baseline.json',{'campaign_id':'campaign','trial_id':'baseline','job_id':jid,'state':'RUNNING','result':None,'gate':None})
    controller.execution.runs['OFFLINE']={'task':tid,'plan':'OFFLINE','status':'RUNNING','output':str(output)}
    folder=store.job_dir(jid)/'solver_stdout';folder.mkdir();path=folder/'native.log'
    from dsh_fluent.codegen import RESULT_MARKER
    def segment(start,values):
        return 'iter continuity energy time/iter\n'+''.join(f'{start+i} 1e-4 1e-7 0:01\n' for i in range(len(values)))+RESULT_MARKER+repr({'thermal_history_raw':[[{'heater':[v,'K']}] for v in values]})+'\n'
    first=segment(3499,[330.,331.]);path.write_text(first)
    before=c.get(f'/api/ui/tasks/{tid}/monitor').json();cursor=before['next_cursor']
    old={p['id']:p for p in before['points']}
    path.write_text(first+segment(3749,[332.,333.]))
    delta=c.get(f'/api/ui/tasks/{tid}/monitor?after={cursor}').json()
    assert [p['iteration'] for p in delta['points'] if p['temperatures']]==[3749,3750]
    report=c.get(f'/api/ui/tasks/{tid}/report').json()
    assert report['temperature_results'][0]['iteration']==3750
    assert report['temperature_results'][0]['temperatures']['heater']['value']==333.
    replay=c.get(f'/api/ui/tasks/{tid}/monitor').json()
    assert all(next(p for p in replay['points'] if p['id']==i)==p for i,p in old.items())
    assert [p['id'] for p in c.get(f'/api/ui/tasks/{tid}/monitor').json()['points']]==[p['id'] for p in replay['points']]
    # Legacy cached index 0 must also survive a latest-window-only recovery.
    path.write_text(segment(3999,[334.,335.]))
    recovered=c.get(f'/api/ui/tasks/{tid}/monitor').json()
    assert any(p['iteration']==4000 and p['temperatures']['heater']['value']==335. for p in recovered['points'] if p['temperatures'])
    assert all(next(p for p in recovered['points'] if p['id']==i)==p for i,p in old.items())


@pytest.mark.parametrize('uncertain',[False,True])
def test_native_transport_recovers_same_session_without_replaying_prompt(dev,monkeypatch,uncertain):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id'])
    import dsh_simulation_agent.api as module
    from dsh_simulation_agent.bridge import NativeTurnError
    class Native:
        def __init__(self,*args,**kwargs):self.proc=NS(returncode=None);self.calls=[]
        async def start(self):pass
        async def close(self):pass
        async def run(self,mid,text):
            self.calls.append((mid,text))
            if len(self.calls)==1:raise NativeTurnError('TRANSPORT')
            return {'source':'OFFLINE_NATIVE_IDLE'}
    monkeypatch.setattr(module,'Bridge',Native)
    mid='p1-message-'+uuid4().hex
    app.state.store.message(task['id'],mid,'ORIGINAL_OFFLINE_PROMPT')
    if uncertain:app.state.store.reserve_tool(task['id'],'unknown-mutation','write',{})
    asyncio.run(app.state.run_message(task,module.Message(message_id=mid,text='ORIGINAL_OFFLINE_PROMPT')))
    calls=app.state.bridges[task['id']].calls
    assert len(calls)==(1 if uncertain else 2)
    if not uncertain:
        assert calls[1][0]!=mid and 'ORIGINAL_OFFLINE_PROMPT' not in calls[1][1]
        assert app.state.store.get_message(mid)['status']=='agent_idle'
    else:assert app.state.store.get_message(mid)['status']=='failed'


def test_completed_domain_operation_reconciles_lost_final_receipt(dev):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id']);store=app.state.store
    store.reserve_tool(task['id'],'exact-native-write','fluent_position_apply',{'x':1})
    value=app.state.capability.operations.execute(task['id'],'exact-native-write','position_apply',{'x':1},lambda:{'native_readback':1})
    store.recover_interrupted();app.state.reconcile_tool_receipts()
    receipt=store.tool_receipt(task['id'],'exact-native-write')
    assert receipt['state']=='COMPLETED' and receipt['result']['data']==value
    assert receipt['result']['source']['replayed'] is False


def test_qualified_platform_release_can_reconnect_without_rewriting_native_route(dev,monkeypatch):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id']);controller=app.state.capability
    original=app.state.store.task(task['id'])['route']
    app.state.route['ui_code_sha256']='qualified-new-platform-code'
    native=controller.native_for(task['id'])
    monkeypatch.setattr(native,'connect',lambda *a,**kw:{'connection':'CONNECTED','task':kw['task'],'session':kw['session']})
    result=controller.connect_native(task['id'],task['session_id'],controller.resources(task['id']))
    assert result['connection']=='CONNECTED'
    assert app.state.store.task(task['id'])['route']==original
    app.state.route['model']='DIFFERENT_NATIVE_MODEL'
    with pytest.raises(ValueError,match='HISTORICAL_TASK'):controller.connect_native(task['id'],task['session_id'],controller.resources(task['id']))


def test_reference_pair_identity_cannot_silently_drop_scientific_gate(tmp_path):
    from dsh_simulation_agent.capability_unlock.model_execution import preset_for,validate_preset_solver
    case=tmp_path/'case.cas.h5';case.write_bytes(b'OFFLINE_CASE');data=tmp_path/'case.dat.h5';data.write_bytes(b'WRONG_DATA')
    from dsh_simulation_agent.capability_unlock.resources import sha
    atomic_json(tmp_path/'config/fluent/scientific-presets/reference.json',{'spec':{'connection':{'baseline_sha256':sha(case)},'solver':{'thermal_guard':{'data_sha256':'0'*64}}}})
    with pytest.raises(ValueError,match='DATA_IDENTITY_MISMATCH'):preset_for(tmp_path,{'case':str(case),'data':str(data)})
    expected={'initialization':'none','iterations':1000,'residual_thresholds':{'energy':1e-6},'thermal_guard':{'window':201},'iteration_extension_policy':{'maximum_iterations':2500}}
    actual={**expected,'iterations':1200,'iteration_extension_policy':None}
    validate_preset_solver(expected,actual)
    with pytest.raises(ValueError,match='OUTSIDE_QUALIFIED'):validate_preset_solver(expected,{**actual,'iterations':3000})
    with pytest.raises(ValueError,match='OUTSIDE_QUALIFIED'):validate_preset_solver(expected,{**actual,'iterations':300})
    with pytest.raises(ValueError,match='residual_thresholds'):validate_preset_solver(expected,{**actual,'residual_thresholds':{'energy':1e-2}})


def test_success_response_lost_tcp_reconnect_and_service_restart(tmp_path):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    url=f'http://127.0.0.1:{port}';log=(tmp_path/'server.log').open('ab')
    def launch():
        proc=subprocess.Popen([sys.executable,'-B',str(ROOT/'tests/fixtures/stability_fault_host.py'),str(tmp_path/'owned'),str(port)],
            stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        for _ in range(120):
            if proc.poll() is not None:raise AssertionError((tmp_path/'server.log').read_text())
            try:
                if httpx.get(url+'/api/agent-v1/runtime',trust_env=False,timeout=.3).status_code==200:return proc
            except httpx.HTTPError:pass
            time.sleep(.05)
        raise AssertionError('owned test server did not start')
    proc=launch()
    try:
        work=tmp_path/'owned';task=json.loads((work/'task.json').read_text())
        body={'name':'OFFLINE_COMMIT','arguments':{'delay':.2},'session_id':task['session_id'],'call_id':'lost-response'}
        headers={'authorization':'Bearer OFFLINE-FAULT-TEST'}
        # Real TCP client abandons the response while a real server thread owns
        # the already committed action. The second request is not a new action.
        with pytest.raises(httpx.ReadTimeout):httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False,timeout=.001)
        time.sleep(.4)
        response=httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False).json()
        assert response['ok'] and response['data']['committed']
        assert (work/'executions.txt').read_text().splitlines()==['lost-response']
        proc.terminate();proc.wait(timeout=15);proc=launch()
        response=httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False).json()
        assert response['ok'] and (work/'executions.txt').read_text().splitlines()==['lost-response']
        body['arguments']['delay']=.5
        assert httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False).status_code==409
        body.update(call_id='crash-after-commit',arguments={'delay':3})
        pending=httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False).json()
        assert pending['pending'] and pending['operation_state']=='RUNNING'
        for _ in range(100):
            if 'crash-after-commit' in (work/'executions.txt').read_text():break
            time.sleep(.01)
        proc.terminate();proc.wait(timeout=15);proc=launch()
        unknown=httpx.post(url+'/internal/tools',json=body,headers=headers,trust_env=False).json()
        assert unknown['code']=='OPERATION_UNCERTAIN_NO_REPLAY'
        assert (work/'executions.txt').read_text().splitlines()==['lost-response','crash-after-commit']
    finally:
        proc.terminate();proc.wait(timeout=15);log.close()


def test_native_completed_but_idle_response_missing_and_unknown_not_replayed(tmp_path):
    store=Store(tmp_path);task=store.create({});mid='p1-message-exact'
    store.message(task['id'],mid,'OFFLINE')
    store.set_message(mid,'running')
    for seq,typ,data in [(1,'user/message',{'source':{'kind':'user','rpcId':mid}}),(2,'turn/end',{'reason':{'kind':'completed'}})]:
        store.event(task['id'],'session.event',{'seq':seq,'type':typ,'data':data})
    other='p1-message-uncertain';store.message(task['id'],other,'UNKNOWN')
    store.reserve_tool(task['id'],'uncertain','mutation',{})
    Store(tmp_path).recover_interrupted()
    assert store.get_message(mid)['status']=='agent_idle'
    assert store.get_message(other)['status']=='RUNTIME_LOST'
    assert store.tool_receipt(task['id'],'uncertain')['state']=='UNKNOWN'


def test_worker_committed_submit_response_lost_reconnect_duplicate_clicks(tmp_path):
    from dsh_fluent.job_client import FluentJobClient
    async def run():
        executor=RecordingExecutor();service=SingleWorkerJobService(JobStore(tmp_path),executor);lost=True
        class RPC:
            async def __aenter__(self):return self
            async def __aexit__(self,*args):pass
            async def call_tool(self,name,arguments,**kw):
                nonlocal lost
                value=await service.submit_job(arguments['job_spec']) if name=='submit_job' else getattr(service,name)(**arguments)
                if name=='submit_job' and lost:lost=False;raise ConnectionError('response lost AFTER durable reservation')
                return NS(structured_content=value)
        spec=optimization_spec();spec=replace(spec,connection=replace(spec.connection,job_endpoint='http://127.0.0.1:1/mcp'))
        client=FluentJobClient(spec,client_factory=lambda *a:RPC());await client.open_session()
        raw=job_spec();receipt=await client.submit_point(raw)
        duplicates=await asyncio.gather(*[client.submit_point(raw) for _ in range(8)])
        assert all(r['job_id']==receipt['job_id'] for r in duplicates)
        await wait_terminal(service,receipt['job_id']);assert executor.calls==1
        restarted=SingleWorkerJobService(JobStore(tmp_path),RecordingExecutor())
        assert (await restarted.submit_job(raw))['idempotent']
        assert restarted.job_status(receipt['job_id'])['state']=='SUCCEEDED'
    asyncio.run(run())


def test_atomic_json_parallel_writers_never_lose_temporary_file(tmp_path):
    path=tmp_path/'state.json'
    with ThreadPoolExecutor(max_workers=8) as pool:list(pool.map(lambda i:atomic_json(path,{'value':i}),range(100)))
    assert json.loads(path.read_text())['value'] in range(100)


def test_task_activity_monitor_replay_report_and_other_owner_denied(dev,tmp_path,monkeypatch):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id']);tid=task['id']
    controller=app.state.capability;real_root=controller.root;fake_root=tmp_path/'install'/'source';fake_root.mkdir(parents=True)
    jobs_root=tmp_path/'jobs';atomic_json(fake_root.parent/'runtime-assets.json',{'primary_jobs_root':str(jobs_root)})
    monkeypatch.setattr(controller,'root',fake_root)
    raw=job_spec();store=JobStore(jobs_root);document,_=store.create_or_get(JobSpec.from_dict(raw));jid=document['job_id']
    result={'iterations_actual':2,'reports':{'heater':{'value':333.,'unit':'K'}},'residuals':{'values':{'energy':.01}},
            'temperature_history':[{'iteration':1,'temperatures':{}},{'iteration':2,'temperatures':{}}]}
    store.save_result(jid,result)
    folder=store.job_dir(jid)/'solver_stdout';folder.mkdir()
    from dsh_fluent.codegen import RESULT_MARKER
    (folder/'native.log').write_text('iter continuity energy time/iter\n1 1e-2 1e-3 0:01\n2 1e-3 1e-4 0:01\n'+
        RESULT_MARKER+repr({'thermal_history_raw':[[{'heater':[330.,'K']}],[{'heater':[333.,'K']}]]})+'\n')
    document['job_spec']['experiment_spec']={'solver':{'thermal_guard':{'temperature_reports':['heater']}}}
    atomic_json(store.job_dir(jid)/'job.json',document)
    output=controller.workspace/'outputs'/'OFFLINE';ledger=output/'trial_ledger'/'campaign';ledger.mkdir(parents=True)
    atomic_json(ledger/'baseline.json',{'campaign_id':'campaign','trial_id':'baseline','job_id':jid,'state':'RUNNING','result':None,'gate':None})
    controller.execution.runs['OFFLINE']={'task':tid,'plan':'OFFLINE','status':'RUNNING','output':str(output)}
    with app.state.store.db() as db:
        db.execute('CREATE TABLE IF NOT EXISTS monitor_samples(id INTEGER PRIMARY KEY AUTOINCREMENT,task_id TEXT,source_key TEXT,payload TEXT,UNIQUE(task_id,source_key))')
        db.execute('INSERT INTO monitor_samples(task_id,source_key,payload) VALUES(?,?,?)',
            (tid,jid+':temperature:0',json.dumps({'job_id':jid,'iteration':1,'temperatures':{},'residuals':{}})))
    first=c.get(f'/api/ui/tasks/{tid}/monitor?limit=1');assert first.status_code==200,first.text
    first=first.json();assert first['has_more'] and len(first['jobs'])==1
    rest=c.get(f'/api/ui/tasks/{tid}/monitor?after='+str(first['next_cursor'])).json()
    assert len(rest['points'])==3
    replay=c.get(f'/api/ui/tasks/{tid}/monitor').json()
    assert [p['id'] for p in replay['points']]==[p['id'] for p in first['points']+rest['points']]
    assert replay['points'][0]['temperatures']['heater']['value']==330.
    residual=next(p for p in replay['points'] if p['residuals'])
    assert residual['observed_at'] and residual['elapsed_seconds'] is None
    report=c.get(f'/api/ui/tasks/{tid}/report').json()
    assert report['verification']['status']=='NOT_RUN'
    assert report['budget']['elapsed_seconds'] is None
    assert report['temperature_results'][0]['temperatures']['heater']['value']==333.
    app.state.store.event(tid,'session.event',{'type':'turn/start','seq':1,'data':{}})
    assert c.get(f'/api/ui/tasks/{tid}/activity').json()['state']=='disconnected'
    # Transport liveness, not a browser animation, confirms activity.
    app.state.bridges[tid]=NS(proc=NS(returncode=None))
    assert c.get(f'/api/ui/tasks/{tid}/activity').json()['state']=='thinking'
    app.state.bridges.pop(tid)
    app.state.store.event(tid,'session.event',{'type':'turn/end','seq':2,'data':{'reason':{'kind':'completed'}}})
    assert c.get(f'/api/ui/tasks/{tid}/activity').json()['state']=='waiting' # Worker CREATED
    app.state.store.event(tid,'ui.execution.diagnostic',{'code':'OLD_FAILURE'})
    app.state.store.event(tid,'ui.recovery.started',{'code':'TECHNICAL_REFRESH'})
    app.state.store.event(tid,'ui.recovery.completed',{'code':'RESTORED'})
    recovered=c.get(f'/api/ui/tasks/{tid}/activity').json()
    assert recovered['error'] is None and recovered['recovery'] is None
    from test_preview_security import authorize,ORIGIN
    from fastapi.testclient import TestClient
    other=TestClient(app,base_url=ORIGIN)
    authorize(app,other)
    assert other.get(f'/api/ui/tasks/{tid}/monitor').status_code==404
    other.close()
    controller.execution.runs.clear()
