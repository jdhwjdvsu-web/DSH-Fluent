"""Generate fixed-shape PyFluent code from a validated experiment spec."""

from __future__ import annotations

import ast
import re
from typing import Any

from .spec import DesignPointSpec, ExperimentSpec, ParameterSpec
from .pressure_direction import update_lines

RESULT_MARKER = "VEGAPUNK_FLUENT_RESULT="
SETUP_MARKER = "VEGAPUNK_FLUENT_SETUP=ok"


def _settings_expression(parameter: ParameterSpec) -> str:
    return (
        f"solver.settings.{parameter.collection_path}[{parameter.object_name!r}]"
        f".{parameter.property_path}"
    )


def _report_setup_lines(spec: ExperimentSpec) -> list[str]:
    lines = ["__vp_report_defs = solver.settings.solution.report_definitions"]
    references = [r.pressure_reference for r in spec.reports if r.kind == 'derived_scalar']
    for reference in references:
        lines.extend([
            '__vp_pressure_reference = float(solver.settings.setup.general.operating_conditions.operating_pressure.get_state())',
            f"if __vp_pressure_reference != {reference['operating_pressure_pa']!r}:",
            "    raise ValueError('Approved pressure reference does not match native readback')",
        ])
    for report in spec.reports:
        if report.kind in {"existing", "derived_ratio", "derived_scalar"}:
            continue
        lines.append(f"__vp_collection = __vp_report_defs.{report.kind}")
        lines.append(f"__vp_collection[{report.name!r}] = {{}}")
        lines.append(f"__vp_report = __vp_collection[{report.name!r}]")
        if report.kind in {"surface", "volume"}:
            lines.append(f"__vp_report.report_type = {report.report_type!r}")
            lines.append(f"__vp_report.field = {report.field_name!r}")
            location_field = (
                "surface_names" if report.kind == "surface" else "cell_zones"
            )
            lines.append(
                f"__vp_report.{location_field} = {list(report.locations)!r}"
            )
        else:
            if report.report_type is not None:
                lines.append(f"__vp_report.report_type = {report.report_type!r}")
            lines.append(f"__vp_report.boundaries = {list(report.locations)!r}")
    return lines


def build_report_setup_code(spec: ExperimentSpec) -> str:
    """Create report definitions using only validated, declarative fields."""

    lines = _report_setup_lines(spec)
    lines.append(f"print({SETUP_MARKER!r})")
    return "\n".join(lines) + "\n"


