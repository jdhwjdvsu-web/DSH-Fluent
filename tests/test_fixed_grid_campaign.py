"""Offline coverage of the approved grid, continuation, and shared budget."""

import asyncio
import time
from types import SimpleNamespace

import pytest

from dsh_simulation_agent.capability_unlock import fixed_grid
from dsh_simulation_agent.ui_v05.iteration_counts import live_grid_progress, scope_samples
from offline_scientific_reviews import fixture_reviews
from test_universal_execution import thermal


def grid_plan(thermal, monkeypatch):
    broker, snapshot, plan, original, _ = thermal
    monkeypatch.setattr(fixed_grid, 'require_identity', lambda case, data: None)
    proposal = plan['proposal']
    for variable in proposal['variables']:
        variable.update(minimum=-45, maximum=45)
    proposal['termination'].update(max_trials=5, max_wall_time_seconds=14400)
    proposal['solver_requirements']['thermal_guard']['pseudo_courant'] = 0.5
    plan.update(points=[dict(zip(('theta_plus', 'theta_minus'), pair)) for pair in fixed_grid.ANGLES],
                seconds=14400)
    plan['bindings'][fixed_grid.KEY] = fixed_grid.POLICY
    fixture_reviews(broker.controller, 'task', 'session', plan)
    return broker, snapshot, plan, original


@pytest.mark.parametrize('failure,expected,solves', [
    ('candidate_temperature', 'BEST_VERIFIED', 6),
    ('baseline_temperature', 'NO_QUALIFIED_RESULT', 1),
    ('candidate_conservation', 'NO_QUALIFIED_RESULT', 2),
    ('incomplete_capture', 'NO_QUALIFIED_RESULT', 2),
    ('budget', 'NO_QUALIFIED_RESULT', 0),
])
def test_grid_preserves_gate_and_rechecks_only_qualified_candidate(
        thermal, monkeypatch, tmp_path, failure, expected, solves):
    broker, snapshot, plan, original = grid_plan(thermal, monkeypatch)
    public = broker.compile('task', 'session', snapshot['snapshot_id'], plan)
    compiled, experiment, registry = broker.plans[public['id']]
    assert public['budget'] == dict(evaluations=6, iterations=15000, trial_limit=5,
                                    verification_limit=1, seconds=14400)
    assert public['fixed_grid'] == fixed_grid.POLICY
    assert compiled['payload'].get('diagnostic_target') is None
    assert public['solver']['iteration_extension_policy'] == original['solver']['iteration_extension_policy']
    calls = []

    class NativeBoundary:
        def __init__(self, spec, path):
            self.spec = spec

        async def open_session(self):
            pass

        async def close_session(self):
            pass

        async def evaluate_point(self, parameters, *, name, artifact_stem=None):
            calls.append((name, parameters))
            fail = ((name == 'baseline' and failure == 'baseline_temperature')
                    or (name == 'candidate' and failure in ('candidate_temperature', 'candidate_conservation')))
            incomplete = name == 'candidate' and failure == 'incomplete_capture'
            temp = 350 - sum(abs(v) for k,v in parameters.items() if 'flow_direction_y' in k)
            reports = {r.name: {'value': 0.0 if r.unit=='kg/s' else temp, 'unit': r.unit} for r in self.spec.reports}
            return dict(name=name, status='completed', parameters=parameters, reports=reports,
                objective_value=temp, objective_unit='K', baseline_reloaded=True, native_command_errors=[],
                mass_flow_in=1, mass_flow_out=1, convergence={'required':True,'passed':True},
                thermal_guard={'required':True,'passed':not fail,'samples':201,
                    'residual_window_pass':True,'residual_window_finite':True,'mass_error_max':0,
                    'heat_error_max':.02 if failure=='candidate_conservation' and fail else .001,
                    'temperature_spans_K':{'heater_max_temperature':.11 if fail else .05,'heater_avg_temperature':.05}},
                stop_reason='NOT_CONVERGED_AT_MAX_ITERATIONS' if fail else 'CONVERGED',
                iterations_actual=2500 if fail else 1000,
                execution_context={'state':'VALID','case_sha256':fixed_grid.CASE,'data_sha256':fixed_grid.DATA},
                diagnostic_numerical_readback={'initial_courant':1,'pseudo_courant':.5,'initialization_operation':'none'},
                diagnostic_capture={'status':'INCOMPLETE' if incomplete else 'COMPLETE',
                                    'provenance':{'native_start':2500}})

    result = asyncio.run(broker._run_points(experiment, tmp_path/'campaign', registry, compiled,
        NativeBoundary, deadline=time.monotonic()+(60 if failure=='budget' else 14400)))
    assert result['best_status'] == expected and len(calls) == solves
    assert len(result['points']) == 5
    if failure == 'candidate_temperature':
        assert result['points'][1]['qualification'] == 'TEMPERATURE_STABILITY_FAIL'
        assert calls[-1] == ('independent-best-verification', calls[2][1])
        assert result['verification']['absolute_difference'] == 0
    else:
        assert result['verification']['status'] == 'NOT_RUN'
        assert result['points'][-1]['qualification'] == 'NOT_RUN'


