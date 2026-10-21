# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Server-owned physical knowledge. No runtime web lookup or arbitrary evaluation."""
from __future__ import annotations

import hashlib
import json
from enum import StrEnum

from pydantic import Field

from .schema import (NumericRange, PermittedUse, StrictContract, VerificationStatus)


class RelationType(StrEnum):
    QUALITATIVE_TREND = "QUALITATIVE_TREND"
    CORRELATION = "CORRELATION"
    BOUNDED_RULE = "BOUNDED_RULE"
    CASE_FAMILY_PRIOR = "CASE_FAMILY_PRIOR"


class ApplicabilityStatus(StrEnum):
    APPLICABLE = "APPLICABLE"
    CONDITIONAL = "CONDITIONAL"
    INSUFFICIENT = "INSUFFICIENT"
    NOT_APPLICABLE = "NOT_APPLICABLE"


class PhysicsRelation(StrictContract):
    relation_id: str = Field(min_length=1)
    version: str = Field(min_length=1)
    relation_type: RelationType
    variables: list[str] = Field(min_length=1)
    variable_semantics: list[str] = Field(default_factory=list)
    objective_semantics: list[str] = Field(default_factory=list)
    objective_or_metric: list[str] = Field(min_length=1)
    objective_direction: str = "minimize"
    required_inputs: dict[str, str] = Field(default_factory=dict)  # feature -> unit
    geometry_conditions: dict[str, object] = Field(default_factory=dict)
    boundary_conditions: dict[str, object] = Field(default_factory=dict)
    fixed_conditions: list[str] = Field(default_factory=list)
    validity_domain: dict[str, NumericRange] = Field(default_factory=dict)
    parameter_domain: NumericRange
    equation_or_rule: str = Field(min_length=1)  # documentation, never executed
    source_reference: str = Field(min_length=1)
    uncertainty: list[str] = Field(min_length=1)
    maximum_permitted_use: PermittedUse
    notes: list[str] = Field(default_factory=list)
    # Optional server-reviewed evidence about excluded regions, not an LLM claim.
    restriction_range: NumericRange | None = None
    exclusion_basis: str | None = None
    high_potential_domain: NumericRange | None = None
    evaluator: str | None = None


class ApplicabilityResult(StrictContract):
    relation_id: str
    version: str
    applicability_status: ApplicabilityStatus
    missing_inputs: list[str]
    violated_conditions: list[str]
    verified_conditions: list[str]
    checks_not_required: list[str]
    applicable_domain: NumericRange | None
    effective_permitted_use: PermittedUse


def effusion_relation_specification():
    """Conservative specification, not an angle-optimum or exclusion rule.

    The official tutorial establishes the model, not an angle performance law.
    The cited NASA benchmark has one angle and a different flow/geometry.
    Therefore this production entry cannot authorize bias or restriction.
    """
    return PhysicsRelation(
        relation_id="effusion_hole_inclination_effect", version="1",
        relation_type="QUALITATIVE_TREND", variables=["effusion_hole_angle"],
        variable_semantics=["effusion_hole_angle"], objective_semantics=["wall_temperature"],
        objective_or_metric=["wall_area_mean_temperature", "wall_maximum_temperature"],
        objective_direction="minimize",
        required_inputs={"effusion_density_ratio": "dimensionless", "effusion_blowing_ratio": "dimensionless",
                         "effusion_momentum_ratio": "dimensionless", "effusion_hole_diameter": "m",
                         "effusion_pitch_over_diameter": "dimensionless", "effusion_length_over_diameter": "dimensionless"},
        geometry_conditions={"effusion/35_hole_mapping_verified": True, "effusion/azimuth_frozen": True,
                             "effusion/local_tangent_convention_verified": True},
        boundary_conditions={"effusion/target_temperature_definition_verified": True,
                             "effusion/pressure_driven_coupled_flow_verified": True},
        fixed_conditions=["hole_positions", "hole_diameters", "azimuth", "mesh", "FGM", "DPM",
                          "materials", "main_flow_conditions", "coolant_conditions", "combustion_setup"],
        parameter_domain=NumericRange(lower=0.000001, upper=89.999999, unit="deg"),
        equation_or_rule="Inclination changes normal/tangential axis components and may alter coolant attachment/mixing. No universal monotone wall-temperature trend or optimum is established.",
        source_reference=("Ansys Fluent 2026R1 Tutorial Chapter20 and User Guide 8.4.16: "
            "https://ansyshelp.ansys.com/public/Views/Secured/corp/v261/en/flu_tg/flu_tg_effusion_cooling.html ; "
            "https://ansyshelp.ansys.com/public/Views/Secured/corp/v261/en/flu_ug/flu_ug_bcs_sec_bound_cond.html ; "
            "NASA E-662718, 2014, single-angle flat-plate transfer limitations: https://ntrs.nasa.gov/citations/20150006746"),
        uncertainty=["No matched quantitative angle sweep", "Pressure-driven coolant flow may vary with axis changes",
                     "Flat-plate adiabatic effectiveness cannot substitute for reacting curved-wall temperature"],
        maximum_permitted_use="EXPLANATION_ONLY",
        notes=["Geometric parameter domain is not an approved engineering feasible range.",
               "Effectiveness maximization requires a separately reviewed objective-direction specification.",
               "A 30-degree benchmark geometry is not evidence that 30 degrees is optimal."],
    )


