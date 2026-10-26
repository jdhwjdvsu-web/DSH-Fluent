"""Offline HTTP contracts. Synthetic Case; no real model or Fluent launch."""
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.capability_unlock.authorization import sha

@pytest.fixture
def scope(monkeypatch):
 root=Path(__file__).resolve().parents[2];run='rd-http-'+uuid4().hex[:8]
 app=create_app(root,root/'workspace/ui-v05'/run,root/'evidence/ui-v05'/run,18815,development=True,native_standard=True,offline_fixture=False)
 async def no_model(*args,**kw):return {'offline_no_model':True}
 app.state.continue_approval=no_model
 def never_connect(*args,**kw):raise AssertionError('REAL_FLUENT_MUST_NOT_BE_CALLED')
 monkeypatch.setattr(app.state.capability.native,'connect',never_connect)
 with TestClient(app,base_url='http://127.0.0.1:18815',headers={'Origin':'http://127.0.0.1:18815'}) as client:
  assert client.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).status_code==200
  client.headers['x-ui-human-control']=client.get('/api/ui/bootstrap').json()['human_control']
  m=client.post('/api/ui/import?filename=OFFLINE_CONTRACT.cas.h5&kind=case',content=b'\x89HDF\r\n\x1a\nSYNTHETIC_NOT_FLUENT',headers={'content-type':'application/octet-stream'}).json()['model']
  t=client.post('/api/ui/tasks',json={'request_id':uuid4().hex,'model_id':m['model_id'],'goal':'OFFLINE_CONTRACT_NO_MODEL_NO_FLUENT'}).json()['task']
  yield app,client,t

def prepare(client,t,level='R'):
 r=client.post('/api/ui/tasks/'+t['id']+'/capability/grants',json={'level':level,'operations':['connect','research','inspect','disconnect'] if level=='R' else ['objective_create'],'budget':{'operations':3,'seconds':60,'iterations':0},'contract':{'objective':{'name':'test_report','surface':'synthetic','type':'surface-areaavg','field':'temperature','unit':'K'}}})
 assert r.status_code==200,r.text
 return r.json()

def test_development_profile_has_no_offline_hard_block_and_no_implicit_connect(scope):
 app,c,t=scope
 assert app.state.capability.offline_native is False
 result=app.state.tools.call('fluent_research',{'grant':'not-approved','operation':'get_state','arguments':{}},task_id=t['id'],session_id=t['session_id'],call_id='negative')
 assert not result['ok'] and 'OFFLINE_NATIVE_INSTANCE' not in str(result)
 g=prepare(c,t)
 r=c.post('/api/ui/tasks/'+t['id']+'/capability/connect/'+g['id'])
 assert r.status_code==409 and 'CURRENT_APPROVAL_REQUIRED' in r.text
 assert app.state.capability.native.status['connection']=='NOT_CONNECTED'

def test_button_and_chat_approvals_use_same_engineering_ledger(scope):
 app,c,t=scope;g=prepare(c,t)
 assert c.post('/api/ui/tasks/'+t['id']+'/capability/grants/'+g['id']+'/approve',json={'fingerprint':'wrong'}).status_code==409
 response=c.post('/api/ui/tasks/'+t['id']+'/capability/grants/'+g['id']+'/approve',json={'fingerprint':g['fingerprint']})
 assert response.status_code==200,response.text
 assert app.state.capability.grants.get(g['id'])['status']=='APPROVED'
 d=prepare(c,t,'D')
 response=c.post('/api/agent-v1/tasks/'+t['id']+'/messages',json={'message_id':'p1-message-'+uuid4().hex,'text':'批准 '+d['id']})
 assert response.status_code==202,response.text
 assert app.state.capability.grants.get(d['id'])['status']=='APPROVED'
 with pytest.raises(ValueError):app.state.capability.grants.check(g['id'],t['id'],t['session_id'],'objective_create')
 assert not app.state.bridges and app.state.capability.native.status['connection']=='NOT_CONNECTED'

def test_rd_preparation_reuses_native_security_receipt_without_legacy_development(scope,monkeypatch):
 app,c,t=scope
 from dsh_simulation_agent.capability_unlock import research_session
 resource=app.state.capability.resources(t['id'])['case']
 monkeypatch.setattr(research_session,'CASE_SHA',sha(resource)) # Explicit synthetic identity in this offline test only.
 r=c.post('/api/ui/tasks/'+t['id']+'/capability/research-session')
 assert r.status_code==200,r.text
 g=r.json();assert g['status']=='AWAITING_APPROVAL' and g['payload']['level']=='RD'
 assert g['payload']['contract']['security_receipt_sha256']
 assert app.state.tools.development is None
 assert g['payload']['budget']['iterations']==0
 assert app.state.capability.native.status['connection']=='NOT_CONNECTED'

def test_wrong_case_and_excess_budget_stay_blocked(scope):
 app,c,t=scope
 r=c.post('/api/ui/tasks/'+t['id']+'/capability/research-session')
 assert r.status_code==409 and 'CASE_SHA256' in r.text
 r=c.post('/api/ui/tasks/'+t['id']+'/capability/grants',json={'level':'R','operations':['connect'],'budget':{'operations':101,'seconds':601,'iterations':0}})
 assert r.status_code==409 and 'RESOURCE_LIMIT' in r.text

def test_native_authored_directory_reuses_existing_adapter_executor_without_fluent(scope,monkeypatch):
 app,c,t=scope
 from dsh_simulation_agent.p3.sandbox import create_work
 checkout=app.state.capability.root.parent/'dev'/t['id'];create_work(checkout)
 project=checkout/'adapters/synthetic';project.mkdir(parents=True)
 (project/'adapter.py').write_text('def adapt(client, payload):\n    return {"value": payload["value"] + 1}\n',encoding='utf-8')
 r=c.post('/api/ui/tasks/'+t['id']+'/capability/grants',json={'level':'D','operations':['adapter_test'],'budget':{'operations':2,'seconds':60,'iterations':0}})
 assert r.status_code==200;g=r.json()
 assert c.post('/api/ui/tasks/'+t['id']+'/capability/grants/'+g['id']+'/approve',json={'fingerprint':g['fingerprint']}).status_code==200
 monkeypatch.setattr(app.state.capability.native,'require',lambda *args:None) # No native calls in this pure replay fixture.
 result=app.state.tools.call('fluent_adapter_test',{'grant':g['id'],'project':'adapters/synthetic','payload':{'value':2}},task_id=t['id'],session_id=t['session_id'],call_id='offline-pure-adapter')
 assert result['ok'],result
 assert result['data']['status']=='PASS' and result['data']['adapter_result']['value']=={'value':3}
 assert result['data']['transcript']==[] and result['source']['live_solver_contacted'] is False
 assert app.state.tools.development is None