def test_live_native_report_needs_loaded_anchor_and_contiguous_current_rows(tmp_path):
    names=['heater_max_temperature','heater_avg_temperature']
    spec={'execution_contract':{'fixed_grid':fixed_grid.POLICY,'diagnostic_capture':{'reports':names}},
          'solver':{'iteration_extension_policy':{'base_iterations':1000,'extension_iterations':250,'maximum_iterations':2500}}}
    directory=tmp_path/'diagnostic-capture'/'baseline-attempt-0'
    directory.mkdir(parents=True)
    file=directory/'iterations.out'
    header='("Iteration" "heater_max_temperature" "heater_avg_temperature")\n'
    file.write_text(header+'2501 330 328\n')
    counts={}
    assert live_grid_progress(counts,tmp_path,spec)==[] and not counts
    file.write_text(header+'2500 329 327\n2501 330 328\n2502 331')
    assert [row['native_iteration'] for row in live_grid_progress(counts,tmp_path,spec)]==[2501]
    assert counts['iterations_added']==1 and counts['segment_iterations_completed']==1
    job=dict(counts,job_id='baseline')
    scoped=scope_samples([{'job_id':'baseline','iteration':2500},{'job_id':'baseline','iteration':2501}], [job])
    assert [(s['sample_scope'],s['added_iteration']) for s in scoped]==[('loaded_data',0),('current_job',1)]
    spec['execution_contract'].pop('fixed_grid')
    spec['execution_contract']['diagnostic_capture']['native_fields']={
        'case_sha256':fixed_grid.CASE,'data_sha256':fixed_grid.DATA}
    assert [row['added_iteration'] for row in live_grid_progress({},tmp_path,spec)]==[1]
    spec['execution_contract']['diagnostic_capture']['native_fields']['data_sha256']='0'*64
    assert live_grid_progress({},tmp_path,spec)==[]


