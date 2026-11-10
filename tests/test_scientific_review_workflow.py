"""OFFLINE E2E: real UI routes/reviews/compiler/adapter/Worker/Gate.
Only DSH provider and Fluent process boundary are synthetic. Never production approvals.
"""
import asyncio,copy,json,time
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4
import pytest
from test_development_upload import dev,upload,create,HDF
from test_universal_execution import thermal
from dsh_simulation_agent.ui_v05.domain import fingerprint
from dsh_simulation_agent.capability_unlock.resources import sha


def publish(app,task,stage,content):
    store=app.state.store
    store.event(task['id'],'tool.result',{'ok':True,'tool':'OFFLINE_OBSERVATION'})
    evidence=store.events(task['id'],limit=500)[-1]['id']
    return app.state.reviews.publish(task['id'],stage,content,[evidence])


def accept(c,h,task,stage,sha_,decision='accept',request_id=None):
    return c.post('/api/ui/tasks/'+task['id']+'/reviews/'+stage,headers=h,json={
        'request_id':request_id or uuid4().hex,'draft_sha':sha_,'decision':decision,'feedback':'OFFLINE HUMAN FIXTURE'})


def test_review_binding_version_rejection_and_material_change(dev,monkeypatch):
    app,c,h=dev;model=upload(c,h).json()['model'];t=create(c,h,model['model_id'])
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    assert c.post('/api/ui/tasks/'+t['id']+'/goal',headers=h,json={'goal':'new target'}).status_code==200
    p=publish(app,t,'prior',{'mode':'NONE','physical_facts':['OFFLINE'],'constraints':['finite']})
    with pytest.raises(ValueError,match='PRIOR_REVIEW_REQUIRED'):app.state.reviews.publish(t['id'],'mapping',{},[1])
    assert accept(c,h,t,'prior','0'*64).status_code==409
    assert accept(c,{'origin':h['origin'],'authorization':'Bearer agent-token'},t,'prior',p['sha']).status_code==403
    rejected=accept(c,h,t,'prior',p['sha'],'revise');assert rejected.status_code==200
    assert app.state.reviews.current(t['id'])['stages']['prior']['status']=='CHANGES_REQUESTED'
    p2=publish(app,t,'prior',{'mode':'NONE','physical_facts':['CHANGED'],'constraints':['finite']})
    assert p2['sha']!=p['sha']
    accepted=accept(c,h,t,'prior',p2['sha']);assert accepted.status_code==200
    again=publish(app,t,'prior',{'mode':'NONE','physical_facts':['CHANGED'],'constraints':['finite'],'summary':'wording only'})
    assert again['duplicate'] and app.state.reviews.current(t['id'])['stages']['prior']['status']=='REVIEWED'
    mapping={'proposal':{'variables':[{'id':'x','minimum':-45,'maximum':45}],'objective':{'unit':'K'}},'bindings':{'x':{}}}
    m=publish(app,t,'mapping',{'plan_object':mapping});assert accept(c,h,t,'mapping',m['sha']).status_code==200
    publish(app,t,'prior',{'mode':'NONE','physical_facts':['MATERIALLY CHANGED']})
    assert app.state.reviews.current(t['id'])['stages']['mapping']['status']=='STALE'
    other=create(c,h,model['model_id'])
    assert accept(c,h,other,'prior',p2['sha']).status_code==409
    assert c.post('/api/ui/tasks/'+t['id']+'/goal',headers=h,json={'goal':'mutate bound goal'}).status_code==409


