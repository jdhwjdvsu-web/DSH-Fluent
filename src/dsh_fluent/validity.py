"""Parameter, numeric, and conservation gates for Fluent optimization trials."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field
from typing import Any

from .spec import ExperimentSpec, SpecError


@dataclass(frozen=True)
class GateResult:
    passed: bool
    status: str = "PASS"
    checks: tuple[dict[str, Any], ...] = ()
    reasons: tuple[str, ...] = ()
    metrics: dict[str, float] = field(default_factory=dict)
    constraint_vector: tuple[float, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_parameter_values(
    spec: ExperimentSpec, values: Mapping[str, Any]
) -> tuple[dict[str, float] | None, GateResult]:
    """Validate the exact parameter allowlist and numeric bounds before MCP use."""

    by_name = {parameter.name: parameter for parameter in spec.parameters}
    missing = sorted(set(by_name) - set(values))
    extra = sorted(set(values) - set(by_name))
    if missing or extra:
        reason = f"parameter mismatch; missing={missing}, extra={extra}"
        return None, GateResult(False, status="PARAMETER", reasons=(reason,))
    normalized: dict[str, float] = {}
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    for name, parameter in by_name.items():
        try:
            normalized[name] = parameter.validate_value(
                values[name], f"parameters.{name}"
            )
            checks.append({"name": name, "passed": True, "value": normalized[name]})
        except SpecError as exc:
            checks.append({"name": name, "passed": False, "value": values.get(name)})
            reasons.append(str(exc))
    if not reasons:
        for combination in spec.parameter_constraints:
            actual = sum(
                coefficient * normalized[name]
                for name, coefficient in combination.coefficients.items()
            )
            passed = {
                "<": actual < combination.value,
                "<=": actual <= combination.value,
                ">": actual > combination.value,
                ">=": actual >= combination.value,
                "==": actual == combination.value,
            }[combination.operator]
            checks.append(
                {
                    "name": combination.name,
                    "passed": passed,
                    "actual": actual,
                    "operator": combination.operator,
                    "limit": combination.value,
                }
            )
            if not passed:
                reasons.append(
                    f"parameter constraint {combination.name} failed: "
                    f"{actual:g} {combination.operator} {combination.value:g}"
                )
    if reasons:
        return None, GateResult(
            False,
            status="PARAMETER",
            checks=tuple(checks),
            reasons=tuple(reasons),
        )
    return normalized, GateResult(True, checks=tuple(checks))


def _constraint_violation(check: Mapping[str, Any]) -> float:
    actual = float(check["actual"])
    limit = float(check["limit"])
    operator = check["operator"]
    if operator in {"<", "<="}:
        return max(0.0, actual - limit)
    if operator in {">", ">="}:
        return max(0.0, limit - actual)
    return abs(actual - limit)


def _conservation_error(
    reports: Mapping[str, Any],
    input_names: tuple[str, ...],
    output_names: tuple[str, ...],
    epsilon: float,
) -> float | None:
    try:
        inputs = sum(abs(float(reports[name]["value"])) for name in input_names)
        outputs = sum(abs(float(reports[name]["value"])) for name in output_names)
    except (KeyError, TypeError, ValueError):
        return None
    if not math.isfinite(inputs) or not math.isfinite(outputs):
        return None
    return abs(inputs - outputs) / max(inputs, outputs, epsilon)


def evaluate_result_gate(spec: ExperimentSpec, result: Mapping[str, Any]) -> GateResult:
    """Classify a Trial as PASS, CONSTRAINT, or DIVERGED.

    ``CONSTRAINT`` is reserved for a trustworthy objective with an engineering
    constraint violation.  Solver, numeric, convergence, mass, or component balance
    failures are ``DIVERGED`` and must not be disguised as successful Optuna Trials.
    """

    if spec.optimization is None:
        raise ValueError("an optimization block is required for Fluent result gates")
    checks: list[dict[str, Any]] = []
    reasons: list[str] = []
    metrics: dict[str, float] = {}
    diverged = False
    if 'native_command_errors' in result:
        errors = result['native_command_errors']
        passed = isinstance(errors, list) and len(errors) == 0
        checks.append({'name': 'native_command_errors', 'passed': passed, 'details': errors})
        if not passed:
            reasons.append('Native Fluent command error evidence; call return is not solver success')
            diverged = True
    axis_controls = [p for p in spec.parameters if (p.native_control or {}).get('kind') == 'perforated_wall_axis_group.v1']
    if axis_controls:
        evidence = result.get('native_axis_evidence', [])
        passed = isinstance(evidence, list) and len(evidence) == len(axis_controls)
        if not isinstance(evidence, list):
            evidence = []
        for p in axis_controls:
            rows = [r for r in evidence if isinstance(r, dict) and r.get('group_index') == p.native_control['index']]
            expected = result.get('parameters', {}).get(p.name)
            passed = passed and len(rows) == 1 and rows[0].get('passed') is True and rows[0].get('native_model_valid') is True and rows[0].get('protected_state_unchanged') is True and rows[0].get('hole_count') == len(p.native_control['frames']) and rows[0].get('angle_deg') == expected
        checks.append({'name': 'native_axis_group_integrity', 'passed': bool(passed)})
        if not passed:
            reasons.append('Native axis group update/integrity evidence missing or inconsistent')
            diverged = True

    position_controls = [p for p in spec.parameters if (p.native_control or {}).get('kind') == 'perforated_wall_position.v1']
    fixed_position_controls = (spec.execution_contract or {}).get('fixed_position_controls', [])
    if position_controls or fixed_position_controls:
        evidence = result.get('native_position_evidence', [])
        expected = {}
        for p in position_controls:
            expected.setdefault(p.native_control['adapter_sha256'], {})[p.native_control['field']] = result.get('parameters', {}).get(p.name)
        for fixed in fixed_position_controls:
            control = fixed['native_control']
            expected.setdefault(control['adapter_sha256'], {})[control['field']] = fixed['value']
        passed = isinstance(evidence, list) and len(evidence) == len(expected)
        for identity, values in expected.items():
            rows = [r for r in evidence if isinstance(r, dict) and r.get('adapter_sha256') == identity] if isinstance(evidence, list) else []
            passed = passed and len(rows) == 1
            if len(rows) == 1:
                row = rows[0]
                controls=[p.native_control for p in position_controls if p.native_control['adapter_sha256']==identity]
                basic=bool(controls) and all(c.get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1' for c in controls)
                if basic:
                    from .perforated_wall_position import transform,position_readback_matches,protected_model
                    descriptor={k:v for k,v in controls[0].items() if k!='field'}
                    try:
                        expected_holes=transform(descriptor,values)
                        native=row['native_readback']['model_setup']['injection'][descriptor['index']]['holes_setup']['injection_hole']
                        full_readback=position_readback_matches(native,expected_holes) and protected_model(row['native_readback'],descriptor)
                        full_readback=full_readback and row.get('source_binding')==descriptor['native_evidence_binding'] and row.get('session_id')==descriptor['native_evidence_binding']['session_id']
                    except (KeyError,ValueError,TypeError,IndexError):full_readback=False
                    tags=row.get('tagged_face_summary',{})
                    valid_tags=set(tags)=={'wall-liner','wall-liner-cold'} and all(
                        type(v.get('faces')) is int and type(v.get('marked_faces')) is int and 0<v['marked_faces']<=v['faces']
                        for v in tags.values())
                    arrays=row.get('tagged_face_values',{})
                    if valid_tags:
                        for wall,sign in [('wall-liner',1),('wall-liner-cold',-1)]:
                            arr=arrays.get(wall,[]);t=tags[wall]
                            valid_tags=valid_tags and len(arr)==t['faces'] and arr.count(sign)==t['marked_faces'] and all(type(x) in (int,float) and math.isfinite(x) and x in (0,sign) for x in arr)
                    passed=passed and full_readback
                    unit=row.get('temperature_unit',{})
                    passed=passed and unit.get('unit_name')=='K' and unit.get('scale_factor')==1 and unit.get('offset')==0
                    passed=passed and row.get('policy')=='FLUENT_NATIVE_BASIC.v1' and row.get('native_basic_validation')=='PASS' and row.get('point_pair_readback_verified') is True and row.get('native_model_valid') is True and row.get('protected_state_unchanged') is True and valid_tags and row.get('parameter_vector')==values and row.get('case_sha256')==spec.connection.baseline_sha256 and row.get('task_id')==(spec.execution_contract or {}).get('position_task_id') and row.get('enhanced_geometry_analysis') in {'PASS','WARNING','UNKNOWN'} and row.get('per_hole_mapping_verification')=='NOT_VERIFIED'
                    checks.append({'name':'native_position_basic_policy','passed':bool(passed),
                        'policy':'FLUENT_NATIVE_BASIC.v1','enhanced_geometry_analysis':row.get('enhanced_geometry_analysis'),
                        'per_hole_mapping_verification':'NOT_VERIFIED'})
                else:
                    passed = passed and row.get('passed') is True and row.get('native_model_valid') is True and row.get('protected_state_unchanged') is True and row.get('geometry_mapping', {}).get('passed') is True and row.get('parameter_vector') == values and row.get('case_sha256') == spec.connection.baseline_sha256 and row.get('task_id') == (spec.execution_contract or {}).get('position_task_id')
        checks.append({'name': 'native_position_array_integrity', 'passed': bool(passed)})
        if not passed:
            reasons.append('Native position import/readback/geometry or execution identity evidence invalid')
            diverged = True

    status_ok = result.get("status") == "completed"
    checks.append({"name": "solver_status", "passed": status_ok})
    if not status_ok:
        reasons.append(f"solver status is {result.get('status')!r}")
        diverged = True

    numeric_values: dict[str, float] = {}
    numeric_keys = ["objective_value"]
    if spec.optimization.enable_legacy_mass_balance:
        numeric_keys.extend(["mass_flow_in", "mass_flow_out"])
    for key in numeric_keys:
        try:
            value = float(result[key])
            passed = math.isfinite(value)
        except (KeyError, TypeError, ValueError):
            value = float("nan")
            passed = False
        checks.append({"name": f"finite_{key}", "passed": passed, "value": value})
        if passed:
            numeric_values[key] = value
        else:
            reasons.append(f"{key} is missing or non-finite")
            diverged = True

    if {"mass_flow_in", "mass_flow_out"} <= set(numeric_values):
        inlet = abs(numeric_values["mass_flow_in"])
        outlet = abs(numeric_values["mass_flow_out"])
        denominator = max(inlet, outlet, spec.optimization.mass_balance_epsilon)
        native_net_name = spec.optimization.native_mass_balance_report
        balance_details = {}
        if native_net_name is not None:
            native_net = result.get('reports', {}).get(native_net_name, {})
            value = native_net.get('value')
            finite_net = (native_net.get('unit') == 'kg/s' and not isinstance(value, bool)
                          and isinstance(value, (int, float)) and math.isfinite(value))
            relative_error = abs(value) / denominator if finite_net else float('inf')
            balance_details = {'method': 'complete_native_external_boundary_net',
                               'native_report': native_net_name, 'signed_net': value,
                               'reference_scale_kg_s': denominator,
                               'global_sources_accounted_once': True}
        else:
            relative_error = abs(inlet - outlet) / denominator
        tolerance = spec.optimization.mass_balance_relative_tolerance
        passed = relative_error <= tolerance
        metrics["mass_balance_relative_error"] = relative_error
        checks.append(
            {
                "name": "mass_balance",
                "passed": passed,
                "relative_error": relative_error,
                "tolerance": tolerance,
                **balance_details,
            }
        )
        if not passed:
            reasons.append(
                f"mass balance relative error {relative_error:.6g} exceeds {tolerance:.6g}"
            )
            diverged = True

    convergence = result.get("convergence")
    if isinstance(convergence, Mapping) and convergence.get("required"):
        convergence_passed = convergence.get("passed") is True
        checks.append({"name": "numerical_convergence", "passed": convergence_passed})
        if not convergence_passed:
            reasons.append("configured numerical convergence checks did not pass")
            diverged = True

    if spec.solver.combustion_preset:
        combustion = result.get("combustion_preset")
        combustion_passed = (
            isinstance(combustion, Mapping)
            and combustion.get("required") is True
            and combustion.get("passed") is True
        )
        checks.append({
            "name": "combustion_stage_contract",
            "passed": combustion_passed,
            "details": combustion,
        })
        if not combustion_passed:
            reasons.append("configured combustion stage contract is missing or failed")
            diverged = True

    monitor_history = result.get("monitor_history")
    if spec.solver.thermal_guard:
        thermal = result.get('thermal_guard')
        passed = isinstance(thermal, Mapping) and thermal.get('required') is True and thermal.get('passed') is True
        checks.append({'name': 'thermal_window', 'passed': passed, 'details': thermal})
        if not passed:
            reasons.append('thermal window convergence checks missing or failed')
            diverged = True
    if not isinstance(monitor_history, Mapping):
        monitor_history = {}
    for monitor in spec.optimization.numerical_monitors:
        raw_values = monitor_history.get(monitor.report)
        values = []
        if isinstance(raw_values, (list, tuple)):
            try:
                values = [float(value) for value in raw_values[-monitor.window :]]
            except (TypeError, ValueError):
                values = []
        finite = len(values) >= monitor.window and all(math.isfinite(v) for v in values)
        if finite:
            scale = max(abs(sum(values) / len(values)), 1e-12)
            relative_slope = abs(values[-1] - values[0]) / (len(values) - 1) / scale
            relative_span = (max(values) - min(values)) / scale
            passed = (
                relative_slope <= monitor.max_relative_slope
                and relative_span <= monitor.max_relative_span
            )
        else:
            relative_slope = None
            relative_span = None
            passed = False
        checks.append(
            {
                "name": f"monitor:{monitor.report}",
                "passed": passed,
                "samples": len(values),
                "relative_slope": relative_slope,
                "relative_span": relative_span,
                "max_relative_slope": monitor.max_relative_slope,
                "max_relative_span": monitor.max_relative_span,
            }
        )
        if not passed:
            reasons.append(
                f"numerical monitor {monitor.report} is missing or not stationary"
            )
            diverged = True

    reports = result.get("reports")
    if not isinstance(reports, Mapping):
        reports = {}
    for conservation in spec.optimization.conservation_checks:
        relative_error = _conservation_error(
            reports,
            conservation.input_reports,
            conservation.output_reports,
            conservation.epsilon,
        )
        passed = (
            relative_error is not None
            and relative_error <= conservation.relative_tolerance
        )
        metric_name = f"{conservation.name}_relative_error"
        if relative_error is not None:
            metrics[metric_name] = relative_error
        checks.append(
            {
                "name": conservation.name,
                "passed": passed,
                "relative_error": relative_error,
                "tolerance": conservation.relative_tolerance,
            }
        )
        if not passed:
            reasons.append(
                f"{conservation.name} conservation is missing or exceeds tolerance"
            )
            diverged = True

    constraint_checks = result.get("constraints")
    if not isinstance(constraint_checks, list):
        constraint_checks = []
    constraint_vector: list[float] = []
    for item in constraint_checks:
        if not isinstance(item, Mapping):
            continue
        violation = _constraint_violation(item)
        constraint_vector.append(violation)
        checks.append(
            {
                "name": f"constraint:{item.get('report')}",
                "passed": violation <= 0,
                "violation": violation,
            }
        )
        if violation > 0:
            reasons.append(f"engineering constraint failed: {item.get('report')}")

    constrained = any(value > 0 for value in constraint_vector)
    status = "DIVERGED" if diverged else "CONSTRAINT" if constrained else "PASS"

    return GateResult(
        status == "PASS",
        status=status,
        checks=tuple(checks),
        reasons=tuple(reasons),
        metrics=metrics,
        constraint_vector=tuple(constraint_vector),
    )
