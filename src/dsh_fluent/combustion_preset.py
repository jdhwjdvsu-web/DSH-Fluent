# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Typed staged-combustion presets for the native Fluent execution path."""

from __future__ import annotations

from typing import Any, Mapping


PRESET_ID = "fgm-staged-ignition-v1"
_PATCH_VARIABLES = {"progress-variable"}
_REFERENCE_FRAMES = {"Relative to Cell Zone", "Absolute"}


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{label} must be a positive integer")
    return value


def validate_combustion_preset(
    value: Any,
    *,
    initialization: str,
    iterations: int,
) -> dict[str, Any] | None:
    """Validate and canonicalize the only supported combustion stage contract."""

    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise ValueError("solver.combustion_preset must be an object")
    allowed = {
        "preset_id",
        "cold_iterations",
        "reacting_iterations",
        "sample_interval",
        "ignition_patch",
    }
    extra = sorted(set(value) - allowed)
    if extra:
        raise ValueError(f"unsupported combustion preset fields: {extra}")
    if value.get("preset_id") != PRESET_ID:
        raise ValueError(f"solver.combustion_preset.preset_id must be {PRESET_ID!r}")
    if initialization != "hybrid":
        raise ValueError("staged FGM combustion requires solver.initialization=hybrid")
    cold = _positive_int(value.get("cold_iterations"), "cold_iterations")
    reacting = _positive_int(value.get("reacting_iterations"), "reacting_iterations")
    if cold + reacting != iterations:
        raise ValueError("solver.iterations must equal cold_iterations + reacting_iterations")
    interval = _positive_int(value.get("sample_interval", 100), "sample_interval")
    if interval > reacting:
        raise ValueError("sample_interval cannot exceed reacting_iterations")

    patch = value.get("ignition_patch")
    if not isinstance(patch, Mapping):
        raise ValueError("ignition_patch must be an object")
    patch_allowed = {"domain", "cell_zone", "variable", "reference_frame", "value"}
    patch_extra = sorted(set(patch) - patch_allowed)
    if patch_extra:
        raise ValueError(f"unsupported ignition_patch fields: {patch_extra}")
    domain = patch.get("domain")
    cell_zone = patch.get("cell_zone")
    variable = patch.get("variable")
    reference = patch.get("reference_frame", "Relative to Cell Zone")
    patch_value = patch.get("value")
    if not isinstance(domain, str) or not domain.strip():
        raise ValueError("ignition_patch.domain must be a non-empty string")
    if not isinstance(cell_zone, str) or not cell_zone.strip():
        raise ValueError("ignition_patch.cell_zone must be a non-empty string")
    if variable not in _PATCH_VARIABLES:
        raise ValueError("ignition_patch.variable is not allowlisted")
    if reference not in _REFERENCE_FRAMES:
        raise ValueError("ignition_patch.reference_frame is unsupported")
    if isinstance(patch_value, bool) or not isinstance(patch_value, (int, float)):
        raise ValueError("ignition_patch.value must be numeric")
    patch_value = float(patch_value)
    if not 0.0 <= patch_value <= 1.0:
        raise ValueError("progress-variable ignition patch must be within [0, 1]")

    return {
        "preset_id": PRESET_ID,
        "cold_iterations": cold,
        "reacting_iterations": reacting,
        "sample_interval": interval,
        "ignition_patch": {
            "domain": domain.strip(),
            "cell_zone": cell_zone.strip(),
            "variable": variable,
            "reference_frame": reference,
            "value": patch_value,
        },
    }


