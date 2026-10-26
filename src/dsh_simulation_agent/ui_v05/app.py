"""Independent UI candidate on the existing Platform API, SDK and approval service."""
import asyncio
import hmac
import json
import os
from pathlib import Path
import secrets
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from ..api import create_app as platform_app
from ..p3.app import staged_runtime
from ..p2 import P2Service, P2Error
from .domain import Catalog, Reviews, fingerprint, historical_jobs, read, sha
from .tools import WorkbenchTools
from .security import LocalAccess


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CreateTask(Strict):
    request_id: str = Field(pattern=r'^[a-zA-Z0-9-]{8,100}$')
    model_id: str = Field(pattern=r'^model-[a-f0-9]{24}$')
    goal: str = Field(min_length=1, max_length=6000)


class Review(Strict):
    review_id: str = Field(pattern=r'^[a-zA-Z0-9-]{8,100}$')
    stage: Literal['prior', 'mapping']
    draft_sha: str = Field(pattern=r'^[a-f0-9]{64}$')
    decision: Literal['accept', 'revise']
    feedback: str = Field(max_length=4000)


class Approval(Strict):
    fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    approved_by: str = Field(min_length=1, max_length=120)


class ReviewedP2(P2Service):
    def payload(self, task_id, session_id, version, parameters):
        value = super().payload(task_id, session_id, version, parameters)
        state = self.reviews.current(task_id)
        model = self.reviews.catalog.get(state['binding']['model_id'])
        if model['case_sha256'] != value['case_sha256'] or model['data_sha256'] != value['data_sha256']:
            raise P2Error('PLAN_MODEL_IDENTITY_MISMATCH')
        for name in ('prior', 'mapping'):
            if state['stages'][name]['status'] != 'REVIEWED':
                raise P2Error('CURRENT_PRIOR_AND_MAPPING_REVIEWS_REQUIRED')
        draft = state['stages']['execution']['draft']
        if not draft or state['stages']['execution']['status'] == 'STALE':
            raise P2Error('CURRENT_EXECUTION_DRAFT_REQUIRED')
        # Only an explicitly proposed fixed baseline can be translated to the existing executor.
        content = draft['payload']['content']
        objective = content.get('objective', {})
        if any(objective.get(k) != value['objective'][k] for k in ('report', 'unit', 'direction')):
            raise P2Error('DRAFT_OBJECTIVE_NOT_SUPPORTED_BY_P2_EXECUTOR')
        if content.get('execution_parameters') != value['parameters']:
            raise P2Error('DRAFT_PARAMETERS_NOT_EXACT_FIXED_BASELINE')
        value['ui_review_chain_sha256'] = state['review_chain_sha256']
        value['ui_model_binding_sha256'] = state['binding']['binding_sha256']
        value['ui_code_sha256'] = self.ui_code_sha256
        value['ui_execution_scope'] = 'FIXED_P2_BASELINE_ONLY_NO_OPTIMIZATION'
        return value


