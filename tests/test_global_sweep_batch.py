"""Compile a 19-point batch and check the fixed-point Runner boundary offline."""
import asyncio
from copy import deepcopy

import pytest

from dsh_fluent import experiment_orchestrator, validity
from dsh_fluent.validity import GateResult
from dsh_simulation_agent.capability_unlock import fixed_grid
from offline_scientific_reviews import fixture_reviews
from test_fixed_grid_campaign import grid_plan
from test_universal_execution import thermal


def batch_plan(thermal, monkeypatch):
    broker, snapshot, plan, _ = grid_plan(thermal, monkeypatch)
    plan['points'] = [{'theta_plus': -40, 'theta_minus': minus} for minus in range(-45, 46, 5)]
    plan.update(verify_best=False, seconds=fixed_grid.SWEEP_POINT_SECONDS)
    plan['bindings'][fixed_grid.KEY] = fixed_grid.sweep_policy(19)
    plan['proposal']['termination'].update(max_trials=19, max_wall_time_seconds=51300)
    fixture_reviews(broker.controller, 'task', 'session', plan)
    return broker, snapshot, plan


def test_batch_compiles_all_points_then_records_each_gate_independently(thermal, monkeypatch, tmp_path):
    broker, snapshot, plan = batch_plan(thermal, monkeypatch)
    public = broker.compile('task', 'session', snapshot['snapshot_id'], plan)
    compiled, experiment, registry = broker.plans[public['id']]
    assert public['fixed_points'] == [{'name': f'sweep-{i:02d}', 'parameters': p}
                                      for i,p in enumerate(plan['points'], 1)]
    assert public['budget'] == dict(evaluations=19, trial_limit=19, iterations=47500,
                                    verification_limit=0, seconds=51300)
    assert experiment.native_spec.optimization.trial_timeout_seconds == 2700
    assert experiment.native_spec.execution_contract['execution_context_mode'] == 'FRESH_CONTROLLED'
    calls = []

    class Boundary:
        def __init__(self, *args, **kwargs):
            pass

        async def open_session(self):
            pass

        async def close_session(self):
            pass

        async def evaluate_point(self, parameters, *, name, artifact_stem):
            calls.append(parameters)
            return {'name': name, 'parameters': parameters}

    monkeypatch.setattr(experiment_orchestrator, 'MappingRunnerAdapter', Boundary)
    monkeypatch.setattr(validity, 'evaluate_result_gate', lambda spec, result: GateResult(result['name'] != 'sweep-02'))
    result = asyncio.run(broker._run_points(experiment, tmp_path/'batch', registry, compiled, None))
    assert calls == plan['points']
    assert len(list((tmp_path/'batch/point_results').glob('*.json'))) == 19
    assert [p['gate']['passed'] for p in result['points']] == [True, False] + [True]*17


@pytest.mark.parametrize('change', ['duplicate', 'off_grid', 'budget', 'verification'])
def test_batch_contract_rejects_unapproved_changes(thermal, monkeypatch, change):
    _, _, original = batch_plan(thermal, monkeypatch)
    plan = deepcopy(original)
    if change == 'duplicate':
        plan['points'][-1] = plan['points'][0]
    elif change == 'off_grid':
        plan['points'][-1]['theta_minus'] = 41
    elif change == 'budget':
        plan['proposal']['termination']['max_wall_time_seconds'] += 1
    else:
        plan['verify_best'] = True
    with pytest.raises(ValueError):
        fixed_grid.request(plan)
