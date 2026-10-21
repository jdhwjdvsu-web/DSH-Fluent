# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Opt-in, no-solve forced-convection builder and definition evidence boundary.

Does not replace P0 Reasoner/Fusion/Validator or install physics relations.
Real admission, engineering approval and existing approval/freeze remain required.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

from .evidence import evidence_catalog
from .physics import PhysicsFeatureExtractor
from .prior import PriorFusion, _current_value
from .relations import ApplicabilityChecker, PhysicsRelationRegistry
from .schema import PriorProposal, PriorReasoningRequest
from .variables import _catalog


BUILDER_POLICY = 'convection_direction_quantile_075.v1'
_FACTS = {
    'velocity_m_s', 'hydraulic_diameter_m', 'density_kg_m3', 'dynamic_viscosity_Pa_s',
    'specific_heat_J_kg_K', 'thermal_conductivity_W_m_K', 'thermal_load_W',
    'inlet_area_m2', 'heat_transfer_area_m2', 'uniform_normal_single_inlet',
    'inlet_outward_unit_normal', 'velocity_direction', 'solid_volume_m3',
    'heat_source_density', 'inlet_temperature', 'solid_thermal_conductivity',
    'flow_area_m2', 'wetted_perimeter_m', 'channel_length_m', 'roughness_m',
    'context/geometry_class', 'context/convection_controls_target',
    'context/imposed_velocity', 'context/unchanged_flow_path',
    'context/smooth_fully_developed_tube', 'context/length_over_diameter_gt_10',
    'context/fluid_is_heated', 'context/modest_property_variation',
    'context/properties_evaluated_at_bulk_temperature',
}


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                    allow_nan=False, separators=(',', ':')).encode()).hexdigest()


