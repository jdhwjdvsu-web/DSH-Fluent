"""Focused resource/release checks; all Fluent boundaries here are synthetic."""
import asyncio
import importlib.util
import json
import hashlib
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest
from test_development_upload import dev,upload,create
from test_lease_handoff import Socket,Timer
from dsh_simulation_agent.capability_unlock import native as module
from dsh_simulation_agent.capability_unlock.native import OwnedNative,NativeConnectError
from dsh_simulation_agent.capability_unlock.resources import digest,sha
from dsh_simulation_agent.ui_v05.source_changes import files,fingerprint


def call(app,task):
    return app.state.tools.call('fluent_connect',{},task_id=task['id'],session_id=task['session_id'],call_id=uuid4().hex)


def test_single_student_seat_normally_releases_only_idle_owner(dev,monkeypatch):
    app,c,h=dev;controller=app.state.capability;controller.single_solver_seat=True
    model=upload(c,h).json()['model'];tasks=[create(c,h,model['model_id']) for _ in range(2)];released=[]
    def connect(self,case,**kw):
        self.task,self.session=kw['task'],kw['session'];self.gateway=NS(case=Path(case))
        self.status={'connection':'CONNECTED','task':self.task,'session':self.session};return dict(self.status)
    def release(self):released.append(self.task);self.gateway=None;self.status['connection']='DISCONNECTED'
    monkeypatch.setattr(OwnedNative,'connect',connect);monkeypatch.setattr(OwnedNative,'release_idle',release)
    assert call(app,tasks[0])['ok'] and call(app,tasks[1])['ok']
    assert released==[tasks[0]['id']]
    assert controller.native_for(tasks[1]['id']).task==tasks[1]['id']
    assert controller.resources(tasks[0]['id'])!=controller.resources(tasks[1]['id'])


@pytest.mark.parametrize('reason',['unsaved','campaign','message','uncertain'])
def test_busy_or_unsaved_owner_is_preserved(dev,monkeypatch,reason):
    app,c,h=dev;controller=app.state.capability;controller.single_solver_seat=True
    model=upload(c,h).json()['model'];first,second=[create(c,h,model['model_id']) for _ in range(2)]
    native=controller.native_for(first['id']);native.task=first['id'];native.session=first['session_id'];native.gateway=object()
    monkeypatch.setattr(native,'release_idle',lambda:pytest.fail('must preserve owner'))
    if reason=='unsaved':native.unsaved_changes=True
    if reason=='campaign':controller.execution.runs['offline']={'task':first['id'],'status':'RUNNING'}
    if reason=='message':
        with app.state.store.db() as db:db.execute('insert into messages values(?,?,?,?,?,?)',('offline',first['id'],'OFFLINE','running',None,None))
    if reason=='uncertain':
        with controller.operations.db() as db:db.execute('insert into operations values(?,?,?,?,?,?,?)',(first['id'],'offline','offline','position_apply',0,'UNCERTAIN',None))
    result=call(app,second)
    assert not result['ok'] and not result['error']['recoverable']
    assert result['error']['resource_conflict']['owner']['task']==first['id']
    assert native.gateway is not None
    controller.execution.runs.clear()


def test_unknown_student_solver_is_not_adopted_or_relaunched(tmp_path,monkeypatch):
    case=tmp_path/'case.cas.h5';case.write_bytes(b'OFFLINE');native=OwnedNative(tmp_path,tmp_path,tmp_path,'NOT_RUN')
    monkeypatch.setenv('AWP_ROOT261','D:/ANSYS Student/v261')
    monkeypatch.setattr(module,'discovery',lambda:{'processes':[{'pid':123,'name':'fluent.exe'}]})
    monkeypatch.setattr(module.subprocess,'Popen',lambda *a,**kw:pytest.fail('must not launch'))
    with pytest.raises(NativeConnectError,match='FLUENT_LICENSE_SESSION_BUSY'):
        native.connect(case,task='task',session='session',seconds=60)


