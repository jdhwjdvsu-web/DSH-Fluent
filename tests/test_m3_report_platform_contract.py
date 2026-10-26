"""Real Platform/Grants integration with an explicitly synthetic native stub."""
import hashlib
import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.capability_unlock.authorization import BeforeMutationError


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
        c.native.task=task['id'];c.native.session=task['session_id'];c.native.gateway=object()
        yield app,task,c
        c.native.gateway=None


def prepare(c,task,operations,budget=2,level='R',contract=None):
    files={str(p):hashlib.sha256(Path(p).read_bytes()).hexdigest()
           for p in c.resources(task['id']).values() if p}
    return c.grants.prepare(task['id'],task['session_id'],level,files,operations,
        {'operations':budget,'seconds':60,'iterations':0},contract=contract)


def invoke(app,task,name,args,key='one',session=None):
    return app.state.tools.call(name,args,task_id=task['id'],
        session_id=session or task['session_id'],call_id=key)


def approve(c,task,grant):
    c.grants.approve(grant['id'],grant['fingerprint'],task=task['id'],
        session=task['session_id'],actor='OFFLINE_FIXTURE_NOT_REAL_HUMAN_APPROVAL')


def test_missing_historical_reviews_does_not_break_current_context(platform):
    app,task,c=platform
    reference=dict(origin_task='OFFLINE_OLD_TASK',origin_session='OFFLINE_OLD_SESSION',origin_url='http://127.0.0.1:18819/',
        origin_code='OFFLINE_OLD_CODE',goal='OFFLINE_REFERENCE_ONLY',research_sha256='a'*64,
        policy='HISTORICAL_ONLY_NO_APPROVAL_TRANSFER',messages=[])
    (c.workspace/'research-reference.json').write_text(json.dumps(reference),encoding='utf-8')
    result=invoke(app,task,'workbench_context',{})
    assert result['ok'] is True
    assert result['task_id']==task['id'] and result['session_id']==task['session_id']
    assert result['data']['research_reference']['prior_stages']=={}
    assert result['data']['research_reference']['prior_stages_status']=='NOT_AVAILABLE_IN_HANDOVER'
    with c.grants.db() as db:
        assert db.execute('SELECT COUNT(*) FROM grants').fetchone()[0]==0


def test_report_tool_needs_scope_approval_session_and_unchanged_resource(platform,monkeypatch):
    app,task,c=platform;calls=[]
    monkeypatch.setattr(c.native,'report_diagnose',lambda:calls.append('called') or {'fixture':True})
    grant=prepare(c,task,['research']);args={'grant':grant['id']}
    assert not invoke(app,task,'fluent_report_diagnose',args)['ok']
    assert calls==[]
    approve(c,task,grant)
    assert not invoke(app,task,'fluent_report_diagnose',args,session='FOREIGN')['ok']
    assert not invoke(app,task,'fluent_report_diagnose',{**args,'paths':['results']})['ok']
    assert calls==[]
    Path(c.resources(task['id'])['case']).write_bytes(b'CHANGED_OFFLINE_FIXTURE')
    failed=invoke(app,task,'fluent_report_diagnose',args)
    assert not failed['ok'] and calls==[]


def test_failure_envelope_and_receipt_survive_idempotency_and_budget(platform,monkeypatch,tmp_path):
    app,task,c=platform;calls=[]
    raw=tmp_path/'OFFLINE_RECEIPT.json';raw.write_text('{"fixture":true}',encoding='utf-8')
    diagnostic={'phase':'report_metadata','raw_path':str(raw),
        'raw_sha256':hashlib.sha256(raw.read_bytes()).hexdigest(),
        'errors':[{'type':'OFFLINE_ERROR','message':'OFFLINE_ONLY'}]}
    def fail():
        calls.append(1)
        return {'native_error':'OFFLINE_REPORT_ERROR','message':'OFFLINE_ONLY',
                'native_diagnostic':diagnostic,'capability_conclusion':'UNKNOWN'}
    monkeypatch.setattr(c.native,'report_diagnose',fail)
    grant=prepare(c,task,['research'],budget=1);approve(c,task,grant)
    args={'grant':grant['id']}
    one=invoke(app,task,'fluent_report_diagnose',args)
    assert not one['ok'] and one['error']['native_diagnostic']==diagnostic
    assert one['error']['capability_conclusion']=='UNKNOWN'
    replay=invoke(app,task,'fluent_report_diagnose',args)
    assert replay['error']['native_diagnostic']==diagnostic and len(calls)==1
    assert not invoke(app,task,'fluent_report_diagnose',args,key='second')['ok']
    assert len(calls)==1
    assert c.grants.get(grant['id'])['operations_used'][0]['state']=='COMPLETED'


def test_wrong_operation_grant_cannot_use_report_diagnostic(platform,monkeypatch):
    app,task,c=platform
    def denied():raise AssertionError('Native stub must not run')
    monkeypatch.setattr(c.native,'report_diagnose',denied)
    grant=prepare(c,task,['inspect']);approve(c,task,grant)
    result=invoke(app,task,'fluent_report_diagnose',{'grant':grant['id']})
    assert not result['ok'] and 'OPERATION_NOT_APPROVED' in result['error']['message']


def test_before_mutation_error_is_rejected_safe_with_original_diagnostic(platform,monkeypatch):
    app,task,c=platform
    diagnostic={'phase':'native_result','operation_phase':'objective_preflight',
                'raw_path':'OFFLINE_RECEIPT','raw_sha256':'a'*64,'mutates_model':False}
    calls=[]
    def denied(*a,**k):
        calls.append(1)
        error=BeforeMutationError('OFFLINE native inactive')
        error.native_diagnostic=diagnostic
        raise error
    monkeypatch.setattr(c.native,'objective',denied)
    objective={'name':'offline_report','surface':'offline-wall','type':'surface-areaavg','field':'temperature','unit':'K'}
    grant=prepare(c,task,['objective_create'],level='D',contract={'objective':objective})
    approve(c,task,grant)
    args={'grant':grant['id'],'name':'offline_report','surface':'offline-wall','create':True}
    result=invoke(app,task,'fluent_objective',args)
    assert not result['ok'] and result['error']['native_diagnostic']==diagnostic
    assert c.grants.get(grant['id'])['operations_used'][0]['state']=='REJECTED_SAFE'
    assert not invoke(app,task,'fluent_objective',args)['ok']
    assert len(calls)==1  # Rejected operations are not silently replayed.
