# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Deterministic physical features from verified ModelProfile readbacks."""

from __future__ import annotations

import math

from .schema import (
    EvidenceRef,
    EvidenceStatus,
    FeatureObservation,
    ModelProfile,
    PhysicsFeatures,
    VerificationStatus,
)


_RULE_UNITS = {
    "velocity": "m/s",
    "hydraulic_diameter": "m",
    "density": "kg/m³",
    "viscosity": "Pa·s",
    "thermal_conductivity": "W/(m·K)",
    "specific_heat": "J/(kg·K)",
}


def _finite_positive(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) and number > 0 else None


def _read(profile: ModelProfile, key: str, rule_id: str | None, unit: str) -> tuple[float | None, EvidenceRef | None]:
    observed = profile.readbacks.get(key)
    if (observed is not None and observed.verification == VerificationStatus.VERIFIED
            and observed.profile_version in (None, profile.profile_version) and observed.unit == unit
            and (observed.source or observed.evidence)
            and (not observed.definition or observed.evaluation_conditions)):
        number = _finite_positive(observed.value)
        if number is not None:
            return number, EvidenceRef(
                source_type="model_readback", source_id=key, fact=f"{key}={number} {unit}",
                profile_version=profile.profile_version, verification=VerificationStatus.VERIFIED,
            )
    if rule_id is not None:
        matches = [item for item in profile.parameters if item.get("rule_id") == rule_id]
        # Multiple zones are not collapsed into an unjustified single scale.
        if (len(matches) == 1 and _RULE_UNITS.get(rule_id) == unit
                and (profile.verification == VerificationStatus.VERIFIED or
                     matches[0].get("verification") == "VERIFIED")
                and matches[0].get("source")
                and matches[0].get("profile_version") in (None, profile.profile_version)
                and matches[0].get("verification", "VERIFIED") == "VERIFIED"):
            number = _finite_positive(matches[0].get("value"))
            if number is not None:
                return number, EvidenceRef(
                    source_type="model_readback",
                    source_id=str(matches[0].get("object_name") or rule_id),
                    fact=f"{rule_id}={number} {unit}",
                    profile_version=profile.profile_version,
                    verification=VerificationStatus.VERIFIED,
                )
    return None, None


def _observation(
    value: float | None, unit: str, refs: list[EvidenceRef | None], missing: list[str]
) -> FeatureObservation:
    evidence = [item for item in refs if item is not None]
    return FeatureObservation(
        value=value,
        unit=unit,
        evidence=evidence,
        evidence_status=EvidenceStatus.SUPPORTED if value is not None else EvidenceStatus.INSUFFICIENT,
        missing_information=[] if value is not None else missing,
        verification=VerificationStatus.VERIFIED if value is not None else VerificationStatus.UNKNOWN,
        knowledge_kind="DERIVED_FEATURE",
    )


