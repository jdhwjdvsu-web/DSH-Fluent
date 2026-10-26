"""Scientific input identity checks shared by the compiler and Runner.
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



def is_fixed_baseline(experiment: ResolvedExperiment) -> bool:
    resolved = experiment.resolved_task
    return (not resolved.task.variables and not resolved.variables and not resolved.mappings
            and resolved.task.termination.max_trials == 1
            and resolved.task.solver_requirements.combustion_preset is not None)


def execution_payload(experiment: ResolvedExperiment, registry: CapabilityRegistry) -> dict:
    return {
        "resolved_task": experiment.resolved_task.model_dump(mode="json"),
        "semantic_spec": experiment.semantic_spec.to_dict(),
        "native_spec": experiment.native_spec.to_dict(),
        "capability_registry": registry.llm_context(),
        "gate_version": GATE_VERSION,
    }


def validate_experiment(experiment, registry):
    from .campaign import verify_baseline_file
    verify_baseline_file(experiment.native_spec)
    if not experiment.resolved_task.executable:
        raise ValueError('Executable resolved task required')
    validate_fixed_position(experiment.native_spec)
    if experiment.native_spec.solver.thermal_guard:
        from .thermal_guard import verify_thermal_data
        verify_thermal_data(experiment.native_spec.solver.thermal_guard)
    return execution_payload(experiment, registry)

def validate_fixed_position(spec, context=None, parameters=None):
    positions=[p for p in spec.parameters if (p.native_control or {}).get('kind')=='perforated_wall_position.v1']
    if not positions:return
    from .perforated_wall_position import FIELDS, validate_adapter
    fields=set();adapters=set();contract=spec.execution_contract or {}
    for p in positions:
        control=dict(p.native_control);fields.add(control.pop('field'))
        adapter=validate_adapter(control);adapters.add(adapter['adapter_sha256'])
        if adapter['task_id']!=contract.get('position_task_id') or adapter['case_sha256']!=spec.connection.baseline_sha256:
            raise ValueError('Fixed position Task/Case identity mismatch')
    if fields!=set(FIELDS) or len(adapters)!=1:raise ValueError('Fixed position requires all four linked components')
    if parameters is not None:
        by_key={p.key:p for p in spec.parameters}
        for key,value in parameters.items():
            if key not in by_key:raise ValueError('Unknown native parameter')
            by_key[key].validate_display_value(value,key)
