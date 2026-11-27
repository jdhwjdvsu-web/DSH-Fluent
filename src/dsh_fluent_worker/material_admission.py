"""Check a protected material Job against the originating Workbench reservation."""
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3
import time

from dsh_fluent.campaign import baseline_fingerprint
from dsh_fluent.execution_validation import digest
from dsh_fluent.history import TrialLedger
from dsh_fluent.material_study import SELECTOR, is_binding
from dsh_fluent.spec import ExperimentSpec

from .job_store import JobSpec


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def _fingerprint(value):
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _identity(value, kind):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,160}", value):
        raise ValueError("MATERIAL_JOB_INVALID_" + kind)
    return value


def _receipt(workspace, plan, run, binding):
    database = workspace / "agent" / "simulation_agent.sqlite3"
    uri = database.resolve(strict=True).as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as db:
        row = db.execute("""
            SELECT t.session_id,t.stopped,r.id,r.draft_sha,r.dependency_sha,r.decision,
                a.payload,d.payload,d.sha
            FROM tasks t JOIN ui_reviews r ON r.task_id=t.id
            JOIN ui_review_authorities a ON a.review_id=r.id
            JOIN ui_drafts d ON d.task_id=t.id AND d.stage=r.stage
            WHERE t.id=? AND r.stage='execution' AND r.id=?
                AND d.version=(SELECT MAX(version) FROM ui_drafts
                   WHERE task_id=t.id AND stage='execution')
            """, (binding["task_id"], run["review_id"])).fetchone()
        earlier_revision = db.execute("""
            SELECT r.id FROM ui_reviews r JOIN ui_drafts d
                ON d.task_id=r.task_id AND d.stage=r.stage AND d.sha=r.draft_sha
            WHERE r.task_id=? AND r.stage='execution' AND r.decision='revise'
            ORDER BY d.version DESC LIMIT 1
            """, (binding["task_id"],)).fetchone()
        mapping = db.execute("""
            SELECT r.id,r.decision,a.payload
            FROM ui_reviews r JOIN ui_review_authorities a ON a.review_id=r.id
            WHERE r.id=? AND r.task_id=? AND r.stage='mapping'
            """, (binding["mapping_review_id"], binding["task_id"])).fetchone()
    if not row or not mapping:
        raise ValueError("MATERIAL_JOB_DELEGATED_REVIEWS_REQUIRED")
    session, stopped, _, draft, dependency, decision, raw, body, current_sha = row
    authority, document = json.loads(raw), json.loads(body)
    mapping_authority = json.loads(mapping[2])
    content = document["content"]
    material = {key: content.get(key) for key in ("plan_object", "compiled_contract")}
    version = content.get("execution_version_id")
    if version:
        material["execution_version_id"] = version
    compiled = content.get("compiled_contract") or {}
    followup = compiled.get("material_followup")
    frozen_followup = plan["payload"]["native_spec"]["execution_contract"].get("material_followup")
    if followup != frozen_followup:
        raise ValueError("MATERIAL_JOB_FOLLOWUP_CONTRACT_CHANGED")
    if followup:
        authorized = (version == plan.get("execution_version_id") == run.get("execution_version_id")
            and authority.get("followup_draft_sha") == draft
            and authority.get("followup_sha256") == _fingerprint(followup)
            and authority.get("parent_review_id") == followup["parent_review_id"]
            and authority.get("mapping_authority_id") == mapping_authority.get("id")
            and authority.get("operation") == "submit_linked_material_jobs")
    else:
        authorized = not authority.get("followup_draft_sha") and mapping_authority.get("id") == authority.get("id")
    material_sha = _fingerprint([document["model_binding_sha"], "execution", dependency, material])
    valid_fingerprints = {material_sha}
    if earlier_revision:
        valid_fingerprints.add(_fingerprint([material_sha, earlier_revision[0]]))
    if (session != binding["session_id"] or stopped or decision != "accept" or mapping[1] != "accept"
            or draft != current_sha or document.get("material_sha256") != material_sha
            or current_sha not in valid_fingerprints
            or content.get("plan_id") != plan["id"]
            or (content.get("compiled_contract") or {}).get("material_study") != binding
            or authority.get("draft_sha256") != draft or authority.get("dependency_sha256") != dependency
            or not authority.get("id") or not authorized):
        raise ValueError("MATERIAL_JOB_EXECUTION_REVIEW_CHANGED")
    for stage, reviewed in (("mapping", mapping_authority), ("execution", authority)):
        required = {
            "kind": "USER_DELEGATED_CODEX", "scope": "100w_five_material_study.v1", "stage": stage,
            "task_id": binding["task_id"], "session_id": session,
            "study_sha256": binding["scope_sha256"],
            "case_sha256": binding["contract"]["case_sha256"],
            "data_sha256": binding["contract"]["data_sha256"],
        }
        if any(reviewed.get(key) != value for key, value in required.items()):
            raise ValueError("MATERIAL_JOB_AUTHORITY_SCOPE_CHANGED")


