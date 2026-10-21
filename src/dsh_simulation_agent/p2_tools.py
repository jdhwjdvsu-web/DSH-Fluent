"""Approval-gated tools; no approval, arbitrary MCP, Python or shell tool exists."""
import asyncio
import json
from jsonschema import Draft202012Validator, ValidationError
from .tools import Tools, obj, STRING, OPEN_OBJECT
from .p2 import P2Error
from pathlib import Path
import hashlib


def status_projection(value):
    """Job identity/state without repeatedly replaying the full executable spec."""
    result = dict(value)
    result['jobs'] = {phase: {key: job[key] for key in (
        'job_id', 'state', 'payload_sha256', 'identity', 'started_at', 'finished_at',
        'updated_at', 'error', 'retry_safe', 'automatic_retry') if key in job}
        for phase, job in value.get('jobs', {}).items()}
    return result


def results_projection(value, root):
    """Keep engineering evidence in context; retain full diagnostic artifacts on disk.

    No Gate input, threshold, native output or persisted Job is changed.
    """
    result = dict(value)
    result['status'] = status_projection(value['status'])
    result['artifacts'] = {}
    for phase in ('primary', 'verification'):
        raw = value.get(phase + '_result')
        if raw is None:
            continue
        result[phase + '_result'] = {key: raw[key] for key in (
            'name', 'status', 'parameters', 'objective_value', 'objective_unit', 'reports',
            'residuals', 'convergence', 'thermal_guard', 'execution_context', 'baseline_reloaded',
            'iterations_actual', 'iterations_requested', 'iteration_count_source', 'elapsed_seconds',
            'stop_reason', 'iteration_extension_policy_digest', 'native_command_errors') if key in raw}
        job = value['status']['jobs'][phase]
        path = Path(root) / 'workspace/fluent-jobs/jobs' / job['job_id'] / 'result.json'
        artifact = {'job_id': job['job_id'], 'path': str(path), 'availability': 'UNKNOWN',
                    'omitted_from_model_context': ['solver_diagnostics', 'thermal_history_raw'],
                    'stored_result_unchanged': True}
        if path.is_file():
            with path.open('rb') as stream:
                artifact.update(availability='AVAILABLE', sha256=hashlib.file_digest(stream, 'sha256').hexdigest(),
                                bytes=path.stat().st_size)
        result['artifacts'][phase] = artifact
    result['projection'] = 'BOUNDED_ENGINEERING_EVIDENCE_V1'
    return result

PLAN = {"plan_id": STRING}
EXEC = {**PLAN, "fingerprint": {"type": "string", "pattern": "^[a-f0-9]{64}$"}}
DEFINITIONS = [
    ("simulation_inspect_runtime", "simulation.inspect_runtime", "Read actual MCP/Worker availability and fixed 100W contract. Optional probe_copy=true starts an owned fresh Case-copy readback, then disconnects: consumes a solver instance but never initializes or iterates. Refresh this proof before an authorized submit; default is status-only. Probe is blocked if Worker busy or orphaned.", obj({"probe_copy": {"type": "boolean"}})),
    ("simulation_validate_plan", "simulation.validate_plan", "Validate and freeze an immutable single baseline PlanVersion for this task. Returns exact Case, native bindings, Gate and budget for human review. Does not approve or solve. Only current fixed baseline is permitted.", obj({"parameters": OPEN_OBJECT})),
    ("simulation_submit", "simulation.submit", "Submit the approved single-point Plan through the existing persistent Worker. Requires exact fingerprint and separate human approval; stale preflight or changed facts block. Unknown submission is never retried automatically.", obj(EXEC, EXEC)),
    ("simulation_status", "simulation.status", "Read persisted actual Jobs for this task's plan. Agent idle/stop request is not solver completion/stop. UNKNOWN and ORPHANED require diagnosis, never automatic resubmit.", obj(PLAN, PLAN)),
    ("simulation_results", "simulation.results", "Read actual Worker results, existing Gate and independent repeatability assessment, if completed. Does not solve; tool success does not mean Gate passed or physics validated.", obj(PLAN, PLAN)),
    ("simulation_verify", "simulation.verify", "Submit one separately approved independent baseline reload/recompute Job, only after primary Gate passes. Same immutable plan, budget and idempotency checks; use results for assessment afterward.", obj(EXEC, EXEC)),
]


class P2Tools(Tools):
    def __init__(self, snapshot, service):
        super().__init__(snapshot)
        self.service = service
        self.p2_definitions = {name: schema for name, _, _, schema in DEFINITIONS}

    def schemas(self):
        return super().schemas() + [{"name": n, "canonical_name": c, "description": d, "parameters": s}
                                   for n, c, d, s in DEFINITIONS]

    async def call_async(self, name, arguments, *, task_id, session_id, call_id, stopped=False):
        if name not in self.p2_definitions:
            return await asyncio.to_thread(self.call, name, arguments, task_id=task_id,
                session_id=session_id, call_id=call_id, stopped=stopped)
        result = {"ok": False, "tool": name, "task_id": task_id, "session_id": session_id,
                  "call_id": call_id, "read_only": name in {"simulation_status", "simulation_results"} or
                    (name == "simulation_inspect_runtime" and not arguments.get("probe_copy", False)),
                  "source": {"kind": "PERSISTENT_PLATFORM_AND_WORKER", "physical_validity": "NOT_VERIFIED"}}
        try:
            if stopped:
                raise P2Error("FUTURE_OPERATIONS_BLOCKED")
            Draft202012Validator(self.p2_definitions[name]).validate(arguments)
            if len(json.dumps(arguments)) > 48000:
                raise P2Error("INPUT_TOO_LARGE")
            if "plan_id" in arguments:
                plan = self.service.plan(arguments["plan_id"])
                if (plan["task_id"] != task_id or plan["payload"]["session_id"] != session_id):
                    raise P2Error("PLAN_TASK_SESSION_MISMATCH")
            if name == "simulation_validate_plan":
                data = self.service.propose(task_id, session_id, arguments.get("parameters"))
            elif name == "simulation_inspect_runtime":
                data = await self.service.inspect_runtime(arguments.get("probe_copy", False))
                data["task_plans"] = self.service.task_plans(task_id)
            elif name == "simulation_status":
                data = status_projection(await self.service.status(arguments["plan_id"]))
            elif name == "simulation_results":
                data = results_projection(await self.service.results(arguments["plan_id"]), self.service.root)
            else:
                data = await self.service.submit(arguments["plan_id"], arguments["fingerprint"],
                    "verification" if name == "simulation_verify" else "primary")
            result.update(ok=True, data=data, error=None)
        except P2Error as exc:
            result["error"] = {"code": str(exc), "recoverable": True}
        except (ValidationError, ValueError, TypeError, KeyError):
            result["error"] = {"code": "INVALID_TOOL_INPUT", "recoverable": True}
        except Exception as exc:
            result["error"] = {"code": "P2_OPERATION_UNCERTAIN", "type": type(exc).__name__,
                               "automatic_retry": False, "recoverable": True}
        return result