def build_design_point_code(spec: ExperimentSpec, point: DesignPointSpec, *, diagnostic_setup_prepared=False) -> str:
    """Create one deterministic parameter-update and solve transaction."""

    parameter_by_name = {parameter.name: parameter for parameter in spec.parameters}
    if any((p.native_control or {}).get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1' for p in spec.parameters):
        if (spec.execution_contract or {}).get('native_basic_fixed_points',{}).get(point.name)!=point.values:
            raise ValueError('NATIVE_BASIC_POINT_OUTSIDE_APPROVED_FIXED_PAIR')
    lines = [f"__vp_point_name = {point.name!r}", "__vp_applied = {}"]
    from .material_study import SELECTOR, TEMP_REPORTS, native_lines, validate_spec
    material = validate_spec(spec, point.values)
    if material:
        checkpoint = (spec.execution_contract or {}).get('material_followup', {}).get('checkpoint')
        lines.extend(native_lines(material, point.values, apply=not checkpoint))
        lines.append(f"__vp_applied[{SELECTOR!r}] = {point.values[SELECTOR]!r}")
    from .numerical_policy import solve_lines as numerical_policy_lines
    lines.extend(numerical_policy_lines(spec.solver.numerical_policy))
    direction_lines, direction_names = update_lines(
        spec.parameters, point.values, spec.reports
    )
    lines.extend(direction_lines)
    from .native_axis_group import update_lines as axis_update_lines
    axis_lines, axis_names = axis_update_lines(spec.parameters, point.values)
    lines.extend(axis_lines)
    from .perforated_wall_position import update_lines as position_update_lines
    position_controls = [p for p in spec.parameters if (p.native_control or {}).get('kind') == 'perforated_wall_position.v1']
    position_dir = position_controls[0].native_control['artifact_directory'] if position_controls else ''
    position_lines, position_names = position_update_lines(spec.parameters, point.values,
        task_id=(spec.execution_contract or {}).get('position_task_id'),
        case_sha256=spec.connection.baseline_sha256, output_dir=position_dir)
    lines.extend(position_lines)
    for name, value in point.values.items():
        if (name in direction_names or name in axis_names or name in position_names
                or (material and name == SELECTOR)):
            continue
        target = _settings_expression(parameter_by_name[name])
        lines.append(f"{target} = {value!r}")
        lines.append(f"__vp_applied[{name!r}] = {value!r}")
    aerodynamic = any(
        report.kind == "derived_ratio"
        or (report.kind == "existing" and report.report_type in {"lift", "drag"})
        for report in spec.reports
    )
    velocity_parameters = [
        parameter for parameter in spec.parameters
        if parameter.collection_path == "setup.boundary_conditions.velocity_inlet"
        and parameter.property_path == "momentum.velocity_magnitude.value"
    ]
    if aerodynamic and len(velocity_parameters) > 1:
        raise ValueError("Aerodynamic reference-velocity coupling requires one velocity inlet")
    if aerodynamic and velocity_parameters:
        velocity_parameter = velocity_parameters[0]
        velocity_value = point.values[velocity_parameter.name]
        lines.extend([
            f"solver.settings.setup.reference_values.velocity = {velocity_value!r}",
            "__vp_reference_velocity = float(solver.settings.setup.reference_values.velocity.get_state())",
            f"if abs(__vp_reference_velocity - {velocity_value!r}) > 1e-9:",
            "    raise ValueError('Aerodynamic reference velocity readback mismatch')",
        ])
    if spec.solver.initialization == "hybrid":
        lines.append("solver.settings.solution.initialization.hybrid_initialize()")
    elif spec.solver.initialization == "standard":
        lines.append("solver.settings.solution.initialization.standard_initialize()")
    basic_position=any((p.native_control or {}).get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1' for p in spec.parameters)
    if basic_position:
        from .perforated_wall_position import basic_pre_solve_lines
        lines.extend(_report_setup_lines(spec))
        lines.extend(basic_pre_solve_lines())
    diagnostic=(spec.execution_contract or {}).get('diagnostic_request')
    if diagnostic:
        from .diagnostic_capture import numerical_readback_lines
        lines.extend(numerical_readback_lines(spec,initial=diagnostic_setup_prepared))
    monitored_reports = []
    if spec.optimization is not None:
        monitored_reports = sorted(
            {monitor.report for monitor in spec.optimization.numerical_monitors}
        )
    if material:
        monitored_reports = sorted(set(monitored_reports) | set(TEMP_REPORTS))
    if spec.solver.thermal_guard:
        from .thermal_guard import solve_lines
        lines.extend(solve_lines(spec.solver.thermal_guard, spec.solver.iterations,
                                additional_reports=report_compute_names(spec, set(monitored_reports)),
                                record_full=(spec.execution_contract or {}).get('temperature_history_scope')=='full'))
    elif spec.solver.combustion_preset:
        from .combustion_preset import solve_lines as combustion_solve_lines
        lines.extend(combustion_solve_lines(
            spec.solver.combustion_preset,
            report_compute_names(spec),
        ))
    elif monitored_reports:
        monitor_count = max(
            monitor.window for monitor in spec.optimization.numerical_monitors
        )
        base, remainder = divmod(spec.solver.iterations, monitor_count)
        chunks = [base + (1 if index < remainder else 0) for index in range(monitor_count)]
        lines.append("__vp_monitor_history_raw = []")
        lines.append(f"for __vp_chunk_size in {chunks!r}:")
        lines.append(
            "    solver.settings.solution.run_calculation.iterate"
            "(iter_count=__vp_chunk_size)"
        )
        lines.append(
            "    __vp_monitor_history_raw.append("
            "solver.settings.solution.report_definitions.compute"
            f"(report_defs={report_compute_names(spec, set(monitored_reports))!r}))"
        )
    elif spec.solver.iteration_chunk_size is not None:
        chunk = spec.solver.iteration_chunk_size
        full, remainder = divmod(spec.solver.iterations, chunk)
        chunks = [chunk] * full + ([remainder] if remainder else [])
        lines.append(f"for __vp_chunk_size in {chunks!r}:")
        lines.append(
            "    solver.settings.solution.run_calculation.iterate"
            "(iter_count=__vp_chunk_size)"
        )
    else:
        lines.append(
            "solver.settings.solution.run_calculation.iterate"
            f"(iter_count={spec.solver.iterations})"
        )
    if basic_position:
        lines.extend(basic_pre_solve_lines())  # Recheck native state after solving; never another iterate.
    report_names = report_compute_names(spec)
    lines.append(
        "__vp_computed = solver.settings.solution.report_definitions.compute"
        f"(report_defs={report_names!r})"
    )
    monitor_expression = ("__vp_thermal_history_raw" if spec.solver.thermal_guard else "__vp_monitor_history_raw") if (monitored_reports or spec.solver.combustion_preset) else "[]"
    thermal_expression = "__vp_thermal_history_raw" if spec.solver.thermal_guard else "[]"
    lines.append(
        "__vp_payload = {"
        "'name': __vp_point_name, 'parameters': __vp_applied, "
        "'iterations_requested': "
        f"{spec.solver.iterations}, 'computed_reports': __vp_computed, "
        f"'monitor_history_raw': {monitor_expression}, 'thermal_history_raw': {thermal_expression}"
        "}"
    )
    if spec.solver.combustion_preset:
        lines.append("__vp_payload['combustion_stage_history'] = __vp_combustion_stage_history")
    if spec.solver.thermal_guard and (spec.execution_contract or {}).get('temperature_history_scope')=='full':
        lines.append("__vp_payload['temperature_history_raw'] = __vp_full_thermal_history_raw")
        lines.append("__vp_payload['temperature_iteration_offsets'] = __vp_temperature_iteration_offsets")
    if spec.solver.numerical_policy:
        lines.append("__vp_payload['numerical_policy_evidence'] = __vp_numeric_evidence")
    if material:
        lines.extend(native_lines(material, point.values, apply=False))
        lines.append("__vp_payload['material_study_readback'] = __vp_material_readback")
    if axis_names:
        lines.extend([
            "__vp_pw_enabled = solver.rp_vars('perforated/model-on?')",
            "__vp_pw_valid = solver.rp_vars('perforated/model-setup-valid?')",
            "for __vp_axis_item in __vp_native_axis_evidence:",
            "    __vp_index = __vp_axis_item['group_index']",
            "    __vp_axis_item['native_model_valid'] = __vp_pw_enabled is True and len(__vp_pw_valid) > __vp_index and __vp_pw_valid[__vp_index] is True",
        ])
        lines.append("__vp_payload['native_axis_evidence'] = __vp_native_axis_evidence")
    if position_names:
        lines.append("__vp_payload['native_position_evidence'] = __vp_native_position_evidence")
    if basic_position:
        artifacts=(spec.execution_contract or {}).get('native_basic_artifacts',{})
        target=artifacts.get(point.name)
        if not isinstance(target,str) or not target.endswith('.cas.h5'):
            raise ValueError('NATIVE_BASIC_APPROVED_UNIQUE_CASE_DATA_OUTPUT_REQUIRED')
        lines.extend([f'solver.settings.file.write_case_data(file_name={target!r})',
                      f'__vp_payload["saved_case_data"] = {target!r}'])
    from .execution_context import fresh_controlled
    if fresh_controlled(spec):
        lines.append("__vp_payload['execution_context_load_ack'] = __vp_execution_context_load_ack")
        if (spec.execution_contract or {}).get('material_followup'):
            lines.append("__vp_payload['material_pseudo_courant'] = "
                         "{'initial': __vp_material_initial_courant, 'applied': __vp_material_courant}")
    if (spec.execution_contract or {}).get('diagnostic_request'):lines.append("__vp_payload['diagnostic_numerical_readback'] = __vp_diagnostic_numerics")
    if diagnostic_setup_prepared:
        from .diagnostic_capture import snapshot_lines
        lines.extend(snapshot_lines(spec))
    lines.append(f"print({RESULT_MARKER!r} + repr(__vp_payload))")
    return "\n".join(lines) + "\n"


def build_evaluate_point_code(spec: ExperimentSpec, point: DesignPointSpec, *, capture_directory=None) -> str:
    """Build an isolated trial that reloads the immutable baseline case first."""

    case_file = spec.connection.connect_kwargs.get("case_file_name")
    if not isinstance(case_file, str) or not case_file.strip():
        raise ValueError(
            "connection.connect_kwargs.case_file_name is required for isolated trials"
        )
    transaction = build_design_point_code(spec, point,diagnostic_setup_prepared=True).splitlines()
    lines = [
        f"__vp_baseline_case = {case_file!r}",
        "solver.settings.file.read_case(file_name=__vp_baseline_case)",
    ]
    if not any((p.native_control or {}).get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1' for p in spec.parameters):
        lines.extend(_report_setup_lines(spec))
    if spec.solver.thermal_guard:
        from .thermal_guard import setup_lines
        from .diagnostic_capture import initial_readback_lines
        setup=setup_lines(spec.solver.thermal_guard)
        followup = (spec.execution_contract or {}).get('material_followup')
        if followup:
            # The frozen controls are read immediately after data load and before iteration.
            control = "solver.settings.solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number"
            initial = 1
            target = spec.solver.thermal_guard['pseudo_courant']
            setup[1:1] = [f"__vp_material_initial_courant = {control}.get_state()"] if followup.get('checkpoint') else [
                "__vp_material_initial_courant = None"]
            if followup.get('checkpoint'):
                setup[2:2] = [f"if __vp_material_initial_courant != {initial!r}:",
                    "    raise ValueError('MATERIAL_FOLLOWUP_NATIVE_INITIAL_NUMERICS_CHANGED')"]
            setup += [f"__vp_material_courant = {control}.get_state()",
                      f"if __vp_material_courant != {target!r}:",
                      "    raise ValueError('MATERIAL_FOLLOWUP_NATIVE_NUMERICS_CHANGED')"]
        # Read the loaded solver before ANY numerical setter. Do not reset to a
        # presumed value merely to manufacture the approved initial readback.
        lines.extend(setup[:1]+initial_readback_lines(spec)+setup[1:])
    from .execution_context import fresh_controlled
    if fresh_controlled(spec):
        # Reached only after synchronous read_case/read_data return successfully.
        # Exceptions prevent parameter application and solve in the same locked call.
        lines.append("__vp_execution_context_load_ack = " + repr({
            'mode':'FRESH_CONTROLLED', 'state':'VALID', 'case_load_acknowledged':True,
            'case_path':case_file, 'case_sha256':spec.connection.baseline_sha256,
            'data_load_acknowledged':bool(spec.solver.thermal_guard),
            'data_path':spec.solver.thermal_guard['data_file'] if spec.solver.thermal_guard else None,
            'data_sha256':spec.solver.thermal_guard['data_sha256'] if spec.solver.thermal_guard else None,
            'scope':'Sequential baseline reload and solve in one serialized Runner transaction'}))
    from .diagnostic_capture import setup_lines as capture_setup
    lines.extend(capture_setup(spec,capture_directory))
    lines.extend(transaction)
    return "\n".join(lines) + "\n"


def build_extension_code(spec: ExperimentSpec, point: DesignPointSpec, *, capture_directory=None) -> str:
    """Continue the same model; no reload, parameter mutation or initialization."""
    from .thermal_guard import solve_lines
    iterations = spec.solver.iteration_extension_policy['extension_iterations']
    monitors = {m.report for m in spec.optimization.numerical_monitors} if spec.optimization else set()
    from .material_study import TEMP_REPORTS, native_lines, validate_spec
    material = validate_spec(spec, point.values)
    if material:
        monitors.update(TEMP_REPORTS)
    lines = solve_lines(spec.solver.thermal_guard, iterations,
                        additional_reports=report_compute_names(spec, monitors))
    from .diagnostic_capture import setup_lines as capture_setup
    from .diagnostic_capture import numerical_readback_lines
    lines = numerical_readback_lines(spec)+capture_setup(spec,capture_directory,continuation=True)+lines
    if material:
        lines = native_lines(material, point.values, apply=False) + lines
    lines.append('__vp_computed = solver.settings.solution.report_definitions.compute'
                 + f'(report_defs={report_compute_names(spec)!r})')
    lines.append('__vp_payload = ' + repr({'name': point.name, 'parameters': point.values,
        'iterations_requested': iterations, 'monitor_history_raw': []}))
    lines.extend(["__vp_payload['computed_reports'] = __vp_computed",
                  "__vp_payload['monitor_history_raw'] = __vp_thermal_history_raw" if monitors else "__vp_payload['monitor_history_raw'] = []",
                  "__vp_payload['thermal_history_raw'] = __vp_thermal_history_raw"])
    if material:
        lines.extend(native_lines(material, point.values, apply=False))
        lines.append("__vp_payload['material_study_readback'] = __vp_material_readback")
    if (spec.execution_contract or {}).get('diagnostic_request'):lines.append("__vp_payload['diagnostic_numerical_readback'] = __vp_diagnostic_numerics")
    from .diagnostic_capture import snapshot_lines
    lines.extend(snapshot_lines(spec))
    lines.append(f"print({RESULT_MARKER!r} + repr(__vp_payload))")
    return '\n'.join(lines) + '\n'


def extract_result_payload(stdout: str) -> dict[str, Any]:
    """Extract the final literal payload printed by generated solver code."""

    marker_lines = [
        line[len(RESULT_MARKER) :]
        for line in stdout.splitlines()
        if line.startswith(RESULT_MARKER)
    ]
    if not marker_lines:
        raise ValueError("Fluent output did not contain a Vegapunk result marker")
    try:
        payload = ast.literal_eval(marker_lines[-1])
    except (SyntaxError, ValueError) as exc:
        raise ValueError("Fluent result marker was not a safe Python literal") from exc
    if not isinstance(payload, dict):
        raise TypeError("Fluent result payload must be an object")
    return payload


def normalize_computed_reports(
    raw: Any, expected_names: set[str]
) -> dict[str, dict[str, Any]]:
    """Normalize PyFluent's report compute response to numeric values and units."""

    merged: dict[str, Any] = {}
    items = raw if isinstance(raw, list) else [raw]
    for item in items:
        if isinstance(item, dict):
            merged.update(item)
    normalized: dict[str, dict[str, Any]] = {}
    for name in expected_names:
        if name not in merged:
            raise ValueError(f"Fluent did not return expected report: {name}")
        value = merged[name]
        unit = None
        if isinstance(value, (list, tuple)) and value:
            unit = value[1] if len(value) > 1 else None
            value = value[0]
        if isinstance(value, bool):
            raise TypeError(f"Fluent report {name} was not numeric")
        try:
            numeric = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"Fluent report {name} was not numeric") from exc
        normalized[name] = {"value": numeric, "unit": str(unit) if unit else None}
    return normalized


def report_compute_names(spec: ExperimentSpec, selected_names: set[str] | None = None) -> list[str]:
    """Return only names that Fluent itself can compute."""

    names: list[str] = []
    for report in spec.reports:
        if selected_names is not None and report.name not in selected_names:
            continue
        if report.kind == "derived_ratio":
            names.extend([report.numerator_report, report.denominator_report])
        elif report.kind == 'derived_scalar':
            names.extend([report.minuend_report, report.subtrahend_report])
        else:
            names.append(report.name)
    return list(dict.fromkeys(str(name) for name in names if name))


def normalize_spec_reports(raw: Any, spec: ExperimentSpec, selected_names: set[str] | None = None) -> dict[str, dict[str, Any]]:
    """Normalize Fluent reports and evaluate allowlisted derived ratios."""

    normalized = normalize_computed_reports(raw, set(report_compute_names(spec, selected_names)))
    for report in spec.reports:
        if selected_names is not None and report.name not in selected_names:
            continue
        if report.kind == 'flux' and report.flux_component == 'boundary':
            from .native_flux import boundary_flux_report
            normalized[report.name] = boundary_flux_report(raw, report.name)
        if (report.kind == 'flux' and spec.optimization
                and report.name == spec.optimization.native_mass_balance_report):
            from .native_flux import net_flux_report
            normalized[report.name] = net_flux_report(raw, report.name)
        if report.kind == 'flux' and report.report_type == 'flux-heattransfer' and report.unit == 'W':
            if normalized[report.name]['unit'] is None:
                normalized[report.name]['unit'] = 'W'
                normalized[report.name]['unit_source'] = 'native flux-heattransfer SI contract'
        if report.kind == 'derived_scalar':
            from .derived_scalar import from_report
            normalized[report.name] = from_report(report).evaluate(normalized)
            normalized[report.name]['locations'] = list(report.locations)
        if report.kind != "derived_ratio":
            continue
        numerator = float(normalized[report.numerator_report]["value"])
        denominator = float(normalized[report.denominator_report]["value"])
        if abs(denominator) <= report.epsilon:
            raise ValueError(
                f"Derived ratio {report.name} denominator is within epsilon {report.epsilon}"
            )
        normalized[report.name] = {
            "value": numerator / denominator,
            "unit": report.unit,
            "derived_from": [report.numerator_report, report.denominator_report],
        }
    return normalized


def parse_iteration_statistics(stdout: str, *, initial_segment_iterations: int | None = None) -> dict[str, Any]:
    """Count iterations, excluding repeated start-state rows in segmented solves.

    Thermal codegen knows the first iterate() segment length. Fluent's remaining
    counter distinguishes its initial state from its first completed iteration;
    subsequent monotonic index increments count work independently of the budget.
    Missing counters, gaps or resets are unknown, never clamped to requested work.
    """

    columns: list[str] | None = None
    rows: list[int] = []
    remaining: list[int | None] = []
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("iter") and "time/iter" in stripped:
            header = stripped.split()
            columns = header[1 : header.index("time/iter")]
            continue
        if not columns:
            continue
        match = _ITERATION_ROW.match(line)
        if not match:
            continue
        tokens = match.group(2).split()
        if len(tokens) < len(columns):
            continue
        try:
            [float(token) for token in tokens[: len(columns)]]
        except ValueError:
            continue
        rows.append(int(match.group(1)))
        tail = tokens[len(columns):]
        remaining.append(int(tail[1]) if len(tail) >= 2 and ":" in tail[0] and tail[1].isdigit() else None)
    count = len(rows)
    source = "solver_stdout_residual_rows"
    if initial_segment_iterations is not None:
        count, source = None, "unverified_iteration_sequence"
        if (rows and all(value is not None for value in remaining)
                and all(b - a in (0, 1) for a, b in zip(rows, rows[1:]))):
            if remaining[0] == initial_segment_iterations:
                count = rows[-1] - rows[0]
            elif remaining[0] == initial_segment_iterations - 1:
                count = rows[-1] - rows[0] + 1
            if count is not None:
                source = "solver_stdout_iteration_increments"
    return {
        "iterations_actual": count,
        "first_iteration_number": rows[0] if rows else None,
        "last_iteration_number": rows[-1] if rows else None,
        "iteration_count_source": source,
    }


_ITERATION_ROW = re.compile(r"^\s*(\d+)\s+(.*)$")


def parse_last_residuals(stdout: str) -> dict[str, Any] | None:
    """Parse the last Fluent residual row from a solver transcript."""

    columns: list[str] | None = None
    last: dict[str, Any] | None = None
    for line in stdout.splitlines():
        stripped = line.strip()
        if stripped.startswith("iter") and "time/iter" in stripped:
            header = stripped.split()
            time_index = header.index("time/iter")
            columns = header[1:time_index]
            continue
        if not columns:
            continue
        match = _ITERATION_ROW.match(line)
        if not match:
            continue
        tokens = match.group(2).split()
        if len(tokens) < len(columns):
            continue
        try:
            values = [float(token) for token in tokens[: len(columns)]]
        except ValueError:
            continue
        last = {
            "iteration": int(match.group(1)),
            "values": dict(zip(columns, values)),
        }
    return last