def solve_lines(preset: Mapping[str, Any], report_names: list[str]) -> list[str]:
    """Generate fixed-shape PyFluent stage operations from a validated preset."""

    patch = preset["ignition_patch"]
    reacting = int(preset["reacting_iterations"])
    interval = int(preset["sample_interval"])
    full, remainder = divmod(reacting, interval)
    chunks = [interval] * full + ([remainder] if remainder else [])
    from .native_patch import patch_lines
    lines = [
        "__vp_combustion_stage_history = []",
        "__vp_monitor_history_raw = []",
        "__vp_patch_allowed = solver.fields.field_data.scalar_fields.allowed_values()",
        f"__vp_patch_aliases = {[patch['variable'], 'premixc']!r}",
        "__vp_patch_native = None",
        "for __vp_alias in __vp_patch_aliases:",
        "    if __vp_alias in __vp_patch_allowed:",
        "        __vp_patch_native = __vp_alias",
        "        break",
        "if __vp_patch_native is None:",
        "    raise ValueError('Progress-variable ignition patch unsupported by initialized solver: ' + str(__vp_patch_allowed))",
        *patch_lines(patch['domain'], patch['cell_zone'], '__vp_patch_native',
                     patch['reference_frame'], 0.0, evidence_name='__vp_cold_patch_evidence'),
        "__vp_combustion_stage_history.append({'stage': 'ignition_patch_preflight', 'native_variable': __vp_patch_native, 'cold_value': 0.0, 'readback': __vp_cold_patch_evidence})",
        f"solver.settings.solution.run_calculation.iterate(iter_count={int(preset['cold_iterations'])})",
        "__vp_stage_reports = solver.settings.solution.report_definitions.compute"
        f"(report_defs={report_names!r})",
        "__vp_combustion_stage_history.append({'stage': 'cold_completed', "
        f"'iterations_requested': {int(preset['cold_iterations'])}, 'reports': __vp_stage_reports}})",
        *patch_lines(patch['domain'], patch['cell_zone'], '__vp_patch_native',
                     patch['reference_frame'], patch['value'], evidence_name='__vp_ignition_evidence'),
        "__vp_combustion_stage_history.append({'stage': 'ignition_patch_applied', "
        f"'patch': {dict(patch)!r}, 'native_variable': __vp_patch_native, 'readback': __vp_ignition_evidence}})",
        f"for __vp_chunk_size in {chunks!r}:",
        "    solver.settings.solution.run_calculation.iterate(iter_count=__vp_chunk_size)",
        "    __vp_stage_reports = solver.settings.solution.report_definitions.compute"
        f"(report_defs={report_names!r})",
        "    __vp_monitor_history_raw.append(__vp_stage_reports)",
        "    __vp_combustion_stage_history.append({'stage': 'reacting_sample', "
        "'iterations_requested': __vp_chunk_size, 'reports': __vp_stage_reports})",
        "__vp_combustion_stage_history.append({'stage': 'reacting_completed', "
        f"'iterations_requested': {reacting}}})",
    ]
    return lines


def evaluate_stage_evidence(preset: Mapping[str, Any], history: Any) -> dict[str, Any]:
    """Require the native execution payload to prove the ordered stage sequence."""

    rows = history if isinstance(history, list) else []
    stages = [row.get("stage") for row in rows if isinstance(row, Mapping)]
    expected_edges = ["cold_completed", "ignition_patch_applied", "reacting_completed"]
    ordered = all(stage in stages for stage in expected_edges)
    if ordered:
        ordered = [stages.index(stage) for stage in expected_edges] == sorted(
            stages.index(stage) for stage in expected_edges
        )
    reacting_samples = sum(stage == "reacting_sample" for stage in stages)
    expected_samples = (
        int(preset["reacting_iterations"]) + int(preset["sample_interval"]) - 1
    ) // int(preset["sample_interval"])
    patch_rows = [
        row for row in rows
        if isinstance(row, Mapping) and row.get("stage") == "ignition_patch_applied"
    ]
    patch_matches = len(patch_rows) == 1 and patch_rows[0].get("patch") == dict(
        preset["ignition_patch"]
    )
    readback_verified = True
    for stage, target in [('ignition_patch_preflight', 0.0),
                          ('ignition_patch_applied', preset['ignition_patch']['value'])]:
        matches = [row for row in rows if isinstance(row, Mapping) and row.get('stage') == stage]
        if len(matches) != 1:
            readback_verified = False
            continue
        evidence = matches[0].get('readback', {})
        readback_verified = readback_verified and isinstance(evidence, Mapping)
        if not isinstance(evidence, Mapping):
            continue
        readback_verified = readback_verified and evidence.get('verified') is True
        for key in ('min', 'max', 'target_value'):
            value = evidence.get(key)
            readback_verified = readback_verified and not isinstance(value, bool) and isinstance(value, (int, float)) and abs(value - target) <= 1e-8
        readback_verified = readback_verified and evidence.get('cell_zone') == preset['ignition_patch']['cell_zone'] and evidence.get('domain') == preset['ignition_patch']['domain']
    passed = ordered and reacting_samples == expected_samples and patch_matches and readback_verified
    return {
        "required": True,
        "passed": passed,
        "preset_id": preset["preset_id"],
        "ordered_stage_sequence": ordered,
        "reacting_samples": reacting_samples,
        "expected_reacting_samples": expected_samples,
        "patch_matches_contract": patch_matches,
        "native_patch_readback_verified": bool(readback_verified),
        "stages": stages,
    }
