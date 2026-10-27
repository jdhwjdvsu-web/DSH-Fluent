"""Task deletion contracts with synthetic runtimes; no Fluent or model calls."""
import asyncio
import json
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

import pytest
from test_development_upload import dev, upload, create, HDF
from dsh_simulation_agent.ui_v05.task_reset import reset_model_tasks


def reset(c, h, model):
    return c.post('/api/ui/models/' + model['model_id'] + '/reset-tasks', headers=h)


def test_reset_removes_durable_context_but_preserves_models_and_other_tasks(dev):
    app,c,h=dev
    first=upload(c,h).json()['model']
    second=upload(c,h,body=HDF+b'SECOND').json()['model']
    old=[create(c,h,first['model_id']) for _ in range(2)]
    other=create(c,h,second['model_id'])
    folders=[]
    for task in old+[other]:
        app.state.store.message(task['id'],'message-'+task['id'],'OLD CONTEXT')
        folder=app.state.store.root/'tasks'/task['id'];folder.mkdir(parents=True)
        (folder/'native-session-created').write_text(task['session_id'])
        folders.append(folder)
        with app.state.capability.operations.db() as db:
            db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,?)',
                       (task['id'],'old','hash','connect',0,'UNCERTAIN',None))
    pointer=app.state.catalog.workspace/'migration.json'
    pointer.write_text(json.dumps({'task':old[0]['id'],'selected_model':first['model_id']}))
    result=reset(c,h,first)
    assert result.status_code==200,result.text
    assert set(result.json()['cleared_tasks'])=={t['id'] for t in old}
    assert not folders[0].exists() and not folders[1].exists() and folders[2].exists()
    assert 'task' not in json.loads(pointer.read_text())
    assert Path(first['case_file']).read_bytes()==HDF
    assert Path(second['case_file']).read_bytes()==HDF+b'SECOND'
    with app.state.store.db() as db:
        for task in old:
            for table in ('events','messages','ui_bindings','ui_drafts','ui_task_owners'):
                assert db.execute('SELECT COUNT(*) FROM '+table+' WHERE task_id=?',(task['id'],)).fetchone()[0]==0
            assert db.execute('SELECT COUNT(*) FROM tasks WHERE id=?',(task['id'],)).fetchone()[0]==0
    with app.state.capability.operations.db() as db:
        assert [r['task'] for r in db.execute('SELECT task FROM operations')]==[other['id']]
    assert c.get('/api/ui/tasks/'+old[0]['id']).status_code==404
    assert c.get('/api/ui/tasks/'+other['id']).status_code==200
    fresh=create(c,h,first['model_id'])
    projection=c.get('/api/ui/tasks/'+fresh['id']).json()
    assert fresh['session_id'] not in {t['session_id'] for t in old}
    assert projection['messages']==[] and projection['plans']==[]
    assert projection['model_resources']['connection']=='NOT_CONNECTED'
    assert projection['model_resources']['native_evidence']=='NOT_RUN'
    assert app.state.catalog.get(first['model_id'])['native_evidence']=='NO_NATIVE_SCAN'


@pytest.mark.parametrize('reason',['unsaved','campaign','running_operation','uncertain_live','cleanup'])
def test_active_or_unsaved_resource_is_not_deleted(dev,monkeypatch,reason):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    controller=app.state.capability;native=controller.native_for(task['id'])
    monkeypatch.setattr(native,'release_idle',lambda:pytest.fail('must preserve live resource'))
    if reason=='unsaved':native.unsaved_changes=True
    if reason=='campaign':controller.execution.runs['run']={'task':task['id'],'status':'RUNNING'}
    if reason=='cleanup':native.status['cleanup_unconfirmed']=['unknown child']
    if reason in ('running_operation','uncertain_live'):
        if reason=='uncertain_live':native.gateway=object()
        with controller.operations.db() as db:
            db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,?)',
                       (task['id'],'op','hash','connect',0,'RUNNING' if reason=='running_operation' else 'UNCERTAIN',None))
    result=reset(c,h,model)
    assert result.status_code==409
    assert app.state.store.task(task['id'])['stopped']==0
    controller.execution.runs.clear();native.gateway=None;native.unsaved_changes=False


def test_owned_idle_native_is_normally_released(dev,monkeypatch):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    native=app.state.capability.native_for(task['id']);native.gateway=object();calls=[]
    def release():calls.append('normal');native.gateway=None
    monkeypatch.setattr(native,'release_idle',release)
    assert reset(c,h,model).status_code==200
    assert calls==['normal']
    assert (task['id'],task['session_id']) not in app.state.capability.native_sessions


