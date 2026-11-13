"""Explicit local-user delegation, scoped to one immutable scientific plan.

Only the maintenance authority can register an actual user instruction. DSH has
no grant/decision tool. Decisions still enter the original three-review route.
"""
import hashlib
import hmac
import json
from itertools import product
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


def matches_plan_fingerprint(plan, expected):
    if fingerprint(plan) == expected:
        return True
    from ..capability_unlock.diagnostic_workflow import KEY, KIND, request
    if plan['bindings'].get(KEY, {}).get('kind') != KIND:
        return False
    # JSON transports can serialize an integral Courant as either 1 or 1.0.
    # Preserve existing approval hashes and allow only that representation change.
    contract = request(plan['bindings'])
    path = 'thermal_guard.pseudo_courant'
    courant = contract['solver_changes'].get(path)
    if not courant:
        return False
    options = []
    for value in courant.values():
        other = float(value) if type(value) is int else int(value)
        options.append((value, other) if value == other else (value,))
    alternate = {**plan, 'bindings': {**plan['bindings'], KEY: contract}}
    for values in product(*options):
        contract['solver_changes'][path] = dict(zip(courant, values))
        if fingerprint(alternate) == expected:
            return True
    return False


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
            stored = {**record,'approved_plan_object':plan} if fixed_grid.is_extension(grid) else record
            db.execute('INSERT INTO ui_diagnostic_delegations VALUES(?,?,?,?)',
                       (identifier, body.task_id, json.dumps(stored, ensure_ascii=False), hashlib.sha256(token.encode()).hexdigest()))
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
            if not matches_plan_fingerprint(plan, record['plan_sha256']): raise ValueError('DELEGATED_PLAN_SCOPE_CHANGED')
        return {k: record[k] for k in ('id', 'kind', 'actor', 'authorization_reference', 'authorization_sha256', 'plan_sha256')}

    def extension_plan(self, task, authority):
        if not authority:return None
        with self.reviews.store.db() as db:
            row=db.execute('SELECT payload FROM ui_diagnostic_delegations WHERE id=? AND task_id=?',
                           (authority['id'],task)).fetchone()
        record=json.loads(row[0]) if row else {}
        plan=record.get('approved_plan_object')
        if plan is None:return None
        from ..capability_unlock import fixed_grid
        if (not fixed_grid.is_extension(fixed_grid.request(plan)) or fingerprint(plan)!=authority['plan_sha256']
                or record['plan_sha256']!=authority['plan_sha256']):
            raise ValueError('DELEGATED_EXTENSION_PLAN_CHANGED')
        return plan


def continue_extension(controller, task, session, stage, review, plan):
    """Materialize the next draft through the registered tools; never submit a Job."""
    reviews=controller.app.state.reviews
    store=reviews.store
    current=reviews.require(task,stage)
    if current['review']['id']!=review['id'] or store.task(task)['stopped']:
        raise ValueError('DELEGATED_EXTENSION_REVIEW_CHANGED')
    next_stage={'prior':'mapping','mapping':'execution'}[stage]
    if reviews.current(task)['stages'][next_stage].get('draft'):
        return

    def call(tool,args):
        call_id='delegated-extension-'+uuid4().hex
        result=controller.tools.call(tool,args,task_id=task,session_id=session,call_id=call_id)
        key='tool-result:'+call_id
        store.event(task,'tool.result',result,key=key)
        if not result['ok']:
            raise ValueError(result.get('error',{}).get('code','DELEGATED_EXTENSION_TOOL_FAILED'))
        with store.db() as db:
            event=db.execute('SELECT id FROM events WHERE task_id=? AND event_key=?',(task,key)).fetchone()[0]
        return result['data'],event

    if stage=='mapping':
        content=current['draft']['payload']['content']
        if fingerprint(content['plan_object'])!=fingerprint(plan):
            raise ValueError('DELEGATED_EXTENSION_MAPPING_CHANGED')
        call('simulation_prepare',{'snapshot_id':content['native_snapshot_id'],'plan_object':plan})
        return

    call('fluent_connect',{})
    scan,event=call('simulation_scan',{})
    groups={row['object_name']:row for row in scan['angle_controls']}
    proposal=plan['proposal']
    variables=[]
    for var in proposal['variables']:
        object_name=plan['bindings'][var['id']]['object_name']
        row=groups[object_name]
        if row['initial_angle_deg']!=var['initial_value']:
            raise ValueError('DELEGATED_EXTENSION_NATIVE_INITIAL_CHANGED')
        variables.append({'name':var['id'],'meaning':var['name'],'unit':'deg',
            'range':f"{var['minimum']} to {var['maximum']}; initial {row['initial_angle_deg']}",
            'object':object_name,'native_path':row['collection']+'.'+object_name+'.momentum.flow_direction',
            'case_binding':row['coordinate_convention'],'software_support':'Registered independent XYZ adapter',
            'verification':'Current native scan; Runner validates direction writes by readback'})
    obj=proposal['objective']
    call('workbench_publish',{'stage':'mapping','evidence_event_ids':[event],'content':{
        'summary':'按本轮冻结合同映射两入口及温度目标，等待本轮映射审批。',
        'evidence':[scan['snapshot_id']],'uncertainties':['原生稳定会话 UUID 不可用；同策略基线证据独立归档。'],
        'blockers':[],'variables':variables,'objective':{'report':obj['metric_key'],'direction':obj['direction'],
            'unit':obj['unit'],'definition':obj['semantic_metric']},
        'constraints':proposal['preserved_conditions'],'native_snapshot_id':scan['snapshot_id'],'plan_object':plan}})


def install(app, security, reviews):
    service = Delegations(app, security, reviews)
    app.state.diagnostic_delegations = service

    @app.post('/internal/diagnostic-delegations')
    async def register(body: DiagnosticDelegation, request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + security.admin):
            raise HTTPException(403, 'LOCAL_MAINTENANCE_AUTHORITY_REQUIRED')
        return service.create(body)
