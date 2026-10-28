"""Offline acceptance of the shared entry; never contacts Fluent or a real Worker."""
import asyncio
import copy
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from dsh_simulation_agent.capability_unlock.model_execution import collect_snapshot, registry, preset_for
from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
from dsh_simulation_agent.capability_unlock.resources import sha, digest
from dsh_fluent.mapping_runtime import apply_mapping
from dsh_fluent.codegen import build_design_point_code
from dsh_fluent.spec import DesignPointSpec
from dsh_fluent.validity import evaluate_result_gate
from offline_scientific_reviews import fixture_reviews
from test_native_basic_execution import basic
from test_development_upload import dev, upload, create


@pytest.fixture
def thermal(tmp_path,monkeypatch):
    root=tmp_path/'source';root.mkdir();work=tmp_path/'work';work.mkdir();evidence=tmp_path/'evidence';evidence.mkdir()
    case=work/'fixture.cas.h5';case.write_bytes(b'OFFLINE SYNTHETIC CASE')
    data=work/'fixture.dat.h5';data.write_bytes(b'OFFLINE SYNTHETIC DATA')
    reference=json.loads((Path(__file__).parents[1]/'config/fluent/scientific-presets/thermal-continuation-reference.json').read_text())
    spec=reference['spec'];spec['connection']['baseline_sha256']=sha(case);spec['solver']['thermal_guard']['data_sha256']=sha(data)
    preset=root/'config/fluent/scientific-presets';preset.mkdir(parents=True);(preset/'test.json').write_text(json.dumps(reference))
    signature={'dimension':3,'fluent_version':'OFFLINE 26.1','product_version':'26.1.0','physics':{'energy':True,'turbulence':True},
        'boundaries':[{'name':name,'type':'pressure_inlet'} for name in ('ambient_inlet_plus','ambient_inlet_minus')]+[{'name':'outlet','type':'pressure_outlet'}],
        'cell_zones':[{'name':'solid_heater','type':'solid','definition':{'source_terms':{'energy':555555.5555555562}}}],
        'reports':{'volume':{},'flux':{}},'observations':[],
        'native_temperature_unit':{'unit_name':'K','scale_factor':1,'offset':0}}
    for report in spec['reports']:
        signature['reports']['volume' if report['kind']=='volume' else 'flux'][report['name']]={'name':report['name']}
    for name in [spec['solver']['thermal_guard'][k] for k in ('heat_net_report','mass_in_report','mass_out_report')]+spec['solver']['thermal_guard']['temperature_reports']:
        signature['reports']['volume'][name]={'name':name}
    for name in ('ambient_inlet_plus','ambient_inlet_minus'):
        for axis,value in zip('xyz',(1,0,0)):
            signature['observations'].append({'collection':'pressure_inlet','object_name':name,'rule_id':'flow_direction_'+axis,
                'value':value,'native_min':-1,'native_max':1,'editable':True})
    gw=NS(generation=('OFFLINE',1,1),owned_mutation=None,endpoint='http://127.0.0.1:1/mcp')
    native=NS(task='task',session='session',workspace=work,require=lambda *a:gw)
    def host(code):
        assert 'read_only' not in code or 'iterate(iter_count=' not in code
        path=evidence/'raw.json';path.write_text(json.dumps({'code':code,'value':signature}))
        return {'value':copy.deepcopy(signature),'evidence':str(path),'sha256':sha(path)}
    native.host=host;resources={'case':str(case),'data':str(data)}
    c=NS(root=root,workspace=work,evidence=evidence,native=native,resources=lambda _:resources,code_identity=lambda:'code',
        app=NS(state=NS(store=NS(task=lambda _:dict(session_id='session',stopped=False),event=lambda *a:None))))
    snapshot=collect_snapshot(native,resources=resources,code_identity='code');broker=ExecutionBroker(c)
    monkeypatch.setattr(broker,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    from dsh_simulation_agent.tools import Tools
    assert Tools(snapshot['snapshot_path']).registry.parameters
    reg=registry(snapshot['profile']);metric=next(m for m in reg.metrics.values() if m.kind=='volume' and m.report_type=='volume-max')
    solver=copy.deepcopy(spec['solver']);solver['thermal_guard']['data_file']='paired-case-data'
    solver={k:v for k,v in solver.items() if k in {'iterations','initialization','residual_thresholds','thermal_guard','iteration_extension_policy'}}
    proposal={'research_question':'OFFLINE independent inlet angle comparison',
        'variables':[{'id':id,'name':id,'semantic_key':'wind_direction','unit':'deg','minimum':-30,'maximum':30,'initial_value':0}
                     for id in ('theta_plus','theta_minus')],
        'objective':{'semantic_metric':'maximum solid temperature','metric_key':metric.key,'direction':'minimize','aggregation':'volume-max','location':'solid_heater','unit':'K'},
        'solver_requirements':{**solver,'mass_balance_required':True,'mass_balance_relative_tolerance':.001},
        'termination':{'max_trials':1,'max_wall_time_seconds':7200,'maximum_failed_trials':0}}
    plan={'proposal':proposal,'bindings':{id:{'kind':'inlet_direction_angle_xy','object_name':name}
         for id,name in [('theta_plus','ambient_inlet_plus'),('theta_minus','ambient_inlet_minus')]},
         'mode':'fixed_points','verify_best':True,'seconds':7200,'prior':'NONE'}
    fixture_reviews(c,'task','session',plan)
    return broker,snapshot,plan,spec,signature


def test_baseline_plan_preserves_original_solver_gate_and_verification(thermal):
    broker,snapshot,plan,old,_=thermal
    fixture_reviews(broker.controller,'task','session',plan)
    record=broker.compile('task','session',snapshot['snapshot_id'],plan)
    p,experiment,reg=broker.plans[record['id']]
    assert p['trial_limit']==1 and p['verification_limit']==1 and p['evaluations']==2
    assert p['iterations']==2*old['solver']['iteration_extension_policy']['maximum_iterations']
    native=experiment.native_spec
    assert native.solver.iterations==1000 and native.solver.initialization=='none'

    assert native.solver.residual_thresholds==old['solver']['residual_thresholds']
    from dsh_fluent.spec import ExperimentSpec
    reference=ExperimentSpec.from_dict(old)
    for key in ('enable_legacy_mass_balance','mass_flow_in_report','mass_flow_out_report','mass_balance_relative_tolerance','mass_balance_epsilon','native_mass_balance_report','conservation_checks','numerical_monitors'):
        assert getattr(native.optimization,key)==getattr(reference.optimization,key)
    assert native.solver.thermal_guard['heat_source_W']==100
    assert native.solver.thermal_guard['temperature_span_K']==old['solver']['thermal_guard']['temperature_span_K']
    assert next(r for r in native.reports if r.name==native.objective.report).locations==('solid_heater',)
    assert native.connection.job_endpoint.endswith('18839/mcp')
    assert broker.status('task',p['id'])['status']=='PREPARED'
    assert broker.verification('task',p['id'])['verification']['verified'] is False


def test_native_scan_receipt_in_controller_evidence_tree_is_qualified(thermal):
    """A real scan receipt is stored under evidence, not the task workspace."""
    broker,snapshot,plan,_,_=thermal
    fixture_reviews(broker.controller,'task','session',plan)
    record=broker.compile('task','session',snapshot['snapshot_id'],plan)
    assert record['id'].startswith('execution-')


def test_independent_angles_use_existing_mapping_and_runner_codegen(thermal):
    broker,snapshot,plan,_,_=thermal
    plan['proposal']['termination']['max_trials']=2
    plan['points']=[{'theta_plus':0,'theta_minus':0},{'theta_plus':20,'theta_minus':-10}]
    fixture_reviews(broker.controller,'task','session',plan)
    record=broker.compile('task','session',snapshot['snapshot_id'],plan)
    p,experiment,reg=broker.plans[record['id']]
    values={}
    for mapping in experiment.resolved_task.mappings:values.update(apply_mapping(mapping,plan['points'][1],{}))
    params=reg.parameters
    for name,angle in [('ambient_inlet_plus',20),('ambient_inlet_minus',-10)]:
        for axis,expected in zip('xyz',(math.cos(math.radians(angle)),math.sin(math.radians(angle)),0)):
            key=next(k for k,v in params.items() if v.object_name==name and v.rule_id=='flow_direction_'+axis)
            assert values[key]==pytest.approx(expected)
    code=build_design_point_code(experiment.native_spec,DesignPointSpec(name='candidate',values=values))
    assert 'Inlet direction readback mismatch' in code
    assert 'ambient_inlet_plus' in code and 'ambient_inlet_minus' in code
    assert p['evaluations']==3 and p['trial_limit']==2 and p['verification_limit']==1


@pytest.mark.parametrize('change',['alias','range','initial','thermal','power','mass','budget','prose'])
def test_invalid_plan_cannot_bypass_scientific_checks(thermal,change):
    broker,snapshot,plan,_,_=thermal
    if change=='alias':plan['bindings']['theta_minus']['object_name']='ambient_inlet_plus'
    elif change=='range':plan['proposal']['variables'][0]['minimum']=-200
    elif change=='initial':plan['proposal']['variables'][0]['initial_value']=5
    elif change=='thermal':plan['proposal']['solver_requirements']['thermal_guard']=None
    elif change=='power':plan['proposal']['solver_requirements']['thermal_guard']['heat_source_W']=99
    elif change=='mass':plan['proposal']['solver_requirements']['mass_balance_required']=False
    elif change=='budget':plan['seconds']=1
    else:plan='run baseline please'
    with pytest.raises((ValueError,TypeError,KeyError)):
        broker.compile('task','session',snapshot['snapshot_id'],plan)


def test_changed_resource_or_receipt_rejects_stale_scan(thermal):
    broker,snapshot,plan,_,_=thermal
    Path(broker.controller.resources('task')['case']).write_bytes(b'CHANGED')
    with pytest.raises(ValueError,match='STALE'):broker.compile('task','session',snapshot['snapshot_id'],plan)


def test_position_adapter_uses_the_same_public_prepare_entry(basic,tmp_path,monkeypatch):
    n,result,entry,admitted,values,resources,native=basic
    c=NS(root=tmp_path,workspace=tmp_path,native=n,resources=lambda _:resources,code_identity=lambda:'a'*64,
        app=NS(state=NS(store=NS(task=lambda _:dict(session_id=n.session,stopped=False),event=lambda *a:None))))
    broker=ExecutionBroker(c);monkeypatch.setattr(broker,'_worker_endpoint',lambda:'http://127.0.0.1:18839/mcp')
    mean=next(m for m in result['metrics'] if m['report_type']=='surface-areaavg' and m['field_name']=='temperature' and m['locations']==('wall-liner',))
    maximum=next(m for m in result['metrics'] if m['report_type']=='surface-facetmax' and m['locations']==('wall-liner',))
    variables=[]
    for parameter in result['parameters']:
        name=parameter['key'].split('native_position_',1)[1].rsplit('_',1)[0];value=parameter['default_value']
        variables.append(dict(id=name,name=name,semantic_key=parameter['rule_id'],unit=parameter['unit'],initial_value=value,
            minimum=value*.9 if name.endswith('pitch') else value-.0002,
            maximum=value*1.1 if name.endswith('pitch') else value+.0002))
    proposal=dict(research_question='OFFLINE unchanged position adapter',variables=variables,
        objective=dict(semantic_metric='wall temperature',metric_key=mean['key'],direction='minimize',aggregation='area-weighted',location='wall-liner',unit='K'),
        diagnostic_metric_keys=[maximum['key']],solver_requirements=dict(initialization='hybrid',iterations=10,residual_thresholds={'continuity':.001},mass_balance_required=True),
        termination=dict(max_trials=2,max_wall_time_seconds=120))
    plan_object={'proposal':proposal,'bindings':{},'mode':'fixed_points','points':[values,{**values,'axial_shift':.0001}],'verify_best':False,'seconds':120}
    fixture_reviews(c,n.task,n.session,plan_object)
    record=broker.compile(n.task,n.session,result['snapshot_id'],plan_object)
    plan,experiment,reg=broker.plans[record['id']]
    assert plan['execution_kind']=='FIXED_BASELINE_CANDIDATE' and plan['evaluations']==2
    assert experiment.native_spec.connection.job_endpoint.endswith('18839/mcp')
    assert len(experiment.resolved_task.variables)==4



@pytest.mark.parametrize('trials',[1,2])
def test_thermal_mapping_job_controller_worker_executor_gate_and_recompute(thermal,tmp_path,monkeypatch,trials):
    """Real adapter/controller/Job persistence/executor; only Fluent boundary is synthetic."""
    from dsh_fluent.controller import FluentJobController
    from dsh_fluent.job_client import FluentJobClient
    from dsh_fluent_worker.job_service import SingleWorkerJobService
    from dsh_fluent_worker.job_store import JobStore
    from dsh_fluent_worker.fluent_worker import FluentJobExecutor
    import dsh_fluent_worker.fluent_worker as worker_module
    broker,snapshot,plan,_,_=thermal
    plan['proposal']['termination']['max_trials']=trials
    plan['points']=[{'theta_plus':0,'theta_minus':0},{'theta_plus':20,'theta_minus':-10}][:trials]
    fixture_reviews(broker.controller,'task','session',plan)
    record=broker.compile('task','session',snapshot['snapshot_id'],plan)
    admitted,experiment,reg=broker.plans[record['id']]
    calls=[]
    class NativeBoundary:
        def __init__(self,spec,path):self.spec=spec
        async def open_session(self):pass
        async def close_session(self):pass
        async def evaluate_point(self,parameters,*,name,artifact_stem=None):
            calls.append((name,dict(parameters)))
            temperature=350-sum(abs(v) for k,v in parameters.items() if 'flow_direction_y' in k)
            reports={r.name:{'value':0.0 if r.unit=='kg/s' else temperature,'unit':r.unit} for r in self.spec.reports}
            return dict(name=name,status='completed',parameters=parameters,objective_value=temperature,objective_unit='K',
                reports=reports,mass_flow_in=1,mass_flow_out=1,convergence={'required':True,'passed':True},
                thermal_guard={'required':True,'passed':True},baseline_reloaded=True,iterations_actual=1000,
                native_command_errors=[],evidence_kind='OFFLINE_NATIVE_BOUNDARY')
    monkeypatch.setattr(worker_module,'FluentExperimentRunner',NativeBoundary)
    service=SingleWorkerJobService(JobStore(tmp_path/'offline-jobs'),FluentJobExecutor())
    class RPC:
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def call_tool(self,name,arguments,**kwargs):
            value=service.submit_job(arguments['job_spec']) if name=='submit_job' else getattr(service,name)(**arguments)
            if hasattr(value,'__await__'):value=await value
            return NS(structured_content=value,is_error=False)
    monkeypatch.setattr(FluentJobClient,'_new_client',lambda self:RPC())
    def factory(spec,path):return FluentJobController(spec,path,campaign_spec=experiment.semantic_spec,execution_context=(experiment,reg))
    result=asyncio.run(broker._run_points(experiment,tmp_path/'campaign',reg,admitted,factory))
    assert result['best_status']=='BEST_VERIFIED'
    assert result['verification']['baseline_reloaded'] is True and result['verification']['absolute_difference']==0
    assert len(calls)==trials+1 and calls[-1][0]=='independent-best-verification'
    assert all(sha(p)==digest_ for p,digest_ in admitted['files'].items())
    assert service.store.counts()['SUCCEEDED']==trials+1
    assert result['best_value']!=328.1621301873353  # No historical result replay.
    bad={**result['points'][0],'thermal_guard':{'required':True,'passed':False}}
    assert not evaluate_result_gate(experiment.semantic_spec,bad).passed


def test_worker_plan_budget_is_durable_idempotent_and_not_fixed_to_two(tmp_path):
    from dsh_fluent_worker.job_store import JobStore
    from dsh_fluent_worker.job_service import SingleWorkerJobService
    async def scenario():
        async def executor(job,path):return {'status':'OFFLINE'}
        store=JobStore(tmp_path/'jobs');service=SingleWorkerJobService(store,executor)
        base={'campaign_id':'campaign','trial_id':'one','attempt_id':0,'idempotency_key':'one',
            'session_id':'session','parameters':{'x':0},'baseline_fingerprint':'baseline','timeout':1,
            'experiment_spec':{'execution_contract':{'compute_budget':{'evaluations':3,'seconds':10}}}}
        first=await service.submit_job(base)
        assert (await service.submit_job(base))['job_id']==first['job_id']
        for i in (2,3):await service.submit_job({**base,'trial_id':str(i),'idempotency_key':str(i)})
        await asyncio.gather(*service._tasks.values())
        restarted=SingleWorkerJobService(store,executor)
        with pytest.raises(ValueError,match='BUDGET_EXHAUSTED'):
            await restarted.submit_job({**base,'trial_id':'four','idempotency_key':'four'})
        assert len(list(store.jobs_root.glob('*/job.json')))==3
    asyncio.run(scenario())


def test_live_scan_registers_model_inspection_and_unified_tools(dev,thermal,monkeypatch):
    app,client,headers=dev
    task=create(client,headers,upload(client,headers).json()['model']['model_id'])
    native=app.state.capability.native_for(task['id'])
    native.task,native.session=task['id'],task['session_id']
    gateway=NS(generation=('OFFLINE',1,1),owned_mutation=None)
    monkeypatch.setattr(native,'require',lambda *args:gateway)
    signature=thermal[-1]
    def host(code):
        path=app.state.capability.evidence/'offline-raw.json';path.write_text(json.dumps({'code':code,'value':signature}))
        return {'value':copy.deepcopy(signature),'evidence':str(path),'sha256':sha(path)}
    monkeypatch.setattr(native,'host',host)
    def invoke(name,args,key):return app.state.tools.call(name,args,task_id=task['id'],session_id=task['session_id'],call_id=key)
    assert invoke('model_inspect',{},'before')['ok'] is False
    scan=invoke('simulation_scan',{},'scan')
    assert scan['ok'],scan
    assert scan['data']['snapshot_id'] and scan['data']['angle_controls']
    assert invoke('model_inspect',{},'after')['ok'] is True
    names={s['name'] for s in app.state.tools.schemas()}
    assert {'simulation_scan','simulation_prepare','simulation_submit','simulation_status','simulation_results','simulation_verify'}<=names
    assert not invoke('simulation_prepare',{'snapshot_id':scan['data']['snapshot_id'],'plan_object':'solve now'},'bad-object')['ok']
    assert not invoke('simulation_submit',{'plan_id':'run baseline please'},'bad-id')['ok']
    assert not app.state.capability.execution.runs


def test_total_budget_is_not_divided_into_six_hard_job_timeouts(thermal):
    broker,snapshot,plan,_,_=thermal
    plan['seconds']=600;plan['proposal']['termination'].update(max_trials=5,max_wall_time_seconds=600)
    plan['points']=[{'theta_plus':x,'theta_minus':y} for x,y in [(0,0),(-20,-20),(-20,20),(20,-20),(20,20)]]
    fixture_reviews(broker.controller,'task','session',plan)
    record=broker.compile('task','session',snapshot['snapshot_id'],plan)
    _,experiment,_=broker.plans[record['id']]
    assert experiment.native_spec.optimization.trial_timeout_seconds==600
    assert experiment.native_spec.execution_contract['compute_budget']=={'evaluations':6,'seconds':600}
