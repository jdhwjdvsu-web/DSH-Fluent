# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Model-independent semantic projection. Descriptions never install mutations."""
from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import Field, model_validator, field_validator

from .schema import ModelProfile, NumericRange, StrictContract, UserIntent


class FactOrigin(StrEnum):
    READBACK = 'READBACK'
    DETERMINISTIC_DERIVATION = 'DETERMINISTIC_DERIVATION'
    AGENT_INFERENCE = 'AGENT_INFERENCE'
    USER_CONFIRMED = 'USER_CONFIRMED'
    UNKNOWN = 'UNKNOWN'


class MutationCapability(StrEnum):
    DIRECT_EXECUTABLE = 'DIRECT_EXECUTABLE'
    MAPPED_EXECUTABLE = 'MAPPED_EXECUTABLE'
    SEMANTIC_ONLY = 'SEMANTIC_ONLY'
    UNSUPPORTED = 'UNSUPPORTED'
    UNKNOWN = 'UNKNOWN'


Category = Literal['velocity', 'temperature', 'pressure', 'mass_flow', 'heat_flux',
                   'material_property', 'geometric_parameter', 'boundary_direction', 'custom_parameter']


class SemanticFact(StrictContract):
    value: Any = None
    unit: str | None = None
    source: str = Field(min_length=1)
    readback_status: FactOrigin = FactOrigin.UNKNOWN
    confidence_or_verification_status: Literal['VERIFIED', 'UNVERIFIED', 'UNKNOWN'] = 'UNKNOWN'
    profile_version: str

    @field_validator('value')
    @classmethod
    def finite_json_value(cls, value):
        import json
        json.dumps(value, allow_nan=False)
        return value


class ParameterDescriptor(StrictContract):
    variable_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=200)
    category: Category
    unit: str = Field(min_length=1, max_length=80)
    semantic_meaning: str = Field(min_length=1, max_length=2000)
    semantic_provenance: SemanticFact
    semantic_keys: list[str] = Field(default_factory=list)
    native_source: SemanticFact
    allowed_range: NumericRange | None = None
    allowed_range_provenance: SemanticFact
    mutation_capability: MutationCapability = MutationCapability.SEMANTIC_ONLY
    # Catalog reference only. No write path / executable expression is accepted.
    native_parameter_id: str | None = None

    @model_validator(mode='after')
    def units_match(self):
        if self.allowed_range and self.allowed_range.unit != self.unit:
            raise ValueError('Descriptor range unit differs from variable unit')
        return self


class ObjectiveDescriptor(StrictContract):
    objective_id: str = Field(min_length=1, max_length=200)
    semantic_meaning: str = Field(min_length=1, max_length=2000)
    category: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=80)
    direction: Literal['minimize', 'maximize']
    provenance: SemanticFact


class ModelSemanticProfile(StrictContract):
    schema_version: Literal['generic-semantic-v1'] = 'generic-semantic-v1'
    profile_version: str
    case_fingerprint: str
    physics_models: dict[str, SemanticFact] = Field(default_factory=dict)
    materials: dict[str, SemanticFact] = Field(default_factory=dict)
    cell_zones: dict[str, SemanticFact] = Field(default_factory=dict)
    boundary_zones: dict[str, SemanticFact] = Field(default_factory=dict)
    boundary_conditions: dict[str, SemanticFact] = Field(default_factory=dict)
    geometry_facts: dict[str, SemanticFact] = Field(default_factory=dict)
    available_fields: dict[str, SemanticFact] = Field(default_factory=dict)
    candidate_variables: list[ParameterDescriptor] = Field(default_factory=list)
    candidate_objectives: list[ObjectiveDescriptor] = Field(default_factory=list)
    known_constraints: dict[str, SemanticFact] = Field(default_factory=dict)
    fixed_conditions: dict[str, SemanticFact] = Field(default_factory=dict)
    unknown_facts: dict[str, SemanticFact] = Field(default_factory=dict)
    data_provenance: dict[str, SemanticFact] = Field(default_factory=dict)


def user_fact(value, version, unit=None, source='user_confirmation'):
    return SemanticFact(value=value, unit=unit, source=source, readback_status='USER_CONFIRMED',
                        confidence_or_verification_status='VERIFIED', profile_version=version)


