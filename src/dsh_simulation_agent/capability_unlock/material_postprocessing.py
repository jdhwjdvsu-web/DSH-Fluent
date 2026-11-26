"""Task-owned secondary evidence for saved Fluent material results."""

import json
from pathlib import Path
import subprocess

from dsh_fluent.execution_validation import digest
from dsh_fluent.history import atomic_json, utc_now
from dsh_fluent.material_study import material_group

from .resources import safe_path, sha

CAPABILITY = "material_study_saved_field_review"


def _folder(controller, task, plan):
    return safe_path(controller.workspace,
        controller.workspace / "outputs" / task / digest(plan) / "saved-material-fields")


def _load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def receipt(controller, task, run):
    folder = _folder(controller, task, run["plan"])
    path = folder / "receipt.json"
    if not path.is_file():
        return None
    value = _load(path)
    source = {job["job_id"]: job for job in run["jobs"]}
    if (value["task_id"], value["plan_id"], value["session_id"]) != (task, run["plan"], run["session"]):
        raise ValueError("MATERIAL_SAVED_FIELD_RECEIPT_SCOPE_CHANGED")
    if value["sha256"] != digest({key: item for key, item in value.items() if key != "sha256"}):
        raise ValueError("MATERIAL_SAVED_FIELD_RECEIPT_DIGEST_CHANGED")
    for group, item in value["groups"].items():
        job = source.get(item["job_id"])
        if (not job or job["trial_id"] != group or job.get("result_sha256") != item["result_sha256"]
                or job.get("worker_state") != "SUCCEEDED"):
            raise ValueError("MATERIAL_SAVED_FIELD_SOURCE_CHANGED")
        for artifact in item["images"].values():
            image = safe_path(folder, artifact["path"], exists=True)
            if sha(image) != artifact["sha256"] or image.stat().st_size != artifact["bytes"]:
                raise ValueError("MATERIAL_SAVED_FIELD_IMAGE_IDENTITY_CHANGED")
    return value


def _frozen_run(controller, task, session):
    from .material_study_compile import _delegated

    approved, scope = _delegated(controller, task, "execution")
    identifier = approved["draft"]["payload"]["content"]["plan_id"]
    broker = controller.execution
    run = broker.status(task, identifier)
    if not run.get("plan") or run["status"] == "RUNNING" or run.get("session") != session:
        raise ValueError("MATERIAL_SAVED_FIELD_REVIEW_REQUIRES_TERMINAL_CAMPAIGN")
    plan_file = safe_path(controller.workspace, controller.workspace / "execution-plan-records" / (identifier + ".json"), exists=True)
    plan = _load(plan_file)
    binding = plan["payload"]["native_spec"]["execution_contract"]["material_study"]
    if (not run.get("jobs") or binding["scope_sha256"] != scope or (plan["task"], plan["session"]) != (task, session)
            or plan["sha256"] != digest(plan["payload"])
            or approved["review"]["id"] != run["review_id"]
            or binding != approved["draft"]["payload"]["content"]["compiled_contract"]["material_study"]):
        raise ValueError("MATERIAL_SAVED_FIELD_PLAN_BINDING_CHANGED")
    return run, plan, binding


def _source(job, binding):
    result = job["result"]
    proof = result["material_job_binding"]
    source_file = Path(job["result_evidence"])
    job_root = source_file.parent
    native = result["material_study"]["native_readback"]
    files = result["material_study"]["artifacts"]["files"]
    if (result["name"] != job["trial_id"] or sha(source_file) != job["result_sha256"]
            or proof["job_id"] != job["job_id"] or proof["campaign_id"] != job["campaign_id"]
            or proof["binding_sha256"] != binding["binding_sha256"]
            or proof["material"] != material_group(binding["contract"], job["parameters"])
            or proof["task_id"] != binding["task_id"] or proof["session_id"] != binding["session_id"]
            or proof["code_sha256"] != binding["code_sha256"] or not native["protected_state_unchanged"]):
        raise ValueError("MATERIAL_SAVED_FIELD_PERSISTENT_WORKER_IDENTITY_CHANGED")
    paths = {}
    for key in ("case", "data"):
        path = safe_path(job_root, files[key]["path"], exists=True)
        if sha(path) != files[key]["sha256"]:
            raise ValueError("MATERIAL_SAVED_FIELD_CASE_DATA_CHANGED")
        paths.update({key: str(path), key + "_sha256": files[key]["sha256"]})
    return {**paths, "base_temperature": result["material_study"]["observed_T_base_K"],
            "volume_m3": native["housing_volume_m3"]}


