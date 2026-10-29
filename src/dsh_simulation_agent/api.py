"""Opt-in read-only P1 Platform API. Does not mount or mutate the V3 app."""
import asyncio
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from dsh_fluent.dsh_model import load_connection
from .bridge import Bridge, NativeTurnError
from .store import Store
from .tools import Tools
from .lease import WorkspaceLease
from .context_release import validate_release


ROOT = Path(__file__).resolve().parents[2]


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=8000)
    message_id: str = Field(default_factory=lambda: "p1-message-" + uuid4().hex, pattern=r"^p1-message-[a-zA-Z0-9-]{1,80}$")


class ToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(max_length=100)
    arguments: dict
    session_id: str = Field(max_length=100)
    call_id: str = Field(max_length=240)


def route_matches(previous, current):
    # A qualified platform/UI release does not change the native provider, tool
    # roster, dependency security or Case binding. Preserve the original route.
    return {k:v for k,v in previous.items() if k!='ui_code_sha256'} == {k:v for k,v in current.items() if k!='ui_code_sha256'}


def create_app(*, workspace, snapshot, connection_file, port=8793, snapshot_kind="recorded_native_scan", root=ROOT,
               tool_timeout=5.0, tool_set=None, agent_profile="simulation-agent", context_release=None):
    root = Path(root).resolve()
    workspace = Path(workspace).resolve()
    # Even an accidental opt-in must never share the old task registry.
    legacy = root / "workspace/workbench"
    if workspace == legacy or legacy in workspace.parents or workspace in legacy.parents:
        raise ValueError("LEGACY_WORKSPACE_FORBIDDEN")
    connection = load_connection(Path(connection_file))
    if agent_profile not in {"simulation-agent", "simulation-agent-p2"}:
        raise ValueError("PROFILE_NOT_ALLOWED")
    release_identity=None
    if context_release is not None:
        for protected in (root/'workspace/simulation-agent-p1',root/'workspace/simulation-agent-p2'):
            if workspace==protected or protected in workspace.parents or workspace in protected.parents:
                raise ValueError('LEGACY_CONTEXT_WORKSPACE_FORBIDDEN')
        _,release_identity=validate_release(root,context_release,connection,agent_profile)
    store, tools = Store(workspace), tool_set or Tools(snapshot, snapshot_kind)
    fingerprint = hashlib.sha256(json.dumps(connection, sort_keys=True).encode()).hexdigest()
    route = {"provider": connection["provider"], "model": connection["model"], "protocol": connection["protocol"],
             "connection_sha256": fingerprint, "profile": agent_profile, "commit": "687f282e8625c6b8d11ff58211a90524be2e4317",
             "snapshot_sha256": tools.digest}
    if release_identity is not None:
        route['context_release']=release_identity
    bridges, running = {}, {}
    tool_tasks = {}
    endpoint = f"http://127.0.0.1:{port}/internal/tools"
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        lease = WorkspaceLease(workspace)
        lease.acquire()
        try:
            store.recover_interrupted()
            reconcile=getattr(app.state,'reconcile_tool_receipts',None)
            if reconcile:reconcile()
            yield
        finally:
            # Teardown owns only these P1 bridges. No solver/service process handles exist here.
            for background in list(running.values()):
                if not background.done():
                    background.cancel()
            await asyncio.gather(*running.values(), return_exceptions=True)
            try:
                for bridge in list(bridges.values()):
                    await bridge.close()
            finally:
                lease.release()

    app = FastAPI(title="DSH Simulation Agent P1", lifespan=lifespan)
    app.state.store, app.state.tools = store, tools
    app.state.route = route
    app.state.bridges, app.state.running = bridges, running

    @app.middleware("http")
    async def loopback_only(request, call_next):
        origin = request.headers.get("origin")
        if request.headers.get("host", "").split(":")[0] not in {"127.0.0.1", "localhost", "testserver"}:
            return JSONResponse({"code": "LOCALHOST_ONLY"}, status_code=403)
        if origin and origin not in {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}:
            return JSONResponse({"code": "ORIGIN_REJECTED"}, status_code=403)
        return await call_next(request)

    def task(task_id):
        try:
            value = store.task(task_id)
        except KeyError:
            raise HTTPException(404, "TASK_NOT_FOUND") from None
        if not route_matches(value["route"], route):
            raise HTTPException(409, "TASK_ROUTE_OR_SNAPSHOT_CHANGED")
        return value

    async def ensure_bridge(value):
        task_id = value["id"]
        async with lock:
            security_path = getattr(tools, 'dependency_security_manifest', None)
            if security_path is not None and hashlib.sha256(security_path.read_bytes()).hexdigest() != value['route'].get('dependency_security_sha256'):
                raise RuntimeError('DEPENDENCY_SECURITY_CHANGED')
            if release_identity is not None:
                _,current=validate_release(root,context_release,connection,agent_profile)
                if current!=release_identity:
                    raise RuntimeError('CONTEXT_RELEASE_CHANGED')
            bridge = bridges.get(task_id)
            if bridge and bridge.proc.returncode is None:
                return bridge
            if bridge:
                await bridge.close()
                del bridges[task_id]
            bridge = Bridge(root, workspace / "tasks" / task_id, value, connection, tools,
                            endpoint, secrets.token_hex(32), store, tool_timeout_ms=int(tool_timeout * 1000))
            bridges[task_id] = bridge
            try:
                await bridge.start()
            except Exception:
                if bridge.proc is None or bridge.proc.returncode is not None:
                    bridges.pop(task_id, None)
                raise
            return bridge

    app.state.ensure_bridge = ensure_bridge

    async def run_message(value, message):
        message_id, task_id = message.message_id, value["id"]
        store.set_message(message_id, "running")
        try:
            bridge = await ensure_bridge(value)
            try:
                result = await bridge.run(message_id, message.text)
            except NativeTurnError as exc:
                # Resume the existing persisted native Session at its checkpoint,
                # never replay the user prompt or a possibly completed tool call.
                unsafe=any(r['state']!='COMPLETED' for r in store.tool_receipts(task_id))
                if exc.code not in {'TRANSPORT','TIMEOUT'} or unsafe or store.task(task_id)['stopped']:
                    raise
                store.event(task_id,'ui.recovery.started',{'code':exc.code,'message_id':message_id,'automatic_replay':False})
                await asyncio.sleep(1)
                result=await bridge.run(message_id+'-recovery',
                    'Transport recovery notification: continue this same persisted Session from its last checkpoint. '
                    'Read workbench_context and actual operation/Job receipts first. Do not repeat completed tools, '
                    'uncertain mutations or Job submissions. Continue the current user request using existing results; '
                    'preserve all scientific reviews, Gate and budgets. No new user request or approval is implied.')
                store.event(task_id,'ui.recovery.completed',{'message_id':message_id})
            store.set_message(message_id, "agent_idle", result=result)
        except Exception as exc:
            code = str(exc) if str(exc) in {"MODEL_CREDENTIAL_MISSING", "RUNTIME_LOST", "OWNED_RUNTIME_EXIT_UNCONFIRMED",
                "CONTEXT_WINDOW_EXCEEDED", "AGENT_TURN_FAILED", "CONTEXT_RELEASE_CHANGED", "DEPENDENCY_SECURITY_CHANGED",
                "CONTEXT_RELEASE_FILE_CHANGED", "CONTEXT_RELEASE_ROUTE_CHANGED"} else type(exc).__name__
            failure = {"error": code}
            if isinstance(exc, NativeTurnError):
                code = exc.code
                failure = {"error": code, "category": exc.category, "origin": "NATIVE_TURN_END",
                           "root_cause": "NOT_AVAILABLE_FROM_UPSTREAM", "automatic_retry": False}
            store.set_message(message_id, "RUNTIME_LOST" if code == "RUNTIME_LOST" else "failed", result=failure)
            store.event(task_id, "message.failed", {"message_id": message_id, "code": code, **failure})

    app.state.run_message = run_message

    @app.get("/api/agent-v1/runtime")
    async def runtime():
        return {"enabled": True, "read_only": agent_profile == "simulation-agent", "route": route,
                "credential_available": bool(os.environ.get("DSH_FLUENT_API_KEY")),
                "snapshot_kind": snapshot_kind, "binding": tools.binding(),
                "solver_contacted": False if agent_profile == "simulation-agent" else "SEE_P2_JOB_AND_PREFLIGHT_EVIDENCE",
                "execution_authorization": "UNAVAILABLE" if agent_profile == "simulation-agent" else "QUALIFIED_BOUNDED_EXPERIMENT",
                "prompt_cancel_supported": bool(route.get('native_standard')), "approval_callback_supported": bool(route.get('native_standard'))}

    @app.post("/api/agent-v1/tasks", status_code=201)
    async def create_task():
        return store.create(route)

    @app.get("/api/agent-v1/tasks/{task_id}")
    async def get_task(task_id: str):
        return task(task_id)

    @app.post("/api/agent-v1/tasks/{task_id}/messages", status_code=202)
    async def message(task_id: str, message: Message, request: Request):
        value = task(task_id)
        if value["stopped"]:
            raise HTTPException(409, "FUTURE_OPERATIONS_BLOCKED")
        native_chat = getattr(app.state, 'native_chat', None)
        if native_chat is not None:
            native_result=await native_chat(task_id,message,request)
            if native_result is not None:return native_result
        if not app.state.route.get('offline_fixture') and not os.environ.get("DSH_FLUENT_API_KEY"):
            store.event(task_id, "message.rejected", {"code": "MODEL_CREDENTIAL_MISSING"})
            raise HTTPException(409, "MODEL_CREDENTIAL_MISSING")
        if connection['provider'] == 'not-configured':
            raise HTTPException(409, 'MODEL_ROUTE_NOT_CONFIGURED')
        if not getattr(tools, 'preview_runtime_manifest', ROOT / 'config/dsh/build-manifest.json').is_file():
            raise HTTPException(409, 'DSH_RUNTIME_NOT_INSTALLED')
        # Return an existing receipt even while its original run is in progress.
        try:
            old = store.get_message(message.message_id)
            if old["task_id"] != task_id or old["text"] != message.text:
                raise HTTPException(409, "IDEMPOTENCY_CONFLICT")
            return {"message": old, "duplicate": True}
        except KeyError:
            pass
        if task_id in running and not running[task_id].done():
            raise HTTPException(409, "TASK_BUSY")
        record, _ = store.message(task_id, message.message_id, message.text)
        running[task_id] = asyncio.create_task(run_message(value, message))
        return {"message": record, "duplicate": False}

    @app.get("/api/agent-v1/tasks/{task_id}/messages/{message_id}")
    async def message_status(task_id: str, message_id: str):
        task(task_id)
        try:
            record = store.get_message(message_id)
        except KeyError:
            raise HTTPException(404, "MESSAGE_NOT_FOUND") from None
        if record["task_id"] != task_id:
            raise HTTPException(404, "MESSAGE_NOT_FOUND")
        return record

    @app.get("/api/agent-v1/tasks/{task_id}/events")
    async def events(task_id: str, after: int = 0):
        task(task_id)
        if after < 0:
            raise HTTPException(422, "INVALID_CURSOR")
        return {"events": store.events(task_id, after)}

    @app.get("/api/agent-v1/tasks/{task_id}/stream")
    async def stream(task_id: str, request: Request, after: int = 0):
        task(task_id)
        try:
            after = max(after, int(request.headers.get("last-event-id", "0")))
            if after < 0:
                raise ValueError
        except ValueError:
            raise HTTPException(422, "INVALID_CURSOR") from None

        async def generate():
            cursor = after
            while not await request.is_disconnected():
                rows = store.events(task_id, cursor)
                for row in rows:
                    cursor = row["id"]
                    yield f"id: {cursor}\nevent: agent\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
                if not rows:
                    yield ": keepalive\n\n"
                await asyncio.sleep(.25)
        return StreamingResponse(generate(), media_type="text/event-stream")

    @app.post("/api/agent-v1/tasks/{task_id}/stop")
    async def stop(task_id: str):
        task(task_id)
        store.stop(task_id)
        native_cancel=None
        if route.get('native_standard') and task_id in bridges:
            native_cancel=await bridges[task_id].native_control('native_cancel')
        return {"status": "STOP_REQUESTED", "future_tools_blocked": True,
                "agent_interrupted": False, "solver_stopped": False,"native_cancel_result":native_cancel}

    @app.post("/api/agent-v1/tasks/{task_id}/release-runtime")
    async def release(task_id: str):
        task(task_id)
        if task_id in running and not running[task_id].done():
            raise HTTPException(409, "AGENT_BUSY_NO_PROMPT_CANCEL")
        if task_id in bridges:
            await bridges[task_id].close()
            del bridges[task_id]
        return {"owned_runtime_released": True, "external_services_affected": False}

    @app.post("/internal/tools")
    async def internal_tool(request: Request, call: ToolCall):
        owner = next((b for b in bridges.values() if hmac.compare_digest(
            request.headers.get("authorization", ""), "Bearer " + b.token)), None)
        if owner is None or call.session_id != owner.task["session_id"]:
            raise HTTPException(403, "TOOL_IDENTITY_REJECTED")
        task_id = owner.task["id"]
        try:
            receipt,created=store.reserve_tool(task_id,call.call_id,call.name,call.arguments)
        except ValueError:
            raise HTTPException(409,'IDEMPOTENCY_CONFLICT') from None
        def pending(state):
            return {'ok':state=='RUNNING','pending':True,'operation_state':state,
                    'code':'OPERATION_PENDING' if state=='RUNNING' else 'OPERATION_UNCERTAIN_NO_REPLAY',
                    'tool':call.name,'task_id':task_id,'session_id':call.session_id,'call_id':call.call_id,
                    'error':None if state=='RUNNING' else {'code':'OPERATION_UNCERTAIN_NO_REPLAY','recoverable':False},
                    'automatic_retry':False,'recovery_url':f'/api/ui/tasks/{task_id}/operations'}
        if not created:
            return receipt['result'] if receipt['state']=='COMPLETED' else pending(receipt['state'])
        store.event(task_id, "tool.call", {"name": call.name, "arguments": call.arguments,
                                           "call_id": call.call_id, "session_id": call.session_id})
        async def execute():
            kwargs = dict(task_id=task_id, session_id=call.session_id, call_id=call.call_id,
                          stopped=bool(store.task(task_id)["stopped"]))
            try:
                operation = (tools.call_async(call.name, call.arguments, **kwargs) if hasattr(tools, "call_async")
                             else asyncio.to_thread(tools.call, call.name, call.arguments, **kwargs))
                result = await operation
            except Exception as exc:
                result={'ok':False,'tool':call.name,'task_id':task_id,'session_id':call.session_id,
                        'call_id':call.call_id,'error':{'code':type(exc).__name__,'recoverable':False},'automatic_retry':False}
            store.complete_tool(task_id,call.call_id,result)
            store.event(task_id,'tool.result',result,key='tool-result:'+call.call_id)
            return result
        background=asyncio.create_task(execute())
        tool_tasks[(task_id,call.call_id)]=background
        background.add_done_callback(lambda _:tool_tasks.pop((task_id,call.call_id),None))
        try:
            # Disconnect/HTTP timeout must not cancel the owned engineering action.
            result = await asyncio.wait_for(asyncio.shield(background), max(.001,tool_timeout-.25))
        except asyncio.TimeoutError:
            result = pending('RUNNING')
        return result

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (Path(__file__).parent / "monitor.html").read_text(encoding="utf-8")

    return app
