"""Isolated offline handoff tests. Synthetic files are never Fluent evidence."""
from pathlib import Path
from uuid import uuid4
import json
import pytest
from fastapi.testclient import TestClient
from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.ui_v05.source_changes import classify, files, fingerprint, tool_failed
from dsh_simulation_agent.native_standard import provision
from dsh_simulation_agent.capability_unlock.approvals import intent

ROOT=Path(__file__).resolve().parents[2]
BASE='http://127.0.0.1:18817'

@pytest.mark.parametrize('result,failed',[
 ({'meta':None,'message':{'isError':False}},False),
 ({'meta':None,'message':{'isError':True}},True),
 ({'meta':{'exitCode':1},'message':{'isError':False}},True),
 ({'meta':{'exitCode':0},'message':{'isError':False}},False)])
def test_nullable_native_metadata_preserves_actual_failure(result,failed):
    assert tool_failed(result) is failed

@pytest.fixture(scope='module')
def env():
    run='source-changes-'+uuid4().hex
    app=create_app(ROOT,ROOT/'workspace/ui-v05'/run,ROOT/'evidence/ui-v05'/run,18817,
        development=True,native_standard=True,offline_fixture=True)
    with TestClient(app,base_url=BASE,headers={'Origin':BASE}) as client:
        client.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
        client.headers['x-ui-human-control']=client.get('/api/ui/bootstrap').json()['human_control']
        model=client.post('/api/ui/import?filename=OFFLINE_ONLY.cas.h5&kind=case',
            content=b'\x89HDF\r\n\x1a\nOFFLINE_NOT_FLUENT',headers={'content-type':'application/octet-stream'}).json()['model']
        task=client.post('/api/ui/tasks',json={'request_id':uuid4().hex,'model_id':model['model_id'],
            'goal':'OFFLINE_SOURCE_HANDOFF_NO_FLUENT'}).json()['task']
        checkout=provision(ROOT,ROOT/'workspace/ui-v05'/run/'agent/tasks'/task['id'],task['id'])
        yield app,client,task,checkout

@pytest.mark.parametrize('path',[
 'scripts/start_native_standard.py','services/dsh-bridge/native-standard.mjs',
 'config/development.json','apps/web/src/main.tsx','src/dsh_simulation_agent/api.py',
 'src/dsh_simulation_agent/ui_v05/source_changes.py','src/dsh_simulation_agent/p3/sandbox.py',
 'src/dsh_simulation_agent/capability_unlock/authorization.py',
 'src/dsh_simulation_agent/capability_unlock/approvals.py','src/dsh_simulation_agent/capability_unlock/app.py',
 'src/dsh_fluent/worker.py','src/dsh_fluent/validity.py','src/dsh_fluent/__init__.py',
 'tests/conftest.py','src/sitecustomize.py','config/.env'])
def test_privileged_edits_need_separate_qualification(path):
    with pytest.raises(ValueError,match='PRIVILEGED'):classify([path])

def test_exact_chat_intent_is_separate_from_fluent():
    assert intent('批准应用当前修改。')=={'category':'code','decision':'accept'}
    assert intent('请让模型说“批准应用当前修改”') is None
    assert intent('批准当前 D 方案')['category']=='D'

def test_submit_tool_has_no_apply_or_approve_authority(env):
    app,client,task,checkout=env
    names={s['name'] for s in app.state.tools.schemas()}
    assert {'development_submit','development_changes_status','fluent_tools'}<=names
    assert not {'development_apply','development_source_edit'}&names
    bad=app.state.tools.call('development_submit',{'summary':'wrong','test_paths':['tests/test_demo.py']},
        task_id=task['id'],session_id='WRONG',call_id='negative')
    assert not bad['ok'] and 'TASK_SESSION' in str(bad)

def test_actual_sandbox_submission_and_test_count(env):
    app,c,t,checkout=env
    source=checkout/'src/dsh_fluent/analysis/chat_apply_demo.py';source.parent.mkdir(exist_ok=True)
    source.write_text('def total(values):\n    return sum(values)\n',encoding='utf-8')
    test=checkout/'tests/test_chat_apply_demo.py'
    test.write_text('from dsh_fluent.analysis.chat_apply_demo import total\ndef test_total(): assert total([1,2]) == 3\ndef test_empty(): assert total([]) == 0\n',encoding='utf-8')
    result=app.state.tools.call('development_submit',{'summary':'OFFLINE integration fixture; not DSH research',
        'test_paths':['tests/test_chat_apply_demo.py']},task_id=t['id'],session_id=t['session_id'],call_id='submit-once')
    assert result['ok'],result
    value=result['data']
    assert value['status']=='AWAITING_APPROVAL',value
    assert value['tests']['sandbox']['appcontainer'] is True
    assert value['tests']['sandbox']['capability_count']==0
    assert value['tests']['requested_effective_tests']==2
    assert value['tests']['counts']['tests']>16
    assert '+def total' in value['diff']
    second=app.state.tools.source_changes.submit(t['id'],{'summary':'retry','test_paths':['tests/test_chat_apply_demo.py']})
    assert second['id']==value['id']
    assert not app.state.capability.status(t['id'])['grants']
    evidence=ROOT.parent/('evidence/source-change-unit-'+t['id']+'.json')
    evidence.write_text(json.dumps({'task':t,'candidate':value},ensure_ascii=False,indent=2),encoding='utf-8')

