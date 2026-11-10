"""Explicit local-user delegation, scoped to one immutable scientific plan.

Only the maintenance authority can register an actual user instruction. DSH has
no grant/decision tool. Decisions still enter the original three-review route.
"""
import asyncio
import hashlib
import hmac
import json
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .domain import fingerprint
from ..store import now


class DiagnosticDelegation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_id: str = Field(pattern=r'^p1-task-[a-f0-9]{32}$')
    actor: str = Field(pattern=r'^Codex$')
    authorization_source: str = Field(min_length=40, max_length=20000)
    authorization_reference: str = Field(min_length=8, max_length=500)
    plan_object: dict
    case_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    data_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


class Delegations:
    def __init__(self, app, security, reviews):
        self.app, self.security, self.reviews = app, security, reviews
        with reviews.store.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS ui_diagnostic_delegations '
                       '(id TEXT PRIMARY KEY, task_id TEXT UNIQUE NOT NULL, payload TEXT NOT NULL, token_sha TEXT NOT NULL)')

    def create(self, body):
        from ..capability_unlock.model_execution import PlanObject
        from ..capability_unlock.diagnostic_workflow import request as diagnostic_request
        from ..capability_unlock import fixed_grid
        plan = PlanObject.model_validate(body.plan_object).model_dump()
        intent = diagnostic_request(plan['bindings'])
        grid = fixed_grid.request(plan)
        if grid:
            fixed_grid.require_identity(body.case_sha256, body.data_sha256)
        elif (not intent or plan['mode'] != 'fixed_points' or plan['verify_best']
                or len(plan.get('points') or []) != 1
                or plan['proposal']['termination']['max_trials'] != 1):
            raise ValueError('DELEGATION_SINGLE_POINT_ONLY')
        binding = self.reviews.binding(body.task_id)
        model = self.reviews.catalog.get(binding['model_id'])
        if model['case_sha256'] != body.case_sha256 or model.get('data_sha256') != body.data_sha256:
            raise ValueError('DELEGATION_INPUT_IDENTITY_MISMATCH')
        with self.reviews.store.db() as db:
            owner = db.execute('SELECT owner_id FROM ui_task_owners WHERE task_id=?', (body.task_id,)).fetchone()
            if not owner: raise ValueError('DELEGATION_OWNER_REQUIRED')
            previous = db.execute('SELECT id,stage FROM ui_reviews WHERE task_id=?', (body.task_id,)).fetchall()
            human_prior_id = None
            if previous:
                # An approved human prior remains immutable. The local plan can
                # delegate only the two decisions that still lie ahead.
                if not fixed_grid.is_local(grid) or len(previous)!=1 or previous[0]['stage']!='prior':
                    raise ValueError('DELEGATION_MUST_PRECEDE_REVIEWS')
                prior = self.reviews.require(body.task_id,'prior')['review']
                if prior['id']!=previous[0]['id'] or prior.get('authority'):
                    raise ValueError('DELEGATION_REQUIRES_CURRENT_HUMAN_PRIOR')
                human_prior_id = prior['id']
            if db.execute('SELECT 1 FROM ui_diagnostic_delegations WHERE task_id=?', (body.task_id,)).fetchone():
                raise ValueError('DELEGATION_ALREADY_REGISTERED_NO_REISSUE')
            identifier = 'delegation-' + uuid4().hex
            token = secrets.token_urlsafe(32)
            record = {'id': identifier, 'task_id': body.task_id, 'owner_id': owner[0], 'actor': body.actor,
                      'kind': 'USER_DELEGATED_CODEX', 'authorization_reference': body.authorization_reference,
                      'authorization_source': body.authorization_source,
                      'authorization_sha256': hashlib.sha256(body.authorization_source.encode()).hexdigest(),
                      'plan_sha256': fingerprint(plan), 'binding_sha256': binding['binding_sha256'],
                      'case_sha256': body.case_sha256, 'data_sha256': body.data_sha256,
                      'created_at': now(), 'expires_at': time.time() + 8 * 3600}
            if grid: record['scope'] = grid['kind']
            if human_prior_id:
                record.update(human_prior_review_id=human_prior_id, allowed_stages=['mapping','execution'])
            db.execute('INSERT INTO ui_diagnostic_delegations VALUES(?,?,?,?)',
                       (identifier, body.task_id, json.dumps(record, ensure_ascii=False), hashlib.sha256(token.encode()).hexdigest()))
        self.reviews.store.event(body.task_id, 'ui.diagnostic_delegation_registered', record)
        return {'delegation': record, 'credential': identifier + '.' + token}

    def resolve(self, request, task, stage, draft_sha):
        credential = request.headers.get('x-ui-delegation')
        if not credential: return None
        try:
            identifier, token = credential.split('.')
        except ValueError: raise HTTPException(403, 'DELEGATION_CREDENTIAL_REQUIRED') from None
        with self.reviews.store.db() as db:
            row = db.execute('SELECT payload,token_sha FROM ui_diagnostic_delegations WHERE id=? AND task_id=?', (identifier, task)).fetchone()
        if not row or not hmac.compare_digest(row['token_sha'], hashlib.sha256(token.encode()).hexdigest()):
            raise HTTPException(403, 'DELEGATION_NOT_AUTHORIZED')
        record = json.loads(row['payload'])
        if record['expires_at'] < time.time() or record['owner_id'] != self.security.owner(request):
            raise HTTPException(403, 'DELEGATION_EXPIRED_OR_OWNER_CHANGED')
        binding = self.reviews.binding(task)
        if binding['binding_sha256'] != record['binding_sha256']: raise ValueError('DELEGATED_TASK_CHANGED')
        stages = self.reviews.current(task)['stages']
        if record.get('human_prior_review_id'):
            prior = stages['prior']
            if (stage not in record['allowed_stages'] or prior['status']!='REVIEWED'
                    or prior['review']['id']!=record['human_prior_review_id'] or prior['review'].get('authority')):
                raise ValueError('DELEGATION_HUMAN_PRIOR_BOUNDARY')
        item = stages.get(stage, {})
        draft = item.get('draft')
        if draft and draft['sha'] == draft_sha and stage in ('mapping', 'execution'):
            from ..capability_unlock.model_execution import PlanObject
            plan = PlanObject.model_validate(draft['payload']['content']['plan_object']).model_dump()
            if fingerprint(plan) != record['plan_sha256']: raise ValueError('DELEGATED_PLAN_SCOPE_CHANGED')
        return {k: record[k] for k in ('id', 'kind', 'actor', 'authorization_reference', 'authorization_sha256', 'plan_sha256')}


