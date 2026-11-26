"""Compile the reviewed material study into the existing Broker and Worker."""

from copy import deepcopy
from dataclasses import replace
import re

from dsh_fluent.capability_registry import CapabilityRegistry
from dsh_fluent.execution_validation import digest
from dsh_fluent.experiment_orchestrator import ResolvedExperiment
from dsh_fluent.mapping_schema import ResolvedTaskObject, ResolvedVariable, VariableBinding
from dsh_fluent.model_profile import UIParameter
from dsh_fluent.spec import ExperimentSpec
from dsh_fluent.task_schema import SimulationTaskObject

from . import material_study_review as review
from .model_execution import preset_for
from .resources import sha
from .sessions import native_for

MIN_SECONDS = 7200
MAX_SECONDS = 14400
BASE_REPORT = "housing-base-temperature"


def discovery_for(controller, task):
    from dsh_fluent.material_study import CASE_SHA256, DATA_SHA256

    model = controller.app.state.reviews.binding(task)["model"]
    if (model.get("case_sha256"), model.get("data_sha256")) != (CASE_SHA256, DATA_SHA256):
        return None
    return {
        "scope": review.SCOPE,
        "prior": {
            "tool": "workbench_publish",
            "read_baseline": {"tool": "fluent_adapter_test",
                              "arguments": {"project": review.PROJECT, "payload": {"action": "read_baseline"}}},
            "plan_object": {"material_study": {"baseline_event_id": "successful read_baseline tool.result ID", "materials": {
                group: {"grade": grade, "density": "SI number", "specific_heat": "SI number",
                        "thermal_conductivity": "SI number",
                        **({key: "source-qualified description" for key in review.SOURCE_FIELDS}
                           | {"source_event_ids": ["at least two matching capabilities_describe source tool.result IDs"],
                              "property_basis": {field: {"source_event_id": "matching numeric publisher row ID",
                                  "interpretation": "publisher value and units, SI conversion and any rounding"}
                                  for field in review.FIELDS}}
                           if group != "A" else {})}
                for group, grade in review.GRADES.items()
            }}},
            "link_source_events_in_evidence_event_ids": True,
        },
        "mapping": {
            "requires_accepted_delegated_prior": True,
            "tool": "fluent_adapter_test",
            "arguments": {"project": review.PROJECT, "payload": {}},
            "after_tool": "Use its native_snapshot_id and plan_object verbatim in workbench_publish(mapping).",
        },
        "prepare": {
            "requires_accepted_delegated_mapping": True,
            "tool": "fluent_execution_prepare",
            "arguments": {"plan": review.PROJECT, "seconds": MAX_SECONDS},
            "then": "Wait for the execution review; the original Broker submits automatically on acceptance.",
        },
    }


def _delegated(controller, task, stage):
    item = controller.app.state.reviews.require(task, stage)
    authority = item["review"].get("authority") or {}
    if authority.get("kind") != "USER_DELEGATED_CODEX":
        raise ValueError("MATERIAL_STUDY_DELEGATED_REVIEW_REQUIRED")
    scope = review.approval_scope(controller, task, stage, item["draft"])
    if authority.get("study_sha256") != scope:
        raise ValueError("MATERIAL_STUDY_DELEGATION_SCOPE_CHANGED")
    return item, scope


def qualify_mapping(controller, task, session, payload, call_id):
    from .material_study import build_mapping

    if payload != {} or discovery_for(controller, task) is None:
        raise ValueError("MATERIAL_STUDY_MAPPING_ACCEPTS_ONLY_CURRENT_APPROVED_PRIOR")
    _, scope = _delegated(controller, task, "prior")
    _, facts = review.current_scope(controller.app.state.reviews, task)
    values = {key: {field: row[field] for field in review.FIELDS}
              for key, row in review.from_content(
                  controller.app.state.reviews.require(task, "prior")["draft"]["payload"]["content"]
              )["materials"].items()}
    proof = controller.operations.execute(
        task, "material-proof-" + scope, "material_study_mapping",
        {"session": session, "scope": scope, "code": controller.code_identity()},
        lambda: build_mapping(controller, task, session, {"materials": values}),
    )
    proof_sha = proof["proof_sha256"]
    plan = {"material_study": {"scope_sha256": scope, "mapping_proof_sha256": proof_sha}}
    validation = verify_mapping(controller, task, session, proof_sha, plan)
    if validation["contract"] != facts["material_contract"]:
        raise ValueError("MATERIAL_STUDY_NATIVE_PARAMETERS_DIFFER_FROM_PRIOR")
    return {"native_snapshot_id": proof_sha, "plan_object": plan, "native_verification": validation}


def verify_mapping(controller, task, session, snapshot_id, plan_object):
    from .material_study import mapping_proof

    _, scope = _delegated(controller, task, "prior")
    if (not isinstance(snapshot_id, str) or not re.fullmatch("[0-9a-f]{64}", snapshot_id)
            or plan_object != {"material_study": {
                "scope_sha256": scope, "mapping_proof_sha256": snapshot_id
            }}):
        raise ValueError("MATERIAL_STUDY_MAPPING_PROOF_REQUIRED")
    proof = mapping_proof(controller, task, session, snapshot_id)
    _, facts = review.current_scope(controller.app.state.reviews, task)
    if proof["contract"] != facts["material_contract"]:
        raise ValueError("MATERIAL_STUDY_NATIVE_PARAMETERS_DIFFER_FROM_PRIOR")
    return proof


