# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Web adapter for the existing formal workflow; no alternate optimizer or Gate."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from pathlib import Path

from .direct_run import _call
from .execution_context import ExecutionContextGuard, file_sha256
from .history import atomic_json
from .mapping_schema import ResolvedTaskObject
from .pre_simulation.model_inspector import ModelInspector, McpReadOnlyInspectionSource
from .pre_simulation.workflow import PreSimulationWorkflow, adapt_approved_incidence_task, registry_for_profile
from .pre_simulation.validation import SolverBudgetPolicy, PriorValidator
from .pre_simulation.schema import SolverPresetScope
from .pre_simulation.execution_binding import create_execution_binding
from .pre_simulation.solver_policy import reconcile_solver_policy
from .pre_simulation.integration import compile_frozen_experiment, run_frozen_optimization
from .profile_store import case_sha256


def normalize_incidence_mapping_id(resolved):
    """Normalize a known UI label only; original expressions are still validated.

    The existing incidence adapter then independently proves numerical
    equivalence to the registered mapping. No label grants execution authority.
    """
    if (len(resolved.task.variables) == len(resolved.variables) == len(resolved.mappings) == 1
            and resolved.task.variables[0].id == 'inletIncidenceAngle'
            and resolved.mappings[0].mapping_id == 'fan_incidence_2d.v1'
            and resolved.variables[0].mapping_id == 'fan_incidence_2d.v1'):
        raw = resolved.model_dump(mode='json')
        raw['mappings'][0]['mapping_id'] = 'inletIncidenceAngle.fan_incidence_2d.v1'
        raw['variables'][0]['mapping_id'] = raw['mappings'][0]['mapping_id']
        return ResolvedTaskObject.model_validate(raw)
    return resolved