class PhysicsFeatureExtractor:
    """Compute only quantities whose inputs and units are directly evidenced."""

    def extract(self, profile: ModelProfile) -> PhysicsFeatures:
        density, density_ref = _read(profile, "density_kg_m3", "density", "kg/m³")
        viscosity, viscosity_ref = _read(profile, "dynamic_viscosity_Pa_s", "viscosity", "Pa·s")
        velocity, velocity_ref = _read(profile, "velocity_m_s", "velocity", "m/s")
        length, length_ref = _read(profile, "hydraulic_diameter_m", "hydraulic_diameter", "m")
        inlet_area, inlet_area_ref = _read(profile, "inlet_area_m2", None, "m²")
        transfer_area, transfer_area_ref = _read(profile, "heat_transfer_area_m2", None, "m²")
        thermal_load, thermal_ref = _read(profile, "thermal_load_W", None, "W")
        cp, cp_ref = _read(profile, "specific_heat_J_kg_K", "specific_heat", "J/(kg·K)")
        conductivity, k_ref = _read(profile, "thermal_conductivity_W_m_K", "thermal_conductivity", "W/(m·K)")
        def shared_object(rule_ids):
            names = {item.get("object_name") for item in profile.parameters if item.get("rule_id") in rule_ids}
            return len(names) <= 1
        if not shared_object({"velocity", "hydraulic_diameter"}):
            length, length_ref = None, None
        if not shared_object({"density", "viscosity", "specific_heat", "thermal_conductivity"}):
            density, viscosity, cp, conductivity = None, None, None, None
        flow_context = profile.readbacks.get("uniform_normal_single_inlet")
        flow_valid = bool(flow_context and flow_context.value is True
                          and flow_context.verification == VerificationStatus.VERIFIED
                          and (flow_context.source or flow_context.evidence)
                          and flow_context.profile_version in (None, profile.profile_version)
                          and len([b for b in profile.boundary_zones if "inlet" in b.get("type", "")]) == 1)
        load_fact = profile.readbacks.get("thermal_load_W")
        area_fact = profile.readbacks.get("heat_transfer_area_m2")
        flux_valid = bool(load_fact and area_fact and load_fact.object_id
                          and load_fact.object_id == area_fact.object_id)
        if thermal_load is None and len(profile.heat_sources) == 1:
            candidate = profile.heat_sources[0]
            if (candidate.get("unit") == "W" and candidate.get("verification") == "VERIFIED"
                    and candidate.get("zone") and candidate.get("source")
                    and candidate.get("profile_version") in (None, profile.profile_version)):
                thermal_load = _finite_positive(candidate.get("value"))
                if thermal_load is not None:
                    thermal_ref = EvidenceRef(
                        source_type="model_readback", source_id=str(candidate.get("name") or "heat_source"),
                        fact=f"heat source={thermal_load} W", profile_version=profile.profile_version,
                        verification=VerificationStatus.VERIFIED,
                    )
        features = {
            "velocity_scale": _observation(velocity, "m/s", [velocity_ref], ["verified inlet velocity"]),
            "characteristic_length": _observation(length, "m", [length_ref], ["verified hydraulic diameter or characteristic length"]),
            "thermal_load": _observation(thermal_load, "W", [thermal_ref], ["verified heat-source power"]),
            "reynolds_number": _observation(
                density * velocity * length / viscosity
                if None not in (density, velocity, length, viscosity) else None,
                "dimensionless", [density_ref, velocity_ref, length_ref, viscosity_ref],
                [name for name, value in (
                    ("density", density), ("velocity", velocity),
                    ("characteristic length", length), ("dynamic viscosity", viscosity),
                ) if value is None],
            ),
            "mass_flow": _observation(
                density * velocity * inlet_area if flow_valid and None not in (density, velocity, inlet_area) else None,
                "kg/s", [density_ref, velocity_ref, inlet_area_ref],
                [name for name, value in (
                    ("density", density), ("velocity", velocity), ("inlet area", inlet_area),
                ) if value is None] + ([] if flow_valid else ["verified uniform normal flow at a single inlet"]),
            ),
            "heat_flux": _observation(
                thermal_load / transfer_area if flux_valid and None not in (thermal_load, transfer_area) else None,
                "W/m²", [thermal_ref, transfer_area_ref],
                [name for name, value in (
                    ("thermal load", thermal_load), ("heat-transfer area", transfer_area),
                ) if value is None] + ([] if flux_valid else ["heat load and transfer area for the same object"]),
            ),
        }
        features["prandtl_number"] = _observation(
            cp * viscosity / conductivity if None not in (cp, viscosity, conductivity) else None,
            "dimensionless", [cp_ref, viscosity_ref, k_ref],
            [key for key, value in (("specific heat", cp), ("dynamic viscosity", viscosity),
                                    ("thermal conductivity", conductivity)) if value is None],
        )
        re_value = features["reynolds_number"].value
        pr_value = features["prandtl_number"].value
        features["peclet_number"] = _observation(
            re_value * pr_value if re_value is not None and pr_value is not None else None,
            "dimensionless", [density_ref, velocity_ref, length_ref, cp_ref, k_ref],
            ["consistent Reynolds and Prandtl inputs"] if re_value is None or pr_value is None else [],
        )
        for name, unit in (
            ("nusselt_number", "dimensionless"), ("grashof_number", "dimensionless"),
            ("rayleigh_number", "dimensionless"), ("pressure_scale", "Pa"),
            ("thermal_resistance", "K/W"),
        ):
            features[name] = _observation(None, unit, [], [f"{name} inputs and validated correlation unavailable"])
        # Preserve independent material Pr values and inlet scales instead of merging them.
        for material in profile.materials:
            name = material.get("name")
            if material.get("type") != "fluid":
                continue
            values = [_read(profile, f"parameters/fluid/{name}/{rule}", None, unit)
                      for rule, unit in (("specific_heat", "J/(kg·K)"), ("viscosity", "Pa·s"),
                                         ("thermal_conductivity", "W/(m·K)"))]
            nums = [v for v, _ in values]
            features[f"materials/{name}/prandtl_number"] = _observation(
                nums[0] * nums[1] / nums[2] if all(v is not None for v in nums) else None,
                "dimensionless", [ref for _, ref in values], ["constant/evaluated cp, viscosity and conductivity for this material"],
            )
        for boundary in profile.boundary_zones:
            if boundary.get("type") != "velocity_inlet":
                continue
            name = boundary.get("name")
            value, ref = _read(profile, f"parameters/velocity_inlet/{name}/velocity", None, "m/s")
            features[f"boundaries/{name}/velocity_scale"] = _observation(value, "m/s", [ref], ["verified velocity for this inlet"])
        # Task-specific immutable definition facts. Unknown flow features remain
        # unknown; this does not infer native solver footprint verification.
        for key, observed in profile.readbacks.items():
            if key.startswith("effusion/feature/"):
                if observed.profile_version != profile.profile_version:
                    raise ValueError("Stale effusion feature provenance")
                if observed.value is not None and (observed.verification != VerificationStatus.VERIFIED
                                                  or not observed.source or not observed.evidence):
                    raise ValueError("Unevidenced effusion feature")
                features[key.removeprefix("effusion/feature/")] = observed.model_copy(deep=True)
        return PhysicsFeatures(profile_version=profile.profile_version, features=features)
