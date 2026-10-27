"""Autonomous DSH tool/API contracts with fake native boundaries only."""
from pathlib import Path
import inspect,json
from uuid import uuid4
import pytest
from test_development_upload import dev,upload,create
from dsh_simulation_agent.capability_unlock.native import OwnedNative

def publish(app,task,stage):
    store=app.state.store
    store.event(task['id'],'tool.result',{'ok':True,'tool':'OFFLINE_FIXTURE'})
    eid=store.events(task['id'])[-1]['id']
    return app.state.reviews.publish(task['id'],stage,{'summary':'OFFLINE','mode':'NONE','evidence':['fixture'],'uncertainties':[],'blockers':[]},[eid])

def invoke(app,task,name,args,key=None):
    return app.state.tools.call(name,args,task_id=task['id'],session_id=task['session_id'],call_id=key or uuid4().hex)

def test_schemas_have_no_grants_and_deleted_endpoints_are_absent(dev):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id'])
    schemas=app.state.tools.schemas()
    assert not any(s['name']=='capability_propose_development' for s in schemas)
    assert all('grant' not in s['parameters'].get('properties',{}) for s in schemas)
    paths={r.path for r in app.routes if hasattr(r,'path')}
    assert not any('/grants' in p or '/research-session' in p or p.endswith('/approve') for p in paths)
    assert '/api/ui/tasks/{task_id}/reviews/{stage}' in paths
    assert not any('review' in item['name'] or 'approve' in item['name'] for item in schemas)
    assert not hasattr(app.state,'human_approvals')
    assert 'lease_authority' not in inspect.signature(OwnedNative.connect).parameters
    assert not hasattr(OwnedNative,'bind_live_lease')
    assert not (app.state.catalog.workspace/'grants.sqlite').exists()

def test_connect_read_modify_save_and_disconnect_without_human_approval(dev,monkeypatch):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    native=app.state.capability.native_for(task['id']);events=[];before=Path(model['case_file']).read_bytes()
    def connect(case,**kwargs):
        assert Path(case).read_bytes()==before and kwargs['seconds']==600
        native.task,native.session=task['id'],task['session_id'];native.status={'connection':'CONNECTED','native_scan':'OFFLINE_FIXTURE'}
        events.append('connect');return dict(native.status)
    monkeypatch.setattr(native,'connect',connect)
    monkeypatch.setattr(native,'require',lambda *a:object())
    monkeypatch.setattr(native,'research',lambda *a:events.append('read') or {'result':{'value':1}})
    monkeypatch.setattr(native,'objective',lambda *a,**kw:events.append('modify') or {'created':True})
    def save(output):
        assert Path(output)!=Path(model['case_file']);Path(output).write_bytes(b'NEW_OFFLINE_OUTPUT')
        events.append('save_reload');return {'readback_equal':True,'output_case':str(output)}
    monkeypatch.setattr(native,'save_reload',save)
    monkeypatch.setattr(native,'close',lambda:events.append('disconnect'))
    assert c.post(f"/api/ui/tasks/{task['id']}/capability/connect",headers=h).status_code==200
    for name,args in [('fluent_research',{'operation':'get_state','arguments':{'paths':['setup.models']}}),
        ('fluent_objective',{'name':'temperature','surface':'wall-liner','create':True}),('fluent_save_reload',{})]:
        result=invoke(app,task,name,args);assert result['ok'],result
    assert c.post(f"/api/ui/tasks/{task['id']}/capability/disconnect",headers=h).status_code==200
    assert events==['connect','read','modify','save_reload','disconnect']
    assert Path(model['case_file']).read_bytes()==before

def test_stage_publication_requires_only_three_scientific_reviews(dev):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id'])
    for stage in ('prior','mapping','execution'):
        draft=publish(app,task,stage)
        assert draft['status']=='AWAITING_REVIEW'
        if stage!='execution':
            following='mapping' if stage=='prior' else 'execution'
            with pytest.raises(ValueError,match='REVIEW_REQUIRED'):publish(app,task,following)
        app.state.reviews.review(task['id'],stage,draft['sha'],'accept','OFFLINE HUMAN',uuid4().hex)
    state=app.state.reviews.current(task['id'])
    assert all(s['status']=='REVIEWED' for s in state['stages'].values()) and not state['blockers']
    with app.state.store.db() as db:
        assert db.execute('SELECT COUNT(*) FROM ui_reviews WHERE task_id=?',(task['id'],)).fetchone()[0]==3


def test_initialization_dispatch_uses_native_preflight_and_numeric_budget(dev,monkeypatch):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id']);native=app.state.capability.native_for(task['id'])
    monkeypatch.setattr(native,'require',lambda *a:object())
    monkeypatch.setattr(native,'initialization_diagnose',lambda **kw:{'contract_fields':{'source_receipt_sha256':'offline'}})
    seen=[]
    monkeypatch.setattr(native,'initialization_probe',lambda **kw:seen.append(kw['contract']) or {'data_valid':True})
    blocked=invoke(app,task,'fluent_initialization_probe',{'method':'hybrid','max_internal_iterations':10})
    assert not blocked['ok'] and 'REVIEW_REQUIRED' in blocked['error']['code']
    for stage in ('prior','mapping','execution'):
        draft=publish(app,task,stage)
        app.state.reviews.review(task['id'],stage,draft['sha'],'accept','OFFLINE HUMAN',uuid4().hex)
    blocked=invoke(app,task,'fluent_initialization_probe',{'method':'hybrid','max_internal_iterations':10})
    assert blocked['error']['code']=='INITIALIZATION_RUN_BY_APPROVED_RUNNER_ONLY'
    assert seen==[]
    assert not invoke(app,task,'fluent_initialization_probe',{'method':'hybrid','max_internal_iterations':21})['ok']

def test_stop_and_original_resource_drift_still_block_dispatch(dev,monkeypatch):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    monkeypatch.setattr(app.state.capability.native_for(task['id']),'connect',lambda *a,**kw:pytest.fail('must not connect'))
    Path(model['case_file']).write_bytes(b'CHANGED')
    assert not invoke(app,task,'fluent_connect',{})['ok']
    app.state.store.stop(task['id'])
    assert not invoke(app,task,'fluent_tools',{})['ok']
