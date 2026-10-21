# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Admit recorded scanner definitions for advisory review, never live identity.

Only existing local scan artifacts under the configured archive root are read.
Historical plans, approved ranges and evaluated responses are not imported.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path

from .profile_store import case_sha256
from .pre_simulation.facts import reversion_readbacks
from .pre_simulation.generic import digest
from .pre_simulation.model_inspector import ModelInspector, StateConsistencySnapshot


def file_digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@dataclass(frozen=True)
class ArchivedModelAdmission:
    profile: object
    selection: dict
    provenance: dict

    def recheck(self):
        for path, expected in self.provenance['source_files'].items():
            if file_digest(path) != expected:
                raise ValueError('Archived definition changed; reselect and reconfirm')
        if case_sha256(self.selection['case_file']) != self.profile.case_fingerprint:
            raise ValueError('Case changed; archived scan no longer matches')


def admit_archived_model(selection_file, archive_root):
    root = Path(archive_root).resolve()
    def local(path):
        target = Path(path).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            raise ValueError('Existing scanner artifact inside archive root required')
        return target
    path = local(selection_file)
    original = json.loads(path.read_text(encoding='utf-8'))
    stdout = local(Path(original['audit_dir']) / 'stdout.log')
    validation = local(Path(original['audit_dir']) / 'validation.json')
    source_files = {str(p): file_digest(p) for p in (path, stdout, validation)}
    checked = json.loads(validation.read_text(encoding='utf-8'))
    if checked.get('status') != 'ok' or checked.get('error_code'):
        raise ValueError('Archived scanner validation was not successful')
    records = [json.loads(line[len('VEGAPUNK_MODEL='):]) for line in
               stdout.read_text(encoding='utf-8').splitlines() if line.startswith('VEGAPUNK_MODEL=')]
    if len(records) != 1 or records[0] != original['signature']:
        raise ValueError('Archived scanner output and selection signature mismatch')
    signature = records[0]
    signature_sha = hashlib.sha256(json.dumps(signature, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    if signature_sha != original['signature_sha256']:
        raise ValueError('Archived signature digest mismatch')
    case_sha = case_sha256(original['case_file'])
    if case_sha != original['case_sha256']:
        raise ValueError('Case SHA does not match archived scan')
    captured_at = datetime.fromisoformat(original['updated_at'])
    if captured_at.tzinfo is None or not original.get('scanner_version'):
        raise ValueError('Archived scanner version and timestamp required')
    provenance = {'model_identity_status': 'ARCHIVED_SNAPSHOT', 'live_inspection': False,
        'active_case_identity_verified': False, 'execution_ready': False,
        'source_files': source_files, 'case_file': original['case_file'],
        'case_sha256': case_sha, 'signature_sha256': signature_sha,
        'scanner_version': original['scanner_version'], 'captured_at': captured_at.isoformat(),
        'adapter_version': 'archived-definitions-v1', 'historical_responses_imported': False,
        'historical_approvals_imported': False}
    profile = ModelInspector._from_signature(signature, StateConsistencySnapshot(
        case_sha, {'case_file': case_sha, 'archived_source': digest(provenance)}, digest(signature)))
    version = 'archive-' + digest(provenance)[:32]
    profile.profile_version = version
    profile.generated_at = captured_at
    profile.dependency_versions['scanner'] = original['scanner_version']
    profile.dependency_versions['archived_adapter'] = provenance['adapter_version']
    profile.readbacks = reversion_readbacks(profile.readbacks, version)
    profile.parameters = [{**row, 'profile_version': version} for row in profile.parameters]
    # Construct from definitions only; do not carry previous objective/overrides/results.
    selection = {key: original[key] for key in ('model_id', 'case_file', 'case_sha256',
        'signature_sha256', 'dimension', 'fluent_version', 'product_version', 'endpoint',
        'scanner_version', 'rule_version', 'metric_version', 'updated_at')}
    selection.update(signature=signature, name=Path(original['case_file']).name,
        user_overrides={}, history=[], contract_confirmed=False, objective=None, gates=None,
        recommended_parameters=[], research_question='', model_identity_status='ARCHIVED_SNAPSHOT',
        archived_provenance=provenance, execution_ready=False)
    admission = ArchivedModelAdmission(profile, selection, provenance)
    admission.recheck()
    return admission
