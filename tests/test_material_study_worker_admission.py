from dataclasses import asdict, replace
import json
from pathlib import Path
import time

import pytest

from dsh_fluent.campaign import baseline_fingerprint, load_or_create_campaign
from dsh_fluent.execution_validation import digest
from dsh_fluent.history import TrialLedger, TrialState, atomic_json
from dsh_fluent.material_study import SELECTOR, contract, fixed_materials
from dsh_fluent_worker.job_store import JobSpec
from dsh_fluent_worker.material_admission import verify_reservation
from dsh_simulation_agent.capability_unlock.material_study_compile import _experiment
from dsh_simulation_agent.store import Store
from dsh_simulation_agent.ui_v05.domain import Reviews, fingerprint


@pytest.mark.parametrize("linked", [False, True])
def test_worker_requires_frozen_workbench_approval_and_exact_reservation(tmp_path, linked):
    store = Store(tmp_path / "agent")
    Reviews(store, None)
    task = store.create({})
    task_id, session = task["id"], task["session_id"]
    plan_id = "execution-material"
    review_id = "material-execution-review"
    core = {
        "contract": contract(fixed_materials()), "scope_sha256": "1" * 64,
        "task_id": task_id, "session_id": session,
        "mapping_proof_sha256": "2" * 64, "mapping_review_id": "material-mapping-review",
        "code_sha256": "3" * 64,
    }
    binding = {**core, "binding_sha256": digest(core)}
    root = Path(__file__).resolve().parents[1]
    preset = root / "config/fluent/scientific-presets/thermal-continuation-reference.json"
    raw = json.loads(preset.read_text(encoding="utf-8"))["spec"]
    experiment, _ = _experiment(raw, binding, 14400)
    spec = experiment.native_spec
    followup = {"kind": "independent_reload", "groups": ["B"], "parent_review_id": "original-review"} if linked else None
    version = {"execution_version_id": "execution-version-linked"} if linked else {}
    if linked:
        spec = replace(spec, execution_contract={**spec.execution_contract, "material_followup": followup})
    output = tmp_path / "outputs" / task_id / digest(plan_id) / "campaign"
    campaign = load_or_create_campaign(output, spec).campaign_id
    job = JobSpec(campaign, "B", 0, f"{campaign}:B:0", session, {SELECTOR: 1},
                  baseline_fingerprint(spec), 100.0, spec.to_dict())
    ledger = TrialLedger(output / "native_execution", campaign, "B")
    ledger.create(job.parameters)
    ledger.transition(TrialState.SUBMITTED, job_id=job.job_id)
    atomic_json(ledger.path.with_suffix(".attempt-0.submission.json"), asdict(job))
    payload = {"native_spec": spec.to_dict(), "fixed_points": [
        {"name": name, "parameters": {SELECTOR: number}} for number, name in enumerate("ABCDE")
    ]}
    atomic_json(tmp_path / "execution-plan-records" / (plan_id + ".json"), {
        "id": plan_id, "task": task_id, "session": session, "status": "PREPARED",
        "payload": payload, "sha256": digest(payload), "material_mapping_id": binding["mapping_proof_sha256"],
        "verification_limit": 1, "seconds": 14400, **version,
    })
    atomic_json(tmp_path / "development-executions.json", {plan_id: {
        "plan": plan_id, "task": task_id, "session": session, "status": "RUNNING", "review_id": review_id,
        "output": str(output), "deadline_utc": time.time() + 1500, "budget_seconds": 14400, **version,
    }})
    with pytest.raises(ValueError, match="DELEGATED_REVIEWS"):
        verify_reservation(job, binding, tmp_path)

    dependency = "4" * 64
    material = {"plan_object": {"material_study": {}}, "compiled_contract": {"material_study": binding}}
    if linked:
        material = {**material,**version,
                    "compiled_contract": {**material["compiled_contract"],"material_followup":followup}}
    draft_sha = fingerprint(["5" * 64, "execution", dependency, material])
    document = {"model_binding_sha": "5" * 64, "material_sha256": draft_sha,
                "content": {**material, "plan_id": plan_id}}
    scope = {
        "id": "same-delegation", "kind": "USER_DELEGATED_CODEX", "scope": "100w_five_material_study.v1",
        "task_id": task_id, "session_id": session, "study_sha256": core["scope_sha256"],
        **{key: core["contract"][key] for key in ("case_sha256", "data_sha256")},
    }
    with store.db() as db:
        db.execute("INSERT INTO ui_drafts VALUES (?,?,?,?,?,?)",
                   (task_id, "execution", 1, draft_sha, json.dumps(document), "test"))
        for stage, review in (("mapping", core["mapping_review_id"]), ("execution", review_id)):
            db.execute("INSERT INTO ui_reviews VALUES (?,?,?,?,?,?,?,?)",
                       (review, task_id, stage, draft_sha, dependency, "accept", "test", "test"))
            extra = {}
            if linked and stage == "execution":
                extra = {"id":"linked-delegation","followup_draft_sha":draft_sha,
                         "mapping_authority_id":scope["id"],"followup_sha256":fingerprint(followup),
                         "parent_review_id":followup["parent_review_id"],"operation":"submit_linked_material_jobs"}
            db.execute("INSERT INTO ui_review_authorities VALUES (?,?)",
                       (review, json.dumps({**scope, "stage": stage, "draft_sha256": draft_sha,
                                            "dependency_sha256": dependency, **extra})))
    verify_reservation(job, binding, tmp_path)
    with pytest.raises(ValueError, match="TRIAL_NOT_RESERVED"):
        verify_reservation(replace(job, timeout=110.0), binding, tmp_path)
    with pytest.raises(ValueError, match="REQUEST_SCOPE_CHANGED"):
        verify_reservation(replace(job, session_id=campaign), binding, tmp_path)
    with store.db() as db:
        db.execute("UPDATE ui_reviews SET decision='revise' WHERE id=?", (review_id,))
    with pytest.raises(ValueError, match="EXECUTION_REVIEW_CHANGED"):
        verify_reservation(job, binding, tmp_path)