@pytest.mark.parametrize('new_winner',[True,False])
def test_refinement_skips_archived_solves_and_rechecks_only_a_new_winner(tmp_path,monkeypatch,new_winner):
    from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
    from dsh_fluent.validity import GateResult
    from dsh_fluent.task_schema import SolverRequirements
    from dsh_fluent import experiment_orchestrator, validity, verification

    points=[{'name':'baseline' if i==0 else f'p{i}','parameters':{'plus':a,'minus':b}}
            for i,(a,b) in enumerate(fixed_grid.REFINEMENT_ANGLES)]
    archived={p['name']:{**p,'gate':{'passed':True},'qualification':'PASS',
                        'objective_value':330-i*.25,'historical_provenance':{'job_id':f'old-{i}'}}
              for i,p in enumerate(points[:5])}
    def receipt(parameters,value):
        return {'status':'verified','verified':True,'identity_valid':True,'baseline_reloaded':True,
                'parameters':parameters,'reference_objective':value,'verification_objective':value,
                'absolute_difference':0.,'allowed_difference':1e-6,'gate':{'passed':True,'status':'PASS'},
                'verification_contract_sha256':'a'*64}
    previous=receipt(points[4]['parameters'],329.)
    previous['historical_provenance']={'job_id':'original-recheck'}
    calls=[]
    class Boundary:
        def __init__(self,*a,**kw):pass
        async def open_session(self):pass
        async def close_session(self):pass
        async def evaluate_point(self,parameters,*,name,artifact_stem):
            calls.append(name)
            return {'objective_value':328. if new_winner and name=='p5' else 331.,'parameters':parameters}
    async def recheck(spec,output,parameters,value,**kwargs):
        calls.append('fresh-recheck')
        return receipt(parameters,value)
    monkeypatch.setattr(experiment_orchestrator,'MappingRunnerAdapter',Boundary)
    monkeypatch.setattr(validity,'evaluate_result_gate',lambda *_:GateResult(True))
    monkeypatch.setattr(fixed_grid,'evidence_complete',lambda _:True)
    monkeypatch.setattr(verification,'run_independent_verification',recheck)
    experiment=SimpleNamespace(native_spec=SimpleNamespace(execution_contract={'fixed_grid':fixed_grid.REFINEMENT_POLICY}),
        semantic_spec=SimpleNamespace(objective=SimpleNamespace(direction='minimize')),
        resolved_task=SimpleNamespace(task=SimpleNamespace(solver_requirements=SolverRequirements())))
    result=asyncio.run(ExecutionBroker._run_points(experiment,tmp_path,None,
        {'payload':{'fixed_points':points},'verification_limit':1},None,deadline=time.monotonic()+21600,
        reuse=(archived,previous)))
    assert calls==[p['name'] for p in points[5:]]+(['fresh-recheck'] if new_winner else [])
    assert len(result['points'])==14 and result['solved_points']==9 and result['reused_points']==5
    assert result['best_status']=='BEST_VERIFIED'


def test_local_improvement_needs_three_baselines_and_an_independent_candidate():
    from dsh_simulation_agent.capability_unlock.local_improvement import assess
    gate={'passed':True,'status':'PASS','checks':[{'name':'thermal_window',
        'details':{'temperature_spans_K':{'heater_max_temperature':.08}}}]}
    base={'parameters':{'plus':0,'minus':0},'qualification':'PASS','gate':gate,
          'objective_value':328.1,'name':'baseline','historical_provenance':{'job_id':'old'}}
    winner={'plus':22.5,'minus':45}
    best={**base,'name':'candidate-2','parameters':winner,'objective_value':327.9}
    proof={'status':'verified','verified':True,'identity_valid':True,'baseline_reloaded':True,
        'parameters':winner,'reference_objective':327.9,'verification_objective':327.9,
        'absolute_difference':0.,'allowed_difference':1e-6,'gate':gate,
        'verification_contract_sha256':'a'*64}
    source={'baseline':base,'previous_response_fit':{}}
    assert assess([base,best],source,proof,winner,1e-6)['numerical_status']=='NOT_EVALUATED'
    rows=[base,{**base,'name':'baseline-repeat'},best]
    result=assess(rows,source,proof,winner,1e-6)
    assert result['numerical_status']=='RESOLVED_IMPROVEMENT'
    assert result['same_policy_comparison_bound_K']==2e-6
    assert result['delta_K']==pytest.approx(.2)
    assert result['status']=='IMPROVEMENT_NOT_RESOLVED' and not result['verified']
    assert assess(rows,source,None,winner,1e-6)['numerical_status']=='NOT_EVALUATED'


def test_local_fit_is_bounded_to_sampled_neighborhood():
    from dsh_simulation_agent.capability_unlock.response_surface import fit
    observations=[{'angles_deg':p,'tmax_K':327+(p[0]-10)**2/10000+(p[1]-45)**2/10000}
                  for p in fixed_grid.LOCAL_ANGLES[2:]]
    result=fit(observations,local=True)
    assert result['status']=='QUADRATIC_FIT_ONLY'
    assert result['bounds_deg']==[[2.8125,33.75],[33.75,45]]
    assert result['fitted_minimum']['angles_deg']==pytest.approx([10,45])