def _experiment(raw, binding, seconds):
    from dsh_fluent.material_study import SELECTOR, parameter_dict, reports

    raw = deepcopy(raw)
    control = parameter_dict()
    raw["parameters"] = [control]
    raw["design_points"] = [{"name": key, "values": {SELECTOR: i}} for i,key in enumerate("ABCDE")]
    study_reports = reports()
    raw["reports"] = [*raw["reports"], *study_reports]
    raw["objective"] = {"report": BASE_REPORT, "direction": "minimize"}
    raw["optimization"].update(
        target_trials=5, max_attempts_per_trial=1, max_wall_time_seconds=seconds,
        trial_timeout_seconds=seconds, maximum_failed_trials=1,
    )
    raw["execution_contract"] = {
        "material_study": binding,
        "execution_context_mode": "FRESH_CONTROLLED",
        "compute_budget": {"evaluations": 6, "seconds": seconds},
        "diagnostic_report_names": [row["name"] for row in study_reports],
        "prior_mode": "NONE",
    }
    spec = ExperimentSpec.from_dict(raw)
    requirements = {k: raw["solver"][k] for k in (
        "initialization", "iterations", "residual_thresholds", "iteration_extension_policy", "thermal_guard"
    )}
    requirements["thermal_guard"] = {**requirements["thermal_guard"], "data_file": "paired-case-data"}
    task = SimulationTaskObject.model_validate({
        "research_question": "Steady thermal comparison of the five reviewed housing materials",
        "variables": [{"id": SELECTOR, "name": "Housing material group", "semantic_key": "solid_housing_material",
                       "minimum": 0, "maximum": 4, "initial_value": 0, "unit": "dimensionless"}],
        "objective": {"semantic_metric": "Base temperature", "direction": "minimize",
                      "aggregation": "surface-areaavg", "location": "interface-3_s_54", "unit": "K"},
        "preserved_conditions": ["Same mesh and protected Case/Data",
                                 "Only housing changes; heater, air, heat source, boundaries and solver fixed"],
        "solver_requirements": requirements,
        "termination": {"max_trials": 5, "max_wall_time_seconds": seconds, "maximum_failed_trials": 1},
    })
    registry = CapabilityRegistry({}, {SELECTOR: UIParameter(
        key=SELECTOR, label="Housing material group", category="Material study", zone="solid_housing",
        collection_path=control["collection_path"], object_name=control["object_name"],
        property_path=control["property_path"], unit="dimensionless",
        hard_min=0, hard_max=4, recommended_min=0, recommended_max=4, default_value=0, step=1,
        description="Index into the sealed five-grade experiment; not a Fluent scalar.",
        rule_id="material_study_index",
    )}, {})
    resolved = ResolvedTaskObject(
        task=task, variables=[ResolvedVariable(
            intent=task.variables[0], executable=True, binding=VariableBinding(
                variable_id=SELECTOR, classification="DIRECT", confidence=1,
                classification_reason="Task-owned native material object adapter",
                candidate_parameter_ids=[SELECTOR],
            ),
        )], executable=True, capability_registry_version=registry.version,
    )
    return ResolvedExperiment(spec,spec,resolved), registry


def compile_material_study(broker, task, session, seconds):
    from dsh_fluent.material_study import is_binding

    c = broker.controller
    if type(seconds) is not int or not MIN_SECONDS <= seconds <= MAX_SECONDS:
        raise ValueError("MATERIAL_STUDY_FINITE_SHARED_BUDGET_REQUIRED")
    reviewed, scope = _delegated(c, task, "mapping")
    mapped = reviewed["draft"]["payload"]["content"]
    plan_object, snapshot_id = mapped["plan_object"], mapped["native_snapshot_id"]
    proof = verify_mapping(c, task, session, snapshot_id, plan_object)
    resources = c.resources(task)
    preset = preset_for(c.root, resources)
    if not preset:
        raise ValueError("MATERIAL_STUDY_THERMAL_PRESET_REQUIRED")
    raw = deepcopy(preset["spec"])
    native = native_for(c, task, session)
    if not native.gateway:
        c.connect_native(task, session, resources, seconds=600)
    gateway = native.require(task, session)
    raw["connection"].update(endpoint=gateway.endpoint,job_endpoint=broker._worker_endpoint(),
                             reuse_existing_session=True,disconnect_on_exit=True,
                             solve_timeout_seconds=seconds)
    raw["connection"]["connect_kwargs"]["case_file_name"] = resources["case"]
    raw["connection"]["connect_kwargs"].pop("cwd", None)
    raw["solver"]["thermal_guard"]["data_file"] = resources["data"]
    core = {
        "contract": proof["contract"], "scope_sha256": scope, "task_id": task, "session_id": session,
        "mapping_proof_sha256": snapshot_id, "mapping_review_id": reviewed["review"]["id"],
        "code_sha256": c.code_identity(),
    }
    binding = {**core, "binding_sha256": digest(core)}
    if not is_binding(binding):
        raise ValueError("MATERIAL_STUDY_EXECUTION_BINDING_INVALID")
    experiment, registry = _experiment(raw, binding, seconds)

    def evidence(*unused):
        if sha(preset["path"]) != preset["sha256"]:
            raise ValueError("MATERIAL_STUDY_PRESET_CHANGED")
        current = verify_mapping(c, task, session, snapshot_id, plan_object)
        artifact = current["evidence_path"]
        return {"mapping":artifact, "objective":artifact, "numerics":preset["path"]}

    plan = broker.stage_qualified(task, experiment, registry, independent_admission=evidence, verification=1)
    plan["payload"]["fixed_points"] = broker.checked_points(
        experiment, [point.values for point in experiment.native_spec.design_points],
    )
    plan.update(execution_kind="FIXED_POINTS", plan_object=plan_object, material_mapping_id=snapshot_id)
    plan["sha256"] = digest(plan["payload"])
    broker._persist_plan(plan, registry)
    return broker.prepare(task, plan["id"], seconds)
