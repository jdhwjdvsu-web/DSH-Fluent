"""Reviewed continuation policy for the paired 100W fixed design."""

import math
import re

KEY = '__fixed_grid__'
CASE = 'dd85338d13aeb069645a44550ff5a03eb1ced72e00f17a2567b7944052ee15b8'
DATA = '9406eb6db44f427357952656ffb64a2d72203a86ad8cb6ed2ddafa0aae26794b'
ANGLES = ((0, 0), (-45, -45), (-45, 45), (45, -45), (45, 45))
CHANGE = {'thermal_guard.pseudo_courant': {'initial': 1.0, 'target': 0.5}}
POLICY = {'kind': '100w_fixed_grid.v1', 'solver_changes': CHANGE,
          'candidate_continuation': 'TEMPERATURE_STABILITY_ONLY',
          'input_native_iteration': 2500,
          'reserve_seconds_per_remaining_job': 2250}
REFINEMENT_ANGLES = ANGLES + ((-45,0),(0,-45),(0,45),(45,0),
                              (0,22.5),(22.5,0),(22.5,22.5),(22.5,45),(45,22.5))
REFINEMENT_SECONDS = 21600
CONTINUATION_SECONDS = 20000
REFINEMENT_POLICY = {**POLICY,'kind':'100w_fixed_grid_refinement.v1',
    'wall_budget_seconds':REFINEMENT_SECONDS,
    'reserve_seconds_per_remaining_job':2000,
    'reuse_execution_id':'execution-0818e6cbdbdf487ea4ff88b2649adb88',
    'reuse_execution_sha256':'c517c7d39d00708aaeb90af38d5f5c4ffbdbe9455ed198aaf687ae01e984e613'}
LOCAL_ANGLES = ((0,0),(0,0),(22.5,45),
                (2.8125,45),(5.625,45),(11.25,45),(16.875,45),(28.125,45),(33.75,45),
                (11.25,39.375),(22.5,39.375),(33.75,39.375),
                (11.25,33.75),(22.5,33.75),(33.75,33.75))
LOCAL_POLICY = {**POLICY,'kind':'100w_local_refinement.v1',
    'wall_budget_seconds':REFINEMENT_SECONDS,'reserve_seconds_per_remaining_job':1350,
    'reuse_execution_id':'execution-98932d969519431cb7117276aa642e45',
    'reuse_execution_sha256':'97000ac3c446b06ac2af3932d3e149314a999740bb983c0e5ae98065af83bf00',
    'baseline_reference_job_id':'job-9de6a009b7dd7aab71b1',
    'baseline_reference_result_sha256':'069d5841702efe535e1e3126bfe8bcbd4d36fb0f501d8cc169411bed9c5ea53e'}
EXTENSION_ANGLES = ((0,0),(0,0),(33.75,39.375)) + tuple(
    (plus,minus) for plus in (39.375,45) for minus in (33.75,36.5625,39.375,42.1875,45))
EXTENSION_POLICY = {**LOCAL_POLICY,'kind':'100w_local_extension.v1',
    'reserve_seconds_per_remaining_job':1850,
    'reuse_execution_id':'execution-4425608f8d2646bf9539db9e6a739fa7',
    'reuse_execution_sha256':'b19456403b35819d285620e57f2e09559e249e1a25f1479dcb863c3445f58e21'}
BASELINES = {'baseline','baseline-repeat'}
SWEEP_KIND = '100w_global_5deg_batch.v1'
SWEEP_MAX_POINTS = 19
SWEEP_POINT_SECONDS = 2700
SWEEP_MAX_SECONDS = SWEEP_MAX_POINTS * SWEEP_POINT_SECONDS


def is_sweep(grid):
    return bool(grid and grid.get('kind') == SWEEP_KIND)


def sweep_policy(count):
    return {'kind': SWEEP_KIND, 'solver_changes': CHANGE,
            'wall_budget_seconds': count * SWEEP_POINT_SECONDS}