def recover(controller, task, session, call_id):
    run, plan, binding = _frozen_run(controller, task, session)
    existing = receipt(controller, task, run)
    if existing:
        return existing
    folder = _folder(controller, task, run["plan"])
    output = safe_path(folder, folder / ("capture-" + digest(call_id)))
    jobs = {job["trial_id"]: job for job in run["jobs"]
            if job["trial_id"] in "ABCDE" and job["worker_state"] == "SUCCEEDED" and job.get("result")}
    if not jobs:
        raise ValueError("MATERIAL_SAVED_FIELD_NO_NATIVE_RESULTS")

    def action():
        previous = receipt(controller, task, run)
        if previous:
            return previous
        output.mkdir(exist_ok=False, parents=True)
        inputs = {group: _source(job, binding) for group, job in sorted(jobs.items())}
        request = output / "request.json"
        atomic_json(request, inputs)
        root = str((controller.root / "src").resolve(strict=True))
        entry = "import sys,runpy;sys.path.insert(0,sys.argv.pop(1));runpy.run_module('dsh_fluent.material_saved_fields',run_name='__main__')"
        completed = subprocess.run(
            [controller.config["fluent_python"], "-I", "-B", "-X", "utf8", "-c", entry,
             root, str(request), str(output)], capture_output=True, timeout=120,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if completed.returncode:
            (output / "errors.log").write_bytes(completed.stderr)
            raise ValueError("MATERIAL_SAVED_FIELD_EXTRACTION_FAILED")
        fields = json.loads(completed.stdout.decode("utf-8"))
        for group, result in fields.items():
            job = jobs[group]
            result.update(job_id=job["job_id"], result_sha256=job["result_sha256"],
                          saved_case_sha256=inputs[group]["case_sha256"], saved_data_sha256=inputs[group]["data_sha256"])
            for image in result["images"].values():
                path = safe_path(output, image["path"], exists=True)
                if sha(path) != image["sha256"] or path.stat().st_size != image["bytes"]:
                    raise ValueError("MATERIAL_SAVED_FIELD_IMAGE_IDENTITY_CHANGED")
        document = {"task_id": task, "session_id": session, "plan_id": plan["id"],
                    "status": "SAVED_NATIVE_FIELDS_ARCHIVED", "binding_sha256": binding["binding_sha256"],
                    "worker_code_sha256": binding["code_sha256"], "postprocessing_code_sha256": controller.code_identity(),
                    "created_utc": utc_now(), "groups": fields, "solver_iterations_requested": 0}
        value = {**document, "sha256": digest(document)}
        atomic_json(folder / "receipt.json", value)
        controller.app.state.store.event(task, "ui.material_study_saved_fields",
            {"plan_id": plan["id"], "receipt_sha256": value["sha256"], "groups": sorted(fields),
             "solver_iterations_requested": 0})
        return value

    return controller.operations.execute(task, call_id, "research", {"plan": plan["id"],"session": session}, action)


def add_saved_fields(summary, proof):
    from .material_study_results import REPORTS

    comparison = summary.get("material_comparison")
    if not comparison:
        return summary
    rows = []
    for row in comparison["rows"]:
        saved = proof["groups"].get(row["group"])
        if saved and row.get("job_id") == saved["job_id"]:
            gradient = saved["gradient"]
            images = {key: {k: image[k] for k in ("bytes", "sha256", "type", "color_limits")}
                      for key, image in saved["images"].items()}
            row = {**row, "average_temperature_gradient_K_m": gradient["volume_weighted_mean"],
                   "maximum_temperature_gradient_K_m": gradient["max"], "gradient_status": gradient["status"],
                   "gradient_reason": None, "gradient_method": gradient["method"],
                   "artifact_status": "NATIVE_SNAPSHOT_ARTIFACTS_COMPLETE",
                   "artifacts": {**row["artifacts"], **images}}
        rows.append(row)
    complete = all(row.get("job_id") and row.get("gate_passed")
                   and all(row.get(key) is not None for key in REPORTS)
                   and row.get("gradient_status") in {"SAVED_MESH_GREEN_GAUSS_RECONSTRUCTION", "NATIVE_READBACK"}
                   and set(row["artifacts"]) == {"case", "data", "temperature_image", "velocity_image"}
                   for row in rows)
    from dsh_fluent.verification import verification_is_trusted
    verified = verification_is_trusted(comparison["independent_verification"],
                                       summary.get("best_params") or {}, summary.get("best_value"))
    qualified = complete and verified and comparison["all_groups_gate_passed"]
    return {**summary, "material_comparison": {
        **comparison, "rows": rows, "saved_fields_receipt_sha256": proof["sha256"],
        "research_status": "QUALIFIED" if qualified else "EVIDENCE_INCOMPLETE",
    }}