def _default_relations():
    source = "NPTEL Heat Transfer, Module 4, lecture 16, section 4.3: https://archive.nptel.ac.in/content/storage2/courses/103103032/module4/lec16/2.html"
    return [PhysicsRelation(
        relation_id="forced_convection_velocity", version="1",
        relation_type="QUALITATIVE_TREND", variables=["inlet_velocity"],
        variable_semantics=["velocity"], objective_semantics=["temperature"],
        objective_or_metric=["minimize temperature", "solid_max_temperature"],
        required_inputs={"velocity_scale": "m/s", "thermal_load": "W"},
        geometry_conditions={"context/geometry_class": "simple_forced_convection",
                             "context/convection_controls_target": True},
        boundary_conditions={"context/imposed_velocity": True,
                             "context/unchanged_flow_path": True},
        fixed_conditions=["heat_load", "geometry", "materials", "inlet_temperature"],
        parameter_domain=NumericRange(lower=0.000001, upper=100, unit="m/s"),
        equation_or_rule="At fixed load and flow path, increased forced flow can increase convection. A warmer/cooler local hotspot is not guaranteed.",
        source_reference=source,
        uncertainty=["Qualitative engineering transfer to a solid temperature target; no calibrated error or optimum"],
        maximum_permitted_use="WARM_START",
        notes=["Upper-half exploration is a disclosed heuristic, not a source-derived optimum.",
               "Does not apply to inlet_angle or a fan curve treated as known flow."],
    ), PhysicsRelation(
        relation_id="dittus_boelter_heating", version="1", relation_type="CORRELATION",
        variables=["inlet_velocity"], objective_or_metric=["nusselt_number"],
        variable_semantics=["velocity"], objective_semantics=["nusselt_number"],
        objective_direction="maximize",
        required_inputs={"reynolds_number": "dimensionless", "prandtl_number": "dimensionless",
                         "velocity_scale": "m/s"},
        geometry_conditions={"context/smooth_fully_developed_tube": True,
                             "context/length_over_diameter_gt_10": True},
        boundary_conditions={"context/fluid_is_heated": True,
                             "context/modest_property_variation": True,
                             "context/properties_evaluated_at_bulk_temperature": True},
        fixed_conditions=["geometry", "materials"],
        validity_domain={"reynolds_number": NumericRange(lower=10000, upper=1e7, unit="dimensionless"),
                         "prandtl_number": NumericRange(lower=0.7, upper=160, unit="dimensionless")},
        parameter_domain=NumericRange(lower=0.000001, upper=100, unit="m/s"),
        equation_or_rule="Nu = 0.023 Re^0.8 Pr^0.4 (fluid heating)", evaluator="dittus_boelter_heating",
        source_reference=source, uncertainty=["Empirical smooth-tube correlation; no mapping from Nu to solid Tmax"],
        maximum_permitted_use="EXPLANATION_ONLY",
        notes=["Implementation caps Re at 1e7 conservatively; all Re/Pr conditions must cover proposed domain."],
    ), effusion_relation_specification()]


