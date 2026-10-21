# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Zero-iteration single-value qualification, not a numerical search capability.

Only fixed semantic controls are accepted. Native missing bounds remain unknown.
The accepted value must be independently approved and is not a domain claim.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math

ROLE = 'dpm_source_relaxation'
PATH = ('setup', 'models', 'discrete_phase', 'numerics', 'source_term_settings', 'underrelaxation_factor')
LINEAR_ROLE = 'dpm_source_linear_change'
CONTROL_PATHS = {ROLE: PATH, LINEAR_ROLE: PATH[:-1] + ('linear_change_enabled',)}


def validate_change(role, value, baseline):
    if role == LINEAR_ROLE:
        if type(value) is not bool or type(baseline) is not bool or baseline is not False or value is not True:
            raise ValueError('Linear growth qualification requires exactly boolean false to true')
    elif role == ROLE:
        if (type(value) not in (int, float) or type(baseline) not in (int, float)
                or not math.isfinite(value) or not math.isfinite(baseline) or not 0 < value < baseline):
            raise ValueError('Product qualification requires one finite positive reduction')
    else:
        raise ValueError('Unsupported semantic numerical control')


def readback_matches(role, actual, expected):
    if role == LINEAR_ROLE:
        return type(actual) is bool and type(expected) is bool and actual is expected
    return (type(actual) in (int, float) and type(expected) in (int, float)
            and math.isfinite(actual) and math.isfinite(expected)
            and math.isclose(actual, expected, rel_tol=1e-7, abs_tol=1e-12))


def digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode('utf-8')
    if len(encoded) > 16 * 1024 * 1024:
        raise ValueError('Protected configuration exceeds 16 MiB')
    return hashlib.sha256(encoded).hexdigest()


def node_for(solver, role):
    if role not in CONTROL_PATHS:
        raise ValueError('Unsupported semantic numerical control; arbitrary paths are forbidden')
    node = solver.settings
    for component in CONTROL_PATHS[role]:
        node = getattr(node, component)
    return node


def inspect_candidate(solver, role=ROLE):
    node = node_for(solver, role)
    if not node.is_active() or node.is_read_only():
        raise ValueError('Candidate must be active and natively editable')
    value = node.get_state()
    if role == LINEAR_ROLE and type(value) is not bool:
        raise ValueError('Linear growth baseline must be a native boolean')
    if role == ROLE and (type(value) not in (int, float) or not math.isfinite(value) or value <= 0):
        raise ValueError('Candidate baseline must be a finite positive scalar')
    metadata = node.get_attrs(['active?', 'read-only?', 'min', 'max'])
    if metadata.get('active?') is not True or metadata.get('read-only?') is not False:
        raise ValueError('Native editability evidence is incomplete')
    setup = copy.deepcopy(solver.settings.setup.get_state())
    if role == LINEAR_ROLE:
        interaction = setup['models']['discrete_phase']['general_settings']['interaction']
        if interaction.get('enabled') is not True or interaction.get('iteration_interval', 0) <= 0:
            raise ValueError('Linear growth requires enabled continuous phase interaction and positive DPM interval')
    path = CONTROL_PATHS[role]
    excluded = setup
    for name in path[1:-1]:
        excluded = excluded[name]
    if not readback_matches(role, excluded[path[-1]], value):
        raise ValueError('Independent setup and leaf candidate readbacks disagree')
    del excluded[path[-1]]
    protected = {'setup_except_one_numeric_leaf': setup,
                 'solution_methods': solver.settings.solution.methods.get_state(),
                 'residual_monitor': solver.settings.solution.monitor.residual.get_state()}
    if role == LINEAR_ROLE:
        protected['solution_controls'] = solver.settings.solution.controls.get_state()
        protected['run_calculation_settings'] = solver.settings.solution.run_calculation.get_state()
    result = {'version': 1, 'role': role, 'native_path': '.'.join(path),
              'baseline_value': value, 'native_metadata': metadata,
              'range_status': 'NATIVE_BOUNDED' if metadata.get('min') is not None and metadata.get('max') is not None else 'UNKNOWN',
              'protected_configuration': protected, 'protected_sha256': digest(protected),
              'solver_iterations': 0, 'cfd_authorized': False,
              'direct_identity_proven': False}
    result['candidate_snapshot_sha256'] = digest(result)
    return result


def qualify_single_value(solver, *, role, value, expected_snapshot_sha256):
    before = inspect_candidate(solver, role)
    if before['candidate_snapshot_sha256'] != expected_snapshot_sha256:
        raise ValueError('Candidate or protected baseline changed since review')
    validate_change(role, value, before['baseline_value'])
    metadata = before['native_metadata']
    if metadata.get('min') is not None and value < metadata['min']:
        raise ValueError('Candidate below native minimum')
    if metadata.get('max') is not None and value > metadata['max']:
        raise ValueError('Candidate above native maximum')
    node_for(solver, role).set_state(value)
    after = inspect_candidate(solver, role)
    if not readback_matches(role, after['baseline_value'], value):
        raise ValueError('Native accepted-value readback mismatch')
    if after['protected_sha256'] != before['protected_sha256']:
        raise ValueError('Protected physical/method/monitor configuration changed')
    return {'status': 'NATIVE_ACCEPTED_SINGLE_VALUE', 'role': role, 'approved_value': value,
            'before': before, 'after': after, 'native_range_status': before['range_status'],
            'cfd_authorized': False, 'solver_iterations': 0,
            'baseline_recovery': 'NOT_PROVEN_REQUIRES_NEW_OWNED_SOURCE_CASE_LOAD'}


def verify_reloaded_baseline(original, restored):
    if (original['candidate_snapshot_sha256'] != restored['candidate_snapshot_sha256']
            or original['protected_sha256'] != restored['protected_sha256']):
        raise ValueError('Source Case reload did not restore candidate and protected configuration')
    return {'passed': True, 'method': 'new_owned_source_case_load',
            'restored_value': restored['baseline_value'], 'solver_iterations': 0,
            'cfd_authorized': False, 'native_range_status': restored['range_status']}
