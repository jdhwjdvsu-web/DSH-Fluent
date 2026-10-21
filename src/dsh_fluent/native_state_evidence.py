# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Read-only, bounded native state capture for existing qualification tools.

No launcher, settings write, initialization, iteration, geometry normalization,
or Case-specific node is implemented here. Inactive values remain unobserved.
"""
from __future__ import annotations

import copy
import hashlib
import json


VERSION = 'native_state_evidence.v1'
NUMERICAL_PATHS = ('solution.methods', 'solution.controls', 'solution.monitor.residual')
IDENTITY_KEYS = ('ip', 'port', 'cortex_pid', 'fluent_host_pid', 'cortex_pwd')


def state_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def session_identity(solver):
    """Only non-secret ownership fields; never serialize connection properties."""
    properties = solver.connection_properties
    return {key: getattr(properties, key, None) for key in IDENTITY_KEYS}


def validate_identity(identity):
    if (set(identity) != set(IDENTITY_KEYS)
            or any(identity[k] is None for k in IDENTITY_KEYS)
            or any(not isinstance(identity[k], str) or not identity[k].strip()
                   for k in ('ip', 'cortex_pwd'))
            or any(isinstance(identity[k], bool) or not isinstance(identity[k], int) or identity[k] <= 0
                   for k in ('port', 'cortex_pid', 'fluent_host_pid'))):
        raise ValueError('Native state capture lacks owned session identity')


def known_values_preserved(before, after):
    """Pre-baseline visibility may grow; already read values may never drift."""
    if isinstance(before, dict) and isinstance(after, dict):
        return all(k in after and known_values_preserved(v, after[k]) for k, v in before.items())
    return state_digest(before) == state_digest(after)


def startup_values_preserved(before, after):
    if before['setup_active'] is True:
        if after['setup_active'] is not True or not known_values_preserved(before['setup'], after['setup']):
            return False
    for path, row in before['numeric'].items():
        if row['active'] is True and state_digest(row) != state_digest(after['numeric'][path]):
            return False
    return True


def active_path(solver, path):
    node = solver.settings
    traversed = []
    for part in path.split('.'):
        if hasattr(node, 'is_active') and node.is_active() is not True:
            return {'active': False, 'inactive_parent': '.'.join(traversed), 'readback': None,
                    'scope': 'inactive at capture; values unobserved; cause not inferred'}
        node = getattr(node, part)
        traversed.append(part)
    active = node.is_active()
    return {'active': active, 'readback': node.get_state() if active is True else None,
            'scope': 'native readback' if active is True else
                     'inactive at capture; values unobserved; cause not inferred'}


def capture(solver):
    """Keep full native values and activity; do not filter added setup fields."""
    identity = session_identity(solver)
    setup = solver.settings.setup
    setup_active = setup.is_active()
    snapshot = {'session_identity': identity, 'setup_active': setup_active,
                'setup': setup.get_state() if setup_active is True else None,
                'numeric': {path: active_path(solver, path) for path in NUMERICAL_PATHS}}
    if session_identity(solver) != identity:
        raise ValueError('Session identity changed during native state capture')
    state_digest(snapshot)  # Reject nonfinite / non-JSON native state.
    return copy.deepcopy(snapshot)


def observable(snapshot):
    return (snapshot['setup_active'] is True and isinstance(snapshot['setup'], dict)
            and set(snapshot['numeric']) == set(NUMERICAL_PATHS)
            and all(row['active'] is True and isinstance(row['readback'], dict)
                    for row in snapshot['numeric'].values()))


class StateEvidenceError(ValueError):
    def __init__(self, message, audit):
        super().__init__(message)
        self.audit = copy.deepcopy(audit)


def stable_snapshot(solver, *, phase, expected_identity, expected=None, max_reads=4):
    """Two exact consecutive observable reads, or fail with all raw evidence.

    Startup incompleteness may become observable before the baseline is sealed.
    A pinned source/import/recovery check may NOT ignore activity loss, drift,
    added fields, or errors and wait until they disappear.
    """
    if not isinstance(max_reads, int) or isinstance(max_reads, bool) or not 2 <= max_reads <= 8:
        raise ValueError('Native state capture requires a bounded 2..8 reads')
    validate_identity(expected_identity)
    audit = {'version': VERSION, 'phase': phase, 'status': 'FAIL', 'read_only': True,
             'required_consecutive_reads': 2, 'max_reads': max_reads, 'reads': [],
             'expected_identity': expected_identity, 'baseline_pinned': expected is not None,
             'solver_iterations': 0, 'initialization_executed': False}
    previous = None
    previous_sha = None
    for index in range(max_reads):
        try:
            current = capture(solver)
        except Exception as exc:
            audit['error'] = str(exc)
            raise StateEvidenceError('Native state read failed', audit) from exc
        row = {'index': index, 'snapshot': current, 'snapshot_sha256': state_digest(current),
               'fully_observable': observable(current)}
        audit['reads'].append(row)
        if current['session_identity'] != expected_identity:
            raise StateEvidenceError('Owned session identity mismatch', audit)
        if expected is not None and row['snapshot_sha256'] != state_digest(expected):
            audit['expected_snapshot_sha256'] = state_digest(expected)
            raise StateEvidenceError('Pinned native source/protected state differs', audit)
        if expected is None and previous is not None and not startup_values_preserved(previous, current):
            raise StateEvidenceError('Known native values drifted during source readiness', audit)
        if previous_sha == row['snapshot_sha256'] and row['fully_observable']:
            audit.update(status='PASS', snapshot_sha256=row['snapshot_sha256'])
            return current, audit
        previous = current
        previous_sha = row['snapshot_sha256']
    raise StateEvidenceError('Native state not fully observable and stable within read budget', audit)
