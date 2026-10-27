"""Task/resource isolation with synthetic Fluent boundaries; never solves."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from test_development_upload import dev, upload, create, HDF
from dsh_simulation_agent.capability_unlock.native import OwnedNative
from dsh_simulation_agent.capability_unlock.operations import Operations


def invoke(app,task,name,args=None):
    return app.state.tools.call(name,args or {},task_id=task['id'],session_id=task['session_id'],call_id=uuid4().hex)


def test_distinct_models_and_same_model_tasks_never_share_session_or_copy(dev,monkeypatch):
    app,client,headers=dev
    thermal=upload(client,headers,body=HDF+b'THERMAL',name='thermal.cas.h5').json()['model']
    position=upload(client,headers,body=HDF+b'POSITION',name='position.cas.h5').json()['model']
    tasks=[create(client,headers,m['model_id']) for m in (thermal,position,thermal)]
    c=app.state.capability;opened=[];closed=[]
    def connect(self,case,*,task,session,**kw):
        self.task,self.session=task,session;self.gateway=NS(case=Path(case))
        self.status={'connection':'CONNECTED','task':task,'session':session,'case_copy':str(case)}
        opened.append((task,Path(case)));return dict(self.status)
    def close(self):
        closed.append(self.task);self.gateway=None;self.status['connection']='DISCONNECTED'
    monkeypatch.setattr(OwnedNative,'connect',connect);monkeypatch.setattr(OwnedNative,'close',close)
    assert invoke(app,tasks[0],'fluent_connect')['ok']
    second=client.get('/api/ui/tasks/'+tasks[1]['id']).json()
    same=client.get('/api/ui/tasks/'+tasks[2]['id']).json()
    assert not second['model_resources']['loaded'] and not same['model_resources']['loaded']
    for t in tasks[1:]:assert invoke(app,t,'fluent_connect')['ok']
    assert len({id(c.native_for(t['id'])) for t in tasks})==3
    assert len({p for _,p in opened})==3
    assert opened[0][1].read_bytes()==opened[2][1].read_bytes()==HDF+b'THERMAL'
    assert opened[1][1].read_bytes()==HDF+b'POSITION'
    assert all(p not in {Path(thermal['case_file']),Path(position['case_file'])} for _,p in opened)
    for t in tasks:
        state=client.get('/api/ui/tasks/'+t['id']).json()
        assert state['capability']['native']['task']==t['id']
        assert state['model_resources']['native']['session']==t['session_id']
        with pytest.raises(ValueError,match='SESSION_RESOURCE_MISMATCH'):c.native_for(t['id'],'FOREIGN')
    # Releasing one owner cannot close another model or even another Task on the same model.
    assert client.post('/api/ui/tasks/'+tasks[0]['id']+'/capability/disconnect',headers=headers).status_code==200
    assert closed==[tasks[0]['id']]
    assert all(c.native_for(t['id']).gateway is not None for t in tasks[1:])
    # Stopped Task cleanup remains available, without enabling new engineering calls.
    app.state.store.stop(tasks[1]['id'])
    assert client.post('/api/ui/tasks/'+tasks[1]['id']+'/capability/disconnect',headers=headers).status_code==200
    assert c.native_for(tasks[2]['id']).gateway is not None


def test_conflict_is_non_retryable_and_contains_actual_owner(dev):
    app,client,h=dev;model=upload(client,h).json()['model'];task=create(client,h,model['model_id'])
    native=app.state.capability.native_for(task['id'])
    # Deliberately corrupt this fixture's routing to exercise the final ownership guard.
    native.task='foreign-task';native.session='foreign-session';native.gateway=NS(case=Path(model['case_file']))
    try:
        for _ in range(2):
            result=invoke(app,task,'fluent_connect')
            assert not result['ok'] and not result['error']['recoverable']
            assert result['error']['code']=='NATIVE_SESSION_OWNED_BY_OTHER_RESOURCE'
            assert result['error']['resource_conflict']['owner']['task']=='foreign-task'
            assert result['error']['retry_policy']=='ONLY_AFTER_RESOURCE_STATE_CHANGES'
        assert native.task=='foreign-task' and native.proc is None
    finally:native.gateway=None


def test_release_does_not_terminate_active_campaign(dev,monkeypatch):
    app,client,h=dev;task=create(client,h,upload(client,h).json()['model']['model_id']);c=app.state.capability
    monkeypatch.setattr(c.native_for(task['id']),'close',lambda:pytest.fail('must preserve active native session'))
    c.execution.runs['offline']={'task':task['id'],'status':'RUNNING'}
    try:
        assert not invoke(app,task,'fluent_disconnect')['ok']
        r=client.post('/api/ui/tasks/'+task['id']+'/capability/disconnect',headers=h)
        assert r.status_code==409 and 'ACTIVE_NO_DISCONNECT' in r.text
    finally:c.execution.runs.clear();c.native_sessions.clear()


def test_task_copy_drift_cannot_overwrite_another_task_or_original(dev):
    app,client,h=dev;model=upload(client,h).json()['model'];tasks=[create(client,h,model['model_id']) for _ in range(2)]
    c=app.state.capability;first=c.resources(tasks[0]['id']);second=c.resources(tasks[1]['id'])
    Path(first['case']).write_bytes(b'UNSAVED_OR_CHANGED_COPY')
    with pytest.raises(ValueError,match='TASK_RESOURCE_COPY_CHANGED'):c.resources(tasks[0]['id'])
    assert Path(second['case']).read_bytes()==Path(model['case_file']).read_bytes()==HDF


def test_active_task_operation_does_not_block_another_task_connection(tmp_path):
    ops=Operations(tmp_path);started=Event();release=Event()
    def long_task():
        def action():started.set();assert release.wait(5);return {'finished':True}
        return ops.execute('A','long','campaign:A',{},action)
    with ThreadPoolExecutor(2) as pool:
        first=pool.submit(long_task);assert started.wait(2)
        try:
            second=pool.submit(ops.execute,'B','connect','connect',{},lambda:{'connected':True})
            assert second.result(timeout=2)=={'connected':True}
        finally:release.set()
        assert first.result(timeout=2)['finished']