_CATEGORIES = {'velocity': 'velocity', 'temperature': 'temperature', 'pressure': 'pressure',
               'mass_flow': 'mass_flow', 'mass_flow_rate': 'mass_flow', 'heat_flux': 'heat_flux',
               'density': 'material_property', 'viscosity': 'material_property',
               'specific_heat': 'material_property', 'thermal_conductivity': 'material_property',
               'hydraulic_diameter': 'geometric_parameter', 'flow_direction_x': 'boundary_direction',
               'flow_direction_y': 'boundary_direction', 'flow_direction_z': 'boundary_direction'}


def discover_variables(profile, capability_registry=None):
    """Discover from native catalog metadata, irrespective of Case / variable names."""
    from .variables import _catalog
    catalog = _catalog(profile)
    descriptors = []
    for key, parameter in catalog.items():
        rows = [r for r in profile.parameters if r.get('rule_id') == parameter.rule_id
                and r.get('object_name') == parameter.object_name]
        row = rows[0] if len(rows) == 1 else {}
        verified = row.get('verification') == 'VERIFIED' and bool(row.get('source'))
        capabilities = capability_registry.capabilities if capability_registry else []
        executable = verified and any(c.executable and c.verification == 'VERIFIED'
                                       and c.route == 'DIRECT' and c.parameter_ids == [key] for c in capabilities)
        origin = SemanticFact(value=parameter.default_value, unit=parameter.unit,
            source=row.get('source') or f'ModelProfile.parameters/{key}', profile_version=profile.profile_version,
            readback_status='READBACK' if verified else 'UNKNOWN',
            confidence_or_verification_status='VERIFIED' if verified else 'UNKNOWN')
        descriptors.append(ParameterDescriptor(variable_id=key, label=parameter.label,
            category=_CATEGORIES.get(parameter.rule_id, 'custom_parameter'), unit=parameter.unit,
            semantic_meaning=f'{parameter.rule_id} at {parameter.object_name}',
            semantic_provenance=SemanticFact(value=f'{parameter.rule_id} at {parameter.object_name}',
                source='native catalog rule metadata', readback_status='DETERMINISTIC_DERIVATION',
                confidence_or_verification_status='VERIFIED', profile_version=profile.profile_version),
            semantic_keys=[parameter.rule_id], native_source=origin,
            allowed_range_provenance=SemanticFact(source='No user-approved engineering range',
                profile_version=profile.profile_version), native_parameter_id=key,
            mutation_capability='DIRECT_EXECUTABLE' if executable else 'SEMANTIC_ONLY'))
    return descriptors