def create_app(root, workspace, evidence, port=8797, *, development=False, native_standard=False, offline_fixture=False):
    root, workspace, evidence = Path(root).resolve(), Path(workspace).resolve(), Path(evidence).resolve()
    if not workspace.is_relative_to(root / 'workspace/ui-v05') or not evidence.is_relative_to(root / 'evidence/ui-v05'):
        raise ValueError('UI_OWNED_WORKSPACE_REQUIRED')
    workspace.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    paths = [p for folder in ('src/dsh_simulation_agent/ui_v05', 'plugins/simulation-agent-ui-v05', *(['src/dsh_simulation_agent/capability_unlock', 'src/dsh_simulation_agent/p3', 'src/dsh_simulation_agent/p4', 'plugins/simulation-agent-development'] if development else []))
             for p in (root / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    paths += [root / p for p in ('src/dsh_simulation_agent/p3/app.py', 'services/dsh-bridge/agent.mjs',
              'services/dsh-bridge/runtime.mjs', 'services/dsh-bridge/network.mjs', 'plugins/simulation-agent/p25-context.patch.yml')]
    if native_standard:
        paths += [p for p in (root/'src').rglob('*.py') if '__pycache__' not in p.parts]
        paths += [p for folder in ('plugins/simulation-agent-standard','services/dsh-bridge') for p in (root/folder).rglob('*') if p.is_file()]
        paths += [root/p for p in ('src/dsh_simulation_agent/native_standard.py','src/dsh_simulation_agent/bridge.py','src/dsh_simulation_agent/api.py','plugins/simulation-agent/plugin.mjs')]
    manifest = {str(p.relative_to(root)): sha(p) for p in paths}
    code = fingerprint(manifest)
    code_file = workspace / 'runtime-identity.json'
    if code_file.exists():
        previous = read(code_file)
        if previous['code_sha256'] != code:
            raise ValueError('UI_CODE_CHANGED_USE_NEW_WORKSPACE')
        runtime = root if native_standard else workspace / 'runtime-source'
        if sha(runtime / ('services/dsh-bridge/native-standard.mjs' if native_standard else 'services/dsh-bridge/agent.mjs')) != previous['bridge_sha256']:
            raise ValueError('STAGED_BRIDGE_CHANGED')
    else:
        runtime = root if native_standard else staged_runtime(root, workspace, 'simulation-agent-development' if development else 'simulation-agent-ui-v05')
        code_file.write_text(json.dumps({'files': manifest, 'code_sha256': code,
            'bridge_sha256': sha(runtime / ('services/dsh-bridge/native-standard.mjs' if native_standard else 'services/dsh-bridge/agent.mjs')),
            'native_patch_sha256': sha(root/'plugins/simulation-agent/p25-context.patch.yml') if native_standard else sha(runtime / 'p5-native-context.patch.json'),
            'native_loop_unchanged': True}, indent=2), encoding='utf-8')
    catalog = Catalog(root, workspace)
    controller = None
    if development:
        from ..capability_unlock.app import Controller
        from ..capability_unlock.tools import UnlockTools
        controller = Controller(root, workspace, evidence)
        tools = UnlockTools(catalog, controller)
    else:
        tools = WorkbenchTools(catalog)
    tools.preview_runtime_manifest = root / 'config/dsh/build-manifest.json'
    tools.dependency_security_manifest = root / 'config/dsh/security/release-01b/manifest.json'
    app = platform_app(root=runtime, workspace=workspace / 'agent', snapshot=tools.path,
                       connection_file=root/'config/dsh/model.offline.json' if offline_fixture else (root / 'config/dsh/model.json') if (root / 'config/dsh/model.json').exists() else root / 'config/dsh/model.example.json', port=port, tool_set=tools, tool_timeout=360 if development else 20)
    app.title = 'DSH-Fluent v0.5.0-preview'
    app.state.route.update(effective_profile='simulation-agent-development' if development else 'simulation-agent-ui-v05', ui_code_sha256=code,
                           dependency_security_sha256=sha(tools.dependency_security_manifest),
                           permissions='SCOPED_DEVELOPMENT_R_D_E' if development else 'READ_ONLY_ENGINEERING_AND_ADVISORY_DRAFTS', P26='NOT_RELEASED_EVIDENCE_EXCEPTION')
    if native_standard:
        app.state.route.update(native_standard=True,offline_fixture=offline_fixture,effective_profile='simulation-agent-native-development-v1',permissions='NATIVE_WORKSPACE_WRITE_WITH_SEPARATE_ENGINEERING_GATES')
        app.state.native_offline=offline_fixture
        if controller:controller.offline_native=offline_fixture
    reviews = Reviews(app.state.store, catalog)
    tools.reviews = reviews
    app.state.catalog, app.state.reviews = catalog, reviews
    security = LocalAccess(workspace, app.state.store, port)
    app.state.security = security
    create_lock = asyncio.Lock()
    spec_path = workspace / 'execution-spec.json'
    service = None
    if spec_path.exists():
        service = ReviewedP2(root, workspace / 'execution', spec_path, workspace / 'never-authorized-preflight.json')
        service.reviews, service.ui_code_sha256 = reviews, code
    app.state.p2 = service
    security.install(app)

    def control(request):
        if not hmac.compare_digest(request.headers.get('x-ui-human-control', ''), security.csrf(request)):
            raise HTTPException(403, 'HUMAN_CONTROL_REQUIRED')

    def owned(task_id):
        try:
            task = app.state.store.task(task_id)
            reviews.binding(task_id)
        except (KeyError, ValueError):
            raise HTTPException(404, 'UI_TASK_NOT_FOUND') from None
        if task['route'] != app.state.route:
            raise HTTPException(409, 'TASK_ROUTE_CHANGED_NEW_TASK_REQUIRED')
        return task

    if native_standard:
        from ..native_standard import install
        install(app,control,owned)

    @app.exception_handler(P2Error)
    async def p2_error(request, exc):
        return JSONResponse({'code': str(exc)}, status_code=409)

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse({'code': str(exc)[:180]}, status_code=409)

    @app.get('/api/ui/bootstrap')
    async def bootstrap(request: Request):
        return {'human_control': security.csrf(request), 'route': app.state.route,
                'credential_available': bool(os.environ.get('DSH_FLUENT_API_KEY')),
                'production': 'NOT_SWITCHED', 'execution_enabled': False, 'development': development,
                'context_capacity': 'PROVIDER_NOT_VERIFIED', 'output_meter': 'NOT_VERIFIED',
                'native_compaction': 'P25_NATIVE_PATCH_REUSED', 'P5': 'NOT_VERIFIED',
                'P26': 'NOT_RELEASED_EVIDENCE_EXCEPTION','native_standard':native_standard,'offline_fixture':offline_fixture}

    class Ticket(Strict):
        ticket: str = Field(min_length=20, max_length=100)

    @app.post('/api/ui/authorize')
    async def authorize(body: Ticket, request: Request):
        return security.authorize(request, body.ticket)

    @app.post('/internal/ui-ticket')
    async def issue_ticket(request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + security.admin):
            raise HTTPException(403, 'LOCAL_LAUNCHER_REQUIRED')
        body = await request.json() if request.headers.get('content-type','').startswith('application/json') else {}
        owner=body.get('owner')
        if owner is not None and not __import__('re').fullmatch('[a-f0-9]{32}',owner):
            raise ValueError('INVALID_OWNER')
        return {'ticket': security.issue(owner=owner)}

    @app.post('/internal/ui-shutdown')
    async def shutdown(request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + security.admin):
            raise HTTPException(403, 'LOCAL_LAUNCHER_REQUIRED')
        if not hasattr(app.state, 'request_shutdown'):
            raise HTTPException(409, 'OWNED_SERVER_LIFECYCLE_UNAVAILABLE')
        asyncio.get_running_loop().call_later(.1, app.state.request_shutdown)
        return {'owned_server_exit_requested': True, 'solver_stopped': False}

    @app.get('/api/ui/models')
    async def models(request: Request):
        owner = security.owner(request)
        with app.state.store.db() as db:
            ids = {r[0] for r in db.execute('SELECT model_id FROM ui_model_owners WHERE owner_id=?', (owner,))}
        items = [m for m in catalog.list() if m['model_id'] in ids]
        if controller:items = [controller.project_model(m) for m in items]
        return {'models':items, 'live_fluent_connected':any(m.get('loaded') for m in items)}

    @app.post('/api/ui/import')
    async def import_case(request: Request, filename: str, model_id: str | None = None, kind: str | None = None):
        control(request)
        from .uploads import import_resource
        return await import_resource(request,filename=filename,model_id=model_id,kind=kind,
            catalog=catalog,security=security,store=app.state.store,workspace=workspace,development=development)

    @app.get('/api/ui/tasks')
    async def tasks(request: Request):
        with app.state.store.db() as db:
            rows = db.execute('SELECT b.task_id,b.payload FROM ui_bindings b JOIN ui_task_owners o ON o.task_id=b.task_id WHERE o.owner_id=? ORDER BY b.rowid DESC LIMIT 100', (security.owner(request),)).fetchall()
        return {'tasks': [json.loads(row['payload']) for row in rows]}

    @app.post('/api/ui/tasks', status_code=201)
    async def create_task(body: CreateTask, request: Request):
        control(request)
        if not body.goal.strip():
            raise HTTPException(422, 'GOAL_REQUIRED')
        owner = security.owner(request)
        security.owns_model(owner, body.model_id)
        async with create_lock:
            task, created = reviews.create(app.state.route, body.request_id, body.model_id, body.goal.strip())
            with app.state.store.db() as db:
                db.execute('INSERT OR IGNORE INTO ui_task_owners VALUES(?,?)', (task['id'], owner))
            security.owns(owner, task['id'])
        return {'task': task, 'binding': reviews.binding(task['id']), 'created': created}

    @app.get('/api/ui/tasks/{task_id}')
    async def projection(task_id: str):
        owned(task_id)
        state = reviews.current(task_id)
        plans = []
        for item in service.task_plans(task_id) if service else []:
            plan = service.plan(item['id'])
            try:
                service.check_current(plan)
                current = True
            except (P2Error, ValueError, OSError):
                current = False
            plans.append({**item, 'payload': plan['payload'], 'current': current, 'execution_enabled': False})
        if controller:
            state['model_resources'] = controller.model_state(state['binding']['model_id'])
            state['capability'] = controller.status(task_id)
        return {'task': app.state.store.task(task_id), **state, 'plans': plans}

    @app.post('/api/ui/tasks/{task_id}/reviews')
    async def review(task_id: str, body: Review, request: Request):
        control(request)
        owned(task_id)
        if controller:
            result=app.state.human_approvals.review_button(task_id, security.owner(request), body)
            await app.state.continue_approval(task_id,result)
            return result
        return reviews.review(task_id, body.review_id, body.stage, body.draft_sha, body.decision, body.feedback)

    @app.post('/api/ui/tasks/{task_id}/plans')
    async def propose(task_id: str, request: Request):
        control(request)
        task = owned(task_id)
        if service is None:
            raise P2Error('PREVIEW_EXECUTION_NOT_CONFIGURED')
        result = service.propose(task_id, task['session_id'])
        app.state.store.event(task_id, 'plan.proposed', result)
        return result

    @app.post('/api/ui/plans/{plan_id}/approve')
    @app.post('/api/ui/plans/{plan_id}/submit')
    async def disabled_execution(plan_id: str, body: Approval, request: Request):
        control(request)
        raise P2Error('PREVIEW_EXECUTION_DISABLED')

    @app.post('/api/ui/tasks/{task_id}/execute')
    async def execute(task_id: str, request: Request):
        control(request)
        owned(task_id)
        raise P2Error('HUMAN_APPROVAL_REQUIRED_UI_STAGE_EXECUTION_DISABLED')

    @app.get('/api/ui/history')
    async def history():
        return historical_jobs(root)

    @app.get('/api/ui/evidence/{evidence_id}')
    async def evidence_file(evidence_id: str):
        raise HTTPException(404, 'NO_PUBLISHED_PRIVATE_EVIDENCE')

    # Keep original event IDs and ledger; restrict the browser projection to observable data.
    # Provider request/replay structures must never be transported to the Web UI.
    def public_row(row):
        row = dict(row)
        p = row['payload']
        if row['kind'] == 'session.event':
            kind = p.get('type')
            if kind == 'assistant/message':
                message = p.get('data', {}).get('message', {})
                row['payload'] = {'type': kind, 'data': {'message': {'role': 'assistant',
                    'content': [{'type': 'text', 'text': b.get('text', '')} for b in message.get('content', []) if b.get('type') == 'text']}}}
            elif kind in {'tool/call','tool/result','approval/asked','approval/decided','permission/preset','sandbox/mode','approval/policy','compaction/prune'}:
                data=p.get('data',{})
                if kind=='tool/call':
                    data={k:data[k] for k in ('turn','step','callId','name','arguments') if k in data}
                elif kind=='tool/result':
                    message=data.get('message',{})
                    data={'message':{k:message[k] for k in ('id','toolCallId','isError','content') if k in message},'meta':data.get('meta'),'error':data.get('error')}
                row['payload']={k:p[k] for k in ('type','seq','time') if k in p}|{'data':data}
            elif kind in {'turn/start', 'turn/end', 'tool/start', 'tool/end', 'compaction/start', 'compaction/end', 'llm/start', 'llm/end'}:
                reason = p.get('data', {}).get('reason', {})
                code = reason.get('error', {}).get('code')
                safe_reason = {'kind': reason.get('kind')}
                if isinstance(code, str) and code.replace('_', '').isalnum() and len(code) < 100:
                    safe_reason['error'] = {'code': code}
                row['payload'] = {'type': kind, 'data': {'reason': safe_reason} if kind == 'turn/end' else {}}
            else:
                row.update(kind='ui.event_omitted', payload={})
        elif row['kind'] not in {'task.created', 'user.message', 'tool.call', 'tool.result', 'message.failed',
              'RUNTIME_LOST', 'RUNTIME_CLOSED', 'STOP_REQUESTED', 'bridge.idle', 'bridge.ready', 'bridge.native.approval_pending','bridge.native.approval_closed','bridge.native.question_pending','bridge.native.question_closed', 'plan.proposed'} and not row['kind'].startswith('ui.'):
            row.update(kind='ui.event_omitted', payload={})
        return row

    app.router.routes[:] = [r for r in app.router.routes if getattr(r, 'path', '') not in
        {'/api/agent-v1/tasks/{task_id}/events', '/api/agent-v1/tasks/{task_id}/stream'}]

    @app.get('/api/agent-v1/tasks/{task_id}/events')
    async def events(task_id: str, after: int = 0):
        owned(task_id)
        if after < 0:
            raise HTTPException(422, 'INVALID_CURSOR')
        return {'events': [public_row(r) for r in app.state.store.events(task_id, after)]}

    @app.get('/api/agent-v1/tasks/{task_id}/stream')
    async def stream(task_id: str, request: Request, after: int = 0):
        owned(task_id)
        try:
            after = max(after, int(request.headers.get('last-event-id', '0')))
            if after < 0:
                raise ValueError()
        except ValueError:
            raise HTTPException(422, 'INVALID_CURSOR') from None
        async def generate():
            cursor = after
            while not await request.is_disconnected() and not getattr(app.state, 'preview_exit_requested', lambda: False)():
                try:
                    security.owner(request)
                except HTTPException:
                    return  # Expired/revoked browser authority cannot keep reading SSE.
                rows = app.state.store.events(task_id, cursor)
                for row in rows:
                    cursor = row['id']
                    yield f"id: {cursor}\nevent: agent\ndata: {json.dumps(public_row(row), ensure_ascii=False)}\n\n"
                if not rows:
                    yield ': keepalive\n\n'
                await asyncio.sleep(.25)
        return StreamingResponse(generate(), media_type='text/event-stream')

    # Replace only the candidate index. Old UI, routes, launchers and services are untouched.
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, 'path', '') not in {'/', '/api/agent-v1/tasks'}]
    dist = root / 'apps/web/dist'
    if not (dist / 'index.html').is_file():
        raise ValueError('WEB_BUILD_REQUIRED')

    @app.get('/', response_class=HTMLResponse)
    async def index():
        return (dist / 'index.html').read_text(encoding='utf-8')

    app.mount('/assets', StaticFiles(directory=dist / 'assets'), name='ui-v05-assets')
    if controller:
        app.state.capability = controller
        controller.mount(app)
        if native_standard and (root.parent/'runtime-assets.json').is_file():
            from .source_changes import install
            install(app,root,workspace,port,control,owned)
    return app
