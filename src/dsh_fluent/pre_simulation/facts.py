# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Normalize read-only snapshots without inventing values or evaluating expressions."""
from __future__ import annotations

from .schema import EvidenceRef, FeatureObservation, VerificationStatus
from ..parameter_rules import RULES, scalar_value


def signature_readbacks(signature: dict, version: str) -> dict[str, FeatureObservation]:
    result = {}
    for name, raw in (signature.get("readbacks") or {}).items():
        item = FeatureObservation.model_validate(raw)
        # A source must explicitly attest the value, not merely supply a number.
        if not item.source and not item.evidence:
            item.verification = VerificationStatus.UNVERIFIED
        result[name] = item
    for collection in ("boundaries", "materials", "cell_zones", "heat_sources", "observations"):
        for index, obj in enumerate(signature.get(collection) or []):
            name = str(obj.get("name") or obj.get("object_name") or index)
            key = f"{collection}/{name}"
            if collection == "observations":
                key += "/" + str(obj.get("rule_id", index))
            source = obj.get("source") or f"scanner:{collection}/{name}"
            # Scanner records are definitions, not an evaluated constant property.
            result[key] = FeatureObservation(
                name=key, value=obj, source=source, object_id=name,
                verification=obj.get("verification", "VERIFIED"),
                definition=obj.get("definition") or {},
            )
            if collection == "observations":
                rule = next((r for r in RULES if r.id == obj.get("rule_id") and r.collection == obj.get("collection")), None)
                if rule:
                    value = scalar_value(obj.get("value"), rule)
                    if isinstance(value, (float, int)) and not isinstance(value, bool):
                        scalar_key = f"parameters/{rule.collection}/{name}/{rule.id}"
                        result[scalar_key] = FeatureObservation(
                            name=scalar_key, value=value / rule.scale, unit=rule.unit, source=source, object_id=name,
                            verification=obj.get("verification", "VERIFIED"),
                        )
    for key in ("dimension", "solver_type", "time_regime", "physics", "mesh_summary",
                "mesh_quality", "solver_readbacks", "zone_topology"):
        value = signature.get(key)
        result[key] = FeatureObservation(
            name=key, value=value, source=f"scanner:{key}" if value is not None else None,
            verification="VERIFIED" if value is not None else "UNKNOWN",
            missing_information=[] if value is not None else [f"read-only {key} unavailable"],
        )
    for boundary in signature.get("boundaries") or []:
        name = boundary.get("name")
        for field, unit in (("area", "m²"), ("normal", "dimensionless"),
                            ("position", "m"), ("coordinate_system", None),
                            ("fan_curve_source", None), ("fan_curve_version", None)):
            key = f"boundaries/{name}/{field}"
            if key not in result:
                # Raw Fluent definitions do not automatically establish SI units.
                result[key] = FeatureObservation(name=key, unit=unit, object_id=name,
                    verification="UNKNOWN", missing_information=[f"verified {field} readback with units/source"])
    return reversion_readbacks(result, version)


def reversion_readbacks(readbacks: dict, version: str) -> dict[str, FeatureObservation]:
    result = {}
    for key, raw in readbacks.items():
        item = FeatureObservation.model_validate(raw).model_copy(deep=True)
        item.name = key
        item.profile_version = version
        item.evidence = [ref.model_copy(update={"profile_version": version}) for ref in item.evidence]
        if item.source and not item.evidence:
            item.evidence = [EvidenceRef(
                source_type="model_readback", source_id=key,
                fact=f"Read-only definition from {item.source}; value is preserved in ModelProfile.readbacks[{key!r}]",
                profile_version=version, verification=item.verification,
            )]
        result[key] = item
    return result