def normalize_profile(profile: ModelProfile, *, descriptors=(), objective=None, intent=None, registry=None):
    version = profile.profile_version
    view = ModelSemanticProfile(profile_version=version, case_fingerprint=profile.case_fingerprint)

    def observed(value, source, unit=None, verified=False):
        return SemanticFact(value=value, unit=unit, source=source, profile_version=version,
                            readback_status='READBACK' if verified else 'UNKNOWN',
                            confidence_or_verification_status='VERIFIED' if verified else 'UNKNOWN')

    for key, value in profile.readbacks.items():
        origin = ('DETERMINISTIC_DERIVATION' if value.knowledge_kind == 'DERIVED_FEATURE' else
                  'AGENT_INFERENCE' if value.knowledge_kind in ('PHYSICS_ESTIMATE', 'ASSUMPTION') else 'READBACK')
        verified = value.verification == 'VERIFIED' and value.profile_version in (None, version) and bool(value.source or value.evidence)
        fact = SemanticFact(value=value.value, unit=value.unit, source=value.source or 'unavailable',
                            readback_status=origin if value.value is not None else 'UNKNOWN',
                            confidence_or_verification_status=value.verification.value if verified else 'UNKNOWN',
                            profile_version=version)
        view.available_fields[key] = fact
        if value.value is None or not verified:
            view.unknown_facts[key] = fact
        if ('geometry' in key or 'diameter' in key or 'area' in key or 'mesh' in key
                or value.unit in ('m', 'm²', 'm³')):
            view.geometry_facts[key] = fact
        if 'boundary' in key or key.startswith(('boundaries/', 'parameters/')):
            view.boundary_conditions[key] = fact
    for key, value in profile.physical_models.items():
        readback = profile.readbacks.get('physics/' + key) or profile.readbacks.get(key) or profile.readbacks.get('physics')
        verified = bool(readback and readback.verification == 'VERIFIED' and readback.source
                        and readback.profile_version in (None, version)
                        and (readback.value == value or isinstance(readback.value, dict) and readback.value.get(key) == value))
        view.physics_models[key] = observed(value, readback.source if verified else f'ModelProfile.physical_models/{key}',
                                            verified=verified)
    for name, group in (('materials', profile.materials), ('cell_zones', profile.fluid_zones + profile.solid_zones),
                        ('boundary_zones', profile.boundary_zones)):
        for index, row in enumerate(group):
            key = str(row.get('name') or index)
            prefix = {'cell_zones': 'cell_zones', 'boundary_zones': 'boundaries'}.get(name, name)
            fact = profile.readbacks.get(prefix + '/' + key)
            verified = bool(fact and fact.value == row and fact.verification == 'VERIFIED' and fact.source
                            and fact.profile_version in (None, version))
            source = fact.source if verified else row.get('source') or f'ModelProfile.{name}/{key}'
            getattr(view, name)[key] = observed(row, source, verified=verified or (
                row.get('verification') == 'VERIFIED' and bool(row.get('source'))))
    mesh = profile.readbacks.get('mesh_summary')
    mesh_verified = bool(mesh and mesh.value == profile.mesh_summary and mesh.verification == 'VERIFIED'
                         and mesh.source and mesh.profile_version in (None, version))
    view.geometry_facts['mesh_summary'] = observed(profile.mesh_summary,
        mesh.source if mesh_verified else 'ModelProfile.mesh_summary', verified=mesh_verified)
    discovered = {d.variable_id: d for d in discover_variables(profile, registry)}
    for descriptor in descriptors:
        discovered[descriptor.variable_id] = descriptor.model_copy(deep=True)
    view.candidate_variables = list(discovered.values())
    if objective:
        view.candidate_objectives = [objective.model_copy(deep=True)]
    for index, report in enumerate(profile.reports if isinstance(profile.reports, list) else []):
        name = report.get('name')
        if name and name != getattr(objective, 'objective_id', None):
            view.candidate_objectives.append(ObjectiveDescriptor(objective_id=name,
                semantic_meaning=str(report.get('report_type') or report.get('type') or name),
                category=str(report.get('field') or 'custom'), unit=str(report.get('unit') or 'unknown'),
                direction='minimize', provenance=observed(report, f'ModelProfile.reports/{name}',
                    verified=report.get('verification') == 'VERIFIED' and bool(report.get('source')))))
    # Reuse the model-derived metric catalog, including nested Fluent report
    # families. This discovers definitions, not measured objective responses.
    from ..metric_catalog import resolve_metrics
    known_objectives = {o.objective_id for o in view.candidate_objectives}
    metrics = resolve_metrics({'physics': profile.physical_models, 'boundaries': profile.boundary_zones,
        'cell_zones': profile.fluid_zones + profile.solid_zones, 'reports': profile.reports,
        'observations': profile.parameters})
    for metric in metrics:
        if metric.key in known_objectives:
            continue
        view.candidate_objectives.append(ObjectiveDescriptor(objective_id=metric.key,
            semantic_meaning=f'{metric.label}; field={metric.field_name}; locations={list(metric.locations)}',
            category={'K': 'temperature', 'Pa': 'pressure', 'kg/s': 'mass_flow',
                      'm/s': 'velocity', 'W/m²': 'heat_flux'}.get(metric.unit, metric.field_name or 'custom'),
            unit=metric.unit, direction=metric.recommended_direction,
            provenance=SemanticFact(value=metric.report_spec(), source='deterministic existing MetricCatalog definition',
                readback_status='DETERMINISTIC_DERIVATION', confidence_or_verification_status='VERIFIED', profile_version=version)))
    if intent:
        view.fixed_conditions = {k: user_fact(k, version, source='UserIntent.fixed_conditions') for k in intent.fixed_conditions}
        view.known_constraints = {k: user_fact(v.model_dump(mode='json'), version, v.unit,
            source='UserIntent.hard_bounds') for k, v in intent.hard_bounds.items()}
        view.known_constraints.update({f'constraint/{i}': user_fact(v, version, source='UserIntent.constraints')
                                       for i, v in enumerate(intent.constraints)})
    view.unknown_facts.update({k: SemanticFact(source='ModelProfile.unknown_fields', profile_version=version)
                               for k in profile.unknown_fields})
    view.data_provenance['dependencies'] = SemanticFact(value=profile.dependency_versions, source='ModelProfile.dependency_versions',
        readback_status='DETERMINISTIC_DERIVATION', confidence_or_verification_status='VERIFIED', profile_version=version)
    view.data_provenance['case_fingerprint'] = SemanticFact(value=profile.case_fingerprint, source='ModelInspector.identity_gate',
        readback_status='DETERMINISTIC_DERIVATION', confidence_or_verification_status=profile.verification.value, profile_version=version)
    return view
