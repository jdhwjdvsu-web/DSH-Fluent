# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Five-page UI semantic review adapter to the existing prior workflow."""
from __future__ import annotations

from pydantic import Field

from .history import atomic_json
from .web_prior import read_record
from .pre_simulation.schema import StrictContract, NumericRange, UserIntent
from .pre_simulation.semantic import (Category, SemanticFact, ParameterDescriptor, ObjectiveDescriptor,
                                      normalize_profile, user_fact)
from .pre_simulation.feature_registry import GenericFeatureRegistry
from .pre_simulation.generic import digest, SCOPE, BLOCKER
from .pre_simulation.workflow import PreSimulationWorkflow


class SemanticVariableSelection(StrictContract):
    variable_id: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=200)
    category: Category
    unit: str = Field(min_length=1, max_length=80)
    semantic_meaning: str = Field(min_length=1, max_length=2000)
    semantic_keys: list[str] = Field(default_factory=list, max_length=20)
    allowed_range: NumericRange


class SemanticObjectiveSelection(StrictContract):
    objective_id: str = Field(min_length=1, max_length=200)
    semantic_meaning: str = Field(min_length=1, max_length=2000)
    category: str = Field(min_length=1, max_length=100)
    unit: str = Field(min_length=1, max_length=80)
    direction: str = Field(pattern='^(minimize|maximize)$')


class ConfirmSemanticRequest(StrictContract):
    model_profile_version: str
    research_question: str = Field(min_length=1, max_length=4000)
    variables: list[SemanticVariableSelection] = Field(min_length=1, max_length=20)
    objective: SemanticObjectiveSelection
    fixed_conditions: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    explicit_confirmation: bool


