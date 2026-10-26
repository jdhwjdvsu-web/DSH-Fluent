"""New owned offline server only. Never import legacy test fixtures/services."""
from pathlib import Path
import json,time,uuid,os
import httpx
import pytest
from contextlib import closing

pytestmark=pytest.mark.network # Requires a separately launched native fixture server.
BASE='http://127.0.0.1:18814'
RUN=Path(__file__).resolve().parents[3]
INSTANCE=json.loads(Path(os.environ.get('DSH_NATIVE_TEST_INSTANCE',RUN/'instance.json')).read_text(encoding='utf-8'))
WORK=Path(INSTANCE['workspace'])
EVIDENCE=RUN/'evidence'/('integration-'+uuid.uuid4().hex[:12])
EVIDENCE.mkdir(exist_ok=False)
(RUN/'evidence/latest-integration.json').write_text(json.dumps({'directory':str(EVIDENCE)}),encoding='utf-8')

def save(name,value):
    (EVIDENCE/(name+'.json')).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

def authenticate():
    admin=json.loads((WORK/'.local-launch.json').read_text(encoding='utf-8'))['admin']
    client=httpx.Client(base_url=BASE,headers={'Origin':BASE},timeout=100,trust_env=False)
    token=client.post('/internal/ui-ticket',headers={'authorization':'Bearer '+admin}).json()['ticket']
    assert client.post('/api/ui/authorize',json={'ticket':token}).status_code==200
    bootstrap=client.get('/api/ui/bootstrap').json()
    assert bootstrap['offline_fixture'] is True and bootstrap['native_standard'] is True
    client.headers['x-ui-human-control']=bootstrap['human_control']
    return client

@pytest.fixture(scope='module')
def client():
    with closing(authenticate()) as client:
        yield client

@pytest.fixture(scope='module')
def model(client):
    response=client.post('/api/ui/import?filename=OFFLINE_API_FIXTURE.cas.h5&kind=case',content=b'\x89HDF\r\n\x1a\nOFFLINE_SYNTHETIC_NOT_A_FLUENT_CASE',headers={'content-type':'application/octet-stream'})
    assert response.status_code==200,response.text
    return response.json()['model']

def task(client,model):
    response=client.post('/api/ui/tasks',json={'request_id':uuid.uuid4().hex,'model_id':model['model_id'],'goal':'离线原生 Standard 集成测试，禁止 Fluent 连接与求解。'})
    assert response.status_code==201,response.text
    return response.json()['task']

def prompt(client,t,text):
    identifier='p1-message-'+uuid.uuid4().hex
    response=client.post('/api/agent-v1/tasks/'+t['id']+'/messages',json={'message_id':identifier,'text':text})
    assert response.status_code==202,response.text
    return identifier

def wait(client,t,identifier):
    until=time.monotonic()+90
    while time.monotonic()<until:
        response=client.get('/api/agent-v1/tasks/'+t['id']+'/messages/'+identifier)
        response.raise_for_status();value=response.json()
        if value['status'] in {'agent_idle','failed','RUNTIME_LOST','done'}:
            assert value['status'] in {'agent_idle','done'},value
            return value
        time.sleep(.2)
    raise AssertionError('native turn did not finish')

def events(client,t):
    return client.get('/api/agent-v1/tasks/'+t['id']+'/events').json()['events']

def results(rows):
    return [r['payload'] for r in rows if r['kind']=='session.event' and r['payload']['type']=='tool/result']

def pending(client,t,field='pending'):
    until=time.monotonic()+60
    while time.monotonic()<until:
        state=client.get('/api/ui/tasks/'+t['id']+'/native').json()
        if state.get(field):return state[field][0]
        time.sleep(.15)
    raise AssertionError('no native pending interaction')

def policy(client,t,mode):
    r=client.post('/api/ui/tasks/'+t['id']+'/native/policy',json={'mode':mode})
    assert r.status_code==200,r.text

@pytest.fixture(scope='module')
def primary(client,model):
    t=task(client,model);identifier=prompt(client,t,'离线验证：原生开发');wait(client,t,identifier)
    rows=events(client,t)
    state=client.get('/api/ui/tasks/'+t['id']+'/native').json()
    save('native-development',{'task':t,'state':state,'events':rows})
    return t,rows,state

