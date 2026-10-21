# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Independent approval of execution inputs referencing an immutable planning prior."""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import ConfigDict, Field

from ..controlled_load_attestation import AttestationValidator
from ..execution_approval import digest, require_execution_approval
from ..profile_store import case_sha256
from ..task_schema import SimulationTaskObject
from .execution_inputs import FrozenExperimentInputs, snapshot_execution_inputs
from .intent_semantics import (
    INTENT_CANONICALIZATION_VERSION, canonicalize_user_intent, normalized_quantity, resolve_intent_metric,
)
from .schema import StrictContract, SolverPolicyBinding
from .solver_policy import validate_solver_policy_binding, execution_preset_from_policy
from .variables import MAPPING_REGISTRY_VERSION, _VARIABLES, build_registered_mapping_spec, registry_snapshot


class ExecutionBinding(StrictContract):
    model_config = ConfigDict(extra="forbid", frozen=True)
    binding_id: str = Field(min_length=1)
    binding_version: Literal[2] = 2
    created_at: str
    frozen_prior_id: str
    frozen_prior_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    execution_approval_id: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    approval_status: Literal["APPROVED", "DRAFT"]
    execution_binding_status: Literal["READY", "DRAFT"]
    approved_execution_task: SimulationTaskObject
    execution_inputs: FrozenExperimentInputs
    solver_policy_binding: SolverPolicyBinding
    solver_execution_policy_digest: str
    source_user_intent_id: str
    execution_user_intent_id: str
    intent_canonicalization_version: Literal["1"] = INTENT_CANONICALIZATION_VERSION
    source_intent_semantic_digest: str
    execution_intent_semantic_digest: str
    intent_semantic_digest: str
    case_identity_reference: dict
    model_profile_version: str
    capability_registry_version: str
    mapping_registry_version: str
    endpoint_reference: str
    mapping_references: list[dict]
    input_sources: dict = Field(default_factory=dict)
    binding_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


def _contracts(frozen):
    from .integration import _frozen_contract
    return _frozen_contract(frozen)


def semantic_pair(frozen, approved_task, task, registry):
    from .workflow import intent_from_v3
    prior, _, _, _, _ = _contracts(frozen)
    if prior.user_intent is None:
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: source intent is absent")
    source = prior.user_intent
    execution = intent_from_v3(task)
    source_metric = resolve_intent_metric(source.objective, registry)
    actual_metric = registry.metrics.get(task.objective.metric_key)
    approved_metric = registry.metrics.get(approved_task.objective.metric_key)
    if actual_metric is None or source_metric != actual_metric or source_metric != approved_metric:
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: objective metric differs")
    # The human-facing labels may differ; aggregation/location/unit must name the same metric.
    aliases = {source_metric.report_type, (source_metric.report_type or "").replace("-", "_"),
               (source_metric.report_type or "").replace("-max", " maximum").replace("-min", " minimum")}
    for current in (approved_task, task):
        if (current.objective.location not in source_metric.locations or current.objective.unit != source_metric.unit
                or current.objective.aggregation not in aliases):
            raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: objective definition differs")
        if resolve_intent_metric(current.objective.semantic_metric, registry) != source_metric:
            raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: objective label differs")
    source_semantics = canonicalize_user_intent(source, metric=source_metric, execution_contract=approved_task)
    execution_semantics = canonicalize_user_intent(execution, metric=actual_metric, execution_contract=task,
        variable_semantics={x.id: x.semantic_key for x in task.variables})
    if source_semantics != execution_semantics:
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH")
    return source, execution, source_semantics, execution_semantics


