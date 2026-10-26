"""Offline resource contracts. Synthetic fixtures are NOT Fluent tables/Cases."""
import hashlib
import json
import shutil
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.ui_v05.source_changes import copy_source
from dsh_simulation_agent.capability_unlock import combustion_resources as cr
from dsh_simulation_agent.capability_unlock.native import OwnedNative
from dsh_simulation_agent.capability_unlock.authorization import BeforeMutationError

ROOT=Path(__file__).resolve().parents[1]
BASE='http://127.0.0.1:18821'
CASE=b'\x89HDF\r\n\x1a\nOFFLINE_SYNTHETIC_CASE_ONLY'
TABLE=b'(0 "Fluent2023R1")\n(0 "PDF Variables:")\nOFFLINE_SYNTHETIC_TABLE_ONLY'
CSHA=hashlib.sha256(CASE).hexdigest()
TSHA=hashlib.sha256(TABLE).hexdigest()


@pytest.fixture
def scoped_pair(monkeypatch):
    monkeypatch.setitem(cr.APPROVED_TABLES,CSHA,dict(sha256=TSHA,size_bytes=len(TABLE),logical_name='combustor_effusion.pdf'))


@pytest.fixture
def env(scoped_pair):
    run='fgm-offline-'+uuid4().hex
    app=create_app(ROOT,ROOT/'workspace/ui-v05'/run,ROOT/'evidence/ui-v05'/run,18821,development=True,native_standard=True,offline_fixture=False)
    with TestClient(app,base_url=BASE,headers={'Origin':BASE}) as c:
        c.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
        c.headers['x-ui-human-control']=c.get('/api/ui/bootstrap').json()['human_control']
        model=upload(c,'case','OFFLINE_ONLY.cas.h5',CASE).json()['model']
        yield app,c,model


def upload(c,kind,name,content,mid=None,headers=None):
    return c.post('/api/ui/import',params=dict(filename=name,kind=kind,**({'model_id':mid} if mid else {})),
        content=content,headers={'content-type':'application/octet-stream',**(headers or {})})


def test_import_freezes_four_resource_identity_without_touching_old_task(env):
    app,c,model=env
    original=Path(model['case_file']).read_bytes()
    old=c.post('/api/ui/tasks',json=dict(request_id=uuid4().hex,model_id=model['model_id'],goal='OFFLINE_OLD_TASK')).json()['task']
    response=upload(c,'combustion_table','combustor_effusion.pdf',TABLE,model['model_id'])
    assert response.status_code==200,response.text
    new=response.json()['model']
    assert new['model_id']!=model['model_id'] and new['combustion_table_sha256']==TSHA
    assert Path(new['case_file']).read_bytes()==original and new['case_file']!=model['case_file']
    assert Path(new['case_file']).parent==Path(new['combustion_table_file']).parent
    assert Path(model['case_file']).read_bytes()==original
    assert c.get('/api/ui/tasks/'+old['id']).json()['binding']['model_id']==model['model_id']
    assert not app.state.catalog.get(model['model_id']).get('combustion_table_file')
    task=c.post('/api/ui/tasks',json=dict(request_id=uuid4().hex,model_id=new['model_id'],goal='OFFLINE_NEW_BUNDLE')).json()['task']
    controller=app.state.capability;resources=controller.resources(task['id'])
    assert set(resources)=={'case','combustion_table'}
    grant=controller.grants.prepare(task['id'],task['session_id'],'R',
        {p:cr.sha(p) for p in resources.values()},['connect'],{'operations':1,'seconds':30,'iterations':0})
    assert TSHA in grant['payload']['files'].values()
    controller.grants.approve(grant['id'],grant['fingerprint'],task=task['id'],session=task['session_id'],actor='OFFLINE_FIXTURE_ONLY')
    Path(resources['combustion_table']).write_bytes(TABLE+b'CHANGED')
    with pytest.raises(ValueError):controller.grants.check(grant['id'],task['id'],task['session_id'],'connect')
    assert controller.native.status['connection']=='NOT_CONNECTED'


@pytest.mark.parametrize('change',['wrong_case','bad_name','document_pdf','size','hash','limit','other_owner'])
def test_upload_rejects_unapproved_or_malformed_resources(env,change):
    app,c,model=env;data=TABLE;name='combustor_effusion.pdf';mid=model['model_id'];headers={}
    if change=='wrong_case':mid=upload(c,'case','OTHER.cas.h5',CASE+b'OTHER').json()['model']['model_id']
    if change=='bad_name':name='../combustor_effusion.pdf'
    if change=='document_pdf':data=b'%PDF-1.7'+b' '* (len(TABLE)-8)
    if change=='size':data=TABLE+b'EXTRA'
    if change=='hash':data=TABLE[:-1]+b'X'
    if change=='limit':headers={'content-length':str(cr.TABLE_LIMIT+1)}
    if change=='other_owner':
        other=TestClient(app,base_url=BASE,headers={'Origin':BASE})
        try:
            other.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
            other.headers['x-ui-human-control']=other.get('/api/ui/bootstrap').json()['human_control']
            assert upload(other,'combustion_table',name,data,mid).status_code in (403,404)
        finally:other.close()
        return
    result=upload(c,'combustion_table',name,data,mid,headers)
    assert result.status_code in (413,422),result.text
    assert not app.state.catalog.get(model['model_id']).get('combustion_table_file')
    assert app.state.capability.native.status['connection']=='NOT_CONNECTED'