@pytest.mark.parametrize('stage',['prior','mapping'])
def test_resubmission_after_revision_request_restores_human_review(dev,monkeypatch,stage):
    app,c,h=dev;model=upload(c,h).json()['model'];task=create(c,h,model['model_id'])
    async def idle(value,message):app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    if stage=='mapping':
        prior=publish(app,task,'prior',{'mode':'NONE','physical_facts':['OFFLINE']})
        assert accept(c,h,task,'prior',prior['sha']).status_code==200
        content={'plan_object':{'proposal':{'variables':[{'id':'x','minimum':-45,'maximum':45}],
                    'objective':{'unit':'K'},'solver_requirements':{'iterations':800}},'bindings':{'x':{}}}}
    else:content={'mode':'NONE','physical_facts':['OFFLINE'],'constraints':['finite']}
    original=publish(app,task,stage,content)
    assert accept(c,h,task,stage,original['sha'],'revise').status_code==200
    resubmitted=publish(app,task,stage,{**content,'summary':'Revised presentation'})
    assert resubmitted['sha']!=original['sha'] and resubmitted['version']==original['version']+1
    state=app.state.reviews.current(task['id'])
    assert state['stages'][stage]['status']=='AWAITING_REVIEW'
    assert state['stages'][stage]['review'] is None and not state['execution_enabled']
    # Repeated evidence/wording refresh must not create endless review versions.
    again=publish(app,task,stage,{**content,'summary':'Technical refresh'})
    assert again['duplicate'] and again['sha']==resubmitted['sha']
    assert accept(c,h,task,stage,original['sha']).status_code==409
    assert accept(c,h,task,stage,resubmitted['sha']).status_code==200
    final=publish(app,task,stage,{**content,'summary':'Another technical refresh'})
    assert final['duplicate'] and final['sha']==resubmitted['sha']
    assert app.state.reviews.current(task['id'])['stages'][stage]['status']=='REVIEWED'


