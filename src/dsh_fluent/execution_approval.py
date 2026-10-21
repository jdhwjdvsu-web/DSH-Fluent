# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""One admission contract for approved V3 and frozen-prior experiments.

Compilation is not approval. Only a server-side approval handler may seal the
complete compiled experiment; the Runner entry point rechecks it before tools.
"""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .campaign import GATE_VERSION
from .profile_store import case_sha256

if TYPE_CHECKING:
    from .capability_registry import CapabilityRegistry
    from .experiment_orchestrator import ResolvedExperiment


def canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"))


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


class ExecutionApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    schema_version: Literal[1] = 1
    mode: Literal["V3_APPROVED", "FROZEN_PRIOR"]
    approval_id: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    payload_json: str = Field(min_length=1)
    payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class FixedBaselineExecutionBinding(BaseModel):
    """No-search binding, not an optimization prior or a convergence certificate."""
    model_config = ConfigDict(extra="forbid", frozen=True)
    binding_version: Literal[1] = 1
    binding_kind: Literal["NATIVE_FIXED_BASELINE"] = "NATIVE_FIXED_BASELINE"
    prior_applicability: Literal["NOT_APPLICABLE"] = "NOT_APPLICABLE"
    execution_binding_status: Literal["READY"] = "READY"
    binding_id: str
    execution_approval_id: str = Field(min_length=1)
    approved_by: str = Field(min_length=1)
    execution_payload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    case_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    binding_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


def is_fixed_baseline(experiment: ResolvedExperiment) -> bool:
    resolved = experiment.resolved_task
    return (not resolved.task.variables and not resolved.variables and not resolved.mappings
            and resolved.task.termination.max_trials == 1
            and resolved.task.solver_requirements.combustion_preset is not None)


def _baseline_binding(experiment, registry, approval_id, approved_by):
    if not is_fixed_baseline(experiment) or not experiment.resolved_task.executable:
        raise PermissionError("ExecutionBinding requires an executable native fixed baseline")
    payload_sha = digest(execution_payload(experiment, registry))
    fields = dict(binding_version=1, binding_kind="NATIVE_FIXED_BASELINE",
        prior_applicability="NOT_APPLICABLE", execution_binding_status="READY",
        binding_id="baseline-" + payload_sha[:32], execution_approval_id=approval_id,
        approved_by=approved_by, execution_payload_sha256=payload_sha,
        case_sha256=experiment.native_spec.connection.baseline_sha256)
    return FixedBaselineExecutionBinding(**fields, binding_digest=digest(fields))


def execution_payload(experiment: ResolvedExperiment, registry: CapabilityRegistry) -> dict:
    return {
        "resolved_task": experiment.resolved_task.model_dump(mode="json"),
        "semantic_spec": experiment.semantic_spec.to_dict(),
        "native_spec": experiment.native_spec.to_dict(),
        "capability_registry": registry.llm_context(),
        "gate_version": GATE_VERSION,
    }


def seal_execution(
    experiment: ResolvedExperiment, registry: CapabilityRegistry, *,
    approval_id: str, approved_by: str, mode: Literal["V3_APPROVED", "FROZEN_PRIOR"],
) -> ExecutionApproval:
    if not approval_id.strip() or not approved_by.strip():
        raise PermissionError("Explicit full-experiment approval identity is required")
    has_prior = bool((experiment.semantic_spec.execution_contract or {}).get("pre_simulation"))
    if (mode == "FROZEN_PRIOR") != has_prior:
        raise PermissionError("Execution mode does not match the compiled prior contract")
    if has_prior and experiment.semantic_spec.execution_contract["pre_simulation"].get("approval_id") != approval_id:
        raise PermissionError("Full-experiment approval differs from frozen-prior approval")
    payload = execution_payload(experiment, registry)
    if mode == "V3_APPROVED" and is_fixed_baseline(experiment):
        payload["execution_binding"] = _baseline_binding(
            experiment, registry, approval_id, approved_by).model_dump(mode="json")
    return ExecutionApproval(
        mode=mode, approval_id=approval_id, approved_by=approved_by,
        payload_json=canonical_json(payload), payload_sha256=digest(payload),
    )


def require_execution_approval(experiment: ResolvedExperiment, registry: CapabilityRegistry) -> ExecutionApproval:
    approval = experiment.execution_approval
    if approval is None:
        raise PermissionError("Full-experiment approval is required before execution")
    approval = ExecutionApproval.model_validate(approval)
    stored = json.loads(approval.payload_json)
    expected = execution_payload(experiment, registry)
    if approval.mode == "V3_APPROVED" and is_fixed_baseline(experiment):
        binding = FixedBaselineExecutionBinding.model_validate(stored.get("execution_binding") or {})
        if binding != _baseline_binding(experiment, registry, approval.approval_id, approval.approved_by):
            raise PermissionError("Fixed-baseline ExecutionBinding changed")
        expected["execution_binding"] = binding.model_dump(mode="json")
    if digest(stored) != approval.payload_sha256 or digest(expected) != approval.payload_sha256:
        raise PermissionError("Approved experiment changed; a new approval is required")
    has_prior = bool((experiment.semantic_spec.execution_contract or {}).get("pre_simulation"))
    if (approval.mode == "FROZEN_PRIOR") != has_prior:
        raise PermissionError("Execution mode does not match approved experiment")
    native = experiment.native_spec
    case_file = native.connection.connect_kwargs.get("case_file_name")
    if not case_file or not native.connection.baseline_sha256:
        raise PermissionError("Approved baseline Case identity is missing")
    if case_sha256(str(case_file)) != native.connection.baseline_sha256:
        raise PermissionError("Approved baseline Case changed")
    if native.solver.thermal_guard:
        from .thermal_guard import verify_thermal_data
        verify_thermal_data(native.solver.thermal_guard)
    return approval


def require_fixed_position_approval(spec, context=None, parameters=None):
    """Reuse the full approved experiment at direct Runner/Job entry points.

    The context is server-owned, not a caller-provided PASS flag. Fixed values
    cannot become an unapproved second point after a session has opened.
    """
    positions = [p for p in spec.parameters
                 if (p.native_control or {}).get('kind') == 'perforated_wall_position.v1']
    contract = spec.execution_contract or {}
    if not positions:
        return
    if context is None:
        raise PermissionError('Full-experiment approval is required for fixed position execution')
    experiment, registry = context
    require_execution_approval(experiment, registry)
    if spec.to_dict() != experiment.native_spec.to_dict():
        raise PermissionError('Fixed position Runner differs from approved native experiment')
    from .perforated_wall_position import FIELDS, validate_adapter
    fields = set()
    adapters = set()
    for p in positions:
        control = dict(p.native_control)
        fields.add(control.pop('field'))
        adapter = validate_adapter(control)
        adapters.add(adapter['adapter_sha256'])
        if (adapter['task_id'] != contract.get('position_task_id')
                or adapter['case_sha256'] != spec.connection.baseline_sha256):
            raise PermissionError('Fixed position Task/Case identity mismatch')
    if fields != set(FIELDS) or len(adapters) != 1:
        raise PermissionError('Fixed position requires all four linked components')
    if (is_fixed_baseline(experiment) and parameters is not None
            and dict(parameters) != dict(spec.design_points[0].values)):
        raise PermissionError('Fixed position values differ from execution approval')


def execution_context_from_approval(raw):
    """Transport the existing immutable approval into the Job worker.

    The frozen registry snapshot is only an approval input, never a live
    capability registry or a new registration. Runner checks the complete seal,
    native spec, Case and Adapter again before connecting.
    """
    if raw is None:
        return None
    approval = ExecutionApproval.model_validate(raw)
    payload = json.loads(approval.payload_json)
    if digest(payload) != approval.payload_sha256:
        raise PermissionError('Execution approval payload changed in transport')
    from .experiment_orchestrator import ResolvedExperiment
    from .mapping_schema import ResolvedTaskObject
    from .spec import ExperimentSpec
    class ApprovedRegistrySnapshot:
        def llm_context(self):
            return payload['capability_registry']
    experiment = ResolvedExperiment(
        ExperimentSpec.from_dict(payload['semantic_spec']),
        ExperimentSpec.from_dict(payload['native_spec']),
        ResolvedTaskObject.model_validate(payload['resolved_task']), approval)
    return experiment, ApprovedRegistrySnapshot()
