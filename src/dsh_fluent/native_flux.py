# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Structured Fluent flux components, independent of Case or boundary names.

Flux compute's unsuffixed value is Net, not necessarily the selected boundary
quantity. Native ``(without-sources)`` and source entries are retained verbatim;
this module never parses solver prose or guesses a source value.
"""
from __future__ import annotations

import math
from typing import Any


def boundary_flux_report(raw: Any, name: str) -> dict[str, Any]:
    from .codegen import normalize_computed_reports

    merged = {}
    for item in raw if isinstance(raw, list) else [raw]:
        if isinstance(item, dict):
            for key, value in item.items():
                if key in merged and merged[key] != value:
                    raise ValueError(f"Conflicting native flux component: {key}")
                merged[key] = value
    boundary_key = name + "(without-sources)"
    source_keys = sorted(k for k in merged if isinstance(k, str)
                         and k.startswith(name + "(") and k.endswith(")")
                         and k != boundary_key)
    if source_keys and boundary_key not in merged:
        raise ValueError(f"Native sources exist but boundary flux is missing: {name}")
    selected = boundary_key if boundary_key in merged else name
    components = normalize_computed_reports(merged, {name, selected, *source_keys})
    if any(not math.isfinite(v['value']) for v in components.values()):
        raise ValueError(f"Nonfinite native flux component: {name}")
    units = {v['unit'] for v in components.values() if v['unit'] is not None}
    if len(units) > 1:
        raise ValueError(f"Incompatible native flux component units: {name}")
    result = dict(components[selected])
    result.update(flux_component="boundary", native_return_key=selected,
                  native_net=components[name],
                  native_sources={k[len(name)+1:-1]: components[k] for k in source_keys})
    return result


def net_flux_report(raw: Any, name: str) -> dict[str, Any]:
    """Preserve both native boundary/source evidence while selecting Net."""
    boundary = boundary_flux_report(raw, name)
    return {**boundary, **boundary['native_net'], 'flux_component': 'net',
            'native_return_key': name,
            'native_boundary': {'value': boundary['value'], 'unit': boundary['unit']}}
