# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Server-owned UI lifecycle projected from authoritative services and artifacts."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field
from .execution_approval import digest
from .history import atomic_json, utc_now
from .web_prior import read_record

Stage = Literal['NO_MODEL','MODEL_SELECTED','MODEL_SCANNING','MODEL_READY','INTENT_DRAFT','INTENT_PARSED',
    'CONDITIONS_REVIEW','CONDITIONS_CONFIRMED','PRIOR_GENERATING','PRIOR_READY','PRIOR_APPROVED','EXECUTION_READY',
    'CAMPAIGN_STARTING','CAMPAIGN_RUNNING','CAMPAIGN_FINISHED','BEST_VERIFYING','RESULT_READY','FAILED','STALE','INCOMPLETE_HISTORY']

class TaskLifecycleState(BaseModel):
    task_id: str
    task_version: int = 1
    stage: Stage = 'NO_MODEL'
    case_ref: str | None = None
    case_sha256: str | None = None
    data_ref: str | None = None
    data_sha256: str | None = None
    model_profile_id: str | None = None
    model_profile_version: str | None = None
    user_intent_id: str | None = None
    user_intent_version: str | None = None
    conditions_digest: str | None = None
    prior_id: str | None = None
    prior_version: str | None = None
    prior_mode: str | None = None
    approval_id: str | None = None
    approval_status: str = 'NOT_APPROVED'
    frozen_prior_id: str | None = None
    execution_binding_id: str | None = None
    optimization_task_id: str | None = None
    campaign_id: str | None = None
    campaign_state: str = 'NOT_STARTED'
    trial_summary: dict = Field(default_factory=dict)
    best_trial: dict | None = None
    verification_state: str = 'NOT_RUN'
    result_state: str = 'NOT_AVAILABLE'
    last_error: dict | None = None
    stale_reason: str | None = None
    affected_artifacts: list[str] = Field(default_factory=list)
    lineage_scope: Literal['CURRENT_RUN', 'HISTORICAL_RESULT'] = 'CURRENT_RUN'
    execution_authority_available: bool = False
    updated_at: str = ''
    available_actions: dict[str, bool] = Field(default_factory=dict)
    real_workflow: bool = False