class ForcedConvectionEvidenceFirewall:
    """Accept only a sanitized definition request, never a raw scanner payload.

    Unknown dictionary fields are rejected, not silently promoted as evidence.
    Definition material/boundary constants are allowed; computed reports are not.
    This content boundary is not an OS filesystem permission sandbox.
    """

    def __init__(self, relations=None):
        self.relations = relations or PhysicsRelationRegistry()

    def validate(self, request: PriorReasoningRequest):
        if any((request.knowledge_prior, request.historical_prior, request.surrogate_prior)):
            raise ValueError('External or response-trained Prior evidence is prohibited')
        profile = request.model_profile
        if profile.solver_settings:
            raise ValueError('Raw solver state is prohibited in sanitized Prior evidence')
        if set(profile.physical_models) - {'energy', 'turbulence', 'viscous_model', 'species',
                                         'multiphase', 'gravity', 'radiation'}:
            raise ValueError('Unapproved physical model field')
        if set(profile.mesh_summary) - {'cell_count', 'face_count', 'node_count', 'dimension', 'sha256'}:
            raise ValueError('Unapproved mesh evidence field')
        if profile.mesh_quality or profile.residual_settings:
            raise ValueError('Qualification/solver state must stay evaluator-side')
        identity_fields = {'id', 'name', 'type', 'zone', 'source', 'verification', 'profile_version'}
        for records in (profile.materials, profile.boundary_zones, profile.fluid_zones, profile.solid_zones):
            for item in records:
                if set(item) - identity_fields:
                    raise ValueError('Raw definitions must be projected to reviewed facts and object bindings')
        for item in profile.heat_sources:
            if set(item) - (identity_fields | {'unit', 'value'}):
                raise ValueError('Unapproved heat-source evidence field')
            if item.get('unit') != 'W' or item.get('verification') != 'VERIFIED' or not item.get('source'):
                raise ValueError('Heat source must be a verified definition, not a computed report')
        parameter_fields = {'rule_id', 'collection', 'object_name', 'value', 'native_min', 'native_max',
                            'editable', 'source', 'verification', 'profile_version', 'unit'}
        from ..parameter_rules import RULES
        rules = {r.id for r in RULES}
        permitted_facts = set(_FACTS)
        for item in profile.parameters:
            if set(item) - parameter_fields or item.get('rule_id') not in rules:
                raise ValueError('Unapproved parameter evidence field')
            permitted_facts.add(f"parameters/{item['collection']}/{item['object_name']}/{item['rule_id']}")
        for key, fact in profile.readbacks.items():
            if key not in permitted_facts or fact.definition:
                raise ValueError('Unapproved or raw readback evidence: ' + key)
            if isinstance(fact.value, dict):
                raise ValueError('Response payloads cannot be encoded inside definition facts')
            if set(fact.evaluation_conditions) - {'temperature_K', 'pressure_Pa', 'property_method', 'source'}:
                raise ValueError('Unapproved fact evaluation conditions')
            if any(ref.source_type not in {'model_readback', 'model_profile', 'case_metadata', 'user', 'registry', 'policy'}
                   for ref in fact.evidence):
                raise ValueError('Qualification/history evidence cannot enter definition facts')
        reports = profile.reports
        if not isinstance(reports, list):
            raise ValueError('Raw computed report state is prohibited')
        report_fields = {'name', 'kind', 'report_type', 'field', 'field_name', 'locations', 'unit'}
        for report in reports:
            if set(report) - report_fields:
                raise ValueError('Computed report values/history cannot enter Prior evidence')
        features = PhysicsFeatureExtractor().extract(profile)
        if features != request.physics_features:
            raise ValueError('PhysicsFeatures must be recomputed solely from definition facts')
        expected = [c for entry in request.feasible_ranges for c in self.relations.candidates(
            profile, features, entry.variable, request.user_intent, entry.feasible_range)]
        if expected != request.relation_candidates:
            raise ValueError('Registry/applicability evidence must exactly match server recomputation')
        return True

    def seal(self, request, controls):
        self.validate(request)
        required = {'case_sha256', 'data_sha256', 'metadata_sha256', 'engineering_approval',
                    'pressure_limit_pa', 'pressure_reference', 'paired_seeds', 'c_policy', 'scope'}
        if set(controls) != required or controls['paired_seeds'] != [11, 23, 42, 67, 101]:
            raise ValueError('Incomplete pre-response evidence controls')
        import re
        for key in ('case_sha256', 'metadata_sha256'):
            if not isinstance(controls[key], str) or not re.fullmatch('[0-9a-f]{64}', controls[key]):
                raise ValueError('Missing asset/metadata identity')
        if controls['data_sha256'] is not None and not re.fullmatch('[0-9a-f]{64}', controls['data_sha256']):
            raise ValueError('Invalid baseline Data identity')
        from ..derived_scalar import validate_pressure_reference
        validate_pressure_reference(controls['pressure_reference'])
        approval = controls['engineering_approval']
        if (not isinstance(approval, dict) or set(approval) != {'approval_id', 'source', 'verification'}
                or approval['verification'] != 'VERIFIED' or not approval['approval_id'] or not approval['source']):
            raise ValueError('Independent engineering range and pressure-limit approval required')
        import math
        limit = controls['pressure_limit_pa']
        if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or limit <= 0:
            raise ValueError('Approved positive pressure limit required')
        if controls['scope'] not in {'REAL_ADMITTED_DEFINITION', 'OFFLINE_TEST_ONLY'}:
            raise ValueError('Explicit evidence scope required')
        if controls['scope'] == 'REAL_ADMITTED_DEFINITION':
            if request.model_profile.verification != 'VERIFIED':
                raise ValueError('Real evidence requires verified ModelInspector admission')
            if controls['case_sha256'] not in request.model_profile.case_fingerprint:
                raise ValueError('Case identity differs from admitted ModelProfile')
            sources = [f.source or '' for f in request.model_profile.readbacks.values()]
            sources += [approval['source']]
            if any('fixture' in source.lower() or 'offline' in source.lower() for source in sources):
                raise ValueError('Offline fixtures cannot establish real asset admission')
        policy = controls['c_policy']
        if (not isinstance(policy, dict) or set(policy) != {'model_id', 'prompt_sha256', 'decoding_policy', 'max_points', 'allowed_modes'}
                or not policy['model_id'] or not re.fullmatch('[0-9a-f]{64}', policy['prompt_sha256'])
                or policy['max_points'] != 1 or policy['allowed_modes'] != ['NONE', 'WARM_START']
                or not isinstance(policy['decoding_policy'], str) or not policy['decoding_policy']):
            raise ValueError('C prompt/model policy must be pinned with the same one-point authority')
        payload = {'version': 1, 'request': request.model_dump(mode='json'), 'controls': deepcopy(controls),
                   'builder_policy': BUILDER_POLICY, 'relation_registry_digest': self.relations.digest,
                   'timing': 'BEFORE_FIRST_QUALIFICATION_SOLVE'}
        return {'payload': payload, 'evidence_firewall_digest': digest(payload)}

    def request_for_arm(self, bundle, arm):
        if arm not in {'B', 'C'} or set(bundle) != {'payload', 'evidence_firewall_digest'}:
            raise ValueError('Only sealed B/C evidence bundles accepted')
        if digest(bundle['payload']) != bundle['evidence_firewall_digest']:
            raise ValueError('Evidence firewall digest mismatch')
        if bundle['payload']['relation_registry_digest'] != self.relations.digest:
            raise ValueError('Registry changed after evidence freeze')
        request = PriorReasoningRequest.model_validate(deepcopy(bundle['payload']['request']))
        self.validate(request)
        # Revalidate all control fields and payload shape; a self-recomputed hash
        # alone is not permission to change point policy or inject extra evidence.
        if self.seal(request, bundle['payload']['controls']) != bundle:
            raise ValueError('Frozen evidence shape/policy differs from server contract')
        return request

    def input_for_arm(self, bundle, arm):
        request = self.request_for_arm(bundle, arm)
        return {'request': request.model_dump(mode='json'),
                'builder_policy': bundle['payload']['builder_policy'],
                'controls': deepcopy(bundle['payload']['controls']),
                'evidence_firewall_digest': bundle['evidence_firewall_digest']}

    def validate_c_proposals(self, bundle, proposals):
        request = self.request_for_arm(bundle, 'C')
        bounds = {r.variable: r.feasible_range for r in request.feasible_ranges}
        for proposal in proposals:
            if (proposal.requested_application_mode not in {'NONE', 'WARM_START'}
                    or proposal.recommended_range != bounds.get(proposal.variable)
                    or proposal.high_potential_range is not None or len(proposal.initial_points) > 1):
                raise ValueError('C may use only NONE or one WARM_START point with the full range')
        return PriorFusion(self.relations).fuse(request, proposals, point_budget=1)


