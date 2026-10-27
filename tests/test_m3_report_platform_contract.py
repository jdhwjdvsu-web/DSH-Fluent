"""Real Platform/Grants integration with an explicitly synthetic native stub."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.capability_unlock.resources import BeforeMutationError


@pytest.fixture
def platform():
    root=Path(__file__).resolve().parents[1]
    run='m3-offline-'+uuid4().hex
    base='http://127.0.0.1:18820'
    app=create_app(root,root/'workspace/ui-v05'/run,root/'evidence/ui-v05'/run,18820,
                   development=True,native_standard=True,offline_fixture=False)
    with TestClient(app,base_url=base,headers={'Origin':base}) as client:
        client.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
        client.headers['x-ui-human-control']=client.get('/api/ui/bootstrap').json()['human_control']
        response=client.post('/api/ui/import?filename=OFFLINE_ONLY.cas.h5&kind=case',
            content=b'\x89HDF\r\n\x1a\nOFFLINE_NOT_FLUENT',headers={'content-type':'application/octet-stream'})
        response.raise_for_status();model=response.json()['model']
        response=client.post('/api/ui/tasks',json={'request_id':uuid4().hex,
            'model_id':model['model_id'],'goal':'OFFLINE_CONTRACT_ONLY_NO_MODEL_OR_FLUENT'})
        response.raise_for_status();task=response.json()['task']
        c=app.state.capability
        c.native_for(task['id']).task=task['id'];c.native_for(task['id']).session=task['session_id'];c.native_for(task['id']).gateway=object()
        yield app,task,c
        c.native_for(task['id']).gateway=None



def invoke(app,task,name,args,key=None,session=None):
    return app.state.tools.call(name,args,task_id=task['id'],session_id=session or task['session_id'],call_id=key or uuid4().hex)

def test_report_dispatch_without_approval_retains_identity_and_errors(platform,monkeypatch):
    app,task,c=platform;calls=[]
    monkeypatch.setattr(c.native_for(task['id']),'report_diagnose',lambda:calls.append(1) or {'native_error':'native unavailable','message':'OFFLINE'})
    assert not invoke(app,task,'fluent_report_diagnose',{},session='FOREIGN')['ok']
    result=invoke(app,task,'fluent_report_diagnose',{})
    assert not result['ok'] and result['error']['code']=='native unavailable' and calls==[1]
    Path(c.resources(task['id'])['case']).write_bytes(b'CHANGED')
    assert not invoke(app,task,'fluent_report_diagnose',{})['ok'] and calls==[1]
