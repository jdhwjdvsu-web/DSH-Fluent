"""Offline scoped-authority tests. No production approvals or Fluent."""
import copy
from uuid import uuid4
import pytest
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
    p['bindings']['__diagnostic__']['solver_changes']['thermal_guard.pseudo_courant']={'initial':1.0,'target':0.5}
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    grant=c.post('/internal/diagnostic-delegations',headers=admin,json=b).json()
    p['bindings']['__diagnostic__']['solver_changes']['thermal_guard.pseudo_courant']['initial']=1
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


def test_local_delegation_keeps_existing_human_prior_and_covers_remaining_stages(dev,monkeypatch):
    from dsh_simulation_agent.capability_unlock import fixed_grid
    app,c,h,t,_,body,admin=provision(dev)
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    monkeypatch.setattr(fixed_grid,'require_identity',lambda *_:None)
    path='/api/ui/tasks/'+t['id']+'/reviews/'
    prior=publish(app,t,'prior',{'mode':'NONE'})
    decision={'request_id':uuid4().hex,'draft_sha':prior['sha'],'decision':'accept','feedback':'Human prior'}
    assert c.post(path+'prior',headers=h,json=decision).status_code==200
    assert c.post('/internal/diagnostic-delegations',headers=admin,json=body).status_code==409
    plan={'proposal':{'variables':[],'objective':{},'termination':{'max_trials':14,'max_wall_time_seconds':21600}},
        'bindings':{'plus':{'object_name':'ambient_inlet_plus','kind':'inlet_direction_angle_xy'},
            'minus':{'object_name':'ambient_inlet_minus','kind':'inlet_direction_angle_xy'},
            fixed_grid.KEY:{**fixed_grid.LOCAL_POLICY,'reuse_job_results':{'job-'+'1'*20:'a'*64,'job-'+'2'*20:'b'*64}}},
        'mode':'fixed_points','points':[dict(zip(('plus','minus'),p)) for p in fixed_grid.LOCAL_ANGLES],
        'verify_best':True,'seconds':14400,'prior':'NONE'}
    r=c.post('/internal/diagnostic-delegations',headers=admin,json={**body,'plan_object':plan})
    assert r.status_code==200,r.text
    grant=r.json()
    assert grant['delegation']['human_prior_review_id']==decision['request_id']
    assert grant['delegation']['allowed_stages']==['mapping','execution']
    headers={**h,'x-ui-delegation':grant['credential']}
    assert c.post(path+'prior',headers=headers,json=decision).status_code==409
    assert c.post(path+'prior',headers=h,json=decision).json()['duplicate']
    for stage in ('mapping','execution'):
        if stage=='execution':
            monkeypatch.setattr(app.state.capability.execution,'start',lambda *args:{'status':'OFFLINE'})
        draft=publish(app,t,stage,{'plan_object':plan,**({'plan_id':'OFFLINE'} if stage=='execution' else {})})
        r=c.post(path+stage,headers=headers,json={'request_id':uuid4().hex,'draft_sha':draft['sha'],
                    'decision':'accept','feedback':'OFFLINE bounded handoff'})
        assert r.status_code==200,r.text
        assert r.json()['review']['authority']['actor']=='Codex'
    assert 'authority' not in app.state.reviews.require(t['id'],'prior')['review']


@pytest.mark.parametrize('sweep', [False, True])
def test_frozen_grid_advances_registered_drafts_and_launches_only_after_third_review(dev,monkeypatch,sweep):
    import time
    from dsh_simulation_agent.capability_unlock import fixed_grid
    app,c,h,t,_,body,admin=provision(dev)
    monkeypatch.setattr(fixed_grid,'require_identity',lambda *_:None)
    bindings={s:{'kind':'inlet_direction_angle_xy','object_name':'ambient_inlet_'+s} for s in ('plus','minus')}
    plan={'proposal':{'variables':[dict(id=s,name=s,initial_value=0,minimum=-45,maximum=45) for s in bindings],
            'objective':{'metric_key':'temp','direction':'minimize','unit':'K','semantic_metric':'Tmax'},
            'preserved_conditions':['original Gate'],'termination':{'max_trials':9,'max_wall_time_seconds':21600}},
        'bindings':{**bindings,fixed_grid.KEY:{**fixed_grid.EXTENSION_POLICY,
            'reuse_job_results':{f'job-{i:020x}':'a'*64 for i in range(5)}}},
        'points':[dict(zip(bindings,p)) for p in fixed_grid.EXTENSION_ANGLES],
        'mode':'fixed_points','verify_best':True,'seconds':14400,'prior':'NONE'}
    if sweep:
        plan.update(points=[dict(zip(bindings,(-40, minus))) for minus in range(-45,46,5)],
                    verify_best=False,seconds=2700)
        plan['bindings'][fixed_grid.KEY]=fixed_grid.sweep_policy(19)
        plan['proposal']['termination']=dict(max_trials=19,max_wall_time_seconds=51300)
    grant=c.post('/internal/diagnostic-delegations',headers=admin,json={**body,'plan_object':plan}).json()
    assert 'approved_plan_object' not in grant['delegation']
    headers={**h,'x-ui-delegation':grant['credential']}
    calls=[]
    def call(name,args,**kwargs):
        calls.append(name);data={}
        if name=='simulation_scan':
            data={'snapshot_id':'OFFLINE_SCAN','angle_controls':[dict(object_name=b['object_name'],
                initial_angle_deg=0,collection='pressure_inlet',coordinate_convention='XY') for b in bindings.values()]}
        elif name=='workbench_publish':
            app.state.reviews.publish(t['id'],args['stage'],args['content'],args['evidence_event_ids'])
        elif name=='simulation_prepare':
            assert args['snapshot_id']=='OFFLINE_SCAN'
            assert args['plan_object']['points']==plan['points']
            publish(app,t,'execution',{'plan_object':args['plan_object'],'plan_id':'OFFLINE_EXECUTION'})
        return {'ok':True,'data':data}
    monkeypatch.setattr(app.state.capability.tools,'call',call)
    monkeypatch.setattr(app.state.capability.execution,'start',lambda *a:calls.append('original_start') or {'status':'OFFLINE'})
    publish(app,t,'prior',{'mode':'NONE'})
    for stage in ('prior','mapping','execution'):
        for _ in range(60):
            draft=app.state.reviews.current(t['id'])['stages'][stage]['draft']
            if draft:break
            time.sleep(.02)
        assert draft
        assert 'original_start' not in calls
        r=c.post(f"/api/ui/tasks/{t['id']}/reviews/{stage}",headers=headers,json={'request_id':uuid4().hex,
                  'draft_sha':draft['sha'],'decision':'accept','feedback':'Offline delegated extension fixture'})
        assert r.status_code==200,r.text
        assert r.json()['review']['authority']['id']==grant['delegation']['id']
    assert calls==['fluent_connect','simulation_scan','workbench_publish','simulation_prepare','original_start']
