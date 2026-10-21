# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Read-only MCP session observations. Never invent a solver identity."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from typing import Any, Mapping

from .history import utc_now


_SHA256 = re.compile(r"[0-9a-fA-F]{64}\Z")
_TRUSTED_LEGACY_SOURCES = frozenset({"FLUENT", "PYFLUENT"})


def _nonempty(value: Any) -> str | None:
    return value.strip() if isinstance(value, str) and value.strip() else None


def _nested(status: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    value = status.get(key)
    return value if isinstance(value, Mapping) else {}


@dataclass(frozen=True)
class SessionObservation:
    connected: bool | None
    fluent_session_id: str | None
    identity_status: str
    observed_at: str
    case_identity: str | None = None
    case_identity_status: str = "UNKNOWN"
    case_fingerprint: str | None = None
    case_file_sha256: str | None = None
    loaded_case_path: str | None = None
    mesh_identity: str | None = None
    mesh_identity_status: str = "UNKNOWN"
    fluent_version: str | None = None
    solver_mode: str | None = None
    dimension: str | None = None
    legacy_session_id: str | None = None
    # Process/connection continuity tokens are never Fluent session identities.
    mcp_server_epoch_id: str | None = None
    connection_generation: int | None = None
    loaded_data_identity: str | None = None

    @classmethod
    def from_status(cls, status: Mapping[str, Any]) -> SessionObservation:
        connected = status.get("connected")
        connected = connected if isinstance(connected, bool) else None
        explicit = _nonempty(status.get("fluent_session_id"))
        legacy = _nonempty(status.get("session_id"))
        source = _nonempty(status.get("session_identity_source"))
        legacy_trusted = source is not None and source.upper() in _TRUSTED_LEGACY_SOURCES
        identities = {value for value in (explicit, legacy if legacy_trusted else None) if value}
        declared = _nonempty(status.get("session_identity_status"))
        if (explicit and legacy and explicit != legacy) or len(identities) > 1 or declared == "CONFLICT":
            identity, identity_status = None, "CONFLICT"
        elif connected is not True:
            identity, identity_status = None, "UNAVAILABLE"
        elif identities and declared not in {"UNKNOWN", "UNAVAILABLE"}:
            identity, identity_status = next(iter(identities)), "AVAILABLE"
        else:
            identity, identity_status = None, "UNAVAILABLE" if declared != "UNKNOWN" else "UNKNOWN"

        active_case = _nested(status, "active_case")
        case_identity = _nonempty(active_case.get("identity")) or _nonempty(status.get("active_case_identity"))
        case_file_sha256 = _nonempty(active_case.get("case_file_sha256"))
        if case_file_sha256 and not _SHA256.fullmatch(case_file_sha256):
            case_file_sha256 = None
        elif case_file_sha256:
            case_file_sha256 = case_file_sha256.lower()
        raw_case_status = _nonempty(active_case.get("status")) or _nonempty(status.get("case_identity_status"))
        case_status = "VERIFIED" if raw_case_status == "VERIFIED" and case_identity and case_file_sha256 else \
            "UNVERIFIED" if raw_case_status in {"VERIFIED", "UNVERIFIED"} else "UNKNOWN"
        mesh = _nested(status, "mesh")
        mesh_identity = _nonempty(mesh.get("identity")) or _nonempty(status.get("mesh_identity"))
        mesh_status = "VERIFIED" if mesh.get("status") == "VERIFIED" and mesh_identity else "UNKNOWN"
        solver = _nested(status, "solver")
        if connected is not True:
            case_identity = case_file_sha256 = mesh_identity = None
            case_status = mesh_status = "UNKNOWN"
        return cls(
            connected=connected, fluent_session_id=identity, identity_status=identity_status,
            observed_at=_nonempty(status.get("observed_at")) or utc_now(),
            case_identity=case_identity, case_identity_status=case_status,
            case_fingerprint=_nonempty(active_case.get("fingerprint")) if connected else None,
            case_file_sha256=case_file_sha256,
            loaded_case_path=_nonempty(active_case.get("path")) if connected else None,
            mesh_identity=mesh_identity, mesh_identity_status=mesh_status,
            fluent_version=_nonempty(status.get("fluent_version")) if connected else None,
            solver_mode=_nonempty(solver.get("mode")) if connected else None,
            dimension=_nonempty(solver.get("dimension")) if connected else None,
            legacy_session_id=legacy,
            mcp_server_epoch_id=_nonempty(status.get("mcp_server_epoch_id")),
            connection_generation=(status["connection_generation"] if
                type(status.get("connection_generation")) is int and status["connection_generation"] >= 0 else None),
            loaded_data_identity=_nonempty(status.get('loaded_data_identity')) if connected else None,
        )

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("legacy_session_id", None)  # An untrusted MCP alias may be a connection token.
        return data


def continuity_error(previous: SessionObservation | None, current: SessionObservation, *, fresh_controlled: bool = False) -> str | None:
    if current.connected is not True:
        return "Fluent session connection is not confirmed"
    if current.identity_status == "CONFLICT" and not fresh_controlled:
        return "MCP returned conflicting Fluent session identities"
    if previous and previous.mcp_server_epoch_id and current.mcp_server_epoch_id != previous.mcp_server_epoch_id:
        return "MCP server epoch changed or became unavailable"
    if previous and previous.connection_generation is not None and current.connection_generation != previous.connection_generation:
        return "Fluent connection generation changed or became unavailable"
    if fresh_controlled:
        # Direct identities are audit-only for acknowledged fresh reloads.
        # Strict recovery retains every existing check below.
        return None
    if previous and previous.fluent_session_id and current.fluent_session_id != previous.fluent_session_id:
        return "Fluent session identity changed or became unavailable"
    if previous and previous.case_identity and current.case_identity and current.case_identity != previous.case_identity:
        return "Active Case identity changed"
    if previous and previous.mesh_identity and current.mesh_identity and current.mesh_identity != previous.mesh_identity:
        return "Mesh identity changed"
    if previous and previous.case_identity_status == "VERIFIED":
        if current.case_identity_status != "VERIFIED":
            return "Verified active Case identity became unavailable"
        if (current.case_identity != previous.case_identity
                or current.case_file_sha256 != previous.case_file_sha256
                or current.case_fingerprint != previous.case_fingerprint):
            return "Active Case identity changed"
    if previous and previous.mesh_identity_status == "VERIFIED":
        if current.mesh_identity_status != "VERIFIED":
            return "Verified mesh identity became unavailable"
        if current.mesh_identity != previous.mesh_identity:
            return "Mesh identity changed"
    return None