class SemanticWebPriorService:
    def __init__(self, runtime, models, formal, agent):
        self.runtime, self.models, self.formal, self.agent = runtime, models, formal, agent
        self.pending = self.workflow = None
        self.archived = None
        self.archived_task_id = None

    def select_archive(self, admission):
        self.archived, self.archived_task_id = admission, self.runtime.task_id
        self.pending = self.workflow = None

    def archive_selected(self):
        return (self.archived is not None and self.archived_task_id == self.runtime.task_id
                and self.models.profile is self.archived.selection)

    def profile(self):
        if self.archive_selected():
            return self.archived.profile
        profile = self.formal.profile if self.formal else None
        if profile is None or not self.models.profile:
            raise ValueError('Select and scan a model in the current runtime before semantic prior review')
        return profile

    def identity(self):
        profile = self.profile()
        return {'task_id': self.runtime.task_id, 'conversation_revision': self.runtime.conversation_revision,
                'profile_version': profile.profile_version, 'case_fingerprint': profile.case_fingerprint,
                'model_id': self.models.profile.get('model_id'),
                'signature_sha256': self.models.profile.get('signature_sha256'),
                'model_definition_provenance': self.archived.provenance if self.archive_selected() else {'model_identity_status': 'LIVE_INSPECTED'},
                'review_revision_digest': digest(read_record(self.runtime.output_dir / 'web_review_revision.json')),
                'user_overrides_digest': digest(self.models.profile.get('user_overrides'))}

    def snapshot(self, profile):
        from .pre_simulation.workflow import registry_for_profile
        from .pre_simulation.variables import registry_snapshot
        snapshot = registry_snapshot(registry_for_profile(profile), profile)
        if self.archive_selected():
            for capability in snapshot.capabilities:
                capability.executable = False
                capability.verification = 'UNVERIFIED'
        return snapshot

    def catalog(self):
        try:
            profile = self.profile()
        except ValueError:
            return {'available': False}
        semantic = normalize_profile(profile, registry=self.snapshot(profile))
        providers = GenericFeatureRegistry()
        return {'available': True, 'model_profile_version': profile.profile_version,
                'model_identity_status': 'ARCHIVED_SNAPSHOT' if self.archive_selected() else 'LIVE_INSPECTED',
                'model_definition_provenance': self.identity()['model_definition_provenance'],
                'variables': [v.model_dump(mode='json') for v in semantic.candidate_variables],
                'objectives': [o.model_dump(mode='json') for o in semantic.candidate_objectives],
                'selected_feature_providers': providers.selected(profile),
                'physics_features': providers.extract(profile).model_dump(mode='json'),
                'unknown_facts': {k: v.model_dump(mode='json') for k, v in semantic.unknown_facts.items()},
                'execution_ready': False}

    def confirm(self, form):
        profile = self.profile()
        if not form.explicit_confirmation or form.model_profile_version != profile.profile_version:
            raise ValueError('Explicit confirmation of the current ModelProfile required')
        version = profile.profile_version
        snapshot = self.snapshot(profile)
        catalog = {d.variable_id: d for d in normalize_profile(profile, registry=snapshot).candidate_variables}
        descriptors = []
        for variable in form.variables:
            native = catalog.get(variable.variable_id)
            if native and (variable.unit != native.unit or variable.category != native.category):
                raise ValueError('Native variable unit/category cannot be overwritten by semantic confirmation')
            source = native.native_source if native else SemanticFact(source='user defined intended parameter; native mapping unknown', profile_version=version)
            descriptors.append(ParameterDescriptor(variable_id=variable.variable_id, label=variable.label,
                category=variable.category, unit=variable.unit, semantic_meaning=variable.semantic_meaning,
                semantic_provenance=user_fact(variable.semantic_meaning, version),
                semantic_keys=native.semantic_keys if native else variable.semantic_keys,
                native_source=source, native_parameter_id=native.native_parameter_id if native else None,
                allowed_range=variable.allowed_range,
                allowed_range_provenance=user_fact(variable.allowed_range.model_dump(mode='json'), version, variable.unit),
                mutation_capability=native.mutation_capability if native else 'SEMANTIC_ONLY'))
        objective = ObjectiveDescriptor(**form.objective.model_dump(),
            provenance=user_fact(form.objective.semantic_meaning, version))
        intent = UserIntent(intent_id='semantic-intent-' + digest(form.model_dump(mode='json'))[:32],
            target=form.research_question, objective=objective.objective_id, objective_direction=objective.direction,
            requested_variables=[d.variable_id for d in descriptors], hard_bounds={d.variable_id: d.allowed_range for d in descriptors},
            fixed_conditions=form.fixed_conditions, constraints=form.constraints, source_text=form.research_question)
        from .pre_simulation.generic import GenericPriorOrchestrator
        GenericPriorOrchestrator().prepare(profile, intent, descriptors, objective, registry=snapshot)
        payload = {'identity': self.identity(), 'intent': intent.model_dump(mode='json'),
                   'descriptors': [d.model_dump(mode='json') for d in descriptors], 'objective': objective.model_dump(mode='json')}
        record = {**payload, 'fingerprint': digest(payload)}
        directory = self.runtime.output_dir
        atomic_json(directory / 'semantic_conditions.json', record)
        atomic_json(directory / 'conditions_confirmation.json', {'fingerprint': record['fingerprint'], 'identity': record['identity'], 'confirmed_by': 'local-user'})
        self.pending = None
        return record

    def conditions(self, base):
        record = read_record(self.runtime.output_dir / 'semantic_conditions.json')
        if not record:
            return base
        try:
            current = (record['identity'] == self.identity() and
                       digest({k: v for k, v in record.items() if k != 'fingerprint'}) == record['fingerprint'])
        except ValueError:
            current = False
        return {**base, 'status': 'confirmed' if current else 'stale', 'can_confirm': current,
            'fingerprint': record['fingerprint'], 'identity': record['identity'], 'planning_mode': 'generic_semantic',
            'research_question': record['intent']['target'], 'variables': record['descriptors'],
            'objective': record['objective'], 'fixed_conditions': [], 'preserved_conditions': record['intent']['fixed_conditions'],
            'constraints': record['intent']['constraints'], 'semantic_request': record,
            'notice': '语义先验审阅；真实执行仍需独立映射与执行批准。'}

    def verify_approval(self, approval, conditions):
        receipt = read_record(self.runtime.output_dir / 'frozen_prior.json')
        if (not receipt or receipt.get('approval_scope') != SCOPE or receipt.get('execution_ready') is not False
                or digest(receipt.get('payload')) != receipt.get('frozen_prior_digest')
                or receipt.get('frozen_prior_digest') != approval.get('fingerprint')
                or receipt.get('frozen_prior_id') != approval.get('frozen_prior_id')
                or receipt['payload'].get('conditions_digest') != conditions['fingerprint']):
            raise ValueError('Semantic freeze receipt is absent, stale or changed')

    async def recheck_profile(self):
        profile = self.profile()
        if self.archive_selected():
            import asyncio
            await asyncio.to_thread(self.archived.recheck)
            return profile
        if self.formal.inspector is not None:
            selected = self.models.profile
            inspected = await self.formal.inspector.inspect(selected['case_file'], selected['endpoint'], self.formal.connect_kwargs)
            if inspected.profile.profile_version != profile.profile_version:
                raise ValueError('ModelProfile changed; rescan and reconfirm semantic conditions')
        return profile

    async def generate(self, conditions, directory):
        profile = await self.recheck_profile()
        if conditions['identity'] != self.identity():
            raise ValueError('STALE_SEMANTIC_CONTEXT')
        record = conditions['semantic_request']
        self.workflow = PreSimulationWorkflow(directory / 'formal_workflow', self.formal.inspector,
                                              self.agent.runtime, model_id=self.agent.model_id)
        self.pending = await self.workflow.plan_semantic(profile, UserIntent.model_validate(record['intent']),
            [ParameterDescriptor.model_validate(d) for d in record['descriptors']],
            ObjectiveDescriptor.model_validate(record['objective']), registry=self.snapshot(profile))
        p = self.pending
        if not p.validation.valid:
            raise ValueError('; '.join(p.validation.errors))
        return {'origin': 'formal_pre_simulation_workflow', 'approval_scope': SCOPE,
            'summary': '语义先验已通过证据和范围校验；可审阅并冻结，真实执行仍需独立验证。',
            'ranges': [{**proposal.model_dump(mode='json'), 'label': proposal.variable,
                'reasoning': proposal.reasoning_summary,
                'supporting_evidence': [e.model_dump(mode='json') for e in proposal.evidence],
                'search_range': p.prior.applications[proposal.variable].optuna_search_range.model_dump(mode='json'),
                'application_mode': p.prior.applications[proposal.variable].application_mode.value,
                'mutation_capability': next(d.mutation_capability.value for d in p.prepared.descriptors if d.variable_id == proposal.variable)}
                for proposal in p.prior.proposals],
            'application_mode': max((a.application_mode.value for a in p.prior.applications.values()),
                key={'NONE': 0, 'WARM_START': 1, 'RESTRICTED_RANGE': 2}.get),
            'initial_points': p.prior.initial_points, 'initial_points_applied': False,
            'validation': p.validation.model_dump(mode='json'),
            'semantic_gate': p.prepared.semantic_gate, 'execution_gate': p.prepared.execution_gate,
            'physics_features': p.request.physics_features.model_dump(mode='json'),
            'selected_feature_providers': p.request.semantic_context['selected_feature_providers'],
            'relation_applicability': [e.model_dump(mode='json') for e in p.prepared.evidence],
            'execution_ready': False, 'execution_blocker': BLOCKER, 'simulation_executed': False}

    async def freeze(self, conditions, approved_by):
        if self.pending is None or conditions['identity'] != self.identity():
            raise ValueError('Pending semantic prior unavailable; regenerate it in this runtime')
        profile = await self.recheck_profile()
        return self.workflow.freeze_semantic(self.pending, approved_by=approved_by,
            conditions_digest=conditions['fingerprint'], current_profile=profile,
            current_intent=UserIntent.model_validate(conditions['semantic_request']['intent']),
            model_definition_provenance=self.identity()['model_definition_provenance'])
