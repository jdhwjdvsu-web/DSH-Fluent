# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Conservative, read-only enrichment for PyFluent MCP session_status."""

from __future__ import annotations

import asyncio
from typing import Any

from .history import utc_now


def _safe_solver_details(solver: Any) -> dict[str, Any]:
    """Only call established read-only PyFluent accessors; never infer identity."""
    details: dict[str, Any] = {"fluent_version": None, "dimension": None, "mode": None}
    try:
        details["fluent_version"] = str(solver.get_fluent_version())
    except Exception:
        pass
    try:
        two_dim = solver.settings.setup.general.solver.two_dim_space.is_active()
        if isinstance(two_dim, bool):
            details["dimension"] = "2D" if two_dim else "3D"
    except Exception:
        pass
    try:
        value = solver.settings.setup.general.solver.type.get_state()
        if isinstance(value, str) and value.strip():
            details["mode"] = value.strip()
    except Exception:
        pass
    return details


async def observe_mcp_session(base_status: Any, backend: Any | None = None) -> dict[str, Any]:
    """Keep upstream fields and add only facts available from live read-only APIs.

    The installed ansys-fluent-mcp 0.4.0 does not expose a stable Fluent ID,
    loaded Case identity, or mesh revision. Launch arguments, PID, MCP endpoint,
    and the logging session UUID are deliberately not substituted for them.
    """
    raw = base_status.model_dump(mode="json") if hasattr(base_status, "model_dump") else dict(base_status)
    connected = raw.get("connected") is True
    output = {
        **raw,
        "fluent_session_id": None,
        "session_id": None,  # compatibility field, not an MCP connection ID
        "session_identity_status": "UNAVAILABLE",
        "session_identity_source": None,
        "fluent_version": None,
        "active_case": {
            "path": None, "identity": None, "case_file_sha256": None,
            "fingerprint": None, "status": "UNKNOWN",
        },
        "loaded_data_identity": None,
        "mesh": {"identity": None, "status": "UNKNOWN"},
        "solver": {"dimension": None, "mode": None},
        "physical_model_signature": None,
        "observed_at": utc_now(),
    }
    if not connected or backend is None:
        return output
    pyfluent = getattr(backend, "_pyfluent", backend)
    lock = getattr(pyfluent, "_lock", None)
    if lock is None:
        return output
    try:
        await asyncio.wait_for(lock.acquire(), timeout=0.1)
    except asyncio.TimeoutError:
        return output
    try:
        solver = getattr(pyfluent, "_solver", None)
        if solver is not None:
            details = await asyncio.to_thread(_safe_solver_details, solver)
            output["fluent_version"] = details["fluent_version"]
            output["solver"] = {"dimension": details["dimension"], "mode": details["mode"]}
    finally:
        lock.release()
    return output
