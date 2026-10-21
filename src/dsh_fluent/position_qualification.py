# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Task-scoped admission of zero-iteration position evidence, not CFD approval."""
import copy
import hashlib
import json
from pathlib import Path

from .perforated_wall_position import (validate_adapter, digest, transform, GEOMETRY_RULE_VERSION,
                                     geometry_gate, protected_model, render_candidate, position_readback_matches,
                                     changed_position_identities)
from .profile_store import case_sha256


def catalog_view(profile):
    """Non-mutating descriptor view; archived evidence never gains authority.

    Strict admission and Runner validation remain unchanged. An invalid or
    obsolete position group stays in the original Profile for historical
    display, but is not passed to executable parameter discovery. This is
    descriptor validation, not a replay of native evidence or API admission.
    """
    signature = copy.deepcopy(profile.get('signature') or {})
    audit = {'geometry_rule_version': GEOMETRY_RULE_VERSION, 'groups': [],
             'blocked_count': 0, 'source_profile_modified': False,
             'cfd_authorized': False, 'online_admission_performed': False}
    controls = signature.get('native_controls', {})
    if not isinstance(controls, dict):
        signature['native_controls'] = {}
        audit['blocked_count'] = 1
        audit['groups'].append({'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
                               'descriptor_available': False, 'cfd_authorized': False,
                               'reason': 'Native controls container is not a mapping'})
        return signature, audit
    groups = controls.get('position_groups', [])
    if not isinstance(groups, list):
        controls['position_groups'] = []
        audit['blocked_count'] = 1
        audit['groups'].append({'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
                               'descriptor_available': False, 'cfd_authorized': False,
                               'reason': 'Position groups container is not a list'})
        return signature, audit
    current = []
    for ordinal, group in enumerate(groups):
        row = {'ordinal': ordinal, 'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
               'descriptor_available': False, 'cfd_authorized': False}
        if isinstance(group, dict):
            qualification = group.get('qualification')
            row.update(adapter_sha256=group.get('adapter_sha256'),
                       source_task_id=group.get('task_id'),
                       case_sha256=group.get('case_sha256'),
                       geometry_rule_version=(qualification.get('geometry_rule_version')
                                              if isinstance(qualification, dict) else None))
        try:
            checked = validate_adapter(group)
            if (checked['case_sha256'] != profile.get('case_sha256')
                    or checked['model_state'] != controls.get('perforated_wall')):
                raise ValueError('Position descriptor Case/native baseline mismatch')
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
            row['reason'] = str(exc)
            if str(exc) == 'Position geometry policy changed; requires new native qualification and approval':
                row['status'] = 'LEGACY_POLICY_NONEXECUTABLE'
            audit['blocked_count'] += 1
        else:
            current.append(checked)
            row.update(status='CURRENT_POLICY_DESCRIPTOR_VALID', descriptor_available=True,
                       reason='Strict descriptor validation only; Task admission and execution approval still required')
        audit['groups'].append(row)
    if 'position_groups' in controls:
        controls['position_groups'] = current
    return signature, audit


def admit(directory, *, allowed_root, profile, task_id):
    root=Path(allowed_root).resolve(); folder=Path(directory).resolve()
    if folder==root or not folder.is_relative_to(root) or folder.is_symlink():
        raise ValueError('Position qualification must be inside an explicit run directory')
    names=('qualification_summary.json','qualified_position_adapter.json','native_import_readback.json',
           'geometry_mapping_validation.json','source_restore.json','native_meshes.json')
    documents={}; hashes={}
    for name in names:
        path=folder/name
        if path.is_symlink() or not path.is_file() or path.stat().st_size>64*1024*1024:
            raise ValueError('Missing/invalid position qualification artifact')
        raw=path.read_bytes(); documents[name]=json.loads(raw); hashes[name]=hashlib.sha256(raw).hexdigest()
    summary=documents[names[0]]; adapter=validate_adapter(documents[names[1]])
    receipt=documents[names[2]]; geometry=documents[names[3]]; restored=documents[names[4]]; meshes=documents[names[5]]
    if (summary.get('status')!='QUALIFIED_NONZERO_AND_RESTORE' or summary.get('solver_iterations')!=0
            or summary.get('initialization_executed') is not False or summary.get('optuna_executed') is not False
            or summary.get('cfd_authorized') is not False or summary.get('source_case_unchanged') is not True
            or summary.get('source_input_unchanged') is not True or summary.get('zero_definition_exact') is not True
            or adapter['task_id']!=task_id or summary.get('task_id')!=task_id
            or adapter['case_sha256']!=profile['case_sha256'] or summary.get('source_case_sha256')!=profile['case_sha256']
            or adapter['source_input_sha256']!=summary.get('source_input_sha256')
            or adapter['model_state']!=profile['signature']['native_controls']['perforated_wall']):
        raise ValueError('Position qualification task/Case/native baseline/scope mismatch')
    if Path(adapter.get('artifact_directory','')).resolve()!=folder/'candidates':
        raise ValueError('Candidate directory is not qualification-bound')
    values=adapter['qualification']['probe_parameter_vector']; holes=transform(adapter,values)
    expected_changed=changed_position_identities(holes,adapter['state']['holes_setup']['injection_hole'])
    actual=receipt['native_readback']['model_setup']['injection'][adapter['index']]['holes_setup']['injection_hole']
    if (not position_readback_matches(actual,holes) or receipt.get('task_id')!=task_id or receipt.get('case_sha256')!=adapter['case_sha256']
            or not expected_changed or receipt.get('parameter_vector')!=values or receipt.get('changed_identities')!=expected_changed
            or receipt.get('native_model_valid') is not True or receipt.get('passed') is not True
            or receipt.get('protected_state_unchanged') is not True or not protected_model(receipt['native_readback'],adapter)
            or adapter['qualification']['readback_sha256']!=digest(receipt)):
        raise ValueError('Nonzero native readback/protection evidence invalid')
    if geometry_gate(adapter,holes,meshes)!=geometry or receipt.get('geometry_mapping')!=geometry:
        raise ValueError('Position geometry evidence mismatch')
    if {side:digest(mesh) for side,mesh in meshes.items()}!=adapter['mesh_sha256']:
        raise ValueError('Position native mesh identity invalid')
    if restored.get('passed') is not True or restored.get('native_readback')!=adapter['model_state']:
        raise ValueError('Position source recovery missing')
    candidate=Path(receipt['candidate_file']).resolve()
    if not candidate.is_relative_to(folder/'candidates') or candidate.is_symlink():
        raise ValueError('Candidate artifact outside qualification')
    if hashlib.sha256(candidate.read_bytes()).hexdigest()!=receipt.get('candidate_sha256') or candidate.read_bytes()!=render_candidate(adapter,holes).encode():
        raise ValueError('Position candidate identity invalid')
    if case_sha256(profile['case_file'])!=adapter['case_sha256']:
        raise ValueError('Selected source Case changed')
    return {'adapter':adapter,'evidence_directory':str(folder),'artifact_sha256':hashes,
            'cfd_authorized_by_qualification':False,'search_domain_approved':False}
