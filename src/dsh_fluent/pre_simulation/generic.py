# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Semantic preparation and gates for the existing PreSimulationWorkflow.

No alternate reasoner, optimizer, execution binding or solver entry point.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json

from .feature_registry import GenericFeatureRegistry
from .retrieval import PhysicsEvidenceRetriever
from .semantic import normalize_profile, MutationCapability
from .schema import (CandidateVariable, CapabilityRegistrySnapshot, EvidenceRef,
                     ParameterFeasibleRange, PriorReasoningRequest, VariableRouteBinding)


SCOPE = 'SEMANTIC_PRIOR_ONLY'
BLOCKER = 'EXECUTION_MAPPING_NOT_VERIFIED'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False, separators=(',', ':')).encode()).hexdigest()


class PriorSemanticGate:
    def evaluate(self, profile, intent, descriptors, objective):
        failures = []
        version = profile.profile_version
        # Aggregate ModelProfile verification can be UNVERIFIED because solver
        # mesh/fields are unknown. A recorded scan with a consistent file SHA
        # is still a usable *offline model snapshot*, never active-case proof.
        recorded_scan = (len(profile.case_fingerprint) == 64
            and all(c in '0123456789abcdef' for c in profile.case_fingerprint)
            and profile.state_digest.get('case_file') == profile.case_fingerprint
            and bool(profile.dependency_versions.get('scanner'))
            and any(f.source and f.verification == 'VERIFIED' and f.profile_version == version
                    and f.knowledge_kind not in ('PHYSICS_ESTIMATE', 'ASSUMPTION')
                    for f in profile.readbacks.values()))
        if (profile.verification != 'VERIFIED' and not recorded_scan) or not profile.case_fingerprint or not profile.dependency_versions:
            failures.append('MODEL_IDENTITY_OR_DEPENDENCIES_UNVERIFIED')
        ids = [d.variable_id for d in descriptors]
        if len(ids) != len(set(ids)) or set(ids) != set(intent.requested_variables) or set(ids) != set(intent.hard_bounds):
            failures.append('VARIABLE_SET_MISMATCH')
        if intent.objective != objective.objective_id or intent.objective_direction != objective.direction:
            failures.append('OBJECTIVE_MISMATCH')
        if (objective.provenance.profile_version != version or objective.provenance.readback_status != 'USER_CONFIRMED'
                or objective.provenance.confidence_or_verification_status != 'VERIFIED'
                or objective.provenance.value != objective.semantic_meaning):
            failures.append('OBJECTIVE_CONFIRMATION_REQUIRED')
        for descriptor in descriptors:
            provenance = descriptor.allowed_range_provenance
            bound = intent.hard_bounds.get(descriptor.variable_id)
            semantic = descriptor.semantic_provenance
            if (semantic.value != descriptor.semantic_meaning or semantic.profile_version != version
                    or semantic.confidence_or_verification_status != 'VERIFIED'
                    or semantic.readback_status != 'USER_CONFIRMED'):
                failures.append(descriptor.variable_id + ':SEMANTIC_CONFIRMATION_REQUIRED')
            if (descriptor.allowed_range is None or bound != descriptor.allowed_range
                    or provenance.profile_version != version
                    or provenance.readback_status != 'USER_CONFIRMED'
                    or provenance.confidence_or_verification_status != 'VERIFIED'
                    or bound is None or provenance.value != bound.model_dump(mode='json')):
                failures.append(descriptor.variable_id + ':RANGE_CONFIRMATION_REQUIRED')
            if descriptor.native_source.profile_version != version:
                failures.append(descriptor.variable_id + ':STALE_DESCRIPTOR')
        return {'gate': 'PriorSemanticGate', 'version': 'generic-v1', 'passed': not failures,
                'failures': failures, 'approval_scope': SCOPE, 'execution_authority_granted': False,
                'model_identity_scope': 'MODEL_PROFILE_SNAPSHOT_ONLY',
                'active_case_identity_verified_by_this_gate': False,
                'aggregate_profile_verification': profile.verification.value}


class ExecutionMappingGate:
    def evaluate(self, descriptors):
        # Planning has no authenticated binding or live continuity receipt.
        # Even discovered executable catalog capabilities are insufficient here.
        return {'gate': 'ExecutionMappingGate', 'passed': False, 'execution_ready': False,
                'blocker': BLOCKER, 'required': ['verified native mapping', 'live execution context',
                    'existing execution approval and safety validation'],
                'capabilities': {d.variable_id: d.mutation_capability.value for d in descriptors}}

    def require_execution(self):
        raise PermissionError(BLOCKER)


@dataclass(frozen=True)
class PreparedGenericPrior:
    request: PriorReasoningRequest
    semantic_profile: object
    descriptors: list
    objective: object
    evidence: list
    relations: object
    semantic_gate: dict
    execution_gate: dict
    source_registry_digest: str


