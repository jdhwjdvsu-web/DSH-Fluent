"""OFFLINE fixed point lease integration. No CFD or online model invocation."""
import asyncio
import copy
from types import SimpleNamespace as NS

import pytest

from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
from dsh_fluent import experiment_orchestrator, validity


def experiment():
    intent=NS(id='x',minimum=-1.,maximum=1.,initial_value=0.)
    return NS(resolved_task=NS(variables=[NS(intent=intent)]),semantic_spec=object(),
              native_spec=object(),execution_approval=None)


@pytest.mark.parametrize('points',[
    [],[{'x':0.}],[{'x':0.},{'x':.1},{'x':.2}],
    [{'x':.1},{'x':.2}],[{'x':0.},{'x':0.}],
    [{'x':0.},{'x':float('nan')}],[{'x':0.},{'x':True}],
    [{'x':0.},{'x':1.1}],[{'x':0.},{'other':.1}],
])
def test_fixed_pair_rejects_budget_baseline_domain_or_nonfinite_vectors(points):
    with pytest.raises(ValueError):ExecutionBroker.fixed_pair(experiment(),points)


def test_fixed_pair_is_detached_from_caller_input():
    points=[{'x':0.},{'x':.1}];frozen=ExecutionBroker.fixed_pair(experiment(),points)
    points[1]['x']=.9
    assert frozen==[dict(name='baseline',parameters={'x':0.}),dict(name='candidate',parameters={'x':.1})]


@pytest.mark.parametrize('scenario',['pass','baseline_gate_failure','candidate_failure','baseline_exception','open_exception'])
def test_existing_runner_adapter_and_gate_exact_pair_or_stop(monkeypatch,tmp_path,scenario):
    exp=experiment();events=[]
    approval=NS(model_dump=lambda **_:dict(scope='OFFLINE_ONLY_NO_REAL_APPROVAL'))
    module=__import__('dsh_simulation_agent.capability_unlock.execution',fromlist=['x'])
    monkeypatch.setattr(module,'require_execution_approval',lambda *_:approval)
    class Adapter:
        def __init__(self,*a,**kw):events.append('adapter')
        async def open_session(self):
            events.append('open')
            if scenario=='open_exception':raise RuntimeError('OFFLINE_NATIVE_ERROR')
        async def close_session(self):events.append('close')
        async def evaluate_point(self,parameters,*,name,artifact_stem):
            events.append(name)
            if scenario=='baseline_exception' and name=='baseline':raise RuntimeError('OFFLINE_NATIVE_ERROR')
            return dict(parameters=parameters,point=name,fixture=True)
    monkeypatch.setattr(experiment_orchestrator,'MappingRunnerAdapter',Adapter)
    def gate(spec,row):
        passed=not (scenario=='baseline_gate_failure' and row['point']=='baseline' or scenario=='candidate_failure' and row['point']=='candidate')
        return NS(passed=passed,to_dict=lambda:dict(passed=passed,status='PASS' if passed else 'FAIL'))
    monkeypatch.setattr(validity,'evaluate_result_gate',gate)
    points=ExecutionBroker.fixed_pair(exp,[{'x':0.},{'x':.1}])
    if scenario in {'baseline_exception','open_exception'}:
        with pytest.raises(RuntimeError,match='OFFLINE_NATIVE_ERROR'):
            asyncio.run(ExecutionBroker._run_fixed_pair(exp,tmp_path,None,points,None))
    else:
        result=asyncio.run(ExecutionBroker._run_fixed_pair(exp,tmp_path,None,points,None))
        assert result['optuna_executed'] is False
        assert result['independent_verification']=='NOT_RUN_NOT_IN_THIS_BUDGET'
        assert result['pair_gate_passed']==(scenario=='pass')
        assert result['solved_points']==(1 if scenario=='baseline_gate_failure' else 2)
    assert events[0:2]==['adapter','open'] and events[-1]=='close'
    assert events.count('baseline')==(0 if scenario=='open_exception' else 1)
    assert events.count('candidate')==(0 if scenario in {'baseline_gate_failure','baseline_exception','open_exception'} else 1)


def test_fixed_pair_still_requires_existing_full_approval_before_adapter(monkeypatch,tmp_path):
    exp=experiment();called=[]
    monkeypatch.setattr(experiment_orchestrator,'MappingRunnerAdapter',lambda *a,**k:called.append(1))
    with pytest.raises(PermissionError):
        asyncio.run(ExecutionBroker._run_fixed_pair(exp,tmp_path,None,ExecutionBroker.fixed_pair(exp,[{'x':0.},{'x':.1}]),None))
    assert called==[] and not list(tmp_path.iterdir())


