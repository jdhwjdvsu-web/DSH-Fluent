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


def test_saved_material_fields_annotate_receipts_without_upgrading_the_gate():
    from dsh_simulation_agent.capability_unlock.material_postprocessing import add_saved_fields
    comparison = {
        "rows": [{"group": "A", "job_id": "job-a", "gate_passed": True,
                  "artifacts": {"case": {}, "data": {}}},
                 {"group": "B", "job_id": "job-b", "gate_passed": False, "artifacts": {}}],
        "all_groups_gate_passed": False,
        "independent_verification": {"verified": False},
        "research_status": "EVIDENCE_INCOMPLETE",
    }
    image = {"bytes": 200, "sha256": "a" * 64, "type": "image/svg+xml", "color_limits": [295, 400]}
    proof = {"sha256": "b" * 64, "groups": {
        "A": {"job_id": "job-a", "gradient": {"volume_weighted_mean": 5, "max": 10,
              "status": "SAVED_MESH_GREEN_GAUSS_RECONSTRUCTION", "method": "Native snapshot postprocessing"},
              "images": {"temperature_image": image, "velocity_image": image}},
        "B": {"job_id": "a-different-job"},
    }}
    output = add_saved_fields({"material_comparison": comparison}, proof)["material_comparison"]
    assert output["research_status"] == "EVIDENCE_INCOMPLETE"
    assert output["rows"][0]["average_temperature_gradient_K_m"] == 5
    assert output["rows"][0]["artifacts"]["temperature_image"] == image
    assert output["rows"][1] == comparison["rows"][1]


def test_convergence_export_preserves_unsampled_iterations():
    from dsh_fluent.codegen import RESULT_MARKER
    from dsh_simulation_agent.capability_unlock.material_convergence import TEMPERATURES, traces

    names = [*TEMPERATURES, "heat", "mass_in", "mass_out"]
    sample = {name: [310.0, "K"] for name in names}
    def segment(first):
        marker = {"thermal_history_raw": [sample, sample]}
        return (f" iter continuity time/iter\n {first} 1e-2 0:00 1\n"
                f" {first + 1} 5e-3 0:00 0\n{RESULT_MARKER}{marker!r}\n")
    guard = {"window": 2, "heat_net_report": "heat", "mass_in_report": "mass_in", "mass_out_report": "mass_out"}
    residual, windows = traces(segment(10) + segment(14), guard)
    assert [[iteration for iteration, _ in window] for window in windows] == [[10, 11], [14, 15]]
    assert [item["iteration"] for item in residual["residual_rows"]] == [10, 11, 14, 15]
    with pytest.raises(ValueError, match="WINDOW_OVERLAP"):
        traces(segment(10) + segment(11), guard)


def test_independent_material_reload_can_select_a_single_group():
    from dsh_simulation_agent.capability_unlock.material_followup import request
    config = {"kind":"independent_reload","groups":["B"],"seconds":1800,
              "pseudo_courant":1,"maximum_iterations":2500}
    assert request({"material_followup":config})["groups"] == ["B"]
    with pytest.raises(ValueError,match="INVALID_BOUNDED"):
        request({"material_followup":{**config,"seconds":3600}})
    with pytest.raises(ValueError,match="REPEAT_NUMERICS"):
        request({"material_followup":{**config,"pseudo_courant":.5}})


def test_material_repeat_stays_anchored_to_the_preregistered_window():
    from dsh_simulation_agent.capability_unlock.material_followup import assess_repeat

    def metrics(base):
        return {"T_base_K":base,"T_base_mean_201_K":base,
                "T_base_span_201_K":.05,"R_th_K_W":(base-298.15)/100}

    historical = {"A":metrics(324.85),"B":metrics(324.37)}
    repeated = {group:{"gate_passed":True,"primary_gate_passed":True,"primary":values}
                for group,values in historical.items()}
    assert assess_repeat(historical,repeated,.1)["status"] == "REPEATED_ON_FIXED_GRID"
    repeated["A"]["primary_gate_passed"] = False
    assert assess_repeat(historical,repeated,.1)["status"] == "PRIMARY_WINDOW_NOT_QUALIFIED"


def test_material_resource_replacement_requires_stable_execution_identity():
    from dsh_simulation_agent.capability_unlock.material_followup import request
    correction={"kind":"correct_e","groups":["E"],"seconds":1800,
                "pseudo_courant":.5,"maximum_iterations":1000}
    with pytest.raises(ValueError,match="INVALID_BOUNDED"):
        request({"material_followup":{**correction,"resource_retry_of":"job-failed"}})
    previous="execution-"+"a"*32
    assert request({"material_followup":{**correction,"resource_retry_of":previous}})["resource_retry_of"] == previous


def test_resource_replacement_requires_durable_worker_prestart_evidence(tmp_path):
    from types import SimpleNamespace
    from dsh_simulation_agent.capability_unlock.material_followup import resource_rejection

    ident = "job-"+"e"*20
    worker = tmp_path/"persisted"
    job = worker/"jobs"/ident
    job.mkdir(parents=True)
    (tmp_path/"runtime-assets.json").write_text(json.dumps({"primary_jobs_root":str(worker)}))
    document = {"job_id":ident,"state":"FAILED","error":"available memory 1.71 GiB is below 2.00 GiB",
                "retry_safe":True,"started_at":None}
    (job/"job.json").write_text(json.dumps(document))
    (job/"events.jsonl").write_text("\n".join(json.dumps({"job_id":ident,"state":state})
                                                   for state in ("CREATED","FAILED")))
    run = {"status":"FAILED_REQUIRES_REVIEW","jobs":[{"job_id":ident}],"deadline_utc":1234}
    controller = SimpleNamespace(root=tmp_path/"source",execution=SimpleNamespace(status=lambda *_:run))
    assert resource_rejection(controller,"task","plan")["deadline_utc"] == run["deadline_utc"]
    (job/"job.json").write_text(json.dumps({**document,"started_at":"already started"}))
    with pytest.raises(ValueError,match="NEEDS_PRESTART_REJECTION"):
        resource_rejection(controller,"task","plan")


def test_prestart_reconciliation_only_retires_exact_reservation(tmp_path):
    from dsh_simulation_agent.capability_unlock.operations import Operations

    ops=Operations(tmp_path)
    plan="execution-test"
    proof={"job_id":"job-rejected","job_sha256":"actual-hash"}
    def stop():
        raise ValueError("capacity below Worker floor")
    with pytest.raises(ValueError,match="below Worker"):
        ops.execute("task","campaign-"+plan,"campaign:"+plan,{"plan":"persisted-sha"},stop,iterations=1000)
    with pytest.raises(ValueError,match="EXACT_PRESTART"):
        ops.reconcile_prestart_rejection("task",plan,"tampered",1000,proof)
    assert ops.reconcile_prestart_rejection("task",plan,"persisted-sha",1000,proof)
    assert not ops.reconcile_prestart_rejection("task",plan,"persisted-sha",1000,proof)
    assert ops.execute("task","campaign-next","campaign:next",{},lambda:{"started":True}) == {"started":True}