class GenericPriorOrchestrator:
    """Prepare server-owned context; PreSimulationWorkflow runs its usual nodes."""
    def __init__(self, relations=None, *, knowledge=(), knowledge_root=None):
        self.retriever = PhysicsEvidenceRetriever(relations, knowledge=knowledge, knowledge_root=knowledge_root)

    def prepare(self, profile, intent, descriptors, objective, *, registry=None):
        descriptors = [d.model_copy(deep=True) for d in descriptors]
        # Capability labels supplied by configuration are not execution proofs.
        discovered = {d.variable_id: d for d in normalize_profile(profile, registry=registry).candidate_variables}
        for descriptor in descriptors:
            proved = discovered.get(descriptor.native_parameter_id or descriptor.variable_id)
            if descriptor.mutation_capability in (MutationCapability.DIRECT_EXECUTABLE, MutationCapability.MAPPED_EXECUTABLE):
                if not proved or proved.mutation_capability != descriptor.mutation_capability:
                    raise ValueError('Descriptor cannot grant an executable mutation capability')
            if descriptor.native_parameter_id and registry:
                for capability in registry.capabilities:
                    if (capability.parameter_ids == [descriptor.native_parameter_id]
                            and capability.verification == 'VERIFIED' and capability.bound
                            and descriptor.allowed_range is not None
                            and not capability.bound.contains(descriptor.allowed_range)):
                        raise ValueError('Confirmed range exceeds verified native parameter constraints')
        gate = PriorSemanticGate().evaluate(profile, intent, descriptors, objective)
        if not gate['passed']:
            raise ValueError('PriorSemanticGate: ' + '; '.join(gate['failures']))
        semantic = normalize_profile(profile, descriptors=descriptors, objective=objective, intent=intent, registry=registry)
        features = GenericFeatureRegistry().extract(profile)
        relation_registry, evidence, rows = self.retriever.retrieve(profile, features, descriptors,
            objective, intent, intent.hard_bounds)
        from .variables import VariablePlanner, VariableRouter, FeasibleRangeResolver
        snapshot = registry or CapabilityRegistrySnapshot(registry_version='semantic-catalog-v1',
                                                          profile_version=profile.profile_version)
        candidates = VariablePlanner().plan_semantic(intent, descriptors)
        routes = [VariableRouter().route(c, profile, snapshot) for c in candidates]
        ranges = [FeasibleRangeResolver().resolve_semantic(intent, d, profile) for d in descriptors]
        missing = sorted({*profile.unknown_fields, *(m for e in evidence for m in e.missing_features)})
        if not evidence:
            missing.append('No reviewed variable-objective evidence is available')
        missing.append('Execution mapping / context has not been approved by semantic planning')
        request = PriorReasoningRequest(user_intent=intent, model_profile=profile.model_copy(deep=True),
            physics_features=features, candidate_variables=candidates, variable_routes=routes,
            feasible_ranges=ranges, capability_registry=snapshot, relation_candidates=rows,
            feature_registry_version=GenericFeatureRegistry.VERSION, missing_information=missing,
            semantic_context={'approval_scope': SCOPE, 'execution_ready': False,
                'model_semantic_profile': semantic.model_dump(mode='json'),
                'objective': objective.model_dump(mode='json'),
                'applicable_evidence': [e.model_dump(mode='json') for e in evidence
                    if e.applicability['applicability_status'] in ('APPLICABLE', 'CONDITIONAL')],
                'evidence_candidates': [e.model_dump(mode='json') for e in evidence],
                'selected_feature_providers': GenericFeatureRegistry().selected(profile)})
        return PreparedGenericPrior(request, semantic, descriptors, objective, evidence, relation_registry,
                                    gate, ExecutionMappingGate().evaluate(descriptors), self.retriever.registry.digest)


@dataclass(frozen=True)
class PendingGenericPrior:
    prepared: PreparedGenericPrior
    prior: object
    validation: object
    context_digest: str
    prior_digest: str
    reasoner_provenance: dict
    reasoner_provenance_digest: str

    @property
    def request(self):
        return self.prepared.request


def validate_semantic_prior(prepared, prior):
    """Recompute facts and Fusion authority; never substitutes for execution validation."""
    from .prior import PriorFusion
    from .schema import PriorValidation
    errors = []
    request = prepared.request
    if not PriorSemanticGate().evaluate(request.model_profile, request.user_intent,
                                        prepared.descriptors, prepared.objective)['passed']:
        errors.append('SEMANTIC_CONTEXT_INVALID')
    if request.semantic_context.get('model_semantic_profile') != prepared.semantic_profile.model_dump(mode='json'):
        errors.append('SEMANTIC_PROFILE_CHANGED')
    if request.semantic_context.get('approval_scope') != SCOPE or request.semantic_context.get('execution_ready') is not False:
        errors.append('SEMANTIC_SCOPE_REQUIRED')
    if prior.profile_version != request.model_profile.profile_version:
        errors.append('STALE_PRIOR')
    for proposal in prior.proposals:
        if not set(request.missing_information) <= set(proposal.missing_information):
            errors.append('MISSING_INFORMATION_DISCLOSURE_REQUIRED')
        from .retrieval import PhysicsApplicabilityEvaluator
        applicable = False
        for relation_id, relation_version in proposal.supporting_relations.items():
            try:
                relation = prepared.relations.get(relation_id, relation_version)
                check = PhysicsApplicabilityEvaluator().relation(relation, request.model_profile,
                    request.physics_features, proposal.variable, request.user_intent, proposal.feasible_range)
                if (check.applicability_status in ('APPLICABLE', 'CONDITIONAL')
                        and check.effective_permitted_use != 'EXPLANATION_ONLY'):
                    applicable = True
            except ValueError as exc:
                errors.append(str(exc))
        if (proposal.requested_application_mode != 'NONE' or proposal.recommended_range != proposal.feasible_range) and not applicable:
            errors.append('NO_APPLICABLE_VERIFIED_EVIDENCE')
    try:
        rechecked = PriorFusion(prepared.relations).fuse(request, prior.proposals)
        expected = rechecked.model_dump(mode='json')
        actual = prior.model_dump(mode='json')
        expected.pop('prior_id'); actual.pop('prior_id')
        if expected != actual:
            errors.append('FUSED_PRIOR_CHANGED')
    except ValueError as exc:
        errors.append(str(exc))
    return PriorValidation(valid=not errors, errors=errors,
        warnings=['SEMANTIC_PRIOR_ONLY; execution still requires the existing execution validator'],
        profile_version=request.model_profile.profile_version, validator_version='generic-semantic-v1')
