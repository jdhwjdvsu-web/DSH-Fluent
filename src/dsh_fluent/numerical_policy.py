# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Server-owned admission of qualified single numerical values, no inferred domain."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

from .native_numerical_qualification import (ROLE, LINEAR_ROLE, CONTROL_PATHS, digest,
    validate_change, readback_matches, verify_reloaded_baseline)

POLICY_ID = 'qualified-dpm-source-relaxation-v1'
POLICY_IDS = {ROLE: POLICY_ID, LINEAR_ROLE: 'qualified-dpm-source-linear-change-v1'}
_SHA = re.compile(r'[0-9a-f]{64}\Z')


def policy_json_schema():
    """Expose the same exact execution contract to planning providers.

    Descriptive rationale belongs outside this object. Local validate_policy
    remains authoritative, including cross-field scalar constraints.
    """
    choices = []
    for role, identity in POLICY_IDS.items():
        properties = {
            'policy_id': {'type': 'string', 'const': identity},
            'role': {'type': 'string', 'const': role},
            'qualification_sha256': {'type': 'string', 'pattern': '^[0-9a-f]{64}$'},
            'value': {'type': 'boolean', 'const': True} if role == LINEAR_ROLE else {'type': 'number', 'exclusiveMinimum': 0},
            'baseline_value': {'type': 'boolean', 'const': False} if role == LINEAR_ROLE else {'type': 'number', 'exclusiveMinimum': 0},
        }
        choices.append({'type': 'object', 'properties': properties,
                        'required': list(properties), 'additionalProperties': False})
    return {'anyOf': choices + [{'type': 'null'}]}


def validate_policy(raw):
    if raw is None:
        return None
    keys = {'policy_id', 'role', 'value', 'baseline_value', 'qualification_sha256'}
    if (not isinstance(raw, dict) or set(raw) != keys
            or raw['role'] not in POLICY_IDS or raw['policy_id'] != POLICY_IDS[raw['role']]):
        raise ValueError('Only a qualified fixed-semantic single numerical policy is supported')
    value, baseline = raw['value'], raw['baseline_value']
    validate_change(raw['role'], value, baseline)
    if not isinstance(raw['qualification_sha256'], str) or not _SHA.fullmatch(raw['qualification_sha256']):
        raise ValueError('Numerical policy must bind a qualification artifact digest')
    return dict(raw)


def admit_qualification(directory, *, allowed_root, profile):
    root, folder = Path(allowed_root).resolve(), Path(directory).resolve()
    if not folder.is_relative_to(root) or folder == root or folder.is_symlink():
        raise ValueError('Qualification must be an explicit directory inside the run workspace')
    names = ('review.json', 'auxiliary_inventory.json', 'candidate_session_before.json',
             'candidate_snapshot.json', 'single_value_qualification.json', 'candidate_disconnected.json',
             'source_reload_session_before.json', 'source_reload_snapshot.json',
             'source_reload_recovery.json', 'source_reload_disconnected.json', 'qualification_summary.json')
    documents, hashes = {}, {}
    for name in names:
        path = folder / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 16 * 1024 * 1024:
            raise ValueError('Qualification artifact missing, symlinked or oversized')
        raw = path.read_bytes()
        documents[name], hashes[name] = json.loads(raw), hashlib.sha256(raw).hexdigest()
    review, summary = documents['review.json'], documents['qualification_summary.json']
    if (summary.get('status') != 'QUALIFIED_SINGLE_VALUE_AND_RELOAD' or summary.get('solver_iterations') != 0
            or summary.get('cfd_authorized') is not False or review.get('cfd_authorized') is not False
            or review.get('scope') != 'zero_iteration_single_value_qualification'
            or review.get('source_case_sha256') != profile['case_sha256']
            or summary.get('source_case_sha256') != profile['case_sha256']
            or documents['auxiliary_inventory.json'] != profile['auxiliary_inventory']):
        raise ValueError('Qualification identity, scope or source companions do not match selected model')
    expected_review = digest({key: val for key, val in review.items() if key != 'fingerprint'})
    if expected_review != review.get('fingerprint') or summary.get('review_fingerprint') != expected_review:
        raise ValueError('Qualification review fingerprint mismatch')
    before = documents['candidate_snapshot.json']['candidate']
    restored = documents['source_reload_snapshot.json']['candidate']
    change = documents['single_value_qualification.json']
    if change.get('status') != 'ok' or change['qualification'].get('status') != 'NATIVE_ACCEPTED_SINGLE_VALUE':
        raise ValueError('Native single-value acceptance missing')
    accepted = change['qualification']
    role = review.get('role')
    if (role not in POLICY_IDS or summary.get('role') != role or accepted.get('role') != role
            or not readback_matches(role, summary.get('value'), review['value'])
            or not readback_matches(role, accepted.get('approved_value'), review['value'])
            or accepted.get('solver_iterations') != 0 or accepted.get('cfd_authorized') is not False):
        raise ValueError('Single-value qualification role/value/scope mismatch')
    for candidate in (before, restored, accepted['before'], accepted['after']):
        if candidate.get('role') != role or candidate.get('native_path') != '.'.join(CONTROL_PATHS[role]) or candidate.get('solver_iterations') != 0 or candidate.get('cfd_authorized') is not False:
            raise ValueError('Candidate snapshot is not the fixed zero-iteration semantic control')
        fields = {key: val for key, val in candidate.items() if key != 'candidate_snapshot_sha256'}
        if digest(fields) != candidate['candidate_snapshot_sha256'] or digest(candidate['protected_configuration']) != candidate['protected_sha256']:
            raise ValueError('Protected candidate evidence digest mismatch')
    if (before != accepted['before'] or not readback_matches(role, accepted['after']['baseline_value'], review['value'])
            or not readback_matches(role, accepted['before']['baseline_value'], review['reviewed_baseline_value'])
            or accepted['before']['protected_sha256'] != accepted['after']['protected_sha256']):
        raise ValueError('Native accepted value or protected configuration mismatch')
    if verify_reloaded_baseline(before, restored) != documents['source_reload_recovery.json']:
        raise ValueError('Native source reload recovery mismatch')
    from .controlled_load_attestation import AttestationValidator
    for phase in ('candidate', 'source_reload'):
        status = documents[f'{phase}_session_before.json']
        proof = status.get('controlled_load_attestation') or {}
        if not AttestationValidator.valid(proof, status, target_case_path=profile['case_file'],
                target_case_sha256=profile['case_sha256'], mcp_endpoint=proof.get('mcp_endpoint')):
            raise ValueError('Controlled source loading evidence invalid')
        if documents[f'{phase}_disconnected.json'].get('connected') is not False:
            raise ValueError('Qualification session has not safely disconnected')
    from .auxiliary_files import verify_inventory
    from .profile_store import case_sha256
    verify_inventory(profile['case_file'], profile['auxiliary_inventory'])
    if case_sha256(profile['case_file']) != profile['case_sha256']:
        raise ValueError('Selected source Case changed')
    policy = validate_policy({'policy_id': POLICY_IDS[role], 'role': review['role'], 'value': review['value'],
        'baseline_value': review['reviewed_baseline_value'], 'qualification_sha256': digest(hashes)})
    return {'policy': policy, 'evidence_directory': str(folder), 'artifact_sha256': hashes,
            'native_range_status': before['range_status'], 'qualification_status': summary['status'],
            'protected_configuration_sha256': before['protected_sha256'], 'cfd_authorized_by_qualification': False}