class PhysicsRelationRegistry:
    def __init__(self, relations=None):
        self._relations = {}
        for relation in _default_relations() if relations is None else relations:
            self.register(relation)

    def register(self, relation: PhysicsRelation):
        item = PhysicsRelation.model_validate(relation.model_dump()).model_copy(deep=True)
        if item.relation_id in self._relations:
            raise ValueError("Duplicate relation ID; create a new registry/version")
        if item.evaluator not in (None, "dittus_boelter_heating"):
            raise ValueError("Evaluator is not in the server allowlist")
        if item.relation_type == RelationType.QUALITATIVE_TREND and item.maximum_permitted_use == PermittedUse.RANGE_RESTRICTION:
            raise ValueError("Qualitative trend cannot authorize RANGE_RESTRICTION")
        if item.restriction_range and (not item.parameter_domain.contains(item.restriction_range) or not item.exclusion_basis):
            raise ValueError("Restriction requires explicit domain and exclusion evidence")
        if any(key not in item.required_inputs or bounds.unit != item.required_inputs[key]
               for key, bounds in item.validity_domain.items()):
            raise ValueError("Validity domains require typed registered inputs")
        if item.high_potential_domain and (not item.parameter_domain.contains(item.high_potential_domain)
                or not item.exclusion_basis or item.relation_type == RelationType.QUALITATIVE_TREND):
            raise ValueError("High-potential domain requires separate reviewed predictive evidence")
        self._relations[item.relation_id] = item

    def get(self, relation_id, version):
        item = self._relations.get(relation_id)
        if item is None or item.version != version:
            raise ValueError("Relation missing or version mismatch: " + relation_id)
        return item.model_copy(deep=True)

    @property
    def digest(self):
        # Empty additive semantic metadata does not alter legacy registry bytes.
        return hashlib.sha256(json.dumps([{k: v for k, v in self._relations[key].model_dump(mode="json").items()
            if k not in ('variable_semantics', 'objective_semantics')}
            for key in sorted(self._relations)], sort_keys=True).encode()).hexdigest()

    def entries(self):
        return [self._relations[key].model_copy(deep=True) for key in sorted(self._relations)]

    def candidates(self, profile, features, variable, intent, feasible_range):
        candidates = []
        for item in self._relations.values():
            if variable not in item.variables:
                continue
            checker = ApplicabilityChecker()
            check = checker.check(item, profile, features, variable, intent, feasible_range)
            value, reason = None, None
            if item.evaluator:
                try:
                    value = checker.evaluate(item, check, features)
                except ValueError as exc:
                    reason = str(exc)
            candidates.append({"relation": item.model_dump(mode="json"),
                "applicability": check.model_dump(mode="json"),
                "deterministic_evaluation": {"knowledge_kind": "DERIVED_FEATURE", "value": value,
                    "unit": "dimensionless" if item.evaluator == "dittus_boelter_heating" else None,
                    "unavailable_reason": reason}})
        return candidates