def test_native_standard_and_existing_engineering_register_together(primary):
    t,rows,state=primary
    names=set(state['tool_names'])
    assert len(names)==56
    assert {'read','write','edit','pwsh','glob','grep','skill','schedule_list','ask_user_question','fluent_tools','fluent_adapter_test','fluent_research','capability_operations'}<=names
    assert 'development_source_edit' not in names
    registry=json.loads((WORK/'agent/tasks'/t['id']/'native-tool-registry.json').read_text())
    assert registry['agent_preset']=='standard'
    assert all(s['loaded'] for s in registry['services'])
    assert registry['sandbox']['mode']=='workspace-write'

def test_real_confined_pytest_failure_edit_and_success_are_projected(primary):
    t,rows,state=primary
    calls=[r['payload'] for r in rows if r['kind']=='session.event' and r['payload']['type']=='tool/call']
    assert [p['data']['name'] for p in calls]==['write','write','pwsh','read','edit','pwsh','glob','fluent_tools']
    rr=results(rows)
    assert len(rr)==8
    assert rr[2]['data']['meta']['exitCode']==1
    assert rr[5]['data']['meta']['exitCode']==0
    assert '2 passed' in json.dumps(rr[5],ensure_ascii=False)
    assert rr[2]['data']['meta']['sandbox']['mode']=='workspace-write'
    assert rr[2]['data']['meta']['sandbox']['enforcement']=='partial'
    assert rr[4]['data']['message']['isError'] is False
    assert (Path(state['cwd'])/'native_value.py').read_text()=='VALUE = 3\n'
    assert not any(r['kind']=='ui.event_omitted' and r['payload'] for r in rows)

def test_native_resume_and_platform_failure_is_native_error(client,primary):
    t,rows,state=primary
    count=sum(r['kind']=='session.event' and r['payload']['type']=='tool/call' for r in rows)
    assert client.post('/api/agent-v1/tasks/'+t['id']+'/release-runtime').status_code==200
    identifier=prompt(client,t,'离线验证：失败状态');wait(client,t,identifier)
    newer=events(client,t);rr=results(newer)
    assert len([r for r in newer if r['kind']=='session.event' and r['payload']['type']=='tool/call'])==count+2
    assert rr[-2]['data']['message']['isError'] is True
    assert 'OFFLINE_NATIVE_INSTANCE_FLUENT_DISABLED' in json.dumps(rr[-2])
    assert rr[-1]['data']['message']['isError'] is False
    assert client.get('/api/ui/tasks/'+t['id']).json()['task']['session_id']==t['session_id']
    assert client.get('/api/ui/tasks/'+t['id']+'/native').json()['cwd']==state['cwd']
    save('native-resume-and-error',{'task':t,'events':newer})

@pytest.fixture(scope='module')
def interactions(client,model):
    t=task(client,model);identifier=prompt(client,t,'离线验证：沙箱边界');wait(client,t,identifier)
    return t

def test_windows_actual_outside_write_denied_and_credentials_scrubbed(client,interactions):
    rr=results(events(client,interactions))
    assert rr[0]['data']['meta']['sandbox']['mode']=='workspace-write'
    text=json.dumps(rr[0],ensure_ascii=False)
    assert 'OUTSIDE_WRITE_DENIED' in text and 'OUTSIDE_WRITE_UNEXPECTED' not in text
    assert 'CREDENTIAL_ENV_EXPOSED' not in text
    assert 'Python 3.13.13' in text and 'v24.16.0' in text
    assert not (RUN/'dev/outside-sacrifice.txt').exists()
    save('windows-confinement',rr[0])

def test_native_button_approval_executes_only_confined_write(client,interactions):
    t=interactions;policy(client,t,'read-only')
    identifier=prompt(client,t,'离线验证：原生审批，按钮批准')
    item=pending(client,t)
    assert item['scope']=='DSH_NATIVE_TOOL_ONLY'
    assert client.post('/api/ui/tasks/'+t['id']+'/native/answer',json={'approval_id':'wrong-id','decision':'allowed-once'}).status_code==409
    assert client.post('/api/ui/tasks/'+t['id']+'/native/answer',json={'approval_id':item['id'],'decision':'allowed-once'}).status_code==200
    wait(client,t,identifier)
    state=client.get('/api/ui/tasks/'+t['id']+'/native').json()
    assert state['pending']==[] and state['permission_mode']=='read-only'
    assert (Path(state['cwd'])/'native-approval.txt').read_text()=='Native approved confined write\n'
    assert results(events(client,t))[-1]['data']['message']['isError'] is False
    assert client.post('/api/ui/tasks/'+t['id']+'/native/answer',json={'approval_id':item['id'],'decision':'allowed-once'}).status_code==409
    save('native-button-approval',events(client,t))

