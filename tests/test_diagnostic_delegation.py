"""Offline scoped-authority tests. No production approvals or Fluent."""
import copy
from uuid import uuid4
from test_development_upload import dev, upload, create, HDF
from test_scientific_review_workflow import publish


def provision(dev):
    app,c,h=dev
    model=upload(c,h).json()['model']
    model=upload(c,h,'data',model['model_id'],HDF+b'DATA').json()['model']
    task=create(c,h,model['model_id'])
    plan={'proposal':{'variables':[],'objective':{},'termination':{'max_trials':1}},'bindings':{'__diagnostic__':{
        'kind':'single_point_diagnostic.v1','hypothesis':'OFFLINE bounded numerical hypothesis',
        'solver_changes':{},'capture':{}}},'mode':'fixed_points','points':[{'x':-45.0}],
        'verify_best':False,'seconds':2700,'prior':'NONE'}
    body={'task_id':task['id'],'actor':'Codex','authorization_source':'OFFLINE actual-user-instruction fixture: delegated three reviews only for this diagnostic.',
          'authorization_reference':'OFFLINE-test','plan_object':plan,'case_sha256':model['case_sha256'],'data_sha256':model['data_sha256']}
    admin={'origin':h['origin'],'authorization':'Bearer '+app.state.security.admin}
    return app,c,h,task,plan,body,admin


def test_admin_boundary_scope_and_no_retrospective_delegation(dev,monkeypatch):
    app,c,h,t,p,b,admin=provision(dev)
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    assert c.post('/internal/diagnostic-delegations',headers=h,json=b).status_code==403
    bad=copy.deepcopy(b);bad['plan_object']['points'].append({'x':0.0})
    assert c.post('/internal/diagnostic-delegations',headers=admin,json=bad).status_code==409
    bad=copy.deepcopy(b);bad['case_sha256']='0'*64
    assert c.post('/internal/diagnostic-delegations',headers=admin,json=bad).status_code==409
    response=c.post('/internal/diagnostic-delegations',headers=admin,json=b);assert response.status_code==200,response.text
    grant=response.json();assert grant['delegation']['actor']=='Codex'
    assert c.post('/internal/diagnostic-delegations',headers=admin,json=b).status_code==409
    draft=publish(app,t,'prior',{'mode':'NONE','physical_facts':['OFFLINE']})
    route='/api/ui/tasks/'+t['id']+'/reviews/prior'
    decision={'request_id':uuid4().hex,'draft_sha':draft['sha'],'decision':'accept','feedback':'OFFLINE delegated review with reason'}
    assert c.post(route,headers={**h,'x-ui-delegation':'bad.token'},json=decision).status_code==403
    headers={**h,'x-ui-delegation':grant['credential']}
    approved=c.post(route,headers=headers,json=decision);assert approved.status_code==200,approved.text
    assert approved.json()['review']['authority']['kind']=='USER_DELEGATED_CODEX'
    assert c.post(route,headers=headers,json=decision).json()['duplicate']
    assert c.post(route,headers=h,json=decision).status_code==409
    state=app.state.reviews.current(t['id']);assert state['stages']['prior']['review']['authority']['actor']=='Codex'
    from dsh_simulation_agent.ui_v05.delegations import Delegations
    app.state.diagnostic_delegations=Delegations(app,app.state.security,app.state.reviews)
    assert c.post(route,headers=headers,json=decision).json()['duplicate']
    # An unapproved change, including capture/numerics/Gate, changes exact scope.
    changed=copy.deepcopy(p);changed['seconds']=2701
    mapping=publish(app,t,'mapping',{'plan_object':changed})
    decision.update(request_id=uuid4().hex,draft_sha=mapping['sha'])
    denied=c.post(route.replace('/prior','/mapping'),headers=headers,json=decision)
    assert denied.status_code==409 and 'SCOPE_CHANGED' in denied.text


def test_delegated_three_reviews_use_original_execution_and_are_idempotent(dev,monkeypatch):
    app,c,h,t,p,b,admin=provision(dev)
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    grant=c.post('/internal/diagnostic-delegations',headers=admin,json=b).json()
    headers={**h,'x-ui-delegation':grant['credential']};calls=[]
    def start(task,session,plan):calls.append((task,session,plan));return {'task':task,'plan':plan,'review_id':'OFFLINE','status':'OFFLINE_BOUNDARY'}
    monkeypatch.setattr(app.state.capability.execution,'start',start)
    for stage,content in [('prior',{'mode':'NONE'}),('mapping',{'plan_object':p}),('execution',{'plan_object':p,'plan_id':'OFFLINE_PLAN','compiled_contract':{'fingerprint':'OFFLINE'}})]:
        draft=publish(app,t,stage,content)
        body={'request_id':uuid4().hex,'draft_sha':draft['sha'],'decision':'accept','feedback':'OFFLINE scoped reasoning'}
        route='/api/ui/tasks/'+t['id']+'/reviews/'+stage
        r=c.post(route,headers=headers,json=body);assert r.status_code==200,r.text
        assert r.json()['review']['authority']['plan_sha256']==grant['delegation']['plan_sha256']
        assert c.post(route,headers=headers,json=body).json()['duplicate']
    assert len(calls)==1 and app.state.reviews.current(t['id'])['execution_enabled']