def sweep_request(plan, policy, variables):
    names = ('ambient_inlet_plus', 'ambient_inlet_minus')
    bindings = plan['bindings']
    points = plan.get('points') or []
    count = len(points)
    if (len(bindings) != 3 or set(variables) != set(names)
            or any(b.get('kind') != 'inlet_direction_angle_xy' for key,b in bindings.items() if key != KEY)
            or not 1 <= count <= SWEEP_MAX_POINTS or policy != sweep_policy(count)
            or plan['mode'] != 'fixed_points' or plan['verify_best'] is not False
            or plan['seconds'] != SWEEP_POINT_SECONDS):
        raise ValueError('EXACT_100W_SWEEP_BATCH_CONTRACT_REQUIRED')
    axes = tuple(variables[name] for name in names)
    angles = range(-45, 46, 5)
    if any(set(point) != set(axes) or any(point[axis] not in angles for axis in axes) for point in points):
        raise ValueError('SWEEP_BATCH_GRID_POINTS_REQUIRED')
    if len({tuple(point[axis] for axis in axes) for point in points}) != count:
        raise ValueError('SWEEP_BATCH_POINTS_MUST_BE_UNIQUE')
    termination = plan['proposal']['termination']
    if (termination['max_trials'], termination['max_wall_time_seconds']) != (count, policy['wall_budget_seconds']):
        raise ValueError('SWEEP_BATCH_BUDGET_MISMATCH')
    return policy


def is_local(grid):
    return bool(grid and grid.get('kind') == LOCAL_POLICY['kind'])


def is_extension(grid):
    return bool(grid and grid.get('kind') == EXTENSION_POLICY['kind'])


def uses_local_comparison(grid):
    return is_local(grid) or is_extension(grid)


def has_extended_budget(grid):
    return is_refinement(grid) or uses_local_comparison(grid)


def is_refinement(grid):
    return bool(grid and grid.get('kind') == REFINEMENT_POLICY['kind'])


def reuse_count(grid):
    if is_extension(grid):
        return 4
    if is_local(grid):
        return 1
    return len(ANGLES)+int(bool(grid.get('continuation'))) if is_refinement(grid) else 0


def request(plan):
    bindings = plan['bindings']
    if KEY not in bindings:
        return None
    variables = {b.get('object_name'): key for key, b in bindings.items() if key != KEY}
    names = ('ambient_inlet_plus', 'ambient_inlet_minus')
    proposal = plan['proposal']
    policy = bindings[KEY]
    if is_sweep(policy):
        return sweep_request(plan, policy, variables)
    refined = is_refinement(policy)
    local = is_local(policy)
    extension = is_extension(policy)
    reuse = refined or local or extension
    base = EXTENSION_POLICY if extension else LOCAL_POLICY if local else REFINEMENT_POLICY if refined else POLICY
    continuation = policy.get('continuation') if refined else None
    if continuation:
        if (not isinstance(continuation,dict)
                or set(continuation)!={'execution_id','compiled_sha256','completed_job_id','completed_result_sha256','blocked_job_id'}
                or not all(isinstance(v,str) for v in continuation.values())
                or not re.fullmatch(r'execution-[a-f0-9]{32}',continuation['execution_id'])
                or any(not re.fullmatch(r'job-[a-f0-9]{20}',continuation[k]) for k in ('completed_job_id','blocked_job_id'))
                or any(not re.fullmatch(r'[a-f0-9]{64}',continuation[k]) for k in ('compiled_sha256','completed_result_sha256'))):
            raise ValueError('INVALID_REFINEMENT_CONTINUATION_RECEIPT')
        base=base|{'continuation':continuation,'wall_budget_seconds':CONTINUATION_SECONDS}
    hashes = policy.get('reuse_job_results',{})
    if reuse and (not isinstance(hashes,dict) or len(hashes)!=(5 if extension else 2 if local else 6) or any(not re.fullmatch(r'job-[a-f0-9]{20}',k)
            or not isinstance(v,str) or not re.fullmatch(r'[a-f0-9]{64}',v) for k,v in hashes.items())):
        raise ValueError('EXACT_REFINEMENT_REUSE_RECEIPTS_REQUIRED')
    angles = EXTENSION_ANGLES if extension else LOCAL_ANGLES if local else REFINEMENT_ANGLES if refined else ANGLES
    if (policy != (base|{'reuse_job_results':hashes} if reuse else base)
            or len(bindings) != 3 or set(variables) != set(names)
            or any(b.get('kind') != 'inlet_direction_angle_xy' for key, b in bindings.items() if key != KEY)
            or plan.get('mode') != 'fixed_points' or plan.get('verify_best') is not True
            or plan.get('seconds') != 14400
            or proposal['termination']['max_trials'] != len(angles)-reuse_count(policy)
            or proposal['termination']['max_wall_time_seconds'] != (base['wall_budget_seconds'] if reuse else plan['seconds'])):
        raise ValueError('EXACT_100W_FIXED_GRID_CONTRACT_REQUIRED')
    expected = [dict(zip((variables[n] for n in names), point)) for point in angles]
    if plan.get('points') != expected:
        raise ValueError('APPROVED_FIXED_GRID_POINTS_REQUIRED')
    return policy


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
