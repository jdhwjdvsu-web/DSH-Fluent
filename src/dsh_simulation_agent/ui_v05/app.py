"""Independent UI candidate on the existing Platform API, SDK and approval service."""
import asyncio
import hmac
import json
import re
import os
from pathlib import Path
import secrets
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, FileResponse, Response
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


class ScientificReview(Strict):
    request_id: str = Field(min_length=8, max_length=100)
    draft_sha: str = Field(pattern=r'^[a-f0-9]{64}$')
    decision: Literal['accept','revise']
    feedback: str = Field(default='', max_length=6000)


class ResearchGoal(Strict):
    goal: str = Field(min_length=1,max_length=6000)

class ExecutionVersionRequest(Strict):
    request_id: str = Field(min_length=8,max_length=100)
    base_execution_sha: str = Field(pattern=r'^[a-f0-9]{64}$')
    plan_object: dict








def runtime_manifest(root, development=False, native_standard=False):
    paths = [p for folder in ('src/dsh_simulation_agent/ui_v05', 'plugins/simulation-agent-ui-v05', *(['src/dsh_simulation_agent/capability_unlock', 'src/dsh_simulation_agent/p3', 'src/dsh_simulation_agent/p4', 'plugins/simulation-agent-development'] if development else []))
             for p in (root / folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
    paths += [root / p for p in ('src/dsh_simulation_agent/p3/app.py', 'services/dsh-bridge/agent.mjs',
              'services/dsh-bridge/runtime.mjs', 'services/dsh-bridge/network.mjs', 'plugins/simulation-agent/p25-context.patch.yml')]
    if native_standard:
        paths += [p for p in (root/'src').rglob('*.py') if '__pycache__' not in p.parts]
        paths += [p for folder in ('plugins/simulation-agent-standard','services/dsh-bridge') for p in (root/folder).rglob('*') if p.is_file()]
        paths += [root/p for p in ('src/dsh_simulation_agent/native_standard.py','src/dsh_simulation_agent/bridge.py','src/dsh_simulation_agent/api.py','plugins/simulation-agent/plugin.mjs')]
    manifest = {str(p.relative_to(root)): sha(p) for p in paths}
    return manifest


def create_app(root, workspace, evidence, port=8797, *, development=False, native_standard=False, offline_fixture=False):
    root, workspace, evidence = Path(root).resolve(), Path(workspace).resolve(), Path(evidence).resolve()
    assets_path=root.parent/'runtime-assets.json'
    assets=read(assets_path) if assets_path.is_file() else {}
    retained=(assets.get('primary_source')==str(root) and assets.get('primary_workspace')==str(workspace))
    if (not workspace.is_relative_to(root / 'workspace/ui-v05') and not retained) or not evidence.is_relative_to(root / 'evidence/ui-v05'):
        raise ValueError('UI_OWNED_WORKSPACE_REQUIRED')
    workspace.mkdir(parents=True, exist_ok=True)
    evidence.mkdir(parents=True, exist_ok=True)
    manifest = runtime_manifest(root,development,native_standard)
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
                           permissions='TASK_EXPERIMENT_COPIES' if development else 'READ_ONLY_ENGINEERING_AND_ADVISORY_DRAFTS', P26='NOT_RELEASED_EVIDENCE_EXCEPTION')
    if native_standard:
        app.state.route.update(native_standard=True,offline_fixture=offline_fixture,effective_profile='simulation-agent-native-development-v1',permissions='NATIVE_WORKSPACE_WRITE_WITH_SEPARATE_ENGINEERING_GATES')
        # Case scans belong to Task bindings, not the global provider/tool route.
        app.state.route['snapshot_sha256']=fingerprint(tools.schemas())
        app.state.native_offline=offline_fixture
        if controller:controller.offline_native=offline_fixture
    reviews = Reviews(app.state.store, catalog)
    tools.reviews = reviews
    app.state.catalog, app.state.reviews = catalog, reviews
    if controller:
        from ..capability_unlock.material_study_review import approval_scope
        app.state.material_study_review_scope = lambda task,stage,draft: approval_scope(controller,task,stage,draft)
    security = LocalAccess(workspace, app.state.store, port)
    app.state.security = security
    create_lock = asyncio.Lock()
    continuations = set()

    def continue_research(task_id, key, text):
        """Continue the existing native DSH Session; never creates another Agent."""
        if key in continuations: return
        continuations.add(key)
        async def resume():
            previous=app.state.running.get(task_id)
            if previous and not previous.done(): await asyncio.shield(previous)
            task=app.state.store.task(task_id)
            if task['stopped']: return
            message_id='p1-message-scientific-'+fingerprint(key)[:48]
            _,created=app.state.store.message(task_id,message_id,text,source='scientific_workflow')
            if not created: return
            from ..api import Message
            future=asyncio.create_task(app.state.run_message(task,Message(message_id=message_id,text=text)))
            app.state.running[task_id]=future
            await future
        asyncio.create_task(resume())

    app.state.continue_research=continue_research
    spec_path = workspace / 'execution-spec.json'
    service = None
    app.state.p2 = service
    security.install(app)

    def control(request):
        if not hmac.compare_digest(request.headers.get('x-ui-human-control', ''), security.csrf(request)):
            raise HTTPException(403, 'HUMAN_CONTROL_REQUIRED')

    from .workspaces import install as install_window_workspaces
    install_window_workspaces(app,security,control)
    from .history_archive import install as install_history_archive
    install_history_archive(app,workspace,security)
    from .delegations import install as install_delegations
    install_delegations(app,security,reviews)

    def owned(task_id):
        try:
            task = app.state.store.task(task_id)
            reviews.binding(task_id)
        except (KeyError, ValueError):
            raise HTTPException(404, 'UI_TASK_NOT_FOUND') from None
        from ..api import route_matches
        if not route_matches(task['route'], app.state.route):
            raise HTTPException(409, 'TASK_ROUTE_CHANGED_NEW_TASK_REQUIRED')
        return task

    if native_standard:
        from ..native_standard import install
        install(app,control,owned)

    from .observability import activity as project_activity, install as install_observability
    def activity(task_id):return project_activity(app,task_id)
    install_observability(app,owned)
    from .reports import install as install_reports
    install_reports(app,root,workspace,owned)

    @app.exception_handler(P2Error)
    async def p2_error(request, exc):
        return JSONResponse({'code': str(exc)}, status_code=409)

    @app.exception_handler(ValueError)
    async def value_error(request, exc):
        return JSONResponse({'code': str(exc)[:180]}, status_code=409)

    @app.get('/api/ui/bootstrap')
    async def bootstrap(request: Request):
        return {'human_control': security.csrf(request), 'route': app.state.route,'api_contract_version':1,
                'credential_available': bool(os.environ.get('DSH_FLUENT_API_KEY')),
                'production': 'NOT_SWITCHED', 'execution_enabled': development, 'development': development,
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
        new_window=body.get('new_window',False)
        if type(new_window) is not bool:raise ValueError('INVALID_WINDOW_LAUNCH')
        return {'ticket': security.issue(owner=owner,preserve_current=new_window)}

    @app.post('/internal/ui-shutdown')
    async def shutdown(request: Request):
        if not hmac.compare_digest(request.headers.get('authorization', ''), 'Bearer ' + security.admin):
            raise HTTPException(403, 'LOCAL_LAUNCHER_REQUIRED')
        if not hasattr(app.state, 'request_shutdown'):
            raise HTTPException(409, 'OWNED_SERVER_LIFECYCLE_UNAVAILABLE')
        if controller and any(controller.execution.status(r['task'],r['plan'])['status']=='RUNNING' for r in list(controller.execution.runs.values())):
            raise HTTPException(409,'ACTIVE_JOB_SERVICE_PRESERVED')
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
        return {'tasks': [{**json.loads(row['payload']),'current_runtime':app.state.store.task(row['task_id'])['route']==app.state.route} for row in rows]}

    @app.post('/api/ui/models/{model_id}/reset-tasks')
    async def reset_tasks(model_id: str, request: Request):
        control(request)
        owner = security.owner(request)
        security.owns_model(owner, model_id)
        from .task_reset import reset_model_tasks
        async with create_lock:
            return await reset_model_tasks(app, controller, model_id, owner)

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
    async def projection(task_id: str,compact: bool=False):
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
            state['model_resources'] = controller.model_state(state['binding']['model_id'],task_id)
            state['capability'] = controller.status(task_id)
            if compact:
                from .observability import compact_runs
                state['capability']['execution_runs']=compact_runs(state['capability']['execution_runs'])
            state['current_jobs'] = [job for run in state['capability']['execution_runs'] for job in run.get('jobs',[])]
            state.update(controller.execution.versions.projection(task_id))
        return {'task': app.state.store.task(task_id), **state, 'plans': plans,
                'activity':activity(task_id),
                'current_runtime':__import__('dsh_simulation_agent.api',fromlist=['route_matches']).route_matches(app.state.store.task(task_id)['route'],app.state.route)}

    @app.get('/api/ui/tasks/{task_id}/material-results.csv')
    async def material_results_csv(task_id: str):
        from ..capability_unlock.material_convergence import csv_export
        task = owned(task_id)
        if not controller:
            raise HTTPException(404, "MATERIAL_RESULTS_UNAVAILABLE")
        try:
            csv = await asyncio.to_thread(csv_export, controller, task_id, task["session_id"])
        except (OSError, KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc)[:300]) from None
        return Response(csv.encode("utf-8-sig"), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="DSH-Fluent-material-results.csv"',
                                 "Cache-Control": "private, no-store"})

    @app.get('/api/ui/tasks/{task_id}/material-convergence/{group}/{kind}.svg')
    async def material_convergence_figure(task_id: str, group: str, kind: str):
        from ..capability_unlock.material_convergence import figure
        task = owned(task_id)
        if not controller or (group, kind) not in {
            ("all", "maximum"), *((g, k) for g in "ABCDE" for k in ("residual", "temperature"))
        }:
            raise HTTPException(404, "MATERIAL_CONVERGENCE_FIGURE_UNKNOWN")
        try:
            svg = await asyncio.to_thread(figure, controller, task_id, task["session_id"], group, kind)
        except (OSError, KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc)[:300]) from None
        return Response(svg, media_type="image/svg+xml",
                        headers={"Cache-Control": "private, no-store", "Content-Security-Policy": "sandbox; default-src 'none'"})

    @app.get('/api/ui/tasks/{task_id}/material-report.md')
    async def material_report(task_id: str, request: Request):
        from ..capability_unlock.material_scientific_report import archive
        task = owned(task_id)
        security.owns(security.owner(request), task_id)
        if not controller:
            raise HTTPException(404, "MATERIAL_REPORT_UNAVAILABLE")
        try:
            result = await asyncio.to_thread(archive, controller, task_id, task["session_id"])
        except (OSError, KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc)[:300]) from None
        return FileResponse(result["path"], media_type="text/markdown",
                            filename="DSH-Fluent-100W-material-study.md",
                            headers={"Cache-Control": "private, no-store"})

    @app.get('/api/ui/tasks/{task_id}/material-artifacts/{job_id}/{artifact}')
    async def material_artifact(task_id: str, job_id: str, artifact: str, request: Request):
        from ..capability_unlock.resources import safe_path
        owned(task_id)
        security.owns(security.owner(request), task_id)
        artifact_types = {"temperature_image": "image/png", "velocity_image": "image/png",
                          "case": "application/octet-stream", "data": "application/octet-stream"}
        if (not controller or artifact not in artifact_types
                or not re.fullmatch(r"job-[0-9a-f]{20}", job_id)):
            raise HTTPException(404, "MATERIAL_ARTIFACT_NOT_FOUND")
        for run in controller.execution.runs.values():
            if run["task"] != task_id:
                continue
            status = controller.execution.status(task_id, run["plan"])
            job = next((item for item in status["jobs"] if item.get("job_id") == job_id), {})
            result = job.get("result") or {}
            identity = result.get("material_job_binding") or {}
            if (job.get("worker_state") != "SUCCEEDED" or identity.get("task_id") != task_id
                    or identity.get("job_id") != job_id or identity.get("session_id") != run["session"]):
                continue
            files = ((result.get("material_study") or {}).get("artifacts") or {}).get("files") or {}
            file_receipt = files.get(artifact)
            media_type = artifact_types[artifact]
            try:
                folder = Path(job["result_evidence"]).parent
                if artifact in {"temperature_image", "velocity_image"}:
                    from ..capability_unlock.material_postprocessing import receipt, _folder
                    saved = receipt(controller, task_id, status)
                    recovered = (saved or {}).get("groups", {}).get(job["trial_id"], {}).get("images", {}).get(artifact)
                    if recovered:
                        folder = _folder(controller, task_id, run["plan"])
                        file_receipt, media_type = recovered, "image/svg+xml"
                if not file_receipt:
                    break
                path = safe_path(folder, file_receipt["path"], exists=True)
                if sha(path) != file_receipt["sha256"] or path.stat().st_size != file_receipt["bytes"]:
                    raise ValueError("MATERIAL_ARTIFACT_IDENTITY_CHANGED")
            except (OSError, KeyError, ValueError):
                raise HTTPException(409, "MATERIAL_ARTIFACT_IDENTITY_CHANGED") from None
            return FileResponse(path, media_type=media_type,
                                filename=path.name if artifact in {"case", "data"} else None,
                                headers={"Cache-Control": "private, no-store", "Content-Security-Policy": "sandbox; default-src 'none'"})
        raise HTTPException(404, "MATERIAL_ARTIFACT_NOT_FOUND")

    @app.get('/api/ui/tasks/{task_id}/execution-versions')
    async def execution_versions(task_id:str):
        owned(task_id)
        if not controller:raise HTTPException(409,'EXECUTION_VERSION_UNAVAILABLE')
        return controller.execution.versions.projection(task_id)

    @app.post('/api/ui/tasks/{task_id}/execution-versions')
    async def create_execution_version(task_id:str,body:ExecutionVersionRequest,request:Request):
        control(request);owned(task_id)
        if not controller:raise HTTPException(409,'EXECUTION_VERSION_UNAVAILABLE')
        async with create_lock:
            value,created=await asyncio.to_thread(controller.execution.versions.create,task_id,body.request_id,body.base_execution_sha,body.plan_object)
        return JSONResponse({'version':next(v for v in value['versions'] if v.get('request_id')==body.request_id),
            'projection':value,'created':created},status_code=201 if created else 200)

    @app.post('/api/ui/tasks/{task_id}/goal')
    async def set_goal(task_id: str, body: ResearchGoal, request: Request):
        control(request);owned(task_id)
        security.owns(security.owner(request),task_id)
        return reviews.set_goal(task_id,body.goal)

    @app.post('/api/ui/tasks/{task_id}/reviews/{stage}')
    async def scientific_review(task_id: str, stage: str, body: ScientificReview, request: Request):
        control(request);task=owned(task_id)
        security.owns(security.owner(request),task_id)
        async with create_lock:
            authority=app.state.diagnostic_delegations.resolve(request,task_id,stage,body.draft_sha,
                                                               decision=body.decision,feedback=body.feedback)
            # A replay of a historical accepted request is read-only, even when a
            # new execution card is now current. Never route it to the new plan.
            with reviews.store.db() as db:
                previous=db.execute('SELECT * FROM ui_reviews WHERE id=?',(body.request_id,)).fetchone()
            if previous:
                previous=dict(previous)
                with reviews.store.db() as db:
                    saved=db.execute('SELECT payload FROM ui_review_authorities WHERE review_id=?',(previous['id'],)).fetchone()
                if (json.loads(saved[0]) if saved else None)!=authority:raise ValueError('REVIEW_AUTHORITY_CONFLICT')
                if authority:previous['authority']=authority
                if (previous['task_id'],previous['stage'],previous['draft_sha'],previous['decision'],previous['feedback'])!=(task_id,stage,body.draft_sha,body.decision,body.feedback):
                    raise ValueError('IDEMPOTENCY_CONFLICT')
                run=next((r for r in controller.execution.runs.values() if r.get('review_id')==previous['id'] and r['task']==task_id),None) if controller else None
                return {'review':previous,'execution':run,'duplicate':True,'automatic_submission':False}
            if controller and any(r['task']==task_id for r in controller.execution.runs.values()):
                # Once reserved, the finite campaign cannot be changed or repeated.
                item=reviews.current(task_id)['stages'].get(stage,{})
                new_version=(item.get('draft') or {}).get('payload',{}).get('content',{}).get('execution_version_id')
                if new_version and stage=='execution':
                    controller.execution.versions.ensure_available(task_id)
                elif body.decision!='accept' or not item.get('review') or item['review']['draft_sha']!=body.draft_sha:
                    raise ValueError('CAMPAIGN_RESERVED_REVIEW_IMMUTABLE')
            extension=(app.state.diagnostic_delegations.extension_plan(task_id,authority)
                       if controller and stage in ('prior','mapping') and body.decision=='accept' else None)
            review=reviews.review(task_id,stage,body.draft_sha,body.decision,body.feedback,body.request_id,authority=authority)
            if extension:
                from .delegations import continue_extension
                async def advance_extension():
                    previous=app.state.running.get(task_id)
                    if previous and not previous.done():await asyncio.shield(previous)
                    try:
                        await asyncio.to_thread(continue_extension,controller,task_id,task['session_id'],stage,review,extension)
                    except (ValueError,KeyError,OSError) as exc:
                        app.state.store.event(task_id,'ui.execution.diagnostic',
                            {'code':'DELEGATED_EXTENSION_CONTINUATION_FAILED','stage':stage,'error':str(exc)})
                asyncio.create_task(advance_extension())
                return {'review':review,'continuation_scheduled':True}
            if stage=='execution' and controller and reviews.current(task_id)['stages']['execution']['draft']['payload']['content'].get('execution_version_id') and body.decision=='revise':
                # Revision requests do not launch the native solver to compile a review.
                return {'review':review,'continuation_scheduled':False,'execution_version_revision_required':True}
            if body.decision=='accept' and stage=='execution' and controller:
                plan=reviews.require(task_id,'execution')['draft']['payload']['content']['plan_id']
                try:
                    run=await asyncio.to_thread(controller.execution.start,task_id,task['session_id'],plan)
                    return {'review':review,'execution':run,'automatic_submission':True}
                except (ValueError,OSError) as exc:
                    app.state.store.event(task_id,'ui.execution.diagnostic',{'plan':plan,'error':str(exc),'human_review_preserved':True})
                    continue_research(task_id,review['id']+'-diagnostic',
                        '第三次科研审批已通过（审批主体：'+('Codex，用户明确委托' if authority else '真实用户UI')+'），但自动提交前技术校验失败：'+str(exc)+
                        '。读取当前状态并诊断、正常恢复连接/扫描；不得放宽科学方案、Gate或预算。相同科研内容重新prepare复用审批并自动提交，不得要求第四次批准。')
                    return {'review':review,'automatic_submission':False,'diagnostic':str(exc)}
            action=('审批已通过，继续下一阶段。' if body.decision=='accept' else '用户要求修改当前阶段，修订后重新展示当前阶段，停止等待UI审批。反馈：'+body.feedback)
            material_content=reviews.current(task_id)['stages'][stage]['draft']['payload']['content']
            from ..capability_unlock.material_study_review import from_content
            next_steps=(
                '先调用 capability_operations 查看本任务 material_study 的已注册操作。'
                '先验批准后通过受控 adapter 生成五组原生读回并发布 mapping。'
                '映射批准后通过受控 fluent_execution_prepare 编译五组执行计划。每阶段发布后停止。'
                if from_content(material_content) is not None else
                '先调用workbench_context核对当前Task/Case及三阶段状态。先验通过后完成原生扫描、参数和目标映射并workbench_publish mapping；映射通过后simulation_prepare生成完整执行审批卡。发布后停止等待真实UI审批。第三次审批已自动提交，无需再请求运行或其他批准。'
            )
            continue_research(task_id,review['id'],
                '服务端科研状态通知（不是代替用户的消息）：'+stage+' '+action+next_steps)
            return {'review':review,'continuation_scheduled':True}




    @app.get('/api/ui/history')
    async def history():
        return historical_jobs(root)

    @app.get('/api/ui/demo-evidence')
    async def demo_evidence():
        # Explicit read-only replay, separate from Task results and approvals.
        path = workspace / 'demo-evidence.json'
        if not path.is_file():raise HTTPException(404, 'NO_PUBLISHED_DEMO_EVIDENCE')
        value = read(path)
        if value.get('mode') != 'HISTORICAL_REPLAY':raise HTTPException(409, 'INVALID_DEMO_EVIDENCE')
        for item in value['cases'].values():
            for record in item['sources']:
                source = Path(record['path'])
                if not source.is_file() or sha(source) != record['sha256']:
                    raise HTTPException(409, 'HISTORICAL_SOURCE_CHANGED')
        return value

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
        try:
            rows = app.state.store.events(task_id, after)
        except KeyError as exc:
            if exc.args != ('TASK_NOT_FOUND',):
                raise
            raise HTTPException(404, 'TASK_NOT_FOUND') from None
        return {'events': [public_row(r) for r in rows]}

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
                try:
                    rows = app.state.store.events(task_id, cursor)
                except KeyError as exc:
                    if exc.args != ('TASK_NOT_FOUND',):
                        raise
                    return  # Reset removed this task; end the old SSE normally.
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
        from contextlib import asynccontextmanager
        original_lifespan=app.router.lifespan_context
        @asynccontextmanager
        async def scientific_lifespan(application):
            loop=asyncio.get_running_loop()
            def finished(task_id,plan_id):
                from ..capability_unlock.material_study_review import from_content
                state=reviews.current(task_id)['stages']['execution']
                content=(state.get('draft') or {}).get('payload',{}).get('content',{})
                if from_content(content) is not None:
                    message=('五材料原生Worker运行结束。先通过capabilities_describe调用material_study_saved_field_review，'
                             '依据真实Worker保存场补齐温度与速度截面，再读取simulation_verify和'
                             '通过capabilities_describe调用material_study_scientific_report。审核Gate、复算和H1–H5，'
                             '保留缺失或失败证据，不得再提交Job或扩预算。计划ID：'+plan_id)
                else:
                    message=('现有通用Runner执行结束。请读取simulation_results和simulation_verify，依据真实Job、Gate和独立复算分析结果并给出结论；'
                             '基线Gate失败时停止候选比较并诊断，不能宣称寻优成功。不得再次提交或增加预算。计划ID：'+plan_id)
                loop.call_soon_threadsafe(continue_research,task_id,plan_id+'-finished',message)
            app.state.scientific_execution_finished=finished
            async with original_lifespan(application):
                recovery=asyncio.create_task(asyncio.to_thread(controller.execution.recover_prepared))
                try:yield
                finally:
                    if recovery.done():await recovery
        app.router.lifespan_context=scientific_lifespan
        if native_standard and (root.parent/'runtime-assets.json').is_file():
            from .source_changes import install
            install(app,root,workspace,port,control,owned)
    return app
