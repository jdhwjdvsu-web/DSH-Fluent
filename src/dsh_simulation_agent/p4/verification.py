"""Trusted native state comparison, separate from adapter output and self-tests."""
import math
import json

TARGET = 'setup.boundary_conditions.pressure_inlet["ambient_inlet_plus"].momentum.gauge_total_pressure.value'
OBJECTS = 'setup.boundary_conditions.pressure_inlet'


def scalar(result):
    if not isinstance(result, dict) or len(result) != 1: raise ValueError('NATIVE_SCALAR_SHAPE_UNKNOWN')
    value = next(iter(result.values()))
    if type(value) not in (int, float) or not math.isfinite(value): raise ValueError('NATIVE_SCALAR_NOT_FINITE')
    return value


def differences(before, after, path=()):
    if isinstance(before, dict) and isinstance(after, dict):
        found = []
        for key in sorted(before.keys() | after.keys()):
            if key not in before or key not in after: found.append(path + (key,))
            else: found.extend(differences(before[key], after[key], path + (key,)))
        return found
    return [] if before == after else [path]


def verify_readback(gateway, execution, *, task, session):
    receipt = gateway.research('get_state', {'paths': [TARGET]}, task=task, session=session, code_sha256='TRUSTED_NATIVE_VERIFIER')
    units = gateway.research('get_state', {'paths': ['setup.general.units_settings.units'], 'key': 'pressure'}, task=task, session=session, code_sha256='TRUSTED_NATIVE_VERIFIER')
    value = scalar(receipt['result'])
    unit = next(iter(units['result'].values()))
    output = execution.get('adapter_result', {}).get('value', {})
    # A correct-looking constant or forged sandbox output is insufficient.
    # Require host-archived REAL native calls bound to this exact adapter hash,
    # Task, Session and Case, in addition to the fresh independent comparison.
    native_records = [json.loads(p.read_text(encoding='utf-8')) for p in (gateway.evidence / 'native-records').glob('*.json')]
    own = [r for r in native_records if r['task'] == task and r['session'] == session and r['case_sha256'] == gateway.case_sha
           and r['code_sha256'] == execution.get('adapter_sha256') and r['operation'] == 'get_state' and not r['write']]
    pressure_calls = [r for r in own if r['arguments'].get('paths') == [TARGET] or
                      (r['arguments'].get('paths') == [OBJECTS] and r['arguments'].get('key') == 'ambient_inlet_plus')]
    unit_calls = [r for r in own if r['arguments'].get('paths') == ['setup.general.units_settings.units'] and r['arguments'].get('key') == 'pressure']
    provenance_ok = bool(pressure_calls and unit_calls and execution.get('transcript'))
    passed = (execution['status'] == 'PASS' and isinstance(output, dict) and
              output.get('path') == TARGET and output.get('unit') == 'Pa' and
              type(output.get('value')) in (int, float) and output['value'] == value and
              unit.get('unit_name') == 'Pa' and unit.get('scale_factor') == 1 and unit.get('offset') == 0 and provenance_ok)
    return {'status': 'PASS' if passed else 'FAIL', 'V2': 'PASS' if passed else 'FAIL',
            'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED', 'source_hash': execution.get('source_hash'),
            'native_value': value, 'native_unit': unit, 'native_receipts': [receipt['native_receipt'], units['native_receipt']],
            'adapter_execution': execution['id'], 'writability': 'NOT_VERIFIED', 'native_range': 'NOT_VERIFIED',
            'checks': {'successful_adapter': execution['status'] == 'PASS', 'canonical_scalar_leaf': output.get('path') == TARGET,
                       'value_matches_native': output.get('value') == value, 'unit_matches_native': output.get('unit') == 'Pa',
                       'adapter_bound_real_native_calls': provenance_ok},
            'adapter_native_receipts': [r['id'] for r in pressure_calls + unit_calls],
            'diagnostic': {'actual_adapter_output': output, 'independently_queried_scalar_path': TARGET,
                           'native_pressure_unit': unit, 'note': 'A scalar leaf must include .value; its parent group is a different object. This is a verifier observation, not adapter source code.'}}
