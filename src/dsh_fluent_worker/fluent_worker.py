"""Deterministic Job executor backed by the existing PyFluent-MCP service."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from dsh_fluent.campaign import baseline_fingerprint, verify_baseline_file
from dsh_fluent.runner import FluentExperimentRunner
from dsh_fluent.spec import ExperimentSpec

from .job_store import JobSpec


class FluentJobExecutor:
    """Execute one validated point; arbitrary Agent-authored code is never accepted."""

    def __init__(self):
        self._active = set()

    async def verify_termination(self, job):
        from .termination import observe_termination
        return await observe_termination(job, executor_active=job.job_id in self._active)

    async def __call__(self, job: JobSpec, transcript: Path) -> dict[str, Any]:
        if not job.experiment_spec:
            raise ValueError("job_spec.experiment_spec is required by the Fluent worker")
        spec = ExperimentSpec.from_dict(job.experiment_spec)
        verify_baseline_file(spec)
        actual_baseline = baseline_fingerprint(spec)
        if actual_baseline != job.baseline_fingerprint:
            raise ValueError("baseline_fingerprint does not match experiment_spec")
        output_dir = transcript.parent
        from dsh_fluent.material_study import material_group, worker_copy
        spec = worker_copy(spec, job.parameters, output_dir / 'material-inputs')
        runner = FluentExperimentRunner(spec, output_dir)
        runner.artifact_identity = {'job_id':job.job_id,'campaign_id':job.campaign_id,
            'trial_id':job.trial_id,'attempt_id':job.attempt_id,'job_payload_sha256':job.payload_sha256}
        warning = None
        self._active.add(job.job_id)
        try:
            await runner.open_session()
            result = await runner.evaluate_point(
                job.parameters,
                name=job.trial_id,
                artifact_stem=f"{job.trial_id}-attempt-{job.attempt_id}",
            )
        finally:
            try:
                warning = await runner.close_session()
            finally:
                self._active.discard(job.job_id)
        study = (spec.execution_contract or {}).get("material_study")
        if study:
            result["material_job_binding"] = {
                **runner.artifact_identity,
                "task_id": study["task_id"], "session_id": study["session_id"],
                "code_sha256": study["code_sha256"], "binding_sha256": study["binding_sha256"],
                "case_sha256": study["contract"]["case_sha256"], "data_sha256": study["contract"]["data_sha256"],
                "material": material_group(study["contract"], job.parameters),
            }
        audit = {
            "campaign_id": job.campaign_id,
            "trial_id": job.trial_id,
            "attempt_id": job.attempt_id,
            "baseline_fingerprint": actual_baseline,
            "disconnect_warning": warning,
            "result": result,
        }
        transcript.write_text(
            json.dumps(audit, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
            encoding="utf-8",
        )
        return result

    async def cancel(self, job_id: str) -> bool:
        """Refuse to claim success until PyFluent exposes verified solver stop.

        Cancelling a blocking ``run_code`` request can leave Fluent running.  Returning
        ``False`` preserves the V1 safety contract instead of reporting a false stop.
        """

        del job_id
        return False
