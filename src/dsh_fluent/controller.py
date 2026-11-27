"""Heartbeat, retry, timeout, and crash recovery for Job-backed Fluent Trials."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from .campaign import baseline_fingerprint, load_or_create_campaign
from .history import TrialLedger, TrialState, atomic_json
from .job_client import FluentJobClient
from .runner import FluentExperimentError, FluentStateUncertainError
from .spec import ExperimentSpec


_JOB_TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED", "ORPHANED"}


class FluentJobController:
    """Runner-compatible facade that delegates durable work to Windows Job MCP."""

    def __init__(
        self,
        spec: ExperimentSpec,
        output_dir: str | Path,
        client_factory=None,
        *,
        campaign_spec: ExperimentSpec | None = None,
        execution_context=None,
    ):
        if spec.optimization is None:
            raise ValueError("Job Controller requires an optimization block")
        self.spec = spec
        self.campaign_deadline: float | None = None
        self.execution_context = execution_context
        from .execution_validation import validate_fixed_position
        validate_fixed_position(spec, execution_context)
        self.output_dir = Path(output_dir)
        if campaign_spec is not None and (
            campaign_spec.execution_contract != spec.execution_contract
            or baseline_fingerprint(campaign_spec) != baseline_fingerprint(spec)
        ):
            raise ValueError("Semantic/native Job contracts or baseline identities differ")
        self.manifest = load_or_create_campaign(self.output_dir, campaign_spec or spec)
        # Semantic Optuna values and native vector values have different schemas.
        # Keep separate ledgers but the same Campaign/Trial/Job identities.
        self.ledger_root = self.output_dir / 'native_execution' if campaign_spec else self.output_dir
        self.client = FluentJobClient(spec, client_factory=client_factory)

    async def open_session(self) -> None:
        from .execution_validation import validate_fixed_position
        validate_fixed_position(self.spec, self.execution_context)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        await self.client.open_session()

    async def evaluate_point(
        self,
        parameters: dict[str, float],
        *,
        name: str,
        artifact_stem: str | None = None,
    ) -> dict[str, Any]:
        from .execution_validation import validate_fixed_position
        validate_fixed_position(self.spec, self.execution_context, parameters)
        del artifact_stem
        optimization = self.spec.optimization
        assert optimization is not None
        timeout = optimization.trial_timeout_seconds
        if self.campaign_deadline is not None:
            timeout = min(timeout, self.campaign_deadline - time.monotonic())
        if timeout <= 0:
            raise FluentExperimentError('Campaign time budget exhausted before Job submission')
        ledger = TrialLedger(self.ledger_root, self.manifest.campaign_id, name)
        document = ledger.create(parameters)
        if document["state"] in {
            TrialState.RESULT_READY.value,
            TrialState.GATED.value,
            TrialState.TOLD.value,
        }:
            result = document.get("result")
            if isinstance(result, dict):
                return result

        attempt = int(document.get("attempt", 0))
        while attempt < optimization.max_attempts_per_trial:
            document = ledger.load() or document
            job_id = document.get("job_id")
            if document["state"] not in {
                TrialState.SUBMITTED.value,
                TrialState.RUNNING.value,
            }:
                material_binding = (self.spec.execution_contract or {}).get("material_study")
                session_id = material_binding["session_id"] if material_binding else self.manifest.campaign_id
                job_spec = {
                    "campaign_id": self.manifest.campaign_id,
                    "trial_id": name,
                    "attempt_id": attempt,
                    "idempotency_key": f"{self.manifest.campaign_id}:{name}:{attempt}",
                    "session_id": session_id,
                    "parameters": parameters,
                    "baseline_fingerprint": baseline_fingerprint(self.spec),
                    "timeout": timeout,
                    "experiment_spec": self.spec.to_dict(),
                }
                # Freeze the exact timeout and payload BEFORE delivery. A lost
                # response must leave enough identity to recover the real Job.
                request_path=ledger.path.with_suffix('.attempt-'+str(attempt)+'.submission.json')
                if request_path.exists():
                    persisted=json.loads(request_path.read_text(encoding='utf-8'))
                    if (persisted['parameters']!=parameters or persisted['attempt_id']!=attempt
                            or persisted['experiment_spec']!=self.spec.to_dict()):
                        raise FluentStateUncertainError('Persisted Job submission identity changed')
                    job_spec=persisted
                else:atomic_json(request_path,job_spec)
                from dsh_fluent_worker.job_store import JobSpec
                job_id=JobSpec.from_dict(job_spec).job_id
                ledger.transition(
                    TrialState.SUBMITTED, attempt=attempt, job_id=job_id
                )
                submitted = await self.client.submit_point(job_spec)
                if submitted['job_id']!=job_id:
                    raise FluentStateUncertainError('Worker Job receipt identity mismatch')

            started = time.monotonic()
            while True:
                status = await self.client.job_status(str(job_id))
                job_state = status["state"]
                if job_state == "RUNNING":
                    current = (ledger.load() or {})["state"]
                    if current != TrialState.RUNNING.value:
                        ledger.transition(TrialState.RUNNING)
                if job_state in _JOB_TERMINAL:
                    break
                elapsed = time.monotonic() - started
                if elapsed > timeout:
                    cancellation = await self.client.cancel_job(str(job_id))
                    if not cancellation.get("cancelled"):
                        ledger.transition(
                            TrialState.ORPHANED,
                            error="timeout elapsed but Fluent stop was not confirmed",
                        )
                        raise FluentStateUncertainError(
                            "Job timed out and worker stop was not confirmed; refusing "
                            "an automatic retry that could duplicate Fluent work"
                        )
                    job_state = "CANCELLED"
                    break
                await asyncio.sleep(optimization.heartbeat_seconds)

            if job_state == "SUCCEEDED":
                response = await self.client.job_result(str(job_id))
                result = response.get("result")
                if not isinstance(result, dict):
                    raise FluentExperimentError("successful Job has no persisted result")
                ledger.transition(TrialState.RESULT_READY, result=result)
                return result

            if job_state == "ORPHANED" and not status.get("retry_safe", False):
                current = TrialState((ledger.load() or {})["state"])
                if current != TrialState.ORPHANED:
                    ledger.transition(
                        TrialState.ORPHANED,
                        error=status.get("error")
                        or "worker state is uncertain after service interruption",
                    )
                raise FluentStateUncertainError(
                    "Fluent Job is ORPHANED and worker termination was not confirmed; "
                    "manual recovery is required before retry"
                )

            retryable = job_state in {"FAILED", "CANCELLED", "ORPHANED"}
            attempt += 1
            if retryable and attempt < optimization.max_attempts_per_trial:
                current = TrialState((ledger.load() or {})["state"])
                if current not in {TrialState.RETRYING, TrialState.ORPHANED}:
                    if current == TrialState.RUNNING and job_state == "ORPHANED":
                        ledger.transition(TrialState.ORPHANED, error=status.get("error"))
                    ledger.transition(TrialState.RETRYING, attempt=attempt)
                continue
            ledger.transition(
                TrialState.FAILED,
                attempt=attempt,
                error=status.get("error") or f"Job ended as {job_state}",
            )
            failure=FluentExperimentError(status.get("error") or f"Fluent Job ended as {job_state}")
            prestart_rejected=(job_state=='FAILED' and status.get('retry_safe') is True
                               and 'started_at' in status and status['started_at'] is None)
            failure.termination_confirmed=status.get('termination_confirmed') is True or prestart_rejected
            raise failure
        raise FluentExperimentError("Fluent Job exhausted its retry budget")

    def mark_gated(self, trial_name: str, gate: dict[str, Any]) -> None:
        ledger = TrialLedger(
            self.ledger_root, self.manifest.campaign_id, trial_name
        )
        document = ledger.load()
        if document and document["state"] == TrialState.RESULT_READY.value:
            ledger.transition(TrialState.GATED, gate=gate)

    def mark_told(self, trial_name: str) -> None:
        ledger = TrialLedger(
            self.ledger_root, self.manifest.campaign_id, trial_name
        )
        document = ledger.load()
        if document and document["state"] == TrialState.GATED.value:
            ledger.transition(TrialState.TOLD)

    async def close_session(self) -> None:
        await self.client.close_session()