def build_execution_inputs(frozen, approved_task, template, registry, endpoint, case_file, *, model, solver_policy_binding):
    """Deterministic adaptation of an explicitly approved V3 contract, without a model call.

    Planning variables and invariants come from the prior; numerical guards and
    fixed-value evidence come from the approved execution contract. A prior may
    never silently relax those guards to make compilation succeed.
    """
    prior, preset, _, routes, _ = _contracts(frozen)
    source = prior.user_intent
    if source is None:
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: source intent is absent")
    task = SimulationTaskObject.model_validate(approved_task.model_dump(mode="json"))
    if set(x.id for x in task.variables) != set(source.requested_variables):
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: variable set differs")
    # No scalar placeholder values for textual invariants such as mesh/materials.
    if task.preserved_conditions and sorted(task.preserved_conditions) != sorted(source.fixed_conditions):
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: fixed planning conditions differ")
    task.preserved_conditions = list(source.fixed_conditions)
    semantic_pair(frozen, approved_task, task, registry)
    normalized_variables = []
    for variable in task.variables:
        proposal = next(p for p in prior.proposals if p.variable == variable.id)
        lower, unit = normalized_quantity(variable.minimum, variable.unit)
        upper, _ = normalized_quantity(variable.maximum, variable.unit)
        if unit != proposal.unit or variable.semantic_key != _VARIABLES[variable.id][0]:
            raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: execution variable/unit differs")
        initial = (float(normalized_quantity(variable.initial_value, variable.unit)[0])
                   if variable.initial_value is not None else None)
        normalized_variables.append(variable.model_copy(update={"minimum": float(lower), "maximum": float(upper),
                                                              "initial_value": initial, "unit": unit}))
        # V3 hard bounds stay the approved hard bounds. The existing compiler
        # obtains the actual search bounds from prior.applications.
    task.variables = normalized_variables
    policy = validate_solver_policy_binding(solver_policy_binding, frozen, model, template, approved_task)
    task.solver_requirements = policy.solver_requirements.model_copy(deep=True)
    contract = {
        "objective": task.objective.model_dump(mode="json"),
        "constraints": [c.model_dump(mode="json") for c in task.constraints],
        "variables": [{"variable": p.variable, "unit": p.unit,
                       "feasible_range": p.feasible_range.model_dump(mode="json"),
                       "application": prior.applications[p.variable].model_dump(mode="json"),
                       "high_potential_range": p.high_potential_range.model_dump(mode="json") if p.high_potential_range else None}
                      for p in prior.proposals],
        "initial_points": prior.initial_points,
        "routes": [route.model_dump(mode="json") for route in routes],
        "mapping_references": [build_registered_mapping_spec(route.mapping_id, route.parameter_ids,
                                   registry.parameters).model_dump(mode="json") for route in routes if route.mapping_id],
        "solver_execution_policy_digest": policy.execution_solver_policy_digest,
        "solver_policy_binding": solver_policy_binding.model_dump(mode="json"),
    }
    return snapshot_execution_inputs(task, template, endpoint, case_file, prior_execution_contract=contract)


def _live_identity(frozen, model, case_file, endpoint, status, execution_context_guard=None):
    if not isinstance(status, dict):
        raise PermissionError("Live ControlledLoadAttestation status is required")
    if execution_context_guard is not None:
        from ..execution_context import ExecutionContextMode
        if execution_context_guard.mode != ExecutionContextMode.FRESH_CONTROLLED:
            raise PermissionError('Recovery requires the existing strict identity proof')
        execution_context_guard.require_valid(status)
        receipt = execution_context_guard.to_dict()
        if (receipt['target_case_sha256'] != case_sha256(case_file)
                or receipt['target_case_path'] != str(Path(case_file).resolve())
                or receipt['mcp_endpoint'] != endpoint
                or model.case_fingerprint != receipt['target_case_sha256']
                or frozen.case_fingerprint != model.case_fingerprint):
            raise PermissionError('Fresh execution context differs from approved Case/Profile')
        return receipt
    proof = status.get("controlled_load_attestation")
    if not AttestationValidator.valid(proof, status, target_case_path=case_file,
            target_case_sha256=case_sha256(case_file), mcp_endpoint=endpoint):
        raise PermissionError("ControlledLoadAttestation is stale or invalid")
    expected = frozen.payload().get("provenance", {}).get("case_controlled_attestation_digest")
    if expected is not None and proof["attestation_digest"] != expected:
        raise PermissionError("ControlledLoadAttestation differs from frozen provenance")
    if model.case_fingerprint != proof["target_case_sha256"] or frozen.case_fingerprint != model.case_fingerprint:
        raise PermissionError("Case identity differs from frozen Prior/Profile")
    return dict(proof)


