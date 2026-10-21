# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Process-local proof of a controlled PyFluent Case load, not a Fluent ID."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Mapping

ATTESTATION_VERSION = "1"
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _digest(fields: Mapping[str, Any]) -> str:
    payload = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


@dataclass(frozen=True)
class ControlledLoadAttestation:
    target_case_path: str
    target_case_sha256: str
    mcp_endpoint: str
    mcp_server_epoch_id: str
    connection_generation: int
    load_requested_at: str
    load_acknowledged_at: str
    load_acknowledged: bool
    connected_after_load: bool
    case_load_generation: int
    no_case_mutation_since_load: bool
    attestation_version: str
    attestation_digest: str

    @classmethod
    def create(cls, **fields: Any) -> ControlledLoadAttestation:
        fields["attestation_version"] = ATTESTATION_VERSION
        return cls(**fields, attestation_digest=_digest(fields))

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class AttestationValidator:
    """Require both an intact proof and matching live server ledger counters."""

    @staticmethod
    def valid(
        proof: Mapping[str, Any] | None, status: Mapping[str, Any], *,
        target_case_path: str, target_case_sha256: str, mcp_endpoint: str,
    ) -> bool:
        if not isinstance(proof, Mapping) or status.get("connected") is not True:
            return False
        if status.get("session_identity_status") == "CONFLICT":
            return False
        try:
            fields = dict(proof)
            digest = fields.pop("attestation_digest")
            if set(fields) != set(ControlledLoadAttestation.__dataclass_fields__) - {"attestation_digest"}:
                return False
            if not isinstance(digest, str) or digest != _digest(fields):
                return False
            if fields["attestation_version"] != ATTESTATION_VERSION:
                return False
            if fields["target_case_path"] != str(Path(target_case_path).resolve()):
                return False
            if fields["target_case_sha256"] != target_case_sha256.lower() or not _SHA.fullmatch(fields["target_case_sha256"]):
                return False
            if fields["mcp_endpoint"] != mcp_endpoint:
                return False
            active_case = status.get("active_case") or {}
            if isinstance(active_case, Mapping):
                if active_case.get("path") and str(Path(active_case["path"]).resolve()) != fields["target_case_path"]:
                    return False
                if active_case.get("case_file_sha256") and active_case["case_file_sha256"].lower() != fields["target_case_sha256"]:
                    return False
            mesh = status.get("mesh") or {}
            if isinstance(mesh, Mapping) and mesh.get("case_file_sha256") and mesh["case_file_sha256"].lower() != fields["target_case_sha256"]:
                return False
            if fields["load_acknowledged"] is not True or fields["connected_after_load"] is not True:
                return False
            if fields["no_case_mutation_since_load"] is not True:
                return False
            if not fields["load_requested_at"] or not fields["load_acknowledged_at"]:
                return False
            if fields["load_acknowledged_at"] < fields["load_requested_at"]:
                return False
            for name in ("connection_generation", "case_load_generation"):
                if type(fields[name]) is not int or fields[name] <= 0 or status.get(name) != fields[name]:
                    return False
            if not fields["mcp_server_epoch_id"] or status.get("mcp_server_epoch_id") != fields["mcp_server_epoch_id"]:
                return False
            if status.get("no_case_mutation_since_load") is not True:
                return False
            return status.get("controlled_load_attestation") == dict(proof)
        except (AttributeError, KeyError, TypeError, ValueError):
            return False