def project_lifecycle(state, directory, *, formal=None, real_workflow=False):
    profile = state.get('model', {}).get('profile') or {}
    conditions, prior = state.get('conditions', {}), state.get('prior', {})
    graph = state.get('agent', {}).get('state') or {}
    approval = state.get('approval') or {}
    semantic = (state.get('effusion_admission') or {}).get('semantic_prior') or {}
    semantic_only = prior.get('approval_scope') == 'SEMANTIC_PRIOR_ONLY' or semantic.get('approval_scope') == 'SEMANTIC_PRIOR_ONLY'
    summary = state.get('summary') or {}
    job = state.get('job') or {}
    stage = 'NO_MODEL'
    if profile: stage = 'MODEL_READY'
    if state.get('model', {}).get('status') == 'scanning': stage = 'MODEL_SCANNING'
    if graph.get('task_object'): stage = 'INTENT_PARSED'
    if conditions.get('can_confirm'): stage = 'CONDITIONS_REVIEW'
    if conditions.get('status') == 'confirmed': stage = 'CONDITIONS_CONFIRMED'
    if prior.get('status') == 'generating': stage = 'PRIOR_GENERATING'
    if prior.get('status') == 'ready': stage = 'PRIOR_READY'
    approved = approval.get('status') == 'approved' or approval.get('approved') is True
    if approved: stage = 'PRIOR_APPROVED'
    live_ready = formal is not None and formal.compiled is not None and formal.conditions_digest == conditions.get('fingerprint')
    if semantic.get('status') == 'FROZEN': stage = 'PRIOR_APPROVED'
    if approved and (live_ready or not real_workflow) and not semantic_only: stage = 'EXECUTION_READY'
    if conditions.get('status') == 'stale' or prior.get('status') == 'stale': stage = 'STALE'
    if state.get('model', {}).get('status') == 'scanning': stage = 'MODEL_SCANNING'
    if job.get('status') == 'running': stage = 'CAMPAIGN_RUNNING'
    verification = read_record(directory / 'verification/result.json') or summary.get('verification') or {}
    verification_request = read_record(directory / 'verification/request.json')
    if job.get('status') == 'running' and verification_request: stage = 'BEST_VERIFYING'
    if job.get('status') == 'completed': stage = 'RESULT_READY'
    if job.get('status') == 'failed' or prior.get('status') == 'failed': stage = 'FAILED'
    result_status = summary.get('best_status') or ('BEST_OBSERVED' if summary.get('best_value') is not None else 'NOT_AVAILABLE')
    # A stale/absent receipt never grants verified status.
    if result_status == 'BEST_VERIFIED':
        from .verification import verification_is_trusted
        if not verification_is_trusted(verification, summary.get('best_params') or {}, summary.get('best_value')): result_status = 'BEST_OBSERVED'
    pending = formal.pending if formal else None
    valid_binding = approved and live_ready and not semantic_only and stage not in {'STALE','FAILED'}
    campaign = read_record(directory / 'campaign.json') or {}
    selection = formal.selection if formal else {}
    result = TaskLifecycleState(task_id=state['task']['id'], stage=stage, case_ref=profile.get('case_file'),
        case_sha256=profile.get('case_sha256'), data_ref=selection.get('data_ref'), data_sha256=selection.get('data_sha256'),
        model_profile_id=formal.profile.profile_version if formal and formal.profile else profile.get('model_id'),
        model_profile_version=formal.profile.profile_version if formal and formal.profile else profile.get('signature_sha256'),
        user_intent_id=pending.user_intent.intent_id if pending else graph.get('planning_attempt_id'),
        user_intent_version=str(graph.get('plan_revision', 0)), conditions_digest=conditions.get('fingerprint'),
        prior_id=pending.prior.prior_id if pending else prior.get('version'), prior_version=prior.get('version'),
        prior_mode=prior.get('application_mode'), approval_id=(approval.get('record') or {}).get('fingerprint') if approved else None,
        approval_status='APPROVED' if approved else 'NOT_APPROVED',
        frozen_prior_id=formal.frozen.prior_version if valid_binding and formal.frozen else None,
        execution_binding_id=formal.binding.binding_id if valid_binding and formal.binding else None,
        optimization_task_id=formal.compiled.task.task_id if valid_binding else None,
        campaign_id=summary.get('campaign_id') or campaign.get('campaign_id'), campaign_state=job.get('status','idle'),
        trial_summary={name: sum((('COMPLETE' if x.get('state')=='PASS' else x.get('state')) == name)
                                 for x in state.get('trials', []))
                       for name in ('COMPLETE','FAIL','CONSTRAINT','ORPHANED','RUNNING')},
        best_trial={'number':summary.get('best_trial_number'),'parameters':summary.get('best_params'),'objective':summary.get('best_value')}
                   if summary.get('best_value') is not None else None,
        verification_state='COMPLETE' if result_status == 'BEST_VERIFIED' else 'RUNNING' if stage == 'BEST_VERIFYING' else 'NOT_RUN',
        result_state=result_status, real_workflow=real_workflow,
        last_error={'code':'VERIFICATION_FAILED' if verification_request else 'CAMPAIGN_START_FAILED','message':'运行未完成，请查看审计记录。',
                    'stage':stage,'recoverable':False,'suggested_action':'检查当前 Fluent/Job 状态，禁止直接重复提交。'} if stage == 'FAILED' else None)
    result.execution_authority_available = bool(valid_binding)
    if stage == 'STALE':
        revision = read_record(directory / 'web_review_revision.json') or {}
        result.stale_reason = revision.get('reason') or '条件或模型版本与已审阅的先验不一致'
        result.affected_artifacts = ['prior', 'approval', 'frozen_prior', 'execution_binding', 'optimization_task']
    old = read_record(directory / 'task_lifecycle.json') or {}
    # A trusted completed receipt may retain historical lineage after restart.
    # This is display-only: never restore a live guard, compiled task or actions.
    historical = (real_workflow and not profile and job.get('status') == 'idle'
        and result_status == 'BEST_VERIFIED' and old.get('task_id') == result.task_id
        and old.get('campaign_id') == result.campaign_id
        and (old.get('best_trial') or {}).get('parameters') == summary.get('best_params')
        and (old.get('best_trial') or {}).get('objective') == summary.get('best_value'))
    if historical:
        for name in ('case_ref', 'case_sha256', 'data_ref', 'data_sha256', 'model_profile_id',
                     'model_profile_version', 'user_intent_id', 'user_intent_version', 'conditions_digest',
                     'prior_id', 'prior_version', 'prior_mode', 'approval_id', 'approval_status',
                     'frozen_prior_id', 'execution_binding_id', 'optimization_task_id'):
            if old.get(name) is not None:
                setattr(result, name, old[name])
        result.stage = stage = 'RESULT_READY'
        result.campaign_state = 'completed'
        result.lineage_scope = 'HISTORICAL_RESULT'
        result.execution_authority_available = False
    mutable = state.get('server',{}).get('can_control',False) and stage not in {'MODEL_SCANNING','PRIOR_GENERATING','CAMPAIGN_RUNNING','BEST_VERIFYING'}
    attempt = state.get('agent',{}).get('attempt') or {}
    mutable &= attempt.get('status') not in {'queued','running','cancelling'}
    result.available_actions = {
        'select_model': mutable, 'save_ranges':mutable and bool(profile), 'submit_intent':mutable and bool(profile),
        'confirm_conditions':mutable and bool(conditions.get('can_confirm')), 'generate_prior':mutable and conditions.get('status')=='confirmed',
        'approve_prior':mutable and stage=='PRIOR_READY', 'prepare_execution':mutable and stage in {'PRIOR_APPROVED','EXECUTION_READY'},
        'start_campaign':mutable and stage=='EXECUTION_READY', 'verify_best':False,
        'verification_automatic':True, 'new_task':mutable}
    document = result.model_dump()
    if semantic_only:
        document['available_actions']['prepare_execution'] = False
        document['available_actions']['start_campaign'] = False
        document['execution_authority_available'] = False
        document['execution_blocker'] = prior.get('execution_blocker') or 'NATIVE_HOLE_FOOTPRINT_UNVERIFIED'
        document['frozen_prior_id'] = semantic.get('frozen_prior_id') or prior.get('frozen_prior_id') or (approval.get('record') or {}).get('frozen_prior_id')
        document['prior_mode'] = semantic.get('application_mode') or prior.get('application_mode')
    content = {k:v for k,v in document.items() if k not in {'task_version','updated_at'}}
    previous = {k:v for k,v in old.items() if k not in {'task_version','updated_at'}}
    document['task_version'] = old.get('task_version',0) + (content != previous)
    document['updated_at'] = utc_now() if content != previous else old.get('updated_at',utc_now())
    if content != previous: atomic_json(directory / 'task_lifecycle.json', document)
    return document
