# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Bounded diagnostic evidence from generic Fluent stdout, never a solver policy.

Residual display values are not assumed normalized. DPM staggering messages
describe retries, not final particle losses; never sum them or infer a mass rate.
"""
from __future__ import annotations

import hashlib
import math
import re

_ROW = re.compile(r"^\s*(\d+)\s+(.*)$")
_COUNTS = re.compile(r"^number tracked\s*=\s*\d+", re.I)
_PAIR = re.compile(r"([A-Za-z][A-Za-z -]*?)\s*=\s*(\d+)")


def diagnose_stdout(stdout: str, *, cold_iterations: int | None = None,
                    max_rows: int = 20000, max_events: int = 2000) -> dict:
    if not 1 <= max_rows <= 100000 or not 1 <= max_events <= 10000:
        raise ValueError("Diagnostic bounds out of range")
    if cold_iterations is not None and (type(cold_iterations) is not int or cold_iterations < 1):
        raise ValueError("Cold phase boundary must be a positive approved count")
    raw = stdout.encode("utf-8")
    if len(raw) > 16 * 1024 * 1024:
        raise ValueError("Solver diagnostic input exceeds 16 MiB")
    result = {"version": 1, "source": "solver_stdout", "source_sha256": hashlib.sha256(raw).hexdigest(),
              "source_hash_scope": "utf8_stdout_string_not_necessarily_persisted_file_bytes",
              "read_only": True, "changes_gate": False, "truncated": False,
              "residual_normalization": "UNKNOWN_REQUIRE_NATIVE_MONITOR_CONFIGURATION",
              "phase_source": "approved_cold_iteration_boundary" if cold_iterations else "UNKNOWN",
              "residual_rows": [], "dpm_events": [], "warnings": [],
              "particle_mass_accounting": "NOT_PROVEN_BY_TRACKING_COUNTS",
              "cross_trial_comparability": "NOT_PROVEN"}
    columns = None
    previous_iteration = None
    pending = []
    for line_number, line in enumerate(stdout.splitlines(), 1):
        text = line.strip()
        if text.startswith("iter ") and "time/iter" in text.split():
            header = text.split()
            columns = header[1:header.index("time/iter")]
            continue
        is_dpm = (text.startswith("DPM Iteration") or _COUNTS.match(text) or
                  (text.startswith("Injection ") and "lost outside the domain" in text) or
                  ("less injected mass" in text.lower()))
        if is_dpm:
            if len(result["dpm_events"]) < max_events:
                event = {"line": line_number, "raw": text[:2048],
                         "after_iteration": previous_iteration, "before_iteration": None}
                if _COUNTS.match(text):
                    event["native_counts"] = {key.strip(): int(value) for key, value in _PAIR.findall(text)}
                result["dpm_events"].append(event)
                pending.append(event)
            else:
                result["truncated"] = True
        if not columns:
            continue
        match = _ROW.match(line)
        if not match:
            continue
        tokens = match.group(2).split()
        if len(tokens) < len(columns):
            continue
        try:
            values = [float(token) for token in tokens[:len(columns)]]
        except ValueError:
            continue
        if not all(math.isfinite(value) and value >= 0 for value in values):
            if len(result["warnings"]) < 100:
                result["warnings"].append({"line": line_number, "error": "invalid_residual_row"})
            continue
        iteration = int(match.group(1))
        for event in pending:
            event["before_iteration"] = iteration
        pending.clear()
        row = {"line": line_number, "iteration": iteration, "values": dict(zip(columns, values)),
               "phase": ("cold" if iteration <= cold_iterations else "reacting") if cold_iterations else "UNKNOWN",
               "repeated_index": previous_iteration == iteration}
        if len(result["residual_rows"]) < max_rows:
            result["residual_rows"].append(row)
        else:
            result["truncated"] = True
        previous_iteration = iteration
    return result