@pytest.mark.parametrize('scenario',['pass','baseline_fail','resource_recovery'])
def test_three_ui_reviews_auto_submit_monitor_results_and_gate(dev,thermal,tmp_path,monkeypatch,scenario):
    baseline_pass=scenario!='baseline_fail'
    app,c,h=dev;model=upload(c,h).json()['model']
    model=upload(c,h,'data',model['model_id'],HDF+b'DATA').json()['model'];t=create(c,h,model['model_id'])
    controller=app.state.capability;native=controller.native_for(t['id'],t['session_id']);resources=controller.resources(t['id'])
    _,_,original,old,signature=thermal
    proposal=copy.deepcopy(original);proposal.update(seconds=600,points=[{'theta_plus':x,'theta_minus':y} for x,y in [(0,0),(-45,-45),(-45,45),(45,-45),(45,45)]])
    for v in proposal['proposal']['variables']:v.update(minimum=-45,maximum=45)
    proposal['proposal']['termination'].update(max_trials=5,max_wall_time_seconds=600)
    proposal['proposal']['solver_requirements']['thermal_guard']['data_sha256']=sha(resources['data'])
    reference={'spec':copy.deepcopy(old)};reference['spec']['connection']['baseline_sha256']=sha(resources['case'])
    reference['spec']['solver']['thermal_guard']['data_sha256']=sha(resources['data'])
    preset=controller.evidence/'OFFLINE_PRESET.json';preset.write_text(json.dumps(reference))
    import dsh_simulation_agent.capability_unlock.model_execution as model_module
    monkeypatch.setattr(model_module,'preset_for',lambda *a:{'path':str(preset),'sha256':sha(preset),'spec':copy.deepcopy(reference['spec'])})
    gateway=NS(generation=('OFFLINE',1,1),owned_mutation=None,endpoint='http://127.0.0.1:1/mcp')
    native.task,native.session=t['id'],t['session_id']
    monkeypatch.setattr(native,'require',lambda *a:gateway)
    monkeypatch.setattr(native,'reserve_runtime',lambda *a:None)
    monkeypatch.setattr(native,'close',lambda:None)
    def host(code):
        path=controller.evidence/('offline-scan-'+uuid4().hex+'.json');path.write_text(json.dumps({'code':code,'value':signature}))
        return {'value':copy.deepcopy(signature),'evidence':str(path),'sha256':sha(path)}
    monkeypatch.setattr(native,'host',host)
    monkeypatch.setattr(controller.execution,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    notifications=[]
    async def idle(value,message):
        notifications.append(message.text);app.state.store.set_message(message.message_id,'agent_idle')
    monkeypatch.setattr(app.state,'run_message',idle)
    def invoke(name,args):
        result=app.state.tools.call(name,args,task_id=t['id'],session_id=t['session_id'],call_id=uuid4().hex)
        app.state.store.event(t['id'],'tool.result',result)
        return result
    scan=invoke('simulation_scan',{});assert scan['ok'],scan
    before=invoke('simulation_prepare',{'snapshot_id':scan['data']['snapshot_id'],'plan_object':proposal})
    assert not before['ok'] and 'REVIEW_REQUIRED' in before['error']['code']
    p=publish(app,t,'prior',{'mode':'NONE','physical_facts':['OFFLINE 100W'],'scope':'synthetic E2E'})
    assert accept(c,h,t,'prior',p['sha']).status_code==200
    context=invoke('workbench_context',{})
    eid=next(x['event_id'] for x in context['data']['tool_evidence'] if x['tool']=='simulation_scan')
    content={'summary':'OFFLINE mapping','evidence':['synthetic native scan'],'uncertainties':[],'blockers':[],
             'variables':[],'objective':{'report':'heater','direction':'minimize','unit':'K','definition':'volume-max'},
             'constraints':[],'native_snapshot_id':scan['data']['snapshot_id'],'plan_object':proposal}
    mapped=invoke('workbench_publish',{'stage':'mapping','content':content,'evidence_event_ids':[eid]})
    assert mapped['ok'],mapped
    assert accept(c,h,t,'mapping',mapped['data']['sha']).status_code==200
    prepared=invoke('simulation_prepare',{'snapshot_id':scan['data']['snapshot_id'],'plan_object':proposal})
    assert prepared['ok'],prepared.get('error')
    plan_id=prepared['data']['plan_id'];assert prepared['data']['status']=='PREPARED'
    # Reconstruct the compiled contract from durable records, not the original
    # in-memory experiment/qualification closure. Native boundary remains fake.
    from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
    restarted=ExecutionBroker(controller)
    monkeypatch.setattr(restarted,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    persisted=restarted.restore_plan(plan_id)
    assert persisted[0]['plan_object']==proposal
    assert restarted.public_plan(persisted[0])['status']=='PREPARED'
    controller.execution=restarted
    for name,args in [('simulation_submit',{'plan_id':plan_id}),('fluent_optimization_start',{'plan':plan_id})]:
        assert not invoke(name,args)['ok']
    assert c.post('/api/ui/tasks/'+t['id']+'/capability/execution/'+plan_id+'/start',headers=h).status_code==409
    with pytest.raises(ValueError,match='EXECUTION_REVIEW_REQUIRED'):
        controller.execution.dispatch(t['id'],t['session_id'],plan_id,'bypass')
    assert not controller.execution.runs
    # Keep original JobController, persistent Job service, Worker executor and Gate.
    from dsh_fluent.job_client import FluentJobClient
    from dsh_fluent_worker.job_service import SingleWorkerJobService
    from dsh_fluent_worker.job_store import JobStore
    from dsh_fluent_worker.fluent_worker import FluentJobExecutor
    import dsh_fluent_worker.fluent_worker as worker_module
    calls=[]
    class NativeBoundary:
        def __init__(self,spec,path):self.spec=spec
        async def open_session(self):pass
        async def close_session(self):pass
        async def evaluate_point(self,parameters,*,name,artifact_stem=None):
            calls.append((name,parameters));temperature=350-sum(abs(v) for k,v in parameters.items() if 'flow_direction_y' in k)
            reports={r.name:{'value':0. if r.unit=='kg/s' else temperature,'unit':r.unit} for r in self.spec.reports}
            return dict(name=name,status='completed',parameters=parameters,objective_value=temperature,objective_unit='K',reports=reports,
                mass_flow_in=1,mass_flow_out=1,convergence={'required':True,'passed':baseline_pass},
                thermal_guard={'required':True,'passed':True},baseline_reloaded=True,iterations_actual=1000,native_command_errors=[],evidence_kind='OFFLINE_ONLY')
    monkeypatch.setattr(worker_module,'FluentExperimentRunner',NativeBoundary)
    service=SingleWorkerJobService(JobStore(tmp_path/'OFFLINE_JOBS'),FluentJobExecutor())
    class RPC:
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def call_tool(self,name,arguments,**kwargs):
            value=service.submit_job(arguments['job_spec']) if name=='submit_job' else getattr(service,name)(**arguments)
            if hasattr(value,'__await__'):value=await value
            return NS(structured_content=value,is_error=False)
    monkeypatch.setattr(FluentJobClient,'_new_client',lambda self:RPC())
    execution=app.state.reviews.current(t['id'])['stages']['execution']['draft'];request_id=uuid4().hex
    original_current=controller.execution._current
    if scenario=='resource_recovery':
        def conflict(*args):raise ValueError('OWNED_MCP_ENDPOINT_CHANGED')
        monkeypatch.setattr(controller.execution,'_current',conflict)
    response=accept(c,h,t,'execution',execution['sha'],request_id=request_id)
    assert response.status_code==200,response.text
    if scenario=='resource_recovery':
        assert response.json()['automatic_submission'] is False and not calls
        assert app.state.reviews.current(t['id'])['stages']['execution']['status']=='REVIEWED'
        monkeypatch.setattr(controller.execution,'_current',original_current)
        recovered=invoke('simulation_prepare',{'snapshot_id':scan['data']['snapshot_id'],'plan_object':proposal})
        assert recovered['ok'],recovered.get('error')
        plan_id=recovered['data']['plan_id']
        assert app.state.reviews.current(t['id'])['stages']['execution']['draft']['sha']==execution['sha']
    else:assert response.json()['automatic_submission']

    reserved=app.state.reviews.current(t['id'])['stages']['execution']['draft']
    competing=invoke('simulation_prepare',{'snapshot_id':scan['data']['snapshot_id'],'plan_object':proposal})
    assert not competing['ok'] and competing['error']['code']=='RESERVED_CAMPAIGN_EXECUTION_DRAFT_IMMUTABLE'
    assert app.state.reviews.current(t['id'])['stages']['execution']['draft']==reserved

    for _ in range(150):
        status=controller.execution.status(t['id'],plan_id)
        if status['status']!='RUNNING':break
        time.sleep(.1)
    assert status['status']=='FINISHED',status
    assert accept(c,h,t,'execution',execution['sha'],request_id=request_id).status_code==200
    assert len(calls)==(6 if baseline_pass else 1)
    result=status['result']['summary']
    assert result['best_status']==('BEST_VERIFIED' if baseline_pass else 'NO_QUALIFIED_RESULT')
    if scenario=='pass':
        # Simulate an old draft refreshed before the reservation lock existed.
        payload=reserved['payload']
        app.state.reviews.publish(t['id'],'execution',{**payload['content'],'plan_id':'execution-'+'1'*32},
                                  payload['evidence_event_ids'])
        version=controller.execution.versions.projection(t['id'])['current_execution_version']
        assert version['plan_id']==plan_id and version['status']=='FINISHED'
    projection=c.get('/api/ui/tasks/'+t['id']).json()
    assert projection['capability']['execution_runs'][0]['result']['summary']==json.loads(json.dumps(result))
    assert projection['current_jobs'] and all(j['job_id'].startswith('job-') for j in projection['current_jobs'])
    assert len(controller.execution.runs)==1
    with app.state.store.db() as db:assert db.execute("SELECT COUNT(*) FROM ui_reviews WHERE task_id=? AND decision='accept'",(t['id'],)).fetchone()[0]==3
    assert sha(resources['case'])==model['case_sha256'] and sha(resources['data'])==model['data_sha256']
    assert 'independent-best-verification' in calls[-1][0] if baseline_pass else calls[0][0]=='baseline'


def test_compact_browser_projection_retains_evidence_ids_and_omits_duplicate_curves():
    from dsh_simulation_agent.ui_v05.observability import compact_runs
    rows=[{'iteration':2501,'value':1e-6}]
    point={'name':'baseline','objective_value':328.1,'solver_diagnostics':{'residual_rows':rows}}
    job={'job_id':'job-a','result_sha256':'a'*64,'gate':{'status':'PASS'},'iterations_added':1000,
         'result':{'residuals':{'energy':1e-6},'solver_diagnostics':{'residual_rows':rows},
                   'diagnostic_capture':{'history':{'records':rows}}}}
    runs=[{'plan':'execution-a','status':'FINISHED','jobs':[job],'result':{'summary':{'points':[point]}}}]
    compact=compact_runs(runs)[0]
    assert compact['jobs'][0]=={**job,'result':{'residuals':{'energy':1e-6}}}
    assert compact['result']['summary']['points']==[{'name':'baseline','objective_value':328.1}]
    assert job['result']['diagnostic_capture']['history']['records']==rows