def test_native_missing_table_rejected_before_any_process(scoped_pair,tmp_path,monkeypatch):
    case=tmp_path/'case.cas.h5';case.write_bytes(CASE)
    native=OwnedNative(tmp_path,tmp_path,tmp_path,tmp_path/'not-executed.exe')
    monkeypatch.setattr('subprocess.Popen',lambda *a,**k:pytest.fail('No process may start'))
    with pytest.raises(BeforeMutationError,match='BOUND_COMBUSTION_TABLE_REQUIRED'):
        native.connect(case,task='OFFLINE',session='OFFLINE',seconds=30)
    assert native.proc is None and native.gateway is None


def test_native_table_bad_location_or_hash_rejected(scoped_pair,tmp_path,monkeypatch):
    case=tmp_path/'case.cas.h5';case.write_bytes(CASE)
    other=tmp_path/'other';other.mkdir()
    table=other/'combustor_effusion.pdf';table.write_bytes(TABLE)
    native=OwnedNative(tmp_path,tmp_path,tmp_path,tmp_path/'not-executed.exe')
    monkeypatch.setattr('subprocess.Popen',lambda *a,**k:pytest.fail('No process may start'))
    with pytest.raises(BeforeMutationError,match='BUNDLE'):
        native.connect(case,task='OFFLINE',session='OFFLINE',seconds=30,combustion_table=table)
    table.write_bytes(TABLE[:-1]+b'X')
    with pytest.raises(BeforeMutationError,match='SHA256'):
        native.connect(case,task='OFFLINE',session='OFFLINE',seconds=30,combustion_table=table)


def test_table_reparse_rejected(scoped_pair,tmp_path):
    import _winapi
    source=tmp_path/'source';source.mkdir();(source/'combustor_effusion.pdf').write_bytes(TABLE)
    junction=tmp_path/'junction';_winapi.CreateJunction(str(source),str(junction))
    with pytest.raises(ValueError,match='REPARSE'):cr.validate_table(junction/'combustor_effusion.pdf',CSHA)


@pytest.mark.parametrize('text,status',[
    ('PDF file successfully read.','NATIVE_TABLE_READ_CONFIRMED'),
    ('PDF file successfully read.\nThe file X could not be found/opened.','EXTERNAL_RESOURCE_MISSING'),
    ('API connected, models readable','NOT_VERIFIED')])
def test_startup_read_evidence_never_becomes_model_or_mapping_qualification(tmp_path,text,status):
    (tmp_path/'owned.trn').write_text(text)
    result=cr.observe_load(tmp_path)
    assert result['status']==status
    assert result['model_ready']=='NOT_VERIFIED' and result['tagged_face_per_hole']=='UNKNOWN'
    assert result['solver_executed_by_this_probe'] is False
    assert result['transcripts'][0]['sha256']==cr.sha(tmp_path/'owned.trn')


def test_existing_child_handover_preserves_table_hash_not_old_grants(scoped_pair,tmp_path,monkeypatch):
    root=tmp_path/'source';copy_source(ROOT,root)
    shutil.copytree(ROOT/'apps/web/dist',root/'apps/web/dist')
    (tmp_path/'runtime-assets.json').write_bytes((ROOT.parent/'runtime-assets.json').read_bytes())
    resources=tmp_path/'original';resources.mkdir()
    case=resources/'case.cas.h5';case.write_bytes(CASE)
    table=resources/'combustor_effusion.pdf';table.write_bytes(TABLE)
    research=dict(origin_task='OLD_OFFLINE_TASK',origin_session='OLD_OFFLINE_SESSION',origin_url='http://127.0.0.1:18820/',
        origin_code='OLD_CODE',goal='OFFLINE_TABLE_HANDOVER',messages=[],policy='REFERENCE_ONLY_NO_APPROVAL_REUSE',
        binding=dict(model=dict(case_file=str(case),case_sha256=CSHA,combustion_table_file=str(table),
            combustion_table_sha256=TSHA,name='OFFLINE_CASE')))
    reference=tmp_path/'research.json';reference.write_text(json.dumps(research))
    monkeypatch.setenv('DSH_SOURCE_CHANGE_HANDOVER',str(reference))
    app=create_app(root,root/'workspace/ui-v05/child',root/'evidence/ui-v05/child',18821,development=True,native_standard=True,offline_fixture=False)
    with TestClient(app,base_url=BASE,headers={'Origin':BASE}) as c:
        owner=uuid4().hex
        c.post('/api/ui/authorize',json={'ticket':app.state.security.issue(owner=owner)}).raise_for_status()
        c.headers['x-ui-human-control']=c.get('/api/ui/bootstrap').json()['human_control']
        response=c.post('/api/ui/source-change-claim',json=dict(owner=owner,research_sha256=cr.sha(reference)))
        assert response.status_code==200,response.text
        task=response.json()['task']
        assert task['id']!='OLD_OFFLINE_TASK' and task['session_id']!='OLD_OFFLINE_SESSION'
        bound=app.state.capability.resources(task['id'])
        assert cr.validate_bundle(bound['case'],bound['combustion_table'])['sha256']==TSHA
        assert cr.sha(table)==TSHA
        with app.state.capability.grants.db() as db:assert db.execute('SELECT COUNT(*) FROM grants').fetchone()[0]==0
        assert app.state.capability.native.status['connection']=='NOT_CONNECTED'