def solve_lines(raw):
    policy = validate_policy(raw)
    if policy is None:
        return []
    leaf = CONTROL_PATHS[policy['role']][-1]
    linear = policy['role'] == LINEAR_ROLE
    return ([
        '__vp_numeric_node = solver.settings.' + '.'.join(CONTROL_PATHS[policy['role']]),
        'if not __vp_numeric_node.is_active() or __vp_numeric_node.is_read_only():',
        "    raise ValueError('Qualified numerical control not active/editable')",
        '__vp_numeric_baseline = __vp_numeric_node.get_state()',
        (f"if type(__vp_numeric_baseline) is not bool or __vp_numeric_baseline is not {policy['baseline_value']!r}:" if linear
         else f"if type(__vp_numeric_baseline) not in (int, float) or __vp_numeric_baseline != {policy['baseline_value']!r}:"),
        "    raise ValueError('Qualified numerical baseline changed')",
        '__vp_numeric_setup_before = solver.settings.setup.get_state()',
        '__vp_numeric_methods_before = solver.settings.solution.methods.get_state()',
        '__vp_numeric_monitor_before = solver.settings.solution.monitor.residual.get_state()',
    ] + ([
        '__vp_numeric_controls_before = solver.settings.solution.controls.get_state()',
        '__vp_numeric_run_before = solver.settings.solution.run_calculation.get_state()',
        "__vp_numeric_interaction = __vp_numeric_setup_before['models']['discrete_phase']['general_settings']['interaction']",
        "if __vp_numeric_interaction.get('enabled') is not True or __vp_numeric_interaction.get('iteration_interval', 0) <= 0:",
        "    raise ValueError('DPM continuous phase interaction/interval prerequisite failed')",
    ] if linear else []) + [
        'if len(str(__vp_numeric_setup_before)) > 4000000:',
        "    raise ValueError('Protected numerical policy setup snapshot oversized')",
        f"__vp_numeric_node.set_state({policy['value']!r})",
        '__vp_numeric_readback = __vp_numeric_node.get_state()',
        (f"if type(__vp_numeric_readback) is not bool or __vp_numeric_readback is not {policy['value']!r}:" if linear
         else f"if type(__vp_numeric_readback) not in (int, float) or not (abs(__vp_numeric_readback - {policy['value']!r}) <= 1e-7):"),
        "    raise ValueError('Qualified numerical value readback mismatch')",
        '__vp_numeric_setup_after = solver.settings.setup.get_state()',
        f"del __vp_numeric_setup_before['models']['discrete_phase']['numerics']['source_term_settings'][{leaf!r}]",
        f"del __vp_numeric_setup_after['models']['discrete_phase']['numerics']['source_term_settings'][{leaf!r}]",
        'if (__vp_numeric_setup_before != __vp_numeric_setup_after or',
        '    __vp_numeric_methods_before != solver.settings.solution.methods.get_state() or',
        '    __vp_numeric_monitor_before != solver.settings.solution.monitor.residual.get_state()):',
        "    raise ValueError('Protected configuration changed while applying numerical policy')",
    ] + ([
        'if (__vp_numeric_controls_before != solver.settings.solution.controls.get_state() or',
        '    __vp_numeric_run_before != solver.settings.solution.run_calculation.get_state()):',
        "    raise ValueError('Protected solution controls/run calculation changed')",
    ] if linear else []) + [
        f"__vp_numeric_evidence = {{'policy': {policy!r}, 'native_readback': __vp_numeric_readback, 'protected_state_unchanged': True, 'native_range_status': 'QUALIFIED_SINGLE_VALUE_NOT_DOMAIN'}}",
    ])