def _check_versions(frozen, model, registry):
    from .validation import PriorValidator
    if frozen.approval_status != "APPROVED" or not frozen.approval_id.strip():
        raise PermissionError("Planning prior is not approved")
    prior, preset, stored, routes, snapshot = _contracts(frozen)
    if model.profile_version != frozen.profile_version:
        raise PermissionError("ModelProfile version changed")
    if registry.version != frozen.capability_registry_version or registry_snapshot(registry, model) != snapshot:
        raise PermissionError("Capability Registry changed")
    if frozen.mapping_registry_version != MAPPING_REGISTRY_VERSION:
        raise PermissionError("Mapping Registry changed")
    checked = PriorValidator().validate(prior, preset, model, snapshot, routes,
                                      current_case_fingerprint=model.case_fingerprint)
    if not checked.valid or not stored.valid:
        raise PermissionError("PriorValidator rejected binding: " + "; ".join(checked.errors))
    return [{"variable": route.variable, "mapping_id": route.mapping_id,
             "mapping_spec": build_registered_mapping_spec(route.mapping_id, route.parameter_ids,
                                                           registry.parameters).model_dump(mode="json")}
            for route in routes if route.mapping_id]


def create_execution_binding(frozen, model, registry, approved_task, template, endpoint, case_file, *,
                             session_status, execution_approval_id, approved_by, solver_policy_binding, input_sources=None,
                             execution_context_guard=None):
    if not execution_approval_id.strip() or not approved_by.strip():
        raise PermissionError("Explicit execution approval identity is required")
    if frozen.approval_status != "APPROVED":
        raise PermissionError("Planning prior is not approved")
    frozen.payload()  # Verify original payload digest, never re-freeze it.
    proof = _live_identity(frozen, model, case_file, endpoint, session_status, execution_context_guard)
    mappings = _check_versions(frozen, model, registry)
    inputs = build_execution_inputs(frozen, approved_task, template, registry, endpoint, case_file,
                                    model=model, solver_policy_binding=solver_policy_binding)
    source, execution, left, right = semantic_pair(frozen, approved_task, inputs.v3_task, registry)
    fields = dict(
        binding_id="binding-" + uuid4().hex, binding_version=2, created_at=datetime.now(timezone.utc).isoformat(),
        frozen_prior_id=frozen.prior_version, frozen_prior_digest=frozen.payload_sha256,
        execution_approval_id=execution_approval_id, approved_by=approved_by,
        approval_status="APPROVED", execution_binding_status="READY",
        approved_execution_task=approved_task.model_dump(mode="json"), execution_inputs=inputs.model_dump(mode="json"),
        solver_policy_binding=solver_policy_binding.model_dump(mode="json"),
        solver_execution_policy_digest=solver_policy_binding.execution_solver_policy_digest,
        source_user_intent_id=source.intent_id, execution_user_intent_id=execution.intent_id,
        intent_canonicalization_version=INTENT_CANONICALIZATION_VERSION,
        source_intent_semantic_digest=digest(left), execution_intent_semantic_digest=digest(right),
        intent_semantic_digest=digest(left), case_identity_reference=proof,
        model_profile_version=model.profile_version, capability_registry_version=registry.version,
        mapping_registry_version=MAPPING_REGISTRY_VERSION, endpoint_reference=endpoint,
        mapping_references=mappings, input_sources=input_sources or {},
    )
    return ExecutionBinding(**fields, binding_digest=digest(fields))


