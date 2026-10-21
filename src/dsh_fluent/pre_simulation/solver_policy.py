# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Reconcile planning metadata with an independently approved execution policy.

Checksums identify artifacts; human approval remains the existing V3 trust boundary.
No planner, LLM, solver, or optimizer is invoked here.
"""
from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from ..directive import OptimizationDirective
from ..execution_approval import digest
from ..planning import canonical_sha256
from ..task_schema import SimulationTaskObject
from .schema import SolverExecutionPolicy, SolverPolicyBinding, SolverPreset, SolverPresetScope


def physics_reference(model):
    return {name: getattr(model, name) for name in (
        "case_fingerprint", "profile_version", "dimension", "solver_type", "physical_models",
        "materials", "fluid_zones", "solid_zones")}


def approved_execution_policy(approval, model, template):
    """Read the sealed V3 policy, including thermal/residual/verification guards."""
    payload = approval["payload"]
    if canonical_sha256(payload) != approval["fingerprint"]:
        raise PermissionError("Execution approval payload digest mismatch")
    directive = OptimizationDirective.from_dict(approval["directive"])
    directive.assert_approved()
    if (not directive.approved or directive.action == "stop" or not approval.get("approved_at")
            or not approval.get("approved_by") or directive.approved_by != approval["approved_by"]
            or directive.approved_at != approval["approved_at"]):
        raise PermissionError("Execution policy requires a consistent approved V3 record")
    if payload["model"]["case_sha256"] != model.case_fingerprint:
        raise PermissionError("PHYSICS_MODEL_CONFLICT: execution approval Case differs")
    resolved = payload["agent_v3"]["resolved_task"]
    if not resolved.get("executable") or resolved.get("validation_errors"):
        raise PermissionError("Approved V3 task is not executable")
    if not {"iterations", "initialization", "residual_thresholds"}.issubset(resolved["task"].get("solver_requirements", {})):
        raise PermissionError("Approved execution solver policy must be explicit, not defaults")
    task = SimulationTaskObject.model_validate(resolved["task"])
    if directive.objective != task.objective.model_dump(mode="json"):
        raise PermissionError("OPTIMIZATION_SEMANTIC_CONFLICT: approval objective differs")
    requirements = task.solver_requirements
    guard = requirements.thermal_guard
    if guard and (requirements.initialization != "none" or requirements.iterations <= guard.window
                  or not requirements.residual_thresholds):
        raise ValueError("EXECUTION_SAFETY_CONFLICT: approved thermal policy is incomplete")
    # These are projections of existing codegen semantics: fixed budget, no early
    # stop; thermal diagnostics sample each of the final window iterations.
    fields = dict(
        policy_version=1, solver_requirements=requirements.model_dump(mode="json"),
        iteration_policy=dict(min_iterations=requirements.iterations, initial_budget=requirements.iterations,
            hard_limit=requirements.iterations, check_interval=1 if guard else requirements.iterations,
            early_stop_enabled=False, convergence_window=guard.window if guard else None),
        iteration_chunk_size=None, physics_model_reference=physics_reference(model),
        execution_policy_source={"kind": "APPROVED_V3_EXECUTION_CONFIG", "fingerprint": approval["fingerprint"],
            "approved_by": approval["approved_by"], "approved_at": approval["approved_at"],
            "solver_path": "payload.agent_v3.resolved_task.task.solver_requirements",
            "sampling_basis": "existing V3 codegen fixed budget and thermal diagnostic window"},
        template_digest=digest(template))
    return SolverExecutionPolicy(**fields, execution_solver_policy_digest=digest(fields))


def audit_legacy_solver_provenance(frozen, generator_path):
    """Verify the reviewed P0 validation generator's literal configuration/dataflow.

    This narrow migration does not infer scope from arbitrary labels or filenames.
    The original artifact, source, budget, planning call and PRIOR_ONLY freeze are
    cross-referenced, and the proof is recomputed on every binding validation.
    """
    payload = frozen.payload()
    raw = payload["solver_preset"]
    path = Path(generator_path).resolve()
    directory = payload.get("provenance", {}).get("llm_audit", {}).get("artifact_directory")
    if (payload.get("approval_scope") != "PRIOR_ONLY" or raw.get("solver_preset_scope") is not None
            or not directory or path.parent != Path(directory).resolve()):
        raise PermissionError("Legacy solver scope UNKNOWN: provenance does not identify generator")
    source = path.read_bytes()
    tree = ast.parse(source.decode("utf-8-sig"))
    if "read-only" not in (ast.get_docstring(tree) or "").lower():
        raise PermissionError("Legacy solver scope UNKNOWN: validation phase unproven")
    assignments = [n for n in ast.walk(tree) if isinstance(n, ast.Assign) and len(n.targets) == 1
                   and isinstance(n.targets[0], ast.Name) and isinstance(n.value, ast.Call)]
    budgets = [n for n in assignments if isinstance(n.value.func, ast.Name)
               and n.value.func.id == "SolverBudgetPolicy"]
    if len(budgets) != 1:
        raise PermissionError("Legacy solver scope UNKNOWN: ambiguous budget")
    budget_node = budgets[0]
    try:
        budget = {k.arg: ast.literal_eval(k.value) for k in budget_node.value.keywords}
    except (ValueError, TypeError):
        raise PermissionError("Legacy solver scope UNKNOWN: nonliteral budget") from None
    expected_keys = {"policy_id", "min_iterations", "initial_budget", "hard_limit", "check_interval", "residual_thresholds"}
    if (set(budget) != expected_keys or budget["policy_id"] != "P0-read-only-validation-budget"
            or [b["source_id"] for b in raw["preset_basis"]] != [budget["policy_id"]]
            or any(raw["iteration_policy"][k] != budget[k] for k in expected_keys - {"policy_id", "residual_thresholds"})
            or raw["convergence_policy"] != {"monitor_ids": [], "residual_thresholds": budget["residual_thresholds"]}
            or raw["iteration_policy"]["early_stop_enabled"] or raw["iteration_policy"].get("convergence_window") is not None):
        raise PermissionError("Legacy solver scope UNKNOWN: configuration differs from frozen metadata")
    planners = [n for n in assignments if isinstance(n.value.func, ast.Attribute) and n.value.func.attr == "plan"
                and isinstance(n.value.func.value, ast.Call) and isinstance(n.value.func.value.func, ast.Name)
                and n.value.func.value.func.id == "SolverPresetPlanner" and len(n.value.args) == 2
                and isinstance(n.value.args[1], ast.Name) and n.value.args[1].id == budget_node.targets[0].id]
    if len(planners) != 1:
        raise PermissionError("Legacy solver scope UNKNOWN: budget-to-planner link absent")
    freezes = [n for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
               and n.func.attr == "freeze" and len(n.args) >= 2 and isinstance(n.args[1], ast.Name)
               and n.args[1].id == planners[0].targets[0].id]
    if len(freezes) != 1:
        raise PermissionError("Legacy solver scope UNKNOWN: planner-to-freeze link absent")
    kwargs = {k.arg: k.value for k in freezes[0].keywords}
    if ("execution_inputs" in kwargs or "approval_id" not in kwargs
            or ast.literal_eval(kwargs["approval_id"]) != frozen.approval_id):
        raise PermissionError("Legacy solver scope UNKNOWN: freeze approval differs")
    return {"classification": "NON_EXECUTABLE_LEGACY_SOLVER_METADATA", "origin": "P0_READ_ONLY_VALIDATION_CONFIG",
            "frozen_prior_digest": frozen.payload_sha256, "planning_solver_preset_digest": digest(raw),
            "generator_path": str(path), "generator_sha256": hashlib.sha256(source).hexdigest(),
            "budget_line": budget_node.lineno, "planner_line": planners[0].lineno,
            "freeze_line": freezes[0].lineno, "configuration": budget,
            "approval_scope": "PRIOR_ONLY", "approval_id": frozen.approval_id, "provenance_policy_version": 1}


def execution_preset_from_policy(policy, profile_version):
    req = policy.solver_requirements
    guard = req.thermal_guard
    monitors = ([guard.heat_net_report, guard.mass_in_report, guard.mass_out_report, *guard.temperature_reports]
                if guard else [])
    return SolverPreset(preset_id="execution-" + policy.execution_solver_policy_digest,
        profile_version=profile_version, solver_preset_scope=SolverPresetScope.EXECUTION_REQUIRED,
        iteration_policy=policy.iteration_policy, convergence_policy={"residual_thresholds": req.residual_thresholds,
        "monitor_ids": monitors}, confidence=1.0, assumptions=["Approved fixed execution budget; not an optimality prediction"],
        preset_basis=[dict(source_type="policy", source_id=policy.execution_policy_source["fingerprint"],
            fact="Explicitly approved V3 execution policy", profile_version=None, verification="VERIFIED")],
        evidence_status="SUPPORTED", verification="VERIFIED")


def reconcile_solver_policy(frozen, model, template, approval, *, legacy_provenance=None):
    raw = frozen.payload()["solver_preset"]
    preset = SolverPreset.model_validate(raw)
    scope = preset.solver_preset_scope
    if scope == SolverPresetScope.VALIDATION_ONLY:
        raise PermissionError("VALIDATION_ONLY config cannot enter ExecutionBinding")
    if scope is None:
        if not legacy_provenance:
            raise PermissionError("Legacy solver scope UNKNOWN: explicit provenance required")
        checked = audit_legacy_solver_provenance(frozen, legacy_provenance["generator_path"])
        if checked != legacy_provenance:
            raise PermissionError("Legacy solver provenance changed")
        scope = "NON_EXECUTABLE_LEGACY_SOLVER_METADATA"
    elif legacy_provenance is not None:
        raise PermissionError("Legacy provenance cannot reclassify an explicit solver scope")
    policy = approved_execution_policy(approval, model, template)
    active = execution_preset_from_policy(policy, model.profile_version)
    differences = []
    for group in ("iteration_policy", "convergence_policy"):
        old, new = getattr(preset, group).model_dump(mode="json"), getattr(active, group).model_dump(mode="json")
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                differences.append({"field": group + "." + key, "planning": old.get(key), "execution": new.get(key)})
    if scope == SolverPresetScope.EXECUTION_REQUIRED and differences:
        raise ValueError("EXECUTION_SAFETY_CONFLICT: required solver policy differs from approved execution")
    legacy = scope == "NON_EXECUTABLE_LEGACY_SOLVER_METADATA"
    return SolverPolicyBinding(planning_solver_preset=raw, planning_solver_preset_digest=digest(raw),
        planning_solver_scope=scope, approved_execution_solver_policy=policy,
        execution_solver_policy_digest=policy.execution_solver_policy_digest,
        execution_policy_source=policy.execution_policy_source, execution_approval_reference=approval,
        legacy_scope_provenance=legacy_provenance, differences=differences,
        conflict_classification="VALIDATION_CONFIG_LEAKAGE" if legacy else "ADVISORY_DIFFERENCE" if differences else "MATCH",
        resolution="VALIDATION_CONFIG_EXCLUDED" if legacy else "REQUIRED_POLICY_MATCHED" if scope == SolverPresetScope.EXECUTION_REQUIRED
                   else "APPROVED_EXECUTION_POLICY_SELECTED",
        resolution_basis=["Original Frozen Prior remains immutable", "Execution policy derived from approved V3 configuration",
                          "Legacy validation metadata is audit-only" if legacy else "Explicit planning solver scope enforced"])


def validate_solver_policy_binding(binding, frozen, model, template, approved_task):
    policy = binding.approved_execution_solver_policy
    if policy.physics_model_reference != physics_reference(model):
        raise PermissionError("PHYSICS_MODEL_CONFLICT: physical model changed")
    expected = reconcile_solver_policy(frozen, model, template, binding.execution_approval_reference,
                                      legacy_provenance=binding.legacy_scope_provenance)
    if binding != expected:
        raise PermissionError("SolverPolicyBinding or execution policy digest changed")
    if approved_task.solver_requirements != policy.solver_requirements:
        raise PermissionError("EXECUTION_SAFETY_CONFLICT: adapted execution task differs from approved solver policy")
    source_task = SimulationTaskObject.model_validate(
        binding.execution_approval_reference["payload"]["agent_v3"]["resolved_task"]["task"])
    for name in ("objective", "constraints", "diagnostic_metric_keys", "fixed_conditions"):
        if getattr(source_task, name) != getattr(approved_task, name):
            raise PermissionError(f"OPTIMIZATION_SEMANTIC_CONFLICT: approved policy source {name} differs")
    return policy
