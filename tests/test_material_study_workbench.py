import json
from pathlib import Path

import pytest

from dsh_fluent.material_study import contract, fixed_materials, SELECTOR
from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
from dsh_simulation_agent.capability_unlock.material_study_compile import _experiment
from dsh_simulation_agent.capability_unlock.material_study_results import project


def _binding():
    return {"contract": contract(fixed_materials())}


def test_comparison_requires_new_qualified_baseline():
    measured = {
        "name": "B", "gate": {"status": "PASS", "passed": True},
        "reports": {"housing-base-temperature": {"value": 320}},
    }
    summary = project([measured], _binding())
    assert summary["baseline_comparison"] == "NO_QUALIFIED_CURRENT_A"
    assert summary["rows"][0]["gate_status"] == "NOT_RUN"
    assert summary["rows"][1]["thermal_resistance_K_W"] == pytest.approx(0.2185)
    assert "resistance_improvement_pct" not in summary["rows"][1]
    assert summary["comparison_6063"]["status"] == "EVIDENCE_INSUFFICIENT"


def test_comparison_wont_claim_significance_on_small_difference():
    def result(group, value):
        return {"name": group, "gate": {"status": "PASS", "passed": True},
            "reports": {"housing-base-temperature": {"value": value}},
            "iterations_actual": 201, "last_iteration_number": 300,
            "material_study": {"temperature_window": [
                {"iteration": i, "reports": {"housing-base-temperature": {"value": value + .001, "unit": "K"}}}
                for i in range(100, 301)
            ]}}
    summary = project([result("A", 320.4), result("B", 320.399)], _binding())
    assert summary["comparison_6063"]["status"] == "NOT_RESOLVED"
    assert not summary["all_groups_gate_passed"]


def test_fixed_plan_uses_original_solver_and_discrete_order():
    raw=json.loads((Path(__file__).resolve().parents[1] /
        "config/fluent/scientific-presets/thermal-continuation-reference.json").read_text())["spec"]
    experiment, _ = _experiment(raw, _binding(), 14400)
    assert experiment.native_spec.solver.initialization == "none"
    assert experiment.native_spec.solver.thermal_guard["window"] == 201
    assert experiment.native_spec.solver.iteration_extension_policy == raw["solver"]["iteration_extension_policy"]
    points = [point.values for point in experiment.native_spec.design_points]
    assert [point["name"] for point in ExecutionBroker.checked_points(experiment, points)] == list("ABCDE")
    with pytest.raises(ValueError,match="ORDERED"):
        ExecutionBroker.checked_points(experiment, [{SELECTOR: 1}, *points[1:]])