class WebFormalWorkflow:
    def __init__(self, template, agent):
        self.template, self.agent = template, agent
        self.inspector = self.guard = self.profile = self.pending = self.frozen = self.binding = self.compiled = None
        self.conditions_digest = None
        self.selection = {}

    async def status(self, endpoint):
        from fastmcp import Client
        async with Client(endpoint, timeout=30) as client:
            return await _call(client, 'session_status', {})

    async def scan(self, endpoint, kwargs, audit_dir):
        """Only entered by explicit UI model selection; require known idle worker."""
        from fastmcp import Client
        job_endpoint = self.template['connection'].get('job_endpoint')
        if not job_endpoint:
            raise PermissionError('Real workflow requires Job MCP; local fallback is prohibited')
        async with Client(job_endpoint, timeout=30) as client:
            health = await _call(client, 'worker_health', {})
        atomic_json(audit_dir / 'worker_admission.json', health)
        if (health.get('healthy') is not True or health.get('active_job_id') or health.get('queued_jobs')
                or health.get('counts', {}).get('ORPHANED')):
            raise PermissionError('Job worker is not known idle; model load blocked')
        case = kwargs['case_file_name']
        self.connect_kwargs = dict(kwargs)
        fingerprint = await asyncio.to_thread(case_sha256, case)
        before = await self.status(endpoint)
        async with Client(endpoint, timeout=600) as client:
            # Explicit model selection establishes a new owned headless baseline.
            if before.get('connected'):
                result = await _call(client, 'disconnect', {})
                if result.get('status') == 'error':
                    raise PermissionError('Fluent disconnect was not acknowledged')
            result = await _call(client, 'connect', {'connect_kwargs': kwargs})
            atomic_json(audit_dir / 'controlled_connect.json', result)
            if result.get('status') != 'ok':
                raise PermissionError('Controlled Case load was not acknowledged')
        current = await self.status(endpoint)
        self.guard = ExecutionContextGuard.from_attested_case(current, case_path=case, case_sha=fingerprint, endpoint=endpoint)
        self.inspector = ModelInspector(audit_dir, McpReadOnlyInspectionSource(self.guard))
        inspected = await self.inspector.inspect(case, endpoint, kwargs)
        self.profile = inspected.profile
        atomic_json(audit_dir / 'model_profile.json', self.profile.model_dump(mode='json'))
        atomic_json(audit_dir / 'case_identity.json', {'case_identity_gate_passed': inspected.case_identity_gate_passed,
            'case_identity_assurance': inspected.case_identity_assurance,
            'direct_active_case_identity_available': inspected.direct_active_case_identity_available,
            'execution_context': self.guard.to_dict()})
        signature = await self.inspector.source.read_full(case, endpoint, kwargs, audit_dir)
        self.pending = self.compiled = self.binding = self.frozen = None
        return signature

    async def generate(self, conditions, profile, resolved_raw, directory):
        if self.selection.get('semantic_only'):
            raise PermissionError('This model was admitted for semantic prior only; confirm variables and objective in conditions')
        if self.inspector is None or self.guard is None or self.profile is None:
            raise PermissionError('Live model context unavailable; reselect the model after restart')
        registry = registry_for_profile(self.profile)
        self.web_profile = profile
        resolved = ResolvedTaskObject.model_validate(resolved_raw)
        task = resolved.task
        if [v.id for v in task.variables] == ['inletIncidenceAngle']:
            normalized = normalize_incidence_mapping_id(resolved)
            atomic_json(directory/'formal_workflow/mapping_name_adapter.json', {
                'original_mapping_id':resolved.mappings[0].mapping_id,
                'normalized_mapping_id':normalized.mappings[0].mapping_id,
                'expressions_changed':False,'source':'UI label normalization before existing validation/equivalence proof'})
            task = adapt_approved_incidence_task(normalized, registry, self.profile,
                approved_case_fingerprint=profile['case_sha256'])
        req = task.solver_requirements
        ui_policy = self.template.get('ui_workflow') or {}
        if ui_policy.get('candidate_budget') and task.termination.max_trials != ui_policy['candidate_budget']:
            raise PermissionError('Candidate budget differs from the UI acceptance limit')
        if ui_policy.get('validated_angle_range'):
            low, high = ui_policy['validated_angle_range']
            if any(v.minimum < low or v.maximum > high for v in task.variables):
                raise PermissionError('Angle range exceeds the previously qualified demonstration interval')
        # Real mode never drops the configured audited safety policy in an LLM fallback.
        expected = self.template.get('ui_workflow', {}).get('solver_requirements')
        if expected and req.model_dump(mode='json') != expected:
            raise PermissionError('Solver policy differs from the displayed approved model preset; correct conditions first')
        policy = SolverBudgetPolicy(policy_id='ui-confirmed-model-preset', min_iterations=req.iterations,
            initial_budget=req.iterations, hard_limit=req.iterations, check_interval=req.iterations,
            residual_thresholds=req.residual_thresholds, scope=SolverPresetScope.PLANNING_ADVISORY)
        self.workflow = PreSimulationWorkflow(directory / 'formal_workflow', self.inspector, self.agent.runtime, model_id=self.agent.model_id)
        self.pending = await self.workflow.plan(task, profile['case_file'], profile['endpoint'],
            self.connect_kwargs, policy)
        if not self.pending.validation.valid:
            raise PermissionError('PriorValidator rejected planning: ' + '; '.join(self.pending.validation.errors))
        self.conditions_digest = conditions['fingerprint']
        pending = self.pending
        ranges = []
        for proposal in pending.prior.proposals:
            application = pending.prior.applications[proposal.variable]
            ranges.append({'variable': proposal.variable, 'label': proposal.variable, 'unit': proposal.unit,
                'current_value': proposal.current_value, 'feasible_range': proposal.feasible_range.model_dump(mode='json'),
                'recommended_range': proposal.recommended_range.model_dump(mode='json') if proposal.recommended_range else None,
                'search_range': application.optuna_search_range.model_dump(mode='json'),
                'application_mode': application.application_mode.value, 'evidence_status': proposal.evidence_status.value,
                'reasoning': proposal.reasoning_summary, 'evidence': [x.model_dump(mode='json') for x in proposal.evidence],
                'assumptions': proposal.assumptions, 'missing_information': proposal.missing_information})
        atomic_json(directory / 'formal_workflow/reasoner_audit.json', self.workflow.reasoner.last_audit)
        return {'origin': 'formal_pre_simulation_workflow', 'summary': '真实 ModelInspector、PriorReasoner 与 Validator 已通过；审批后冻结并建立执行绑定。',
            'ranges': ranges, 'initial_points': pending.prior.initial_points, 'initial_points_applied': bool(pending.prior.initial_points),
            'application_mode': next(iter(pending.prior.applications.values())).application_mode.value,
            'validation': pending.validation.model_dump(mode='json'), 'solver_preset': pending.solver_preset.model_dump(mode='json'),
            'relation_applicability': pending.prior.relation_evaluations, 'simulation_executed': False}

    async def approve(self, record, conditions, directory):
        if self.selection.get('semantic_only'):
            raise PermissionError('Semantic model admission cannot authorize execution')
        if self.pending is None or conditions['fingerprint'] != self.conditions_digest:
            raise PermissionError('Prior is stale or no live pending formal plan')
        p = self.pending
        status = await self.status(p.endpoint)
        self.guard.require_valid(status)
        current = await self.inspector.inspect(p.case_file, p.endpoint, self.connect_kwargs)
        if current.profile.profile_version != p.profile.profile_version:
            raise PermissionError('ModelProfile changed; regenerate prior')
        self.frozen = self.workflow.freeze_store.freeze(p.prior, p.solver_preset, p.profile, p.registry_snapshot, p.routes,
            approved_by=record['approved_by'], approval_id=record['fingerprint'],
            current_case_fingerprint=case_sha256(p.case_file), validator=PriorValidator(relations=self.workflow.relations))
        # V3 approval references must contain the deterministic registered angle adaptation.
        from .planning import approve_resolved_task
        # Reuse server-registered mappings already proven equivalent by the
        # incidence adapter; retain classification/review evidence.
        from .pre_simulation.variables import build_registered_mapping_spec
        raw = record['payload']['agent_v3']['resolved_task']
        variables, mappings = [], []
        for original, intent, route in zip(raw['variables'], p.v3_task.variables, p.routes, strict=True):
            value = dict(original)
            value['intent'] = intent.model_dump(mode='json')
            value['binding'] = {**value['binding'], 'variable_id':intent.id}
            if route.mapping_id:
                mapping = build_registered_mapping_spec(route.mapping_id, route.parameter_ids, p.registry.parameters)
                mappings.append(mapping.model_dump(mode='json'))
                value['mapping_id'] = mapping.mapping_id
                value['binding']['selected_capability_id'] = mapping.selected_capability_id
            variables.append(value)
        adapted = ResolvedTaskObject.model_validate({**raw, 'task':p.v3_task.model_dump(mode='json'),
            'variables':variables, 'mappings':mappings})
        execution_record = approve_resolved_task(self.web_profile, adapted.model_dump(mode='json'), record['approved_by'])
        solver_binding = reconcile_solver_policy(self.frozen, p.profile, self.template, execution_record)
        self.binding = create_execution_binding(self.frozen, p.profile, p.registry, p.v3_task, self.template,
            p.endpoint, p.case_file, session_status=status, execution_approval_id=record['fingerprint'],
            approved_by=record['approved_by'], solver_policy_binding=solver_binding, execution_context_guard=self.guard)
        self.compiled = compile_frozen_experiment(self.frozen, p.profile, p.case_file, self.binding.execution_inputs.v3_task,
            self.template, p.registry, p.endpoint, execution_binding=self.binding, session_status=status,
            execution_context_guard=self.guard, relations=self.workflow.relations)
        atomic_json(directory / 'frozen_prior.json', asdict(self.frozen))
        atomic_json(directory / 'execution_binding.json', self.binding.model_dump(mode='json'))
        atomic_json(directory / 'optimization_task.json', self.compiled.task.model_dump(mode='json'))
        atomic_json(directory / 'execution_approval.json', self.compiled.experiment.execution_approval.model_dump(mode='json'))
        return self.compiled

    async def run(self, conditions, directory):
        if self.compiled is None or conditions['fingerprint'] != self.conditions_digest:
            raise PermissionError('Execution binding unavailable or stale')
        self.guard.require_valid(await self.status(self.pending.endpoint))
        return await run_frozen_optimization(self.compiled, directory, self.pending.registry)
