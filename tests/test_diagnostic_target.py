"""Offline compilation only; synthetic approvals never touch real Tasks."""
import copy
import pytest
from test_universal_execution import thermal
from offline_scientific_reviews import fixture_reviews


def diagnostic(thermal):
    broker,snapshot,original,*_=thermal
    plan=copy.deepcopy(original)
    plan.update(verify_best=False,seconds=2700,points=[{'theta_plus':-45.0,'theta_minus':-45.0}])
    plan['proposal']['termination'].update(max_trials=1,max_wall_time_seconds=2700)
    for binding in plan['bindings'].values():binding['kind']='diagnostic_inlet_direction_angle_xy'
    for v in plan['proposal']['variables']:v.update(minimum=-45.0,maximum=45.0)
    plan['proposal']['solver_requirements']['thermal_guard']['pseudo_courant']=0.5
    fixture_reviews(broker.controller,'task','session',plan)
    return broker,snapshot,plan


def test_compile_distinct_target_preserves_true_zero_initial_and_gate(thermal):
    b,s,p=diagnostic(thermal);public=b.compile('task','session',s['snapshot_id'],p);result=b.plans[public['id']][0]
    assert {k:v for k,v in result['payload']['diagnostic_target'].items() if k!='request'}=={'native_initial':{'theta_plus':0.0,'theta_minus':0.0},'target':p['points'][0]}
    assert result['payload']['fixed_points'][0]['name']=='diagnostic'
    assert [v['initial_value'] for v in p['proposal']['variables']]==[0,0]
    assert result['verification_limit']==0
    assert b.controller.app.state.reviews.current('task')['stages']['execution']['status']=='AWAITING_REVIEW'


@pytest.mark.parametrize('change',['fake_initial','gate','unreviewed_target','multi','verification'])
def test_diagnostic_does_not_bypass_original_protections(thermal,change):
    b,s,p=diagnostic(thermal)
    if change=='fake_initial':p['proposal']['variables'][0]['initial_value']=-45
    if change=='gate':p['proposal']['solver_requirements']['thermal_guard']['temperature_span_K']=0.2
    if change=='unreviewed_target':p['points'][0]['theta_plus']=-30.0
    if change=='multi':p['points'].append(dict(p['points'][0]))
    if change=='verification':p['verify_best']=True
    if change!='unreviewed_target':fixture_reviews(b.controller,'task','session',p)
    with pytest.raises(ValueError):b.compile('task','session',s['snapshot_id'],p)


def test_ordinary_fixed_plan_still_requires_native_baseline(thermal):
    b,s,p=diagnostic(thermal);[binding.update(kind='inlet_direction_angle_xy') for binding in p['bindings'].values()]
    p['proposal']['solver_requirements']['thermal_guard']['pseudo_courant']=1.0
    fixture_reviews(b.controller,'task','session',p)
    with pytest.raises(ValueError,match='FIXED_BASELINE'):b.compile('task','session',s['snapshot_id'],p)


def test_diagnostic_may_only_shrink_the_reviewed_extension_cap():
    import json
    from pathlib import Path

    from dsh_fluent.iteration_extension import IterationExtensionPolicy
    from dsh_simulation_agent.capability_unlock.model_execution import validate_preset_solver

    path=Path(__file__).resolve().parents[1]/'config/fluent/scientific-presets/thermal-continuation-reference.json'
    reference=json.loads(path.read_text(encoding='utf8'))['spec']['solver']

    def with_policy(**changes):
        policy={**reference['iteration_extension_policy'],**changes}
        policy['digest']=IterationExtensionPolicy.fingerprint(policy)
        return {**reference,'iteration_extension_policy':policy}

    bounded=with_policy(maximum_iterations=1500)
    validate_preset_solver(reference,bounded,bounded_diagnostic=True)
    with pytest.raises(ValueError,match='iteration_extension_policy'):
        validate_preset_solver(reference,bounded)
    for changes in ({'maximum_iterations':1600}, {'maximum_iterations':1500,'extension_iterations':500},
                    {'maximum_iterations':1500,'energy_balance_threshold':0.02}):
        with pytest.raises(ValueError,match='iteration_extension_policy|hard-limit'):
            validate_preset_solver(reference,with_policy(**changes),bounded_diagnostic=True)


def test_compiled_diagnostic_reserves_one_job_and_at_most_1500_iterations(thermal):
    from dsh_fluent.iteration_extension import IterationExtensionPolicy

    broker,snapshot,plan=diagnostic(thermal)
    policy=plan['proposal']['solver_requirements']['iteration_extension_policy']
    policy['maximum_iterations']=1500
    policy['digest']=IterationExtensionPolicy.fingerprint(policy)
    plan['bindings']['__diagnostic__']={
        'kind':'single_point_diagnostic.v1','hypothesis':'OFFLINE bounded same-angle replay',
        'solver_changes':{'thermal_guard.pseudo_courant':{'initial':1.0,'target':0.5}},'capture':{}}
    fixture_reviews(broker.controller,'task','session',plan)
    public=broker.compile('task','session',snapshot['snapshot_id'],plan)
    compiled,experiment,_=broker.plans[public['id']]
    assert (compiled['trial_limit'],compiled['verification_limit'],compiled['iterations'])==(1,0,1500)
    assert experiment.native_spec.solver.iteration_extension_policy==policy
