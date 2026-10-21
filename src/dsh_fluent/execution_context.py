# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Process-local execution consistency, not a synthetic Fluent identity.

Fresh contexts originate at acknowledged controlled loads. Recovery cannot
deserialize a saved receipt into live authority; establish a new baseline or
use the existing strict recovery machinery instead.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
from datetime import datetime, timezone
from enum import StrEnum
from pathlib import Path

from .controlled_load_attestation import AttestationValidator
from .execution_approval import digest
from .profile_store import case_sha256


def file_sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


class ExecutionContextMode(StrEnum):
    FRESH_CONTROLLED = 'FRESH_CONTROLLED'
    RECOVERY_STRICT = 'RECOVERY_STRICT'


class ExecutionContextState(StrEnum):
    VALID = 'VALID'
    STALE = 'STALE'
    UNKNOWN = 'UNKNOWN'


def fresh_controlled(spec):
    return (spec.execution_contract or {}).get('execution_context_mode') == ExecutionContextMode.FRESH_CONTROLLED


class ExecutionContextGuard:
    """A live controller owns this object; persisted audit dictionaries cannot resume it."""

    def __init__(self, mode=ExecutionContextMode.RECOVERY_STRICT):
        self.mode = ExecutionContextMode(mode)
        self.state = ExecutionContextState.UNKNOWN
        self.reason = 'No acknowledged controlled load'
        self._receipt = None
        self._attestation = None

    def invalidate(self, event):
        self.state = ExecutionContextState.STALE
        self.reason = str(event)

    def establish(self, status, *, case_path, case_sha, endpoint, load_acknowledged,
                  data_path=None, data_sha=None, data_load_acknowledged=False):
        # A fresh baseline is a new context, never a relaxation of an old Trial's recovery.
        if self.mode != ExecutionContextMode.FRESH_CONTROLLED:
            raise PermissionError('RECOVERY_STRICT requires existing recovery proof or a new controlled baseline')
        self.state = ExecutionContextState.UNKNOWN
        if status.get('connected') is not True or load_acknowledged is not True:
            raise PermissionError('Connected acknowledged Case load required')
        epoch = status.get('mcp_server_epoch_id')
        generation = status.get('connection_generation')
        if not epoch or type(generation) is not int or generation <= 0:
            raise PermissionError('MCP epoch and connection generation required')
        if not Path(case_path).is_file() or case_sha256(str(case_path)) != case_sha:
            raise PermissionError('Case SHA mismatch')
        if data_path is not None and (not Path(data_path).is_file() or not data_sha or
                file_sha256(data_path) != data_sha or data_load_acknowledged is not True):
            raise PermissionError('Data SHA or Data load acknowledgement mismatch')
        fields = dict(mode=self.mode.value, target_case_path=str(Path(case_path).resolve()),
            target_case_sha256=case_sha, target_data_path=str(Path(data_path).resolve()) if data_path else None,
            target_data_sha256=data_sha, load_requested=True, load_acknowledged=True,
            data_load_acknowledged=data_load_acknowledged, mcp_endpoint=endpoint,
            mcp_server_epoch_id=epoch, connection_generation=generation,
            generations={k:status[k] for k in ('case_load_generation','data_load_generation','context_generation') if k in status},
            created_at=datetime.now(timezone.utc).isoformat(),
            optional_observability={k:deepcopy(status.get(k)) for k in
                ('fluent_session_id','active_case','loaded_data_identity','mesh')})
        self._receipt = {**fields, 'context_digest':digest(fields)}
        self._attestation = None
        self.state, self.reason = ExecutionContextState.VALID, 'Acknowledged controlled baseline'
        return self

    @classmethod
    def from_attested_case(cls, status, *, case_path, case_sha, endpoint):
        proof = status.get('controlled_load_attestation')
        if not AttestationValidator.valid(proof,status,target_case_path=str(case_path),
                                         target_case_sha256=case_sha,mcp_endpoint=endpoint):
            raise PermissionError('No live controlled Case-load provenance')
        guard = cls(ExecutionContextMode.FRESH_CONTROLLED).establish(status, case_path=case_path,
            case_sha=case_sha, endpoint=endpoint, load_acknowledged=proof['load_acknowledged'])
        guard._attestation = deepcopy(proof)
        return guard

    def validate(self, status):
        if self.state != ExecutionContextState.VALID or self._receipt is None:
            return self.state
        r = self._receipt
        changed = (status.get('connected') is not True or
            status.get('mcp_server_epoch_id') != r['mcp_server_epoch_id'] or
            status.get('connection_generation') != r['connection_generation'] or
            any(status.get(k) != v for k,v in r['generations'].items()))
        if self._attestation is not None:
            changed |= status.get('controlled_load_attestation') != self._attestation or status.get('no_case_mutation_since_load') is not True
        try:
            changed |= case_sha256(r['target_case_path']) != r['target_case_sha256']
            if r['target_data_path']:
                changed |= file_sha256(r['target_data_path']) != r['target_data_sha256']
        except OSError:
            changed = True
        if changed:
            self.invalidate('Load/connection/file context changed; establish a new context')
        return self.state

    def require_valid(self, status):
        if self.validate(status) != ExecutionContextState.VALID:
            raise PermissionError('Execution context is '+self.state.value+': '+self.reason)

    def to_dict(self):
        return {**deepcopy(self._receipt or {}), 'state':self.state.value, 'reason':self.reason}
