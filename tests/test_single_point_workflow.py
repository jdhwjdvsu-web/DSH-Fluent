import copy
from types import SimpleNamespace as NS
import pytest
from test_universal_execution import thermal
from offline_scientific_reviews import fixture_reviews
from dsh_simulation_agent.capability_unlock.diagnostic_workflow import request,reference_solver,summary


def test_general_metadata_compiles_keeps_native_initial_and_survives_restart(thermal):
    b,s,p,*_=thermal;p=copy.deepcopy(p)
    p.update(verify_best=False,seconds=2700,points=[{'theta_plus':0.0,'theta_minus':0.0}])
    p['proposal']['termination'].update(max_trials=1,max_wall_time_seconds=2700)
    p['proposal']['solver_requirements']['thermal_guard']['pseudo_courant']=0.5
    p['bindings']['__diagnostic__']={'kind':'single_point_diagnostic.v1','hypothesis':'Numerical-only Courant sensitivity',
        'solver_changes':{'thermal_guard.pseudo_courant':{'initial':1.0,'target':0.5}},'capture':{}}
    fixture_reviews(b.controller,'task','session',p)
    public=b.compile('task','session',s['snapshot_id'],p)
    original=b.plans[public['id']][0];b.plans.clear()
    restored=b.restore_plan(public['id'])[0]
    assert original['sha256']==restored['sha256']
    assert restored['payload']['diagnostic_target']['native_initial']==p['points'][0]
    assert restored['payload']['diagnostic_target']['request']['hypothesis']=='Numerical-only Courant sensitivity'
    assert b.controller.app.state.reviews.current('task')['stages']['execution']['status']=='AWAITING_REVIEW'
    p['proposal']['solver_requirements']['thermal_guard']['pseudo_courant']=0.7
    with pytest.raises(ValueError,match='APPROVED_MAPPING_CHANGED'):b.compile('task','session',s['snapshot_id'],p)


def test_explicit_initialization_override_cannot_modify_gate_or_fake_reference():
    old={'initialization':'none','residual_thresholds':{'energy':1e-6},'thermal_guard':{'pseudo_courant':1.0,'temperature_span_K':0.1}}
    actual=copy.deepcopy(old);actual['initialization']='hybrid'
    d=request({'__diagnostic__':{'kind':'single_point_diagnostic.v1','hypothesis':'Initialization sensitivity',
        'solver_changes':{'initialization':{'initial':'none','target':'hybrid'}},'capture':{}}})
    assert reference_solver(old,actual,d)['initialization']=='hybrid'
    assert reference_solver(old,actual,d)['thermal_guard']['temperature_span_K']==0.1
    d['solver_changes']['initialization']['initial']='standard'
    with pytest.raises(ValueError):reference_solver(old,actual,d)


def test_gate_paths_are_not_numerical_diagnostic_controls():
    with pytest.raises(ValueError,match='UNQUALIFIED_NUMERICAL_CONTROL'):
        request({'__diagnostic__':{'kind':'single_point_diagnostic.v1','hypothesis':'Invalid gate change',
          'solver_changes':{'thermal_guard.temperature_span_K':{'initial':0.1,'target':0.2}},'capture':{}}})


def test_diagnostic_summary_never_calls_an_observation_best_verified():
    d={'native_initial':{'x':0},'target':{'x':1}}
    for passed in [False,True]:
        result=summary(d,[{'parameters':{'x':1},'gate':{'passed':passed}}])
        assert 'best_status' not in result and result['verification']['verified'] is False
        assert result['native_initial']!=result['approved_target']==result['native_readback']
        incomplete=summary({**d,'request':{'capture':{'reports':['T']}}},[{'parameters':{'x':1},'gate':{'passed':passed}}])
        assert incomplete['diagnostic_status']=='EVIDENCE_INCOMPLETE'
        assert incomplete['gate']['passed'] is passed


def test_execution_uses_existing_point_runner_and_never_independent_verifier(monkeypatch):
    import asyncio
    from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
    import dsh_fluent.verification as verify
    async def recorded(*args):return [{'parameters':{'x':1},'gate':{'passed':True}}]
    async def forbidden(*args,**kwargs):pytest.fail('diagnostic must not run optimization verification')
    monkeypatch.setattr(ExecutionBroker,'_point_records',recorded)
    monkeypatch.setattr(verify,'run_independent_verification',forbidden)
    plan={'verification_limit':1,'payload':{'fixed_points':[{'parameters':{'x':1}}],
          'diagnostic_target':{'native_initial':{'x':0},'target':{'x':1}}}}
    result=asyncio.run(ExecutionBroker._run_points(None,None,None,plan,None))
    assert result['experiment_mode']=='SINGLE_POINT_DIAGNOSTIC' and 'best_status' not in result


def test_native_profile_is_bound_to_compilation_and_recovery(thermal):
    import json
    from pathlib import Path
    b,s,p,*_=thermal;p=copy.deepcopy(p)
    p.update(verify_best=False,seconds=2700,points=[{'theta_plus':-45.,'theta_minus':-45.}])
    for variable in p['proposal']['variables']:variable.update(minimum=-45.,maximum=45.)
    p['proposal']['termination'].update(max_trials=1,max_wall_time_seconds=2700)
    guard=p['proposal']['solver_requirements']['thermal_guard']
    guard['pseudo_courant']=.5
    p['bindings']['__diagnostic__']={'kind':'single_point_diagnostic.v1','hypothesis':'OFFLINE native profile binding',
        'solver_changes':{'thermal_guard.pseudo_courant':{'initial':1.,'target':.5}},
        'capture':{'reports':guard['temperature_reports'],'required_metrics':guard['temperature_reports'],'native_profile':'fixture'}}
    # The real field definition remains a trusted input-matched configuration;
    # arbitrary native_fields/code cannot be supplied in the public request.
    resources=b.controller.resources('task')
    from dsh_simulation_agent.capability_unlock.model_execution import preset_for
    preset=preset_for(b.controller.root,resources)
    profile={'case_sha256':preset['spec']['connection']['baseline_sha256'],
             'data_sha256':preset['spec']['solver']['thermal_guard']['data_sha256'],'provides_metrics':[]}
    directory=Path(b.controller.root)/'config/fluent/diagnostic-capture-profiles';directory.mkdir(parents=True)
    path=directory/'fixture.json';path.write_text(json.dumps(profile))
    fixture_reviews(b.controller,'task','session',p)
    public=b.compile('task','session',s['snapshot_id'],p)
    b.plans.clear();restored=b.restore_plan(public['id'])[0]
    assert restored['payload']['diagnostic_target']['native_initial']=={'theta_plus':0.,'theta_minus':0.}
    assert restored['payload']['diagnostic_target']['target']==p['points'][0]
    # Changing the qualification file invalidates the stored execution binding.
    profile['provides_metrics']=['new-metric'];path.write_text(json.dumps(profile));b.plans.clear()
    b.restore_plan(public['id'])  # History is readable even if execution is blocked.
    with pytest.raises(ValueError,match='EVIDENCE_OR_MODEL_CHANGED'):b._current('task',public['id'])