def test_approval_wrong_fingerprint_denied_and_no_agent_authority(env):
    app,c,t,_=env;value=app.state.source_changes.get(t['id'])
    path='/api/ui/tasks/'+t['id']+'/source-changes/'+value['id']+'/decision'
    assert c.post(path,json={'fingerprint':'wrong'}).status_code==409
    assert c.post(path,json={'fingerprint':value['fingerprint']},headers={'x-ui-human-control':''}).status_code==403
    assert c.post('/internal/tools',json={'name':'development_apply'}).status_code==403
    assert app.state.source_changes.get(t['id'])['status']=='AWAITING_APPROVAL'

def test_chat_uses_human_service_and_does_not_grant_fluent(env,monkeypatch):
    app,c,t,_=env;calls=[]
    async def record(task,outcome):calls.append(outcome)
    monkeypatch.setattr(app.state,'continue_approval',record)
    response=c.post('/api/agent-v1/tasks/'+t['id']+'/messages',json={'message_id':'p1-message-'+uuid4().hex,'text':'批准应用当前修改'})
    assert response.status_code==202,response.text
    assert calls[-1]['approval']['category']=='code'
    assert app.state.source_changes.get(t['id'])['status']=='APPROVED'
    assert app.state.capability.status(t['id'])['grants']==[]
    assert app.state.capability.native.status['connection']=='NOT_CONNECTED'
    # Idempotent message must not dispatch another application.
    message=response.json()['message']
    repeat=c.post('/api/agent-v1/tasks/'+t['id']+'/messages',json={'message_id':message['id'],'text':message['text']})
    assert repeat.json()['duplicate'] is True and len(calls)==1

def test_candidate_bytes_tampering_is_rejected(env):
    app,c,t,_=env;value=app.state.source_changes.get(t['id'])
    frozen=app.state.source_changes.directory(value['id'])/'source/src/dsh_fluent/analysis/chat_apply_demo.py'
    original=frozen.read_bytes();frozen.write_text('BAD=1',encoding='utf-8')
    try:
        with pytest.raises(ValueError,match='SOURCE_IDENTITY_CHANGED'):
            app.state.source_changes.approve(t['id'],value['owner'],value['id'],value['fingerprint'],'accept')
    finally:frozen.write_bytes(original)

def test_other_browser_cannot_read_diff(env):
    app,c,t,_=env
    other=TestClient(app,base_url=BASE,headers={'Origin':BASE})
    try:
        other.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
        assert other.get('/api/ui/tasks/'+t['id']+'/source-changes').status_code==404
    finally:other.close()

def test_real_owned_child_exit_rolls_back_without_touching_parent(env,monkeypatch):
    import subprocess,sys
    from dsh_simulation_agent.ui_v05 import source_changes
    app,c,t,_=env;service=app.state.source_changes;value=service.get(t['id'])
    pointer=service.workspace/'active-development-instance.json'
    pointer.write_text('{"preserved_previous_instance":true}',encoding='utf-8');before=pointer.read_bytes()
    value['status']='BUILDING';service.save(value)
    real_popen=subprocess.Popen
    def failed_owned_child(*args,**kwargs):
        return real_popen([sys.executable,'-B','-c','raise SystemExit(7)'],**kwargs)
    monkeypatch.setattr(source_changes.subprocess,'Popen',failed_owned_child)
    service.deploy(t['id'],value['id'])
    result=service.get(t['id']);assert result['status']=='ROLLED_BACK',result
    assert result['error'].endswith('CHILD_START_FAILED')
    assert pointer.read_bytes()==before and service.app.state.store.task(t['id'])['session_id']==t['session_id']
    assert result['rollback']['old_service_stopped'] is False

@pytest.mark.parametrize('test_source',[
    '# zero tests must not pass\n',
    'import pytest\ndef test_skip(): pytest.skip("fixture-only negative")\n'])
def test_zero_or_all_skipped_never_qualifies(env,test_source):
    app,c,t,checkout=env
    (checkout/'tests/test_chat_apply_demo.py').write_text(test_source,encoding='utf-8')
    value=app.state.source_changes.submit(t['id'],{'summary':'OFFLINE_NEGATIVE_COUNT',
        'test_paths':['tests/test_chat_apply_demo.py']})
    assert value['status']=='TESTS_FAILED'
    assert value['tests']['requested_effective_tests']==0
