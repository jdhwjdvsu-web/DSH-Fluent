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
    endpoint = f"http://127.0.0.1:{port}/internal/tools"
    lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app):
        lease = WorkspaceLease(workspace)
        lease.acquire()
        try:
            store.recover_interrupted()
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
        if value["route"] != route:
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
            result = await bridge.run(message_id, message.text)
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

    async def continue_approval(task_id, outcome, *, message=None):
        receipt=outcome.get('approval')
        if not receipt or not os.environ.get('DSH_FLUENT_API_KEY') or connection['provider']=='not-configured':
            return
        identifier='p1-message-approval-'+hashlib.sha256(json.dumps(
            [task_id,receipt['target_id'],receipt['fingerprint'],receipt['decision']],sort_keys=True).encode()).hexdigest()
        try:
            store.get_message(identifier)
            return
        except KeyError:
            pass
        text=('平台已处理真实用户审批（入口：'+receipt['source']+'）：'+json.dumps(
            {k:receipt[k] for k in ('category','target_id','fingerprint','decision')},ensure_ascii=False)+
            '。请先读取 workbench_context 和 capability_status，再按现有用户目标继续。审阅不等于 D/E 授权；不得扩大目标或重放不确定操作。')
        notification=Message(text=text,message_id=identifier)
        store.message(task_id,identifier,text,source='approval_notification')
        previous=running.get(task_id)
        async def follow_up():
            if previous and not previous.done():
                await asyncio.shield(previous)
            value=task(task_id)
            if value['stopped']:
                store.set_message(identifier,'failed',result={'error':'TASK_STOPPED'})
                return
            await run_message(value,notification)
        running[task_id]=asyncio.create_task(follow_up())
    app.state.continue_approval=continue_approval

    @app.get("/api/agent-v1/runtime")
    async def runtime():
        return {"enabled": True, "read_only": agent_profile == "simulation-agent", "route": route,
                "credential_available": bool(os.environ.get("DSH_FLUENT_API_KEY")),
                "snapshot_kind": snapshot_kind, "binding": tools.binding(),
                "solver_contacted": False if agent_profile == "simulation-agent" else "SEE_P2_JOB_AND_PREFLIGHT_EVIDENCE",
                "execution_authorization": "UNAVAILABLE" if agent_profile == "simulation-agent" else "EXACT_PLAN_HUMAN_APPROVAL",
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
        approval_service = getattr(app.state, 'human_approvals', None)
        if approval_service is not None:
            outcome = approval_service.chat(task_id, message, app.state.security.owner(request))
            if outcome is not None:
                if not outcome.get('duplicate'):
                    await app.state.continue_approval(task_id,outcome.get('approval_result',{}))
                return outcome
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
        store.event(task_id, "tool.call", {"name": call.name, "arguments": call.arguments,
                                           "call_id": call.call_id, "session_id": call.session_id})
        try:
            kwargs = dict(task_id=task_id, session_id=call.session_id, call_id=call.call_id,
                          stopped=bool(store.task(task_id)["stopped"]))
            operation = (tools.call_async(call.name, call.arguments, **kwargs) if hasattr(tools, "call_async")
                         else asyncio.to_thread(tools.call, call.name, call.arguments, **kwargs))
            result = await asyncio.wait_for(operation, tool_timeout)
        except asyncio.TimeoutError:
            result = {"ok": False, "tool": call.name, "task_id": task_id, "session_id": call.session_id,
                      "call_id": call.call_id, "error": {"code": "TOOL_TIMEOUT", "recoverable": True},
                      "read_only": agent_profile == "simulation-agent", "automatic_retry": False,
                      "source": {"operation_state": "UNKNOWN"}}
        store.event(task_id, "tool.result", result)
        return result

    @app.get("/", response_class=HTMLResponse)
    async def index():
        return (Path(__file__).parent / "monitor.html").read_text(encoding="utf-8")

    return app