def install(app, security, reviews, control):
    service = Delegations(app, security, reviews)
    app.state.diagnostic_delegations = service
    prepare_lock = asyncio.Lock()

    @app.post('/internal/diagnostic-delegations')
    async def register(body: DiagnosticDelegation, request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + security.admin):
            raise HTTPException(403, 'LOCAL_MAINTENANCE_AUTHORITY_REQUIRED')
        return service.create(body)

    @app.post('/api/ui/tasks/{task}/delegated-execution-prepare')
    async def prepare(task: str, request: Request):
        """Continue only the platform-accepted local handoff through its existing tools."""
        control(request)
        security.owns(security.owner(request),task)
        async with prepare_lock:
            state = reviews.current(task)
            mapped = reviews.require(task,'mapping')
            authority = service.resolve(request,task,'mapping',mapped['draft']['sha'])
            if (not authority or mapped['review'].get('authority')!=authority
                    or 'authority' in state['stages']['prior']['review']):
                raise HTTPException(403,'ACCEPTED_DELEGATED_MAPPING_REQUIRED')
            plan = mapped['draft']['payload']['content']['plan_object']
            from ..capability_unlock import fixed_grid
            if not fixed_grid.is_local(fixed_grid.request(plan)):
                raise ValueError('DELEGATED_LOCAL_PLAN_REQUIRED')
            execution = state['stages']['execution']
            if execution.get('draft'):
                if execution['status']!='AWAITING_REVIEW':
                    raise ValueError('EXECUTION_DRAFT_ALREADY_DECIDED_OR_STALE')
                return {'plan_id':execution['draft']['payload']['content']['plan_id'],'already_prepared':True}
            if any(m['status'] in {'running','queued','enqueued'} for m in state['messages']):
                raise ValueError('ACTIVE_RESEARCH_MESSAGE_PRESERVED')
            session = reviews.store.task(task)['session_id']
            controller = app.state.capability

            async def call(name, arguments):
                receipt = await asyncio.to_thread(controller.tools.call,name,arguments,
                    task_id=task,session_id=session,call_id='delegated-prepare-'+uuid4().hex)
                reviews.store.event(task,'ui.delegated_prepare_tool',{'review_id':mapped['review']['id'],
                    'delegation_id':authority['id'],'name':name,'call_id':receipt.get('call_id'),
                    'ok':receipt['ok'],'error':receipt.get('error')})
                if not receipt['ok']:
                    raise HTTPException(409,receipt.get('error') or 'DELEGATED_PREPARE_FAILED')
                return receipt['data']

            await call('fluent_connect',{})
            scanned = await call('simulation_scan',{})
            result = await call('simulation_prepare',{'snapshot_id':scanned['snapshot_id'],'plan_object':plan})
            return {'plan_id':result['plan_id'],'already_prepared':False}
