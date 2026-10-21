# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Bounded SDK readbacks for numerical diagnosis, never a write capability.

Only documented Settings child nodes are traversed. Commands, queries,
initialization, patching and iteration are deliberately never executed.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any

ROOTS = (
    ("solution", "methods"),
    ("solution", "controls"),
    ("solution", "monitor"),
    ("solution", "run_calculation", "pseudo_time_settings"),
    ("setup", "models", "discrete_phase", "general_settings"),
    ("setup", "models", "discrete_phase", "numerics"),
    ("setup", "models", "discrete_phase", "tracking"),
)


def snapshot(solver: Any, *, max_nodes: int = 512, max_depth: int = 8) -> dict:
    if not 16 <= max_nodes <= 4096 or not 1 <= max_depth <= 12:
        raise ValueError("Diagnostic traversal bounds out of range")
    result = {
        "version": 1, "read_only": True, "writes_authorized": False,
        "scope": "active_public_settings_numerics_and_monitor_configuration_not_complete_solver_diagnosis",
        "records": [], "warnings": [], "truncated": False,
        "residual_history": "NOT_COLLECTED_CONFIGURATION_IS_NOT_HISTORY",
        "dpm_particle_accounting": "NOT_COLLECTED_SETTINGS_ARE_NOT_TRACKING_RESULTS",
        "direct_session_case_mesh_identity": "NOT_PROVEN_BY_NUMERICAL_CONFIGURATION",
    }

    def visit(node, path, depth):
        if len(result["records"]) >= max_nodes:
            result["truncated"] = True
            return
        row = {"path": path, "source": "native_settings_readback", "write_capability": False}
        result["records"].append(row)
        try:
            row["active"] = node.is_active()
            if row["active"] is not True:
                return
            children = list(getattr(node, "child_names", ()))
            if children:
                row["node_type"] = "group"
                if depth >= max_depth:
                    row["truncated"] = result["truncated"] = True
                    return
                for name in children:
                    if len(result["records"]) >= max_nodes:
                        result["truncated"] = True
                        break
                    try:
                        visit(getattr(node, name), path + "." + name, depth + 1)
                    except Exception as exc:
                        result["warnings"].append({"path": path + "." + name, "error": str(exc)[:240]})
                return
            row["node_type"] = "leaf_or_collection"
            row["value"] = node.get_state()
            row["metadata"] = node.get_attrs(["active?", "read-only?", "allowed-values", "min", "max"])
            # Missing runtime range/editability is unknown, never inferred.
            if len(json.dumps(row, allow_nan=False).encode()) > 16384:
                raise ValueError("Diagnostic record exceeds bounded 16 KiB payload")
        except Exception as exc:
            row.pop("value", None)
            row.pop("metadata", None)
            row["error"] = str(exc)[:240]
            result["warnings"].append({"path": path, "error": row["error"]})

    for components in ROOTS:
        try:
            node = solver.settings
            for name in components:
                node = getattr(node, name)
            visit(node, ".".join(components), 0)
        except Exception as exc:
            result["warnings"].append({"path": ".".join(components), "error": str(exc)[:240]})
    canonical = json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False)
    result["snapshot_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    return result