def test_license_denial_has_structured_diagnostic(tmp_path,monkeypatch):
    work=tmp_path/'work';evidence=tmp_path/'evidence';work.mkdir();evidence.mkdir();case=work/'case.cas.h5';case.write_bytes(b'OFFLINE')
    native=OwnedNative(tmp_path,work,evidence,'NOT_RUN')
    monkeypatch.setattr(module,'discovery',lambda:{'processes':[]})
    monkeypatch.setattr(module,'socket',NS(socket=lambda *a,**kw:Socket()))
    monkeypatch.setattr(module.threading,'Timer',Timer)
    monkeypatch.setattr(module.subprocess,'Popen',lambda *a,**kw:NS(pid=1,poll=lambda:None))
    monkeypatch.setattr(module.psutil,'Process',lambda *a:NS(create_time=lambda:123))
    async def fail(self):
        (native.runtime_directory/'licdebug.test.FLUENT.log').write_text('Maximum licensed number of demo users already reached.')
        raise RuntimeError('OWNED_CONTROLLED_CONNECT_FAILED')
    monkeypatch.setattr(module.ResearchGateway,'initialize',fail)
    def cleanup(**kw):native.gateway=None;native.status.update(cleanup_unconfirmed=[])
    monkeypatch.setattr(native,'close',cleanup)
    with pytest.raises(NativeConnectError) as caught:native.connect(case,task='task',session='session',seconds=60)
    assert caught.value.code=='FLUENT_LICENSE_IN_USE' and caught.value.native_diagnostic['license_logs']
    for stream in native.streams:stream.close()


def test_failed_normal_disconnect_preserves_gateway(tmp_path,monkeypatch):
    native=OwnedNative(tmp_path,tmp_path,tmp_path,'NOT_RUN');gateway=NS(endpoint='OFFLINE');native.gateway=gateway
    async def fail(*a,**kw):return {'status':'error'}
    monkeypatch.setattr(module,'call',fail);native.close(normal_only=True)
    assert native.gateway is gateway and native.status['cleanup_unconfirmed']


def test_native_route_does_not_change_when_recorded_scan_is_restored(tmp_path):
    from dsh_simulation_agent.ui_v05.app import create_app
    root=Path(__file__).parents[1];work=root/'workspace/ui-v05'/('stable-route-'+uuid4().hex)
    evidence=root/'evidence/ui-v05'/('stable-route-'+uuid4().hex)
    app=create_app(root,work,evidence,18802,development=True,native_standard=True,offline_fixture=True)
    before=dict(app.state.route);case=work/'case.cas.h5';case.write_bytes(b'OFFLINE')
    model=app.state.catalog.add(case);snapshot=work/'recorded.json'
    snapshot.write_text(json.dumps({'profile':{'case_file':str(case),'case_sha256':sha(case),'signature':{},'parameter_candidates':[]}}))
    model.update(snapshot=str(snapshot),snapshot_sha256=sha(snapshot));app.state.catalog.profiles.save(model)
    after=create_app(root,work,evidence,18802,development=True,native_standard=True,offline_fixture=True)
    assert before==after.state.route


def test_independent_release_refuses_changed_source_or_test_report(tmp_path):
    path=Path(__file__).parents[1]/'scripts/release_primary.py'
    spec=importlib.util.spec_from_file_location('release_primary_test',path);release=importlib.util.module_from_spec(spec);spec.loader.exec_module(release)
    root=tmp_path/'source';root.mkdir();work=tmp_path/'data';work.mkdir();identity=work/'runtime-identity.json';identity.write_text('{}')
    report=tmp_path/'tests.xml';report.write_text('<testsuite tests="1" failures="0" errors="0" skipped="0"/>')
    receipt={'status':'PASS','source_sha256':fingerprint(files(root)),'workspace':str(work),
        'previous_build_sha256':sha(identity),'test_reports':{str(report):sha(report)}}
    assert release.validate(receipt,root,work)==sha(identity)
    (root/'README.md').write_text('CHANGED')
    with pytest.raises(ValueError,match='SOURCE_MISMATCH'):release.validate(receipt,root,work)
    receipt['source_sha256']=fingerprint(files(root));report.write_text('<testsuite tests="1" failures="1"/>')
    with pytest.raises(ValueError,match='REPORT_CHANGED'):release.validate(receipt,root,work)