def test_running_conversation_is_stopped_before_sdk_context_is_removed(dev):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    with app.state.store.db() as db:
        owner=db.execute('SELECT owner_id FROM ui_task_owners WHERE task_id=?',(task['id'],)).fetchone()[0]
    async def exercise():
        future=asyncio.create_task(asyncio.sleep(60));app.state.running[task['id']]=future
        bridge=NS(native_control=AsyncMock(),close=AsyncMock());app.state.bridges[task['id']]=bridge
        await reset_model_tasks(app,app.state.capability,model['model_id'],owner)
        assert future.cancelled()
        bridge.native_control.assert_awaited_once_with('native_cancel')
        bridge.close.assert_awaited_once()
        assert task['id'] not in app.state.running and task['id'] not in app.state.bridges
    asyncio.run(exercise())


def test_other_owner_cannot_reset_model_and_csrf_is_required(dev):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    assert c.post('/api/ui/models/'+model['model_id']+'/reset-tasks',headers={'Origin':'http://127.0.0.1:18802'}).status_code==403
    with app.state.store.db() as db:
        db.execute('UPDATE ui_model_owners SET owner_id=? WHERE model_id=?',('f'*32,model['model_id']))
    assert reset(c,h,model).status_code==404
    assert app.state.store.task(task['id'])['stopped']==0


def test_reset_is_repeatable_and_does_not_start_any_software(dev):
    app,c,h=dev;model=upload(c,h).json()['model'];create(c,h,model['model_id'])
    assert reset(c,h,model).status_code==200
    assert reset(c,h,model).json()['cleared_tasks']==[]
    assert app.state.bridges=={} and app.state.capability.native_sessions=={}


def test_prepared_plan_tuple_is_cleared_without_touching_other_model(dev):
    app,c,h=dev;first=upload(c,h).json()['model']
    second=upload(c,h,body=HDF+b'OTHER PLAN').json()['model']
    task=create(c,h,first['model_id']);other=create(c,h,second['model_id'])
    broker=app.state.capability.execution
    # Match ExecutionBroker.stage_qualified's real cache representation, including
    # opaque compiled experiment/registry objects rather than dictionary mocks.
    def cached(identifier,current):
        return ({'id':identifier,'task':current['id'],'session':current['session_id'],
                 'payload':{'native_spec':{'solver':{},'reports':[],'objective':{}}}},NS(),NS())
    broker.plans['prepared']=cached('prepared',task)
    broker.plans['other']=cached('other',other)
    broker.admissions.update(prepared=object(),other=object())
    r=reset(c,h,first)
    assert r.status_code==200,r.text
    assert set(broker.plans)=={'other'} and set(broker.admissions)=={'other'}
    assert c.get('/api/ui/tasks/'+other['id']).status_code==200
    assert reset(c,h,first).status_code==200  # No tasks, but another plan still exists.


@pytest.mark.parametrize('entry',[{},({'task':'x'},),('bad',None,None),({},None,None)])
def test_bad_plan_cache_is_rejected_before_task_or_sdk_deletion(dev,entry):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    folder=app.state.store.root/'tasks'/task['id'];folder.mkdir(parents=True)
    marker=folder/'native-session-created';marker.write_text('OFFLINE')
    app.state.store.message(task['id'],'old-message','PRESERVE ON PREFLIGHT FAILURE')
    app.state.capability.execution.plans['malformed']=entry
    r=reset(c,h,model)
    assert r.status_code==409 and r.json()['code']=='INVALID_PLAN_CACHE_NO_RESET'
    assert app.state.store.task(task['id'])['stopped']==0
    assert app.state.store.get_message('old-message')['text']=='PRESERVE ON PREFLIGHT FAILURE'
    assert marker.exists()


def test_old_event_stream_ends_normally_when_reset_removes_task(dev,monkeypatch):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    def removed(*args,**kwargs):raise KeyError('TASK_NOT_FOUND')
    monkeypatch.setattr(app.state.store,'events',removed)
    with c.stream('GET','/api/agent-v1/tasks/'+task['id']+'/stream') as response:
        assert response.status_code==200
        assert list(response.iter_text())==[]
    assert c.get('/api/agent-v1/tasks/'+task['id']+'/events').status_code==404
