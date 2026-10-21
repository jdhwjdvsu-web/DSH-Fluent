"""Opt-in P2 API and five-page workbench; never instantiates V3."""
import hmac
import json
from pathlib import Path
import re
import secrets
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from .api import create_app as agent_app
from .p2 import P2Service, P2Error
from .p2_tools import P2Tools
from .readiness import require_p15


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    approved_by: str = Field(min_length=1, max_length=120)


def create_app(*, root, workspace, connection_file, spec_path, preflight_path, snapshot, port=8794, gateway=None):
    root, workspace = Path(root), Path(workspace)
    require_p15(root)
    service = P2Service(root, workspace / "execution", spec_path, preflight_path, gateway)
    tools = P2Tools(snapshot, service)
    app = agent_app(root=root, workspace=workspace, snapshot=snapshot, connection_file=connection_file,
                    port=port, tool_set=tools, agent_profile="simulation-agent-p2", tool_timeout=600)
    app.title = "DSH Simulation Agent P2"
    app.state.p2 = service
    human_token = secrets.token_urlsafe(32)  # Only human workbench receives this; not a DSH tool/token.

    def control(request):
        if not hmac.compare_digest(request.headers.get("x-p2-human-control", ""), human_token):
            raise HTTPException(403, "HUMAN_CONTROL_REQUIRED")

    def owned(plan_id):
        try:
            plan = service.plan(plan_id)
            task = app.state.store.task(plan["task_id"])
            if task["session_id"] != plan["payload"]["session_id"]:
                raise P2Error("PLAN_TASK_SESSION_MISMATCH")
            return plan
        except (P2Error, KeyError):
            raise HTTPException(404, "PLAN_NOT_FOUND") from None

    @app.exception_handler(P2Error)
    async def p2_error(request, exc):
        from fastapi.responses import JSONResponse
        return JSONResponse({"code": str(exc)}, status_code=409)

    @app.get("/api/p2/tasks")
    async def tasks():
        with app.state.store.db() as db:
            rows = db.execute("SELECT id FROM tasks ORDER BY rowid DESC").fetchall()
        return {"tasks": [app.state.store.task(row[0]) for row in rows]}

    @app.get("/api/p2/runtime")
    async def runtime():
        return await service.inspect_runtime()

    @app.get("/api/p2/tasks/{task_id}/plans")
    async def plans(task_id: str):
        try:
            app.state.store.task(task_id)
        except KeyError:
            raise HTTPException(404, "TASK_NOT_FOUND") from None
        with service.db() as db:
            rows = db.execute("SELECT id FROM plans WHERE task_id=? ORDER BY version DESC", (task_id,)).fetchall()
        result = []
        for row in rows:
            plan = service.plan(row[0])
            with service.db() as db:
                approval = db.execute("SELECT payload FROM approvals WHERE plan_id=?", (row[0],)).fetchone()
            plan["approval"] = json.loads(approval[0]) if approval else None
            try:
                service.check_current(plan)
                plan["current"] = True
            except (P2Error, OSError):
                plan["current"] = False
            result.append(plan)
        return {"plans": result}

    @app.post("/api/p2/plans/{plan_id}/approve")
    async def approve(plan_id: str, body: Approval, request: Request):
        control(request)
        plan = owned(plan_id)
        if app.state.store.task(plan["task_id"])["stopped"]:
            raise P2Error("FUTURE_OPERATIONS_BLOCKED")
        receipt = service.approve(plan_id, body.fingerprint, body.approved_by)
        app.state.store.event(plan["task_id"], "plan.approved", receipt)
        return receipt

    @app.get("/api/p2/plans/{plan_id}/status")
    async def status(plan_id: str):
        owned(plan_id)
        return await service.status(plan_id)

    @app.get("/api/p2/plans/{plan_id}/results")
    async def results(plan_id: str):
        owned(plan_id)
        return await service.results(plan_id)

    @app.post("/api/p2/preflight")
    async def preflight(request: Request):
        control(request)
        return (await service.inspect_runtime(probe_copy=True))["probe"]

    @app.get("/api/p2/evidence")
    async def evidence():
        return {"preflight": str(service.preflight_path), "spec": str(service.spec_path),
                "database": str(service.database), "real_solve_approved_by_default": False}

    # Retain the original five-page HTML shell and CSS; select a dedicated DSH binding.
    # No legacy app/router or V3 runtime is created in this process.
    old_index = next(route for route in app.routes if getattr(route, "path", None) == "/")
    app.routes.remove(old_index)
    assets = root / "src/dsh_fluent/assets/ui"

    @app.get("/", response_class=HTMLResponse)
    async def index():
        html = (assets / "index.html").read_text(encoding="utf-8")
        html = re.sub(r'<script[^>]+src="/assets/app\.js[^\"]*"[^>]*></script>',
                      '<script defer src="/p2-assets/workbench.js"></script>', html)
        return html.replace("</head>", '<meta name="p2-human-control" content="' + human_token + '"></head>')

    app.mount("/assets", StaticFiles(directory=assets), name="original-ui-assets")
    app.mount("/p2-assets", StaticFiles(directory=Path(__file__).parent / "p2_assets"), name="p2-ui-assets")
    return app