def validate_execution_binding(binding, frozen, model, registry, endpoint, case_file, *, session_status, execution_context_guard=None):
    binding = ExecutionBinding.model_validate(binding.model_dump(mode="json"))
    fields = binding.model_dump(mode="json", exclude={"binding_digest"})
    if digest(fields) != binding.binding_digest:
        raise PermissionError("ExecutionBinding digest mismatch")
    if binding.approval_status != "APPROVED" or binding.execution_binding_status != "READY" or (
        not binding.execution_approval_id.strip() or not binding.approved_by.strip()
    ):
        raise PermissionError("ExecutionBinding is not approved/READY")
    frozen.payload()
    if binding.frozen_prior_id != frozen.prior_version or binding.frozen_prior_digest != frozen.payload_sha256:
        raise PermissionError("ExecutionBinding references a different Frozen Prior")
    proof = _live_identity(frozen, model, case_file, endpoint, session_status, execution_context_guard)
    if binding.case_identity_reference != proof:
        raise PermissionError("ExecutionBinding Case continuity changed")
    mappings = _check_versions(frozen, model, registry)
    if (binding.model_profile_version != model.profile_version or
        binding.capability_registry_version != registry.version or
        binding.mapping_registry_version != MAPPING_REGISTRY_VERSION or binding.endpoint_reference != endpoint or
        binding.mapping_references != mappings):
        raise PermissionError("ExecutionBinding version/endpoint/mapping mismatch")
    expected = build_execution_inputs(frozen, binding.approved_execution_task, binding.execution_inputs.template,
                                     registry, endpoint, case_file, model=model, solver_policy_binding=binding.solver_policy_binding)
    if binding.solver_execution_policy_digest != binding.solver_policy_binding.execution_solver_policy_digest:
        raise PermissionError("ExecutionBinding solver policy digest mismatch")
    if binding.execution_inputs != expected:
        raise PermissionError("ExecutionBinding execution inputs changed")
    source, execution, left, right = semantic_pair(frozen, binding.approved_execution_task,
                                                  binding.execution_inputs.v3_task, registry)
    if (binding.source_user_intent_id != source.intent_id or binding.execution_user_intent_id != execution.intent_id
            or binding.intent_semantic_digest != digest(left)
            or binding.source_intent_semantic_digest != digest(left)
            or binding.execution_intent_semantic_digest != digest(right)):
        raise PermissionError("USER_INTENT_SEMANTIC_MISMATCH")
    return {"valid": True, "binding_digest": binding.binding_digest,
            "source_semantic_digest": digest(left), "execution_semantic_digest": digest(right)}