def test_native_chat_approval_is_distinct_from_engineering_grants(client,interactions):
    t=interactions;identifier=prompt(client,t,'离线验证：原生审批，聊天批准')
    item=pending(client,t)
    approval=prompt(client,t,'批准原生操作 '+item['id'])
    wait(client,t,approval);wait(client,t,identifier)
    rows=events(client,t)
    native=[r for r in rows if r['kind']=='ui.native_approval_answer']
    assert native[-1]['payload']['source']=='human_chat'
    assert native[-1]['payload']['engineering_grant_created'] is False
    assert client.get('/api/ui/tasks/'+t['id']+'/capability').json()['grants']==[]
    save('native-chat-approval',rows)

def test_native_rejection_and_unconfined_mode_cannot_be_used(client,interactions):
    t=interactions;identifier=prompt(client,t,'离线验证：原生审批，拒绝')
    item=pending(client,t)
    assert client.post('/api/ui/tasks/'+t['id']+'/native/answer',json={'approval_id':item['id'],'decision':'rejected'}).status_code==200
    wait(client,t,identifier)
    assert results(events(client,t))[-1]['data']['message']['isError'] is True
    assert client.post('/api/ui/tasks/'+t['id']+'/native/policy',json={'mode':'danger-full-access'}).status_code==422
    identifier=prompt(client,t,'离线验证：完全权限必须拒绝');wait(client,t,identifier)
    rr=results(events(client,t))[-1]
    assert rr['data']['message']['isError'] is True and 'UNCONFINED_ESCALATION_DISABLED' in json.dumps(rr)
    assert client.get('/api/ui/tasks/'+t['id']+'/native').json()['pending']==[]
    save('native-rejection-and-unconfined-denial',rr)

def test_native_question_round_trip_uses_native_service(client,interactions):
    t=interactions;identifier=prompt(client,t,'离线验证：原生问题')
    item=pending(client,t,'questions')
    assert item['questions'][0]['id']=='native-choice'
    response=client.post('/api/ui/tasks/'+t['id']+'/native/question',json={'question_id':item['id'],'answers':[{'id':'native-choice','selected':['保持隔离开发']}]})
    assert response.status_code==200,response.text
    wait(client,t,identifier)
    assert '保持隔离开发' in json.dumps(results(events(client,t))[-1],ensure_ascii=False)
    assert client.get('/api/ui/tasks/'+t['id']+'/native').json()['questions']==[]
    save('native-question',events(client,t))

def test_existing_local_auth_csrf_and_task_ownership_still_hold(client,primary):
    t,_,_=primary
    assert httpx.get(BASE+'/api/ui/bootstrap',headers={'Host':'evil.invalid'},trust_env=False).status_code==403
    assert client.get('/api/ui/bootstrap',headers={'Origin':'https://evil.invalid'}).status_code==403
    assert client.post('/api/ui/tasks/'+t['id']+'/native/policy',json={'mode':'read-only'},headers={'x-ui-human-control':''}).status_code==403
    with closing(authenticate()) as other:
        assert other.get('/api/ui/tasks/'+t['id']+'/native').status_code==404
    assert client.post('/internal/tools',json={'name':'fluent_connect','arguments':{'grant':'anything'},'session_id':t['session_id'],'call_id':'negative'}).status_code==403

def test_native_host_http_cannot_bypass_controlled_platform(client,primary):
    t,_,_=primary
    rows=events(client,t)
    ready=[r['payload'] for r in rows if r['kind']=='bridge.ready'][-1]
    origin=ready['native_host_http_origin']
    response=httpx.post(origin+'/api/rpc',json={'method':'session.create'},headers={'Origin':origin},trust_env=False)
    assert response.status_code in {401,403,404},response.text
    assert client.post('/api/ui/tasks/'+t['id']+'/capability/connect/fake',json={}).status_code==409
