# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Controlled retrieval and applicability on top of the reviewed relation registry."""
from __future__ import annotations

import hashlib
from pathlib import Path

from pydantic import Field

from .relations import ApplicabilityChecker, PhysicsRelationRegistry
from .schema import StrictContract


class EvidenceCandidate(StrictContract):
    evidence_id: str
    source: dict
    physical_claim: str
    variable_applicability: list[str]
    objective_applicability: list[str]
    required_features: dict[str, str]
    missing_features: list[str]
    transferability: list[str]
    uncertainty: list[str]
    permitted_use: str
    applicability: dict
    relation: dict | None = None


class ReviewedKnowledgeRecord(StrictContract):
    evidence_id: str
    source_reference: str
    content_path: str
    content_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    access_scope: str
    physical_claim: str
    variable_semantics: list[str]
    objective_semantics: list[str]
    physics_models: list[str] = Field(default_factory=list)
    required_features: dict[str, str] = Field(default_factory=dict)
    geometry_conditions: dict = Field(default_factory=dict)
    boundary_conditions: dict = Field(default_factory=dict)
    transferability: list[str] = Field(min_length=1)
    uncertainty: list[str] = Field(min_length=1)
    # Reviewed literature can inform explanations; only registered relations
    # can grant bias or restrictions under the existing Fusion policy.
    permitted_use: str = Field(default='EXPLANATION_ONLY', pattern='^EXPLANATION_ONLY$')


class PhysicsApplicabilityEvaluator:
    def relation(self, relation, profile, features, variable, intent, bounds):
        profile = profile.model_copy(deep=True)
        for fact in profile.readbacks.values():
            if fact.knowledge_kind in ('PHYSICS_ESTIMATE', 'ASSUMPTION'):
                fact.verification = 'UNVERIFIED'
        return ApplicabilityChecker().check(relation, profile, features, variable, intent, bounds)

    def knowledge(self, record, profile, features, *, source_verified):
        missing, violated = [], []
        if not source_verified:
            missing.append('verified source content')
        for key in record.physics_models:
            value = profile.physical_models.get(key)
            if value is None:
                missing.append('physics/' + key)
            elif value in (False, 'off', 'none', 'disabled'):
                violated.append('physics/' + key)
            else:
                fact = profile.readbacks.get('physics/' + key) or profile.readbacks.get('physics')
                if (not fact or fact.verification != 'VERIFIED' or not fact.source or fact.profile_version != profile.profile_version
                        or not (fact.value == value or isinstance(fact.value, dict) and fact.value.get(key) == value)):
                    missing.append('verified physics/' + key)
        for key, unit in record.required_features.items():
            fact = features.features.get(key)
            if not fact or fact.value is None or fact.verification != 'VERIFIED' or fact.unit != unit:
                missing.append(key)
        for key, expected in {**record.geometry_conditions, **record.boundary_conditions}.items():
            fact = profile.readbacks.get(key)
            if (not fact or fact.value is None or fact.verification != 'VERIFIED' or not fact.source
                    or fact.profile_version != profile.profile_version or fact.knowledge_kind in ('PHYSICS_ESTIMATE', 'ASSUMPTION')):
                missing.append(key)
            elif fact.value != expected:
                violated.append(key)
        if features.profile_version != profile.profile_version:
            violated.append('stale features')
        return {'applicability_status': 'NOT_APPLICABLE' if violated else 'INSUFFICIENT' if missing else 'APPLICABLE',
                'missing_inputs': missing, 'violated_conditions': violated,
                'effective_permitted_use': 'EXPLANATION_ONLY'}


class PhysicsEvidenceRetriever:
    VERSION = 'generic-evidence-v1'

    def __init__(self, registry=None, *, knowledge=(), knowledge_root=None):
        self.registry = registry or PhysicsRelationRegistry()
        self.knowledge = [ReviewedKnowledgeRecord.model_validate(r) for r in knowledge]
        self.knowledge_root = Path(knowledge_root).resolve() if knowledge_root else None

    def bind_registry(self, descriptors, objective):
        """Alias reviewed semantic keys; copy all conditions, domains and permissions."""
        bound = list(self.registry.entries())
        for relation in self.registry.entries():
            for descriptor in descriptors:
                keys = set(descriptor.semantic_keys) | {descriptor.category}
                if descriptor.variable_id in relation.variables and objective.objective_id in relation.objective_or_metric:
                    continue
                if not (set(relation.variable_semantics) & keys and objective.category in relation.objective_semantics):
                    continue
                suffix = hashlib.sha256((descriptor.variable_id + '\0' + objective.objective_id).encode()).hexdigest()[:16]
                bound.append(relation.model_copy(update={'relation_id': relation.relation_id + '@' + suffix,
                    'variables': [descriptor.variable_id], 'objective_or_metric': [objective.objective_id]}))
        return PhysicsRelationRegistry(bound)

    def retrieve(self, profile, features, descriptors, objective, intent, ranges):
        registry = self.bind_registry(descriptors, objective)
        evaluator = PhysicsApplicabilityEvaluator()
        candidates, relations = [], []
        for descriptor in descriptors:
            rows = registry.candidates(profile, features, descriptor.variable_id, intent, ranges[descriptor.variable_id])
            for row in rows:
                relation = registry.get(row['relation']['relation_id'], row['relation']['version'])
                row['applicability'] = evaluator.relation(relation, profile, features,
                    descriptor.variable_id, intent, ranges[descriptor.variable_id]).model_dump(mode='json')
                if row['applicability']['applicability_status'] != 'APPLICABLE':
                    row['deterministic_evaluation']['value'] = None
            relations.extend(rows)
            for row in rows:
                relation, result = row['relation'], row['applicability']
                candidates.append(EvidenceCandidate(evidence_id=relation['relation_id'],
                    source={'reference': relation['source_reference'], 'access_scope': 'SERVER_REVIEWED_RELATION',
                            'version': relation['version'], 'registry_digest': registry.digest},
                    physical_claim=relation['equation_or_rule'], variable_applicability=relation['variables'],
                    objective_applicability=relation['objective_or_metric'], required_features=relation['required_inputs'],
                    missing_features=result['missing_inputs'], transferability=relation['notes'],
                    uncertainty=relation['uncertainty'], permitted_use=result['effective_permitted_use'],
                    applicability=result, relation=relation))
        for record in self.knowledge:
            applicable_variables = [d.variable_id for d in descriptors if
                set(record.variable_semantics) & (set(d.semantic_keys) | {d.category})]
            if not applicable_variables or objective.category not in record.objective_semantics:
                continue
            verified = False
            if self.knowledge_root:
                path = (self.knowledge_root / record.content_path).resolve()
                if path.is_relative_to(self.knowledge_root) and path.is_file():
                    verified = hashlib.sha256(path.read_bytes()).hexdigest() == record.content_sha256
            check = evaluator.knowledge(record, profile, features, source_verified=verified)
            candidates.append(EvidenceCandidate(evidence_id=record.evidence_id,
                source={'reference': record.source_reference, 'access_scope': record.access_scope,
                        'content_verified': verified, 'content_sha256': record.content_sha256},
                physical_claim=record.physical_claim if verified else 'UNVERIFIED_SOURCE_CONTENT',
                variable_applicability=applicable_variables, objective_applicability=[objective.objective_id],
                required_features=record.required_features, missing_features=check['missing_inputs'],
                transferability=record.transferability, uncertainty=record.uncertainty,
                permitted_use='EXPLANATION_ONLY', applicability=check))
        return registry, candidates, relations
