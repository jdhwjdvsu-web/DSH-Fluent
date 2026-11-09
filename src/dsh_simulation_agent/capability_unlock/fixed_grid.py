"""Reviewed continuation policy for the paired 100W fixed design."""

import math

KEY = '__fixed_grid__'
CASE = 'dd85338d13aeb069645a44550ff5a03eb1ced72e00f17a2567b7944052ee15b8'
DATA = '9406eb6db44f427357952656ffb64a2d72203a86ad8cb6ed2ddafa0aae26794b'
ANGLES = ((0, 0), (-45, -45), (-45, 45), (45, -45), (45, 45))
CHANGE = {'thermal_guard.pseudo_courant': {'initial': 1.0, 'target': 0.5}}
POLICY = {'kind': '100w_fixed_grid.v1', 'solver_changes': CHANGE,
          'candidate_continuation': 'TEMPERATURE_STABILITY_ONLY',
          'input_native_iteration': 2500,
          'reserve_seconds_per_remaining_job': 2250}


def request(plan):
    bindings = plan['bindings']
    if KEY not in bindings:
        return None
    variables = {b.get('object_name'): key for key, b in bindings.items() if key != KEY}
    names = ('ambient_inlet_plus', 'ambient_inlet_minus')
    proposal = plan['proposal']
    if (bindings[KEY] != POLICY or len(bindings) != 3 or set(variables) != set(names)
            or any(b.get('kind') != 'inlet_direction_angle_xy' for key, b in bindings.items() if key != KEY)
            or plan.get('mode') != 'fixed_points' or plan.get('verify_best') is not True
            or plan.get('seconds') != 14400 or proposal['termination']['max_trials'] != 5
            or proposal['termination']['max_wall_time_seconds'] != plan['seconds']):
        raise ValueError('EXACT_100W_FIXED_GRID_CONTRACT_REQUIRED')
    expected = [dict(zip((variables[n] for n in names), angles)) for angles in ANGLES]
    if plan.get('points') != expected:
        raise ValueError('APPROVED_FIXED_GRID_POINTS_REQUIRED')
    return POLICY


def require_identity(case_sha, data_sha):
    if (case_sha, data_sha) != (CASE, DATA):
        raise ValueError('FIXED_GRID_INPUT_IDENTITY_MISMATCH')


def evidence_complete(result):
    context = result.get('execution_context') or {}
    capture = result.get('diagnostic_capture') or {}
    numerical = result.get('diagnostic_numerical_readback') or {}
    return (result.get('baseline_reloaded') is True and context.get('state') == 'VALID'
            and context.get('case_sha256') == CASE and context.get('data_sha256') == DATA
            and numerical.get('initial_courant') == 1.0 and numerical.get('pseudo_courant') == 0.5
            and numerical.get('initialization_operation') == 'none'
            and capture.get('status') == 'COMPLETE'
            and (capture.get('provenance') or {}).get('native_start') == POLICY['input_native_iteration'])


def temperature_only_failure(result, gate, spec):
    guard = spec.solver.thermal_guard
    window = result.get('thermal_guard') or {}
    spans = window.get('temperature_spans_K') or {}
    checks = [check['name'] for check in gate.checks if not check['passed']]
    mass = window.get('mass_error_max')
    heat = window.get('heat_error_max')
    return (not gate.passed and checks == ['thermal_window']
            and result.get('stop_reason') == 'NOT_CONVERGED_AT_MAX_ITERATIONS'
            and result.get('iterations_actual') == spec.solver.iteration_extension_policy['maximum_iterations']
            and window.get('samples') == guard['window']
            and window.get('residual_window_pass') is True and window.get('residual_window_finite') is True
            and type(mass) in (int, float) and 0 <= mass <= guard['mass_relative_tolerance']
            and type(heat) in (int, float) and 0 <= heat <= guard['heat_relative_tolerance']
            and set(spans) == set(guard['temperature_reports'])
            and all(type(v) in (int, float) and math.isfinite(v) and v >= 0 for v in spans.values())
            and max(spans.values()) > guard['temperature_span_K']
            and evidence_complete(result))
