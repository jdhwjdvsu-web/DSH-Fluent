# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Deterministic authority between an advisory proposal and an approved search."""
from __future__ import annotations

import math

from .relations import ApplicabilityChecker, ApplicabilityStatus, PhysicsRelationRegistry, RelationType
from .schema import (EvidenceStatus, PermittedUse, PriorApplication, PriorApplicationMode)


_RANK = {PermittedUse.EXPLANATION_ONLY: 0, PermittedUse.WARM_START: 1, PermittedUse.RANGE_RESTRICTION: 2}
_MODE_RANK = {PriorApplicationMode.NONE: 0, PriorApplicationMode.WARM_START: 1, PriorApplicationMode.RESTRICTED_RANGE: 2}


class PriorApplicationPolicy:
    def __init__(self, registry=None):
        self.registry = registry or PhysicsRelationRegistry()

    def apply(self, proposals, profile, features, intent, *, point_budget=3):
        applications, proposed_points = {}, []
        for p in proposals:
            applicable = []
            for relation_id, version in p.supporting_relations.items():
                relation = self.registry.get(relation_id, version)
                if intent is None:
                    raise ValueError("Relation inference requires a frozen objective and intent")
                check = ApplicabilityChecker().check(relation, profile, features, p.variable, intent, p.feasible_range)
                if (check.applicability_status in (ApplicabilityStatus.APPLICABLE, ApplicabilityStatus.CONDITIONAL)
                        and check.applicable_domain and check.applicable_domain.contains(p.recommended_range)):
                    required_facts = set(relation.geometry_conditions) | set(relation.boundary_conditions)
                    cited = {ref.source_id for ref in p.evidence if ref.verification.value == "VERIFIED"}
                    if required_facts - cited:
                        raise ValueError("Relation conditions need traceable physical evidence citations")
                    applicable.append((relation, check))
            effective = max((c.effective_permitted_use for _, c in applicable), key=_RANK.get,
                            default=PermittedUse.EXPLANATION_ONLY)
            if p.evidence_status == EvidenceStatus.PARTIAL and effective == PermittedUse.RANGE_RESTRICTION:
                effective = PermittedUse.WARM_START
            if p.evidence_status == EvidenceStatus.INSUFFICIENT:
                effective = PermittedUse.EXPLANATION_ONLY
            mode = p.requested_application_mode
            advisory = p.recommended_range != p.feasible_range or bool(p.initial_points) or mode != PriorApplicationMode.NONE
            if advisory and not applicable:
                raise ValueError("No applicable variable-objective trend authorizes advisory range (conservative policy)")
            if _MODE_RANK[mode] > _RANK[effective]:
                raise ValueError("Requested application mode exceeds effective_permitted_use")
            if mode == PriorApplicationMode.NONE and (p.recommended_range != p.feasible_range or p.initial_points):
                raise ValueError("NONE must preserve feasible range and have no initial points")
            if advisory and (not p.estimate_basis or not p.uncertainty or not p.failure_conditions or not p.assumptions):
                raise ValueError("Estimate requires endpoint basis, assumptions, uncertainty and failure conditions")
            if p.knowledge_kind.value != "PHYSICS_ESTIMATE":
                raise ValueError("Proposal must be PHYSICS_ESTIMATE, never READBACK_FACT")
            if p.high_potential_range is not None and not (
                p.evidence_status == EvidenceStatus.SUPPORTED and any(
                    r.high_potential_domain is not None and r.high_potential_domain.contains(p.high_potential_range)
                    for r, _ in applicable)):
                raise ValueError("High-potential range requires additional registered predictive evidence")
            if mode == PriorApplicationMode.RESTRICTED_RANGE:
                if not any(
                    c.applicability_status == ApplicabilityStatus.APPLICABLE
                    and c.effective_permitted_use == PermittedUse.RANGE_RESTRICTION
                    and r.relation_type != RelationType.QUALITATIVE_TREND
                    and r.exclusion_basis and r.restriction_range == p.recommended_range
                    for r, c in applicable
                ):
                    raise ValueError("Restriction lacks full-domain exclusion evidence and registered bounds")
            search = p.recommended_range if mode == PriorApplicationMode.RESTRICTED_RANGE else p.feasible_range
            applications[p.variable] = PriorApplication(
                application_mode=mode, optuna_search_range=search.model_copy(deep=True), effective_permitted_use=effective,
                point_generation="Explicit complete parameter combinations; otherwise one joint recommended midpoint; deduplicated, capped by frozen point budget"
                if mode != PriorApplicationMode.NONE else "No initial points",
            )
            proposed_points.extend(p.initial_points)
        if not proposed_points and any(a.application_mode != PriorApplicationMode.NONE for a in applications.values()):
            proposed_points = [{p.variable: (p.recommended_range.lower + p.recommended_range.upper) / 2 for p in proposals}]
        points = []
        for point in proposed_points:
            if set(point) != set(applications):
                raise ValueError("Initial points must be complete named parameter combinations")
            for key, value in point.items():
                bounds = applications[key].optuna_search_range
                if isinstance(value, bool) or not math.isfinite(value) or not bounds.lower <= value <= bounds.upper:
                    raise ValueError("Initial point outside actual search bounds")
            if point not in points:
                points.append(point)
        if len(points) > point_budget:
            raise ValueError("Initial points exceed frozen point budget")
        return applications, points