class DeterministicPhysicsPriorBuilder:
    """One fixed exploration point or genuine NONE through existing P0 Fusion."""

    def __init__(self, relations=None):
        self.relations = relations or PhysicsRelationRegistry()

    def build(self, request, *, step=None):
        ForcedConvectionEvidenceFirewall(self.relations).validate(request)
        if len(request.candidate_variables) != 1:
            raise ValueError('Forced-convection builder requires one variable')
        variable = request.candidate_variables[0].variable
        route = request.variable_routes[0]
        bounds = request.feasible_ranges[0].feasible_range
        relation = self.relations.get('forced_convection_velocity', '1')
        check = ApplicabilityChecker().check(relation, request.model_profile, request.physics_features,
                                             variable, request.user_intent, bounds)
        catalog = _catalog(request.model_profile)
        parameter = catalog.get(route.parameter_ids[0]) if len(route.parameter_ids) == 1 else None
        available = (variable == 'inlet_velocity' and route.route == 'DIRECT'
                     and route.capability_status == 'VERIFIED' and parameter is not None
                     and parameter.property_path == 'momentum.velocity_magnitude.value'
                     and parameter.unit == 'm/s' and bounds.unit == 'm/s'
                     and 0 < bounds.lower < bounds.upper and step is None
                     and check.applicability_status == 'APPLICABLE'
                     and check.effective_permitted_use == 'WARM_START')
        evidence = [r for r in evidence_catalog(request.model_profile, request.feasible_ranges,
                    request.capability_registry, request.physics_features) if r.verification == 'VERIFIED']
        proposal = PriorProposal(
            variable=variable, route=route.route, current_value=_current_value(request, variable),
            unit=bounds.unit, feasible_range=bounds, recommended_range=bounds, high_potential_range=None,
            confidence=0.0, evidence_status='PARTIAL' if available else 'INSUFFICIENT', evidence=evidence,
            assumptions=['Fixed load, geometry, materials and inlet temperature; pressure feasibility remains UNKNOWN'],
            missing_information=['No pre-simulation prediction of pressure feasibility or optimum'] if available else
                ['Required DIRECT route/full-domain relation evidence or continuous range is unavailable'],
            reasoning_summary='Fixed upper-half midpoint exploration; no measured optimum or pressure-feasibility claim',
            profile_version=request.model_profile.profile_version,
            supporting_relations={'forced_convection_velocity': '1'} if available else {},
            estimate_basis=[BUILDER_POLICY + ': U_L + 0.75*(U_H-U_L), a disclosed exploration heuristic'],
            uncertainty=['No calibrated objective or pressure prediction'],
            failure_conditions=['Changed mechanism or insufficient evidence'],
            requested_application_mode='WARM_START' if available else 'NONE',
            initial_points=[{variable: bounds.lower + 0.75 * (bounds.upper - bounds.lower)}] if available else [],
        )
        prior = PriorFusion(self.relations).fuse(request, [proposal], point_budget=1)
        prior.prior_id = 'deterministic-' + digest({'request': request.model_dump(mode='json'),
                                                   'policy': BUILDER_POLICY, 'step': step})[:24]
        return prior