def verify_reservation(job, binding, workspace):
    """Require a current delegated draft and exact TrialLedger payload before dispatch."""
    if not is_binding(binding):
        raise ValueError("MATERIAL_JOB_BINDING_INVALID")
    workspace = Path(workspace).resolve(strict=True)
    task = _identity(binding["task_id"], "TASK")
    session = _identity(binding["session_id"], "SESSION")
    campaign_id = _identity(job.campaign_id, "CAMPAIGN")
    trial = _identity(job.trial_id, "TRIAL")
    if (job.session_id != session or job.attempt_id != 0
            or job.idempotency_key != f"{campaign_id}:{trial}:0"
            or not math.isfinite(job.timeout) or set(job.parameters) != {SELECTOR}):
        raise ValueError("MATERIAL_JOB_REQUEST_SCOPE_CHANGED")
    jobs = _read(workspace / "development-executions.json")
    active = [(key, value) for key, value in jobs.items()
              if (value.get("task"), value.get("session"), value.get("status")) == (task, session, "RUNNING")]
    if len(active) != 1:
        raise ValueError("MATERIAL_JOB_NEEDS_ONE_ACTIVE_BROKER_RESERVATION")
    key, run = active[0]
    plan_id = _identity(key, "PLAN")
    if run.get("plan") != plan_id:
        raise ValueError("MATERIAL_JOB_PLAN_RESERVATION_CHANGED")
    now = time.time()
    if not now < run["deadline_utc"] or job.timeout > run["budget_seconds"]:
        raise ValueError("MATERIAL_JOB_EXECUTION_BUDGET_EXHAUSTED")
    plan = _read(workspace / "execution-plan-records" / (plan_id + ".json"))
    payload = plan["payload"]
    if (plan.get("id"), plan.get("task"), plan.get("session"), plan.get("sha256")) != (
            plan_id, task, session, digest(payload)):
        raise ValueError("MATERIAL_JOB_FROZEN_PLAN_INVALID")
    if (plan.get("status") != "PREPARED" or plan.get("seconds") != run["budget_seconds"]
            or plan.get("material_mapping_id") != binding["mapping_proof_sha256"]
            or payload["native_spec"] != job.experiment_spec
            or job.baseline_fingerprint != baseline_fingerprint(ExperimentSpec.from_dict(job.experiment_spec))):
        raise ValueError("MATERIAL_JOB_NATIVE_SPEC_OR_BUDGET_CHANGED")
    point_ids = {item["name"]: item["parameters"] for item in payload["fixed_points"]}
    verification_trial = trial == "independent-best-verification"
    if (verification_trial and (plan.get("verification_limit") != 1
                                or job.parameters not in point_ids.values())
            or not verification_trial and job.parameters != point_ids.get(trial)):
        raise ValueError("MATERIAL_JOB_PARAMETERS_NOT_FROZEN")
    output = workspace / "outputs" / task / digest(plan_id) / "campaign"
    if Path(run["output"]).resolve() != output.resolve() or not output.resolve().is_relative_to(workspace):
        raise ValueError("MATERIAL_JOB_OUTPUT_RESERVATION_CHANGED")
    if verification_trial:
        output /= "verification"
    if _read(output / "campaign.json")["campaign_id"] != campaign_id:
        raise ValueError("MATERIAL_JOB_CAMPAIGN_NOT_RESERVED")
    ledger = TrialLedger(output / "native_execution", campaign_id, trial)
    record = ledger.load() or {}
    reserved = _read(ledger.path.with_suffix(".attempt-0.submission.json"))
    if (JobSpec.from_dict(reserved) != job or record.get("state") not in {"SUBMITTED", "RUNNING"}
            or record.get("job_id") != job.job_id or record.get("parameters") != job.parameters):
        raise ValueError("MATERIAL_JOB_TRIAL_NOT_RESERVED")
    _receipt(workspace, plan, run, binding)


def admit_material_job(job, jobs_root):
    contract = job.experiment_spec.get("execution_contract") or {}
    if "material_study" not in contract:
        return
    root = Path(__file__).resolve().parents[2]
    assets = _read(root.parent / "runtime-assets.json")
    if (root != Path(assets["primary_source"]).resolve()
            or Path(jobs_root).resolve() != Path(assets["primary_jobs_root"]).resolve()):
        raise ValueError("MATERIAL_JOB_UNQUALIFIED_WORKER_RUNTIME")
    verify_reservation(job, contract["material_study"], assets["primary_workspace"])