def staged(monkeypatch,tmp_path,admission_override=None):
    import hashlib
    module=__import__('dsh_simulation_agent.capability_unlock.execution',fromlist=['x'])
    exp=experiment();exp.execution_approval=None
    case=tmp_path/'OFFLINE_ONLY.cas';case.write_bytes(b'NOT_A_REAL_FLUENT_CASE')
    sha=hashlib.sha256(case.read_bytes()).hexdigest()
    exp.resolved_task.executable=True
    exp.resolved_task.task=NS(termination=NS(max_trials=2))
    exp.native_spec=NS(connection=NS(connect_kwargs=dict(case_file_name=str(case),processor_count=2,product_version='26.1'),
        baseline_sha256=sha,job_endpoint=None,disconnect_on_exit=True,reuse_existing_session=True,endpoint='OFFLINE_ENDPOINT'),
        solver=NS(iteration_extension_policy=None,combustion_preset=None,iterations=25),optimization=NS(max_attempts_per_trial=1),parameters=[])
    code=['OFFLINE_CODE'];current=dict(session_id='OFFLINE_SESSION',stopped=False);events=[]
    store=NS(task=lambda _:current,event=lambda *args:events.append(args))
    controller=NS(workspace=tmp_path,resources=lambda _:dict(case=str(case)),code_identity=lambda:code[0],
        native=NS(require=lambda *args:NS(endpoint='OFFLINE_ENDPOINT')),app=NS(state=NS(store=store)))
    evidence={}
    for key in ('mapping','objective','numerics','model_ready','native_marking'):
        path=tmp_path/(key+'.json');path.write_text('{"scope":"OFFLINE_NOT_REAL_QUALIFICATION"}')
        evidence[key]=str(path)
    # This is an explicitly injected trusted-service boundary stub. Actual
    # qualification validators and live Fluent are NOT replaced in production.
    monkeypatch.setattr(module,'execution_payload',lambda *_:dict(compiled='OFFLINE_COMPILED_IDENTITY'))
    broker=ExecutionBroker(controller)
    plan=broker.stage_qualified('OFFLINE_TASK',exp,None,
        independent_admission=lambda *_:admission_override if admission_override is not None else evidence,
        fixed_points=[{'x':0.},{'x':.1}])
    return broker,plan,exp,evidence,code,current


def test_stage_freezes_exact_pair_budget_without_optimizer_or_extra_verification(monkeypatch,tmp_path):
    broker,plan,*_=staged(monkeypatch,tmp_path)
    assert plan['evaluations']==2 and plan['iterations']==50
    assert plan['trial_limit']==2 and plan['verification_limit']==0
    assert plan['execution_kind']=='FIXED_BASELINE_CANDIDATE'
    assert broker._current('OFFLINE_TASK',plan['id'])[0]['sha256']==plan['sha256']


@pytest.mark.parametrize('mutation',['code','evidence','case','task','session','payload','parameters'])
def test_staged_pair_identity_drift_rejected(monkeypatch,tmp_path,mutation):
    broker,plan,exp,evidence,code,current=staged(monkeypatch,tmp_path)
    task='OFFLINE_TASK'
    if mutation=='code':code[0]='CHANGED'
    if mutation=='evidence':__import__('pathlib').Path(evidence['native_marking']).write_text('CHANGED')
    if mutation=='case':__import__('pathlib').Path(exp.native_spec.connection.connect_kwargs['case_file_name']).write_bytes(b'CHANGED')
    if mutation=='task':task='FOREIGN'
    if mutation=='session':current['session_id']='FOREIGN'
    if mutation=='payload':plan['payload']['fixed_points'][0]['name']='NOT_BASELINE'
    if mutation=='parameters':plan['payload']['fixed_points'][1]['parameters']['x']=.9
    with pytest.raises(ValueError):broker._current(task,plan['id'])


@pytest.mark.parametrize('evidence',[{},dict(mapping='PASS',objective='PASS',numerics='PASS'),
    dict(mapping=True,objective=True,numerics=True,model_ready=True,native_marking=True)])
def test_stage_rejects_agent_pass_flags_or_missing_artifacts(monkeypatch,tmp_path,evidence):
    with pytest.raises(ValueError):staged(monkeypatch,tmp_path,evidence)
