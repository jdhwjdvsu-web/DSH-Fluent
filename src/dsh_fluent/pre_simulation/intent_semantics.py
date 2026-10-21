# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Versioned, deterministic optimization semantics; provenance IDs are excluded."""
from __future__ import annotations

from decimal import Decimal

from ..execution_approval import digest
from .variables import _VARIABLES

INTENT_CANONICALIZATION_VERSION = "1"

# Only exact aliases/conversions with defined dimensions. Unknown units fail closed.
_UNITS = {
    "deg": ("deg", "1"), "degree": ("deg", "1"), "degrees": ("deg", "1"), "°": ("deg", "1"),
    "m": ("m", "1"), "mm": ("m", "0.001"), "cm": ("m", "0.01"),
    "m/s": ("m/s", "1"), "m s^-1": ("m/s", "1"), "mm/s": ("m/s", "0.001"),
    "W": ("W", "1"), "kW": ("W", "1000"), "K": ("K", "1"),
    "Pa": ("Pa", "1"), "kPa": ("Pa", "1000"), "kg/s": ("kg/s", "1"),
    "dimensionless": ("dimensionless", "1"), "1": ("dimensionless", "1"),
}


def normalized_quantity(value, unit):
    if unit not in _UNITS or isinstance(value, bool):
        raise ValueError(f"Unsupported semantic quantity/unit: {unit}")
    canonical_unit, scale = _UNITS[unit]
    number = Decimal(str(value)) * Decimal(scale)
    if not number.is_finite():
        raise ValueError("Semantic quantities must be finite")
    return ("0" if number == 0 else format(number.normalize(), "f")), canonical_unit


def _text(value):
    return " ".join(str(value).split())


def resolve_intent_metric(objective, registry):
    """Match exact catalog identities or bounded catalog-derived labels; no fuzzy/LLM matching."""
    name = _text(objective).casefold()
    found = []
    for metric in registry.metrics.values():
        aliases = {metric.key, metric.label}
        if metric.kind == "volume" and metric.field_name == "temperature" and len(metric.locations) == 1:
            location = metric.locations[0]
            short = {"volume-max": "max", "volume-min": "min", "volume-average": "avg"}.get(metric.report_type)
            if short:
                long = {"max": "maximum", "min": "minimum", "avg": "average"}[short]
                cn = {"max": "最高", "min": "最低", "avg": "平均"}[short]
                aliases.update({f"{location} {short} temperature", f"{location} {long} temperature",
                                f"{location} volume {long} temperature", f"{long} {location} temperature",
                                f"{location}区域{cn}温度"})
        if name in {_text(alias).casefold() for alias in aliases}:
            found.append(metric)
    if len(found) != 1:
        raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: objective has no unique catalog identity")
    return found[0]


def canonicalize_user_intent(intent, *, variable_semantics=None, metric=None, execution_contract=None):
    """Whitelist semantics. None collections mean empty; IDs, text provenance and runtime metadata are ignored.

    Structured V3 constraints/fixed values are included when a separately approved
    execution contract supplies the details absent from the planning UserIntent.
    """
    raw = intent.model_dump(mode="json") if hasattr(intent, "model_dump") else dict(intent)
    bounds = raw.get("hard_bounds") or {}
    variables = sorted(set(raw.get("requested_variables") or []) | set(bounds))
    canonical_variables = []
    for name in variables:
        if name not in bounds or name not in _VARIABLES:
            raise ValueError("USER_INTENT_SEMANTIC_MISMATCH: unknown/unbounded variable")
        bound = bounds[name]
        low, unit = normalized_quantity(bound["lower"], bound["unit"])
        high, _ = normalized_quantity(bound["upper"], bound["unit"])
        canonical_variables.append({"variable": name, "unit": unit, "lower": low, "upper": high,
            "semantic_key": (variable_semantics or {}).get(name, _VARIABLES[name][0])})
    result = {
        "canonicalization_version": INTENT_CANONICALIZATION_VERSION,
        "objective": metric.public_dict() if metric is not None else _text(raw["objective"]),
        "objective_direction": raw.get("objective_direction", "minimize"),
        "variables": canonical_variables,
        "constraints": sorted(_text(x) for x in (raw.get("constraints") or [])),
        "fixed_conditions": sorted(_text(x) for x in (raw.get("fixed_conditions") or [])),
    }
    if metric is not None:
        # Labels/confidence/discovery metadata do not define the executable metric.
        result["objective"] = {k: result["objective"][k] for k in (
            "key", "kind", "report_type", "field_name", "locations", "unit",
            "existing_report_name", "numerator_report", "denominator_report", "epsilon")}
    if execution_contract is not None:
        constraints = []
        for item in execution_contract.constraints:
            value, unit = normalized_quantity(item.value, item.unit)
            constraints.append({"metric_key": item.metric_key, "operator": item.operator, "value": value, "unit": unit})
        fixed = []
        for item in execution_contract.fixed_conditions:
            value, unit = normalized_quantity(item.value, item.unit)
            fixed.append({"name": _text(item.name), "value": value, "unit": unit,
                          "parameter_id": item.parameter_id, "report_id": item.report_id,
                          "evidence_key": item.evidence_key, "verification": item.verification})
        result["execution_constraints"] = sorted(constraints, key=digest)
        result["execution_fixed_conditions"] = sorted(fixed, key=digest)
    return result


def intent_semantic_digest(intent, **kwargs):
    return digest(canonicalize_user_intent(intent, **kwargs))