def test_local_resume_keeps_one_reservation_and_rejects_changed_science():
    import threading
    from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
    authority={'actor':'Codex','kind':'USER_DELEGATED_CODEX','id':'grant'}
    plan=dict(id='original',task='t',session='s',sha256='frozen',seconds=21600,
              payload={'science':'frozen'},plan_object={'frozen':True})
    alias={**plan,'id':'refreshed'}
    card=dict(plan_id='refreshed',plan_object=plan['plan_object'],compiled_contract={})
    review={'review':{'id':'review','authority':authority},'draft':{'sha':'draft','payload':{'content':card}}}
    store=SimpleNamespace(task=lambda _: {'stopped':False},event=lambda *_:None)
    controller=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(
        reviews=SimpleNamespace(require=lambda *_:review),store=store)))
    experiment=SimpleNamespace(native_spec=SimpleNamespace(execution_contract={'fixed_grid':fixed_grid.LOCAL_POLICY}))
    broker=object.__new__(ExecutionBroker)
    broker.lock=threading.RLock()
    broker.controller=controller
    broker.restore_plan=lambda identifier: ((plan if identifier=='original' else alias),experiment,None)
    broker.public_plan=lambda _:{}
    deadline=time.time()+21600
    broker.runs={'original':dict(task='t',session='s',review_id='review',status='FAILED_REQUIRES_REVIEW',
        error='SCIENTIFIC_PLAN_CHANGED_DURING_EXECUTION',budget_seconds=21600,deadline_utc=deadline,
        finished_utc=time.time())}
    launches=[]
    broker._save=lambda:None
    broker._launch=lambda *args,**kwargs:launches.append((args[2],kwargs['recover']))
    with pytest.raises(ValueError,match='DELEGATED_APPROVAL'):
        broker.resume('t','s','original',None)
    alias['payload']={'science':'changed'}
    with pytest.raises(ValueError,match='FROZEN_PLAN'):
        broker.resume('t','s','original',authority)
    alias['payload']=plan['payload']
    first=broker.resume('t','s','original',authority)
    assert broker.resume('t','s','original',authority)==first
    assert launches==[('original',True)] and first['deadline_utc']==deadline
    run=broker.runs['original']
    run.update(status='FAILED_REQUIRES_REVIEW',error='PATH_OUTSIDE_WORKSPACE',finished_utc=time.time())
    retried=broker.resume('t','s','original',authority)
    assert retried['recovery']['preflight_errors'][0]['error']=='PATH_OUTSIDE_WORKSPACE'
    assert retried['deadline_utc']==deadline and launches==[('original',True),('original',True)]


def test_local_extension_freezes_requested_rectangle_and_reuses_four_points():
    from copy import deepcopy
    policy={**fixed_grid.EXTENSION_POLICY,'reuse_job_results':{f'job-{i:020x}':'a'*64 for i in range(5)}}
    plan={'bindings':{'plus':{'object_name':'ambient_inlet_plus','kind':'inlet_direction_angle_xy'},
                      'minus':{'object_name':'ambient_inlet_minus','kind':'inlet_direction_angle_xy'},
                      fixed_grid.KEY:policy},
          'proposal':{'termination':{'max_trials':9,'max_wall_time_seconds':21600}},
          'mode':'fixed_points','verify_best':True,'seconds':14400,
          'points':[dict(zip(('plus','minus'),angles)) for angles in fixed_grid.EXTENSION_ANGLES]}
    assert fixed_grid.request(plan)==policy and fixed_grid.reuse_count(policy)==4
    assert len({tuple(p.values()) for p in plan['points'][3:]})==10
    assert plan['points'][-1]=={'plus':45,'minus':45}
    changed=deepcopy(plan)
    changed['points'][-1]['minus']=44
    with pytest.raises(ValueError,match='APPROVED_FIXED_GRID_POINTS'):
        fixed_grid.request(changed)
    plan['proposal']['termination']['max_trials']=10
    with pytest.raises(ValueError,match='EXACT_100W_FIXED_GRID_CONTRACT'):
        fixed_grid.request(plan)
