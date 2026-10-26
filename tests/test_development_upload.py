"""Offline import/security contracts; HDF signatures below are fixtures, not Fluent acceptance."""
from pathlib import Path
from uuid import uuid4
import hashlib
import json

from fastapi.testclient import TestClient
import pytest
from dsh_simulation_agent.ui_v05.app import create_app
from test_preview_security import authorize, ORIGIN

ROOT=Path(__file__).resolve().parents[1]
HDF=b'\x89HDF\r\n\x1a\nOFFLINE_HDF_SIGNATURE_ONLY'


@pytest.fixture
def dev(monkeypatch):
    monkeypatch.delenv('DSH_FLUENT_API_KEY',raising=False)
    name='upload-contract-'+uuid4().hex
    app=create_app(ROOT,ROOT/'workspace/ui-v05'/name,ROOT/'evidence/ui-v05'/name,18802,development=True)
    with TestClient(app,base_url=ORIGIN) as client:
        headers,_=authorize(app,client)
        yield app,client,headers


def upload(c,h,kind='case',mid=None,body=HDF,name=None):
    params={'kind':kind,'filename':name or {'case':'test.cas.h5','data':'test.dat.h5','input':'input.txt'}[kind]}
    if mid:params['model_id']=mid
    return c.post('/api/ui/import',params=params,headers=h,content=body)


def create(c,h,mid):
    r=c.post('/api/ui/tasks',headers=h,json={'request_id':uuid4().hex,'model_id':mid,'goal':'Offline upload contract only'})
    assert r.status_code==201,r.text
    return r.json()['task']


def test_case_only_task_resource_binding_and_no_implicit_native_authority(dev):
    app,c,h=dev
    r=upload(c,h);assert r.status_code==200,r.text
    mid=r.json()['model']['model_id'];task=create(c,h,mid)
    models=c.get('/api/ui/models').json()['models'];state=c.get('/api/ui/development',params={'model_id':mid}).json()
    assert state['model']==models[0]
    assert not models[0]['loaded'] and models[0]['resources']['case']['sha256']==hashlib.sha256(HDF).hexdigest()
    prepared=c.post(f"/api/ui/tasks/{task['id']}/capability/grants",headers=h,json={
        'level':'R','operations':['connect','research','inspect'],'budget':{'operations':10,'seconds':60,'iterations':0}})
    assert prepared.status_code==200,prepared.text
    grant=prepared.json();assert grant['status']=='AWAITING_APPROVAL'
    rejected=c.post(f"/api/ui/tasks/{task['id']}/capability/connect/{grant['id']}",headers=h)
    assert rejected.status_code==409 and 'CURRENT_APPROVAL_REQUIRED' in rejected.text
    assert app.state.capability.native.proc is None and app.state.bridges=={}


def test_attachments_are_immutable_versions_and_task_refresh_keeps_binding(dev):
    app,c,h=dev
    first=upload(c,h).json()['model'];task=create(c,h,first['model_id'])
    data=upload(c,h,'data',first['model_id'],HDF+b'DATA').json()['model']
    final=upload(c,h,'input',data['model_id'],b'// imported text only\n1\n').json()['model']
    assert len({first['model_id'],data['model_id'],final['model_id']})==3
    assert set(final['resources'])=={'case','data','input'}
    assert final['data_sha256']==data['data_sha256']
    assert app.state.catalog.get(first['model_id'])['data_file'] is None
    projection=c.get('/api/ui/tasks/'+task['id']).json()
    assert projection['binding']['model_id']==first['model_id']
    assert set(projection['model_resources']['resources'])=={'case'}
    final_task=create(c,h,final['model_id'])
    assert set(app.state.capability.resources(final_task['id']))=={'case','data','input'}
    for _ in range(2):
        state=c.get('/api/ui/tasks/'+final_task['id']).json()
        assert state['task']['session_id']==final_task['session_id']
        assert state['model_resources']['resources']==final['resources']
    again=upload(c,h,'input',final['model_id'],b'// imported text only\n1\n').json()['model']
    assert again['model_id']==final['model_id']
    assert app.state.capability.native.proc is None


@pytest.mark.parametrize('kind,name,body,code',[
    ('case','data.dat.h5',HDF,'FILE_TYPE_DOES_NOT_MATCH_IMPORT_ENTRY'),
    ('data','model.cas.h5',HDF,'FILE_TYPE_DOES_NOT_MATCH_IMPORT_ENTRY'),
    ('input','data.dat.h5',HDF,'PERFORATED_INPUT_TXT_REQUIRED'),
    ('case','../model.cas.h5',HDF,'INVALID_FILENAME'),
    ('case','bad.cas.h5',b'not HDF5','HDF5_SIGNATURE_REQUIRED'),
    ('input','input.txt',b'\x00binary','INPUT_MUST_BE_NONEMPTY_PLAIN_TEXT'),
    ('input','input.txt',b'\xff','INPUT_TEXT_ENCODING_UTF8_OR_ASCII_REQUIRED'),
])
def test_upload_errors_are_explicit_and_not_registered(dev,kind,name,body,code):
    app,c,h=dev
    first=upload(c,h).json()['model']['model_id']
    r=upload(c,h,kind,first if kind!='case' else None,body,name)
    assert r.status_code==422 and code in r.text
    assert len(c.get('/api/ui/models').json()['models'])==1
    assert len(list(app.state.catalog.workspace.glob('imports/*/*')))==1


def test_declared_size_limits_and_unbound_attachments(dev):
    app,c,h=dev
    assert upload(c,h,'data').status_code==422
    assert upload(c,h,'input',body=b'valid text').status_code==422
    first=upload(c,h).json()['model']['model_id']
    assert upload(c,{**h,'content-length':str(513*1024*1024)}).status_code==413
    r=upload(c,{**h,'content-length':str(9*1024*1024)},'input',first,b'x')
    assert r.status_code==413 and 'INPUT_SIZE_LIMIT_8_MIB' in r.text


def test_cross_owner_resource_access_and_forged_paths_denied(dev):
    app,c,h=dev
    first=upload(c,h).json()['model']['model_id']
    other=TestClient(app,base_url=ORIGIN)
    try:
        oh,_=authorize(app,other)
        assert other.get('/api/ui/models').json()['models']==[]
        assert other.get('/api/ui/development',params={'model_id':first}).status_code==404
        assert upload(other,oh,'data',first).status_code==404
        assert upload(other,oh,'input',first,b'text').status_code==404
        assert c.post('/api/ui/import?filename=x.cas.h5&kind=case',content=HDF,headers={'origin':ORIGIN}).status_code==403
    finally:other.close()


def test_input_hash_changes_invalidate_task_resource_access(dev):
    app,c,h=dev
    first=upload(c,h).json()['model']['model_id']
    bound=upload(c,h,'input',first,b'original text').json()['model']
    task=create(c,h,bound['model_id'])
    Path(bound['input_file']).write_bytes(b'changed fixture')
    r=c.get('/api/ui/tasks/'+task['id']+'/capability')
    assert r.status_code==409 and 'MODEL_INPUT_IDENTITY_CHANGED' in r.text


def test_import_path_junction_is_rejected(dev,tmp_path):
    import _winapi
    app,c,h=dev
    outside=tmp_path/'outside';outside.mkdir()
    _winapi.CreateJunction(str(outside),str(app.state.catalog.workspace/'imports'))
    response=upload(c,h)
    assert response.status_code==409 and 'REPARSE_POINT_REJECTED' in response.text
    assert list(outside.iterdir())==[]
