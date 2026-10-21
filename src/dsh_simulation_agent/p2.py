"""Approval-bound single-point orchestration over the existing persistent Worker.

No Agent loop, solver implementation, optimizer or Gate is defined here.
"""
from contextlib import contextmanager
import asyncio
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import time
from uuid import uuid4

from dsh_fluent.campaign import GATE_VERSION, baseline_fingerprint
from dsh_fluent.execution_approval import digest, canonical_json
from dsh_fluent.spec import ExperimentSpec
from dsh_fluent.validity import evaluate_result_gate, validate_parameter_values
from dsh_fluent.verification import run_independent_verification
from dsh_fluent_worker.job_store import JobSpec

from .p2_gateway import Gateway, file_sha


class P2Error(RuntimeError):
    pass


class P2Service:
    def __init__(self, root, workspace, spec_path, preflight_path, gateway=None):
        self.root, self.workspace = Path(root).resolve(), Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.spec_path, self.preflight_path = Path(spec_path), Path(preflight_path)
        self.spec = ExperimentSpec.from_dict(json.loads(self.spec_path.read_text(encoding="utf-8")))
        self.spec_file_sha256 = file_sha(self.spec_path)
        if self.spec.connection.reuse_existing_session or not self.spec.connection.disconnect_on_exit:
            raise P2Error("P2_REQUIRES_OWNED_FRESH_SESSION")
        self.gateway = gateway or Gateway(self.spec)
        self.database = self.workspace / "p2.sqlite3"
        self.probe_lock = asyncio.Lock()
        self.assessment_lock = asyncio.Lock()
        with self.db() as db:
            db.executescript('''
              CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, task_id TEXT NOT NULL,
                version INTEGER NOT NULL, payload TEXT NOT NULL, fingerprint TEXT NOT NULL,
                UNIQUE(task_id,version));
              CREATE TABLE IF NOT EXISTS approvals(plan_id TEXT PRIMARY KEY, payload TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS submissions(plan_id TEXT NOT NULL, phase TEXT NOT NULL,
                job_id TEXT NOT NULL, job_spec TEXT NOT NULL, state TEXT NOT NULL, created REAL NOT NULL,
                PRIMARY KEY(plan_id,phase));
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.database, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def execution_version(self):
        # Existing worker/Runner code stays installed and unmodified. Source fingerprints
        # fail closed if an operator changes the execution implementation after approval.
        files = list((self.root / "src/dsh_fluent").rglob("*.py"))
        files += list((self.root / "src/dsh_fluent_worker").rglob("*.py"))
        files += list(Path(__file__).parent.glob("*.py"))
        files += list((self.root / "plugins/simulation-agent").glob("*.*"))
        files += list((self.root / "services/dsh-bridge").glob("*.mjs"))
        return digest({str(p.relative_to(self.root)): file_sha(p) for p in files})

    def _files(self):
        if file_sha(self.spec_path) != self.spec_file_sha256:
            raise P2Error("SPEC_FILE_CHANGED_RESTART_AND_REPLAN")
        if file_sha(self.spec.connection.connect_kwargs["case_file_name"]) != self.spec.connection.baseline_sha256:
            raise P2Error("CASE_HASH_CHANGED")
        guard = self.spec.solver.thermal_guard
        if guard and file_sha(guard["data_file"]) != guard["data_sha256"]:
            raise P2Error("DATA_HASH_CHANGED")

    def payload(self, task_id, session_id, version, parameters):
        self._files()
        normalized, gate = validate_parameter_values(self.spec, parameters)
        if not gate.passed:
            raise P2Error("PARAMETERS_INVALID")
        if normalized != dict(self.spec.design_points[0].values):
            raise P2Error("P2_FIXED_SINGLE_BASELINE_ONLY")
        policy = self.spec.solver.iteration_extension_policy
        maximum = policy["maximum_iterations"] if policy else self.spec.solver.iterations
        report = next(r for r in self.spec.reports if r.name == self.spec.objective.report)
        if not report.unit:
            raise P2Error("OBJECTIVE_UNIT_UNKNOWN")
        return {"schema_version": 1, "task_id": task_id, "session_id": session_id, "version": version,
            "case_sha256": self.spec.connection.baseline_sha256,
            "data_sha256": self.spec.solver.thermal_guard["data_sha256"] if self.spec.solver.thermal_guard else None,
            "parameters": normalized, "objective": {"report": report.name, "unit": report.unit,
                "direction": self.spec.objective.direction},
            "spec": self.spec.to_dict(), "mapping_version": "direct-native-binding.v1",
            "gate_version": GATE_VERSION, "execution_version": self.execution_version(),
            "budget": {"primary_jobs": 1, "independent_verification_jobs": 1,
                "max_iterations_per_job": maximum, "max_total_iterations": 2 * maximum,
                "timeout_per_job_seconds": self.spec.optimization.trial_timeout_seconds,
                "total_wall_time_seconds": 2 * self.spec.optimization.trial_timeout_seconds},
            "verification": {"relative_tolerance": .01, "absolute_tolerance": 1e-6,
                "tolerance_mode": "auto", "policy_basis": "Existing 100W repeatability policy; not proof of improvement"},
            "allowed_operations": ["single_point", "independent_verification"]}

    def propose(self, task_id, session_id, parameters=None):
        if not task_id.startswith("p1-task-") or not session_id.startswith("simulation-"):
            raise P2Error("P2_TASK_NAMESPACE_REQUIRED")
        parameters = dict(self.spec.design_points[0].values) if parameters is None else parameters
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            previous = db.execute("SELECT * FROM plans WHERE task_id=? ORDER BY version DESC LIMIT 1", (task_id,)).fetchone()
            if previous:
                unchanged = self.payload(task_id, session_id, previous["version"], parameters)
                if digest(unchanged) == previous["fingerprint"]:
                    return {"plan_id": previous["id"], "fingerprint": previous["fingerprint"], "payload": unchanged,
                            "approval": "SEE_SEPARATE_RECEIPT", "execution_allowed": False, "idempotent": True}
            version = previous["version"] + 1 if previous else 1
            payload = self.payload(task_id, session_id, version, parameters)
            plan_id = "p2-plan-" + uuid4().hex
            db.execute("INSERT INTO plans VALUES (?,?,?,?,?)", (plan_id, task_id, version,
                       canonical_json(payload), digest(payload)))
        return {"plan_id": plan_id, "fingerprint": digest(payload), "payload": payload,
                "approval": "REQUIRED", "execution_allowed": False}

    def task_plans(self, task_id):
        with self.db() as db:
            plans = db.execute("SELECT id,version,fingerprint FROM plans WHERE task_id=? ORDER BY version DESC", (task_id,)).fetchall()
            result = []
            for p in plans:
                approval = db.execute("SELECT payload FROM approvals WHERE plan_id=?", (p["id"],)).fetchone()
                result.append({**dict(p), "approval": json.loads(approval[0]) if approval else None})
        return result

    def plan(self, plan_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM plans WHERE id=?", (plan_id,)).fetchone()
        if row is None:
            raise P2Error("PLAN_NOT_FOUND")
        result = dict(row)
        result["payload"] = json.loads(result["payload"])
        if digest(result["payload"]) != result["fingerprint"]:
            raise P2Error("PLAN_INTEGRITY_FAILED")
        return result

    def check_current(self, plan):
        p = plan["payload"]
        expected = self.payload(p["task_id"], p["session_id"], p["version"], p["parameters"])
        if digest(expected) != plan["fingerprint"]:
            raise P2Error("PLAN_CHANGED_NEW_APPROVAL_REQUIRED")

    def approve(self, plan_id, fingerprint, approved_by):
        """Human-control API only; deliberately absent from Agent tools."""
        plan = self.plan(plan_id)
        self.check_current(plan)
        if fingerprint != plan["fingerprint"] or not approved_by.strip():
            raise P2Error("APPROVAL_FINGERPRINT_MISMATCH")
        receipt = {"plan_id": plan_id, "fingerprint": fingerprint, "approved_by": approved_by,
                   "approved_utc": datetime.now(timezone.utc).isoformat(),
                   "allowed_operations": plan["payload"]["allowed_operations"]}
        with self.db() as db:
            existing = db.execute("SELECT payload FROM approvals WHERE plan_id=?", (plan_id,)).fetchone()
            if existing:
                return json.loads(existing[0])
            db.execute("INSERT INTO approvals VALUES (?,?)", (plan_id, canonical_json(receipt)))
        return receipt

    def require_approval(self, plan_id, fingerprint, phase):
        plan = self.plan(plan_id)
        self.check_current(plan)
        with self.db() as db:
            row = db.execute("SELECT payload FROM approvals WHERE plan_id=?", (plan_id,)).fetchone()
        if row is None:
            raise P2Error("HUMAN_APPROVAL_REQUIRED")
        receipt = json.loads(row[0])
        operation = "single_point" if phase == "primary" else "independent_verification"
        if (fingerprint != plan["fingerprint"] or receipt.get("fingerprint") != plan["fingerprint"]
                or receipt.get("plan_id") != plan_id or operation not in receipt.get("allowed_operations", [])):
            raise P2Error("APPROVAL_FINGERPRINT_OR_SCOPE_MISMATCH")
        return plan

    async def inspect_runtime(self, probe_copy=False):
        self._files()
        probe = None
        if probe_copy:
            async with self.probe_lock:
                health = await self.gateway.health()
                worker = health.get("worker", {}).get("value", {})
                if (not worker.get("healthy") or worker.get("active_job_id") or worker.get("queued_jobs")
                        or worker.get("counts", {}).get("ORPHANED", 0)):
                    raise P2Error("WORKER_NOT_IDLE_OR_ORPHANED")
                target = self.workspace / "preflight" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S-%fZ")
                record = await self.gateway.preflight(target)
                self.preflight_path = target / "preflight.json"
                (self.workspace / "latest-preflight.json").write_text(json.dumps({"path": str(self.preflight_path)}), encoding="utf-8")
                probe = {"status": record["status"], "evidence": str(target), "iterations": 0,
                         "operation": "MODEL_COPY_PROBE", "requires_solve_approval": False}
        health = await self.gateway.health()
        return {"health": health, "case_file": self.spec.connection.connect_kwargs["case_file_name"],
                "case_sha256": self.spec.connection.baseline_sha256,
                "baseline_parameters": dict(self.spec.design_points[0].values),
                "objective": self.spec.objective.report, "gate_version": GATE_VERSION,
                "execution_version": self.execution_version(), "read_only_query": not probe_copy,
                "probe": probe, "preflight_path": str(self.preflight_path)}

    async def validate_live(self):
        self._files()
        if not self.preflight_path.is_file():
            raise P2Error("LIVE_PREFLIGHT_REQUIRED")
        preflight = json.loads(self.preflight_path.read_text(encoding="utf-8"))
        if preflight.get("status") != "PASS" or preflight.get("source") != "LIVE_CONTROLLED_READ_ONLY":
            raise P2Error("LIVE_PREFLIGHT_NOT_PASSED")
        if (preflight.get("case_sha256") != self.spec.connection.baseline_sha256
                or preflight.get("data_sha256") != (self.spec.solver.thermal_guard or {}).get("data_sha256")
                or preflight.get("mcp_endpoint") != self.spec.connection.endpoint):
            raise P2Error("PREFLIGHT_CASE_OR_ENDPOINT_CHANGED")
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(preflight["observed_utc"])).total_seconds()
        if not 0 <= age <= 120:
            raise P2Error("LIVE_PREFLIGHT_EXPIRED_REFRESH_REQUIRED")
        health = await self.gateway.health()
        mcp, worker = health.get("mcp", {}), health.get("worker", {})
        if not mcp.get("reachable") or not worker.get("reachable"):
            raise P2Error("RUNTIME_UNAVAILABLE")
        state, work = mcp["value"], worker["value"]
        if (state.get("mcp_server_epoch_id") != preflight["status_observation"].get("mcp_server_epoch_id")
                or state.get("connected") is not False or not work.get("healthy")
                or work.get("active_job_id") or work.get("queued_jobs") or work.get("counts", {}).get("ORPHANED", 0)):
            raise P2Error("RUNTIME_BUSY_CHANGED_OR_ORPHANED")
        return preflight

    def _job(self, plan, phase):
        p = plan["payload"]
        raw = json.loads(canonical_json(p["spec"]))
        raw["execution_contract"] = {**(raw.get("execution_contract") or {}),
            "p2_binding": {"task_id": p["task_id"], "plan_id": plan["id"], "plan_version": p["version"],
                "plan_fingerprint": plan["fingerprint"], "execution_version": p["execution_version"], "phase": phase}}
        spec = ExperimentSpec.from_dict(raw)
        return JobSpec.from_dict({"campaign_id": p["task_id"] + ":" + plan["id"],
            "trial_id": "p2-baseline" if phase == "primary" else "independent-best-verification",
            "attempt_id": 0, "idempotency_key": plan["fingerprint"] + ":" + phase,
            "session_id": p["session_id"], "parameters": p["parameters"],
            "baseline_fingerprint": baseline_fingerprint(spec), "timeout": p["budget"]["timeout_per_job_seconds"],
            "experiment_spec": spec.to_dict()})

    async def submit(self, plan_id, fingerprint, phase="primary"):
        async with self.probe_lock:
            return await self._submit(plan_id, fingerprint, phase)

    async def _submit(self, plan_id, fingerprint, phase):
        if phase not in {"primary", "verification"}:
            raise P2Error("OPERATION_NOT_ALLOWED")
        plan = self.require_approval(plan_id, fingerprint, phase)
        job = self._job(plan, phase)
        # Recover an already reserved request before performing any fresh submission.
        with self.db() as db:
            old = db.execute("SELECT * FROM submissions WHERE plan_id=? AND phase=?", (plan_id, phase)).fetchone()
        if old:
            saved = JobSpec.from_dict(json.loads(old["job_spec"]))
            if (not 0 < saved.timeout <= job.timeout
                    or json.loads(old["job_spec"]) != json.loads(canonical_json(replace(job, timeout=saved.timeout).__dict__))):
                raise P2Error("RESERVED_JOB_PAYLOAD_CHANGED")
            try:
                status = (await self.status(plan_id))["jobs"][phase]
                if status["state"] == "UNKNOWN":
                    return {"job_id": old["job_id"], "state": "SUBMISSION_UNKNOWN", "automatic_retry": False}
                return {"job_id": old["job_id"], "state": status["state"], "idempotent": True}
            except P2Error:
                raise
            except Exception:
                return {"job_id": old["job_id"], "state": "SUBMISSION_UNKNOWN", "automatic_retry": False}
        if phase == "verification":
            primary = await self.results(plan_id, assess=False)
            if not primary.get("primary_gate", {}).get("passed"):
                raise P2Error("PRIMARY_GATE_NOT_PASSED")
        await self.validate_live()
        self.require_approval(plan_id, fingerprint, phase)  # Recheck after awaited runtime I/O.
        with self.db() as db:
            db.execute("BEGIN IMMEDIATE")
            first = db.execute("SELECT MIN(created) FROM submissions WHERE plan_id=?", (plan_id,)).fetchone()[0]
            if first:
                remaining = first + plan["payload"]["budget"]["total_wall_time_seconds"] - time.time()
                if remaining <= 0:
                    raise P2Error("TOTAL_WALL_BUDGET_EXHAUSTED")
                job = replace(job, timeout=min(job.timeout, remaining))
            try:
                db.execute("INSERT INTO submissions VALUES (?,?,?,?,?,?)", (plan_id, phase, job.job_id,
                    canonical_json(job.__dict__), "RESERVED", time.time()))
            except sqlite3.IntegrityError:
                return {"job_id": job.job_id, "state": "RESERVED", "automatic_retry": False}
        try:
            result = await self.gateway.rpc("submit_job", {"job_spec": job.__dict__}, worker=True)
        except Exception:
            with self.db() as db:
                db.execute("UPDATE submissions SET state='SUBMISSION_UNKNOWN' WHERE plan_id=? AND phase=?", (plan_id, phase))
            return {"job_id": job.job_id, "state": "SUBMISSION_UNKNOWN", "automatic_retry": False}
        if result.get("job_id") != job.job_id:
            raise P2Error("WORKER_JOB_IDENTITY_MISMATCH")
        with self.db() as db:
            db.execute("UPDATE submissions SET state=? WHERE plan_id=? AND phase=?", (result["state"], plan_id, phase))
        return {**result, "plan_id": plan_id, "plan_fingerprint": fingerprint, "phase": phase}

    async def status(self, plan_id):
        self.plan(plan_id)  # Reading persisted jobs does not require a currently valid approval.
        with self.db() as db:
            rows = db.execute("SELECT phase,job_id,state,job_spec FROM submissions WHERE plan_id=?", (plan_id,)).fetchall()
        result = {}
        for row in rows:
            try:
                job = await self.gateway.rpc("job_status", {"job_id": row["job_id"]}, worker=True)
                expected = JobSpec.from_dict(json.loads(row["job_spec"]))
                if job.get("job_id") != expected.job_id or job.get("payload_sha256") != expected.payload_sha256:
                    raise P2Error("WORKER_JOB_PAYLOAD_IDENTITY_MISMATCH")
                result[row["phase"]] = job
            except P2Error:
                raise
            except Exception:
                result[row["phase"]] = {"job_id": row["job_id"], "state": "UNKNOWN", "automatic_retry": False}
        return {"plan_id": plan_id, "jobs": result, "solver_stopped": False}

    async def results(self, plan_id, assess=True):
        plan = self.plan(plan_id)
        stored_spec = ExperimentSpec.from_dict(plan["payload"]["spec"])
        state = await self.status(plan_id)
        result = {"plan_id": plan_id, "status": state, "physical_validity": "NOT_VERIFIED"}
        raw = {}
        for phase, job in state["jobs"].items():
            if job["state"] != "SUCCEEDED":
                continue
            response = await self.gateway.rpc("job_result", {"job_id": job["job_id"]}, worker=True)
            candidate = response.get("result")
            if not isinstance(candidate, dict) or candidate.get("parameters") != plan["payload"]["parameters"]:
                raise P2Error("JOB_RESULT_PARAMETER_IDENTITY_MISMATCH")
            context = candidate.get("execution_context", {})
            if (candidate.get("baseline_reloaded") is not True
                    or candidate.get("objective_unit") != plan["payload"]["objective"]["unit"]
                    or candidate.get("name") != ("p2-baseline" if phase == "primary" else "independent-best-verification")
                    or context.get("case_sha256") != plan["payload"]["case_sha256"]
                    or context.get("case_load_acknowledged") is not True
                    or context.get("data_sha256") != plan["payload"]["data_sha256"]
                    or context.get("data_load_acknowledged") is not True
                    or context.get("mode") != "FRESH_CONTROLLED" or context.get("state") != "VALID"):
                raise P2Error("JOB_RESULT_EXECUTION_IDENTITY_MISMATCH")
            objective = candidate.get("objective_value")
            report = candidate.get("reports", {}).get(plan["payload"]["objective"]["report"], {})
            if (type(objective) not in {int, float} or not math.isfinite(objective)
                    or report.get("value") != objective or report.get("unit") != candidate["objective_unit"]):
                raise P2Error("JOB_OBJECTIVE_EVIDENCE_INVALID")
            actual = candidate.get("iterations_actual")
            if type(actual) is not int or not 0 < actual <= plan["payload"]["budget"]["max_iterations_per_job"]:
                raise P2Error("JOB_ITERATION_BUDGET_EVIDENCE_INVALID")
            raw[phase] = candidate
            result[phase + "_result"] = candidate
            result[phase + "_gate"] = evaluate_result_gate(stored_spec, candidate).to_dict()
        if assess and set(raw) == {"primary", "verification"}:
            a, b = raw["primary"].get("execution_context", {}), raw["verification"].get("execution_context", {})
            identities = [(c.get("mcp_server_epoch_id"), c.get("connection_generation")) for c in (a, b)]
            if (any(not epoch or type(generation) is not int for epoch, generation in identities)
                    or identities[0] == identities[1] or any(c.get("case_sha256") != plan["payload"]["case_sha256"]
                        or c.get("case_load_acknowledged") is not True
                        or c.get("data_sha256") != plan["payload"]["data_sha256"]
                        or c.get("data_load_acknowledged") is not True
                        or c.get("mode") != "FRESH_CONTROLLED" for c in (a, b))):
                raise P2Error("INDEPENDENT_RELOAD_EVIDENCE_MISSING")
            persisted = raw["verification"]

            class PersistedVerificationResult:
                def __init__(self, spec, directory):
                    pass
                async def open_session(self):
                    pass  # Reads an already completed independent Worker Job; never solves here.
                async def evaluate_point(self, parameters, **kwargs):
                    return persisted
                async def close_session(self):
                    return None

            async with self.assessment_lock:
                result["verification_assessment"] = await run_independent_verification(stored_spec,
                    self.workspace / "assessments" / plan_id, plan["payload"]["parameters"],
                    raw["primary"]["objective_value"], runner_factory=PersistedVerificationResult,
                    **plan["payload"]["verification"])
            result["independent_job_ids"] = [state["jobs"][phase]["job_id"] for phase in ("primary", "verification")]
        return result