class ApplicabilityChecker:
    def check(self, relation, profile, features, variable, intent, feasible_range):
        missing, violated, verified, unused = [], [], [], []
        if variable not in relation.variables:
            violated.append("variable semantics")
        if intent.objective not in relation.objective_or_metric or intent.objective_direction != relation.objective_direction:
            violated.append("objective semantics/direction")
        if features.profile_version != profile.profile_version:
            violated.append("stale features")
        for label, conditions in (("geometry", relation.geometry_conditions), ("boundary", relation.boundary_conditions)):
            if not conditions:
                unused.append(label)
            for key, expected in conditions.items():
                fact = profile.readbacks.get(key)
                if (fact is None or fact.verification != VerificationStatus.VERIFIED
                        or fact.profile_version != profile.profile_version or not fact.source):
                    missing.append(key)
                elif fact.value != expected:
                    violated.append(key)
                else:
                    verified.append(key)
        for key in relation.fixed_conditions:
            if key not in intent.fixed_conditions:
                missing.append("fixed condition: " + key)
            else:
                verified.append("fixed condition: " + key)
        domain = None
        if feasible_range.unit != relation.parameter_domain.unit:
            violated.append("parameter unit")
        else:
            low, high = max(feasible_range.lower, relation.parameter_domain.lower), min(feasible_range.upper, relation.parameter_domain.upper)
            if low <= high:
                domain = NumericRange(lower=low, upper=high, unit=feasible_range.unit)
            else:
                violated.append("parameter domain")
        for key, unit in relation.required_inputs.items():
            fact = features.features.get(key)
            if (fact is None or fact.value is None or fact.verification != VerificationStatus.VERIFIED
                    or fact.unit != unit or isinstance(fact.value, bool)
                    or not isinstance(fact.value, (int, float))):
                missing.append(key)
                continue
            verified.append(key)
            valid = relation.validity_domain.get(key)
            if valid:
                if key == "reynolds_number" and variable == "inlet_velocity":
                    velocity = features.features.get("velocity_scale")
                    if velocity is None or not isinstance(velocity.value, (float, int)) or velocity.value <= 0:
                        missing.append("velocity_scale for domain coverage")
                    elif domain:
                        scale = fact.value / velocity.value
                        lo, hi = max(domain.lower, valid.lower / scale), min(domain.upper, valid.upper / scale)
                        if lo <= hi:
                            domain = NumericRange(lower=lo, upper=hi, unit=domain.unit)
                        else:
                            violated.append("Re outside domain throughout feasible range")
                elif not valid.lower <= fact.value <= valid.upper:
                    violated.append(key + " validity domain")
        for key in ("reynolds_number", "prandtl_number"):
            if key not in relation.required_inputs:
                unused.append(key)
        status = (ApplicabilityStatus.NOT_APPLICABLE if violated else ApplicabilityStatus.INSUFFICIENT if missing
                  else ApplicabilityStatus.CONDITIONAL if domain != feasible_range else ApplicabilityStatus.APPLICABLE)
        use = relation.maximum_permitted_use
        if missing or violated:
            use = PermittedUse.EXPLANATION_ONLY
        elif status == ApplicabilityStatus.CONDITIONAL and use == PermittedUse.RANGE_RESTRICTION:
            use = PermittedUse.WARM_START  # Uncovered does not mean excludable.
        return ApplicabilityResult(relation_id=relation.relation_id, version=relation.version,
            applicability_status=status, missing_inputs=missing, violated_conditions=violated,
            verified_conditions=verified, checks_not_required=unused, applicable_domain=domain,
            effective_permitted_use=use)

    def evaluate(self, relation, result, features):
        if result.applicability_status != ApplicabilityStatus.APPLICABLE:
            raise ValueError("Quantitative evaluation requires applicable inputs and domain")
        if result.relation_id != relation.relation_id or result.version != relation.version:
            raise ValueError("Evaluation relation/version mismatch")
        for key, unit in relation.required_inputs.items():
            feature = features.features.get(key)
            if (feature is None or feature.verification != VerificationStatus.VERIFIED or feature.unit != unit
                    or isinstance(feature.value, bool) or not isinstance(feature.value, (int, float))):
                raise ValueError("Quantitative evaluation is missing required input: " + key)
            domain = relation.validity_domain.get(key)
            if domain and not domain.lower <= feature.value <= domain.upper:
                raise ValueError("Current-point evaluation outside correlation validity domain")
        if relation.evaluator == "dittus_boelter_heating":
            return 0.023 * features.features["reynolds_number"].value ** 0.8 * features.features["prandtl_number"].value ** 0.4
        raise ValueError("No registered deterministic evaluator")