def validate_execution_task(compiled, binding, frozen, model, registry, *, session_status, execution_context_guard=None):
    """Postcompile validation without Study, Runner, or solver creation."""
    result = validate_execution_binding(binding, frozen, model, registry,
        binding.endpoint_reference, compiled.case_file, session_status=session_status, execution_context_guard=execution_context_guard)
    approval = require_execution_approval(compiled.experiment, registry)
    prior, _, _, _, _ = _contracts(frozen)
    policy = binding.solver_policy_binding.approved_execution_solver_policy
    preset = execution_preset_from_policy(policy, model.profile_version)
    task = compiled.task
    if (task.prior != prior or task.solver_preset != preset or task.solver_policy_binding != binding.solver_policy_binding
            or task.solver_execution_policy != policy or task.frozen_prior_id != frozen.prior_version
            or task.frozen_prior_digest != frozen.payload_sha256 or task.execution_binding_id != binding.binding_id
            or task.execution_binding_digest != binding.binding_digest
            or task.intent_semantic_digest != binding.intent_semantic_digest
            or task.approval_id != binding.execution_approval_id or approval.approval_id != binding.execution_approval_id):
        raise PermissionError("Compiled task lost planning/binding provenance")
    semantic = compiled.experiment.semantic_spec
    expected = binding.execution_inputs.v3_task
    metric = registry.metrics[expected.objective.metric_key]
    if semantic.objective.report != metric.report_name or semantic.objective.direction != expected.objective.direction:
        raise PermissionError("Compiled objective differs from binding")
    expected_constraints = [(registry.metrics[c.metric_key].report_name, c.operator, c.value) for c in expected.constraints]
    if [(c.report, c.operator, c.value) for c in semantic.constraints] != expected_constraints:
        raise PermissionError("Compiled constraints differ from binding")
    if task.profile_version != model.profile_version or task.case_fingerprint != frozen.case_fingerprint:
        raise PermissionError("Compiled Case/Profile differs from binding")
    for parameter in semantic.parameters:
        proposal = next(p for p in prior.proposals if p.variable == parameter.name)
        application = prior.applications.get(parameter.name)
        bounds = application.optuna_search_range if application else proposal.feasible_range
        if (parameter.minimum, parameter.maximum, parameter.unit) != (bounds.lower, bounds.upper, bounds.unit):
            raise PermissionError("Compiled search bounds differ from frozen prior")
    if set(p.name for p in semantic.parameters) != set(p.variable for p in prior.proposals):
        raise PermissionError("Compiled variables differ from frozen prior")
    for spec in (semantic, compiled.experiment.native_spec):
        runtime_connection = binding.execution_inputs.template.get("connection", {})
        if (spec.connection.reuse_existing_session != runtime_connection.get("reuse_existing_session", False)
                or spec.connection.disconnect_on_exit != runtime_connection.get("disconnect_on_exit", True)):
            raise PermissionError("Compiled session ownership differs from approved binding")
        if spec.connection.endpoint != binding.endpoint_reference or spec.connection.baseline_sha256 != frozen.case_fingerprint:
            raise PermissionError("Compiled Case/endpoint differs from binding")
        if (spec.objective.report != metric.report_name or spec.objective.direction != expected.objective.direction or
            [(c.report, c.operator, c.value) for c in spec.constraints] != expected_constraints):
            raise PermissionError("Compiled objective/constraints differ from binding")
        if (spec.solver.iterations != preset.iteration_policy.hard_limit or
                spec.solver.residual_thresholds != preset.convergence_policy.residual_thresholds):
            raise PermissionError("Compiled solver differs from approved execution policy")
        if spec.solver.iteration_chunk_size != policy.iteration_chunk_size:
            raise PermissionError("Compiled sampling differs from approved execution policy")
        expected_guard = policy.solver_requirements.thermal_guard
        guard = expected_guard.model_dump(mode="json") if expected_guard else None
        if guard is not None:
            guard["data_file"] = str(Path(str(compiled.case_file)[:-7] + ".dat.h5"))
        requirements = policy.solver_requirements
        if (spec.solver.initialization != requirements.initialization or spec.solver.thermal_guard != guard
                or spec.optimization.enable_legacy_mass_balance != requirements.mass_balance_required
                or spec.optimization.mass_balance_relative_tolerance != requirements.mass_balance_relative_tolerance):
            raise PermissionError("Compiled execution safety guards differ from approved policy")
    resolved_task = compiled.experiment.resolved_task.task
    for name in ("objective", "constraints", "diagnostic_metric_keys", "fixed_conditions", "preserved_conditions", "solver_requirements", "termination"):
        if getattr(resolved_task, name) != getattr(expected, name):
            raise PermissionError(f"Compiled {name} differs from binding")
    actual_mappings = [m.model_dump(mode="json") for m in compiled.experiment.resolved_task.mappings]
    if actual_mappings != [r["mapping_spec"] for r in binding.mapping_references]:
        raise PermissionError("Compiled mapping differs from binding")
    result.update(task_digest=digest(task.model_dump(mode="json")), frozen_prior_digest=frozen.payload_sha256,
                  task_id=task.task_id, execution_approval_digest=approval.payload_sha256)
    return result
