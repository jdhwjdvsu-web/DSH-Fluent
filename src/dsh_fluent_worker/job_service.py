"""One-worker asynchronous Job service used by the Windows MCP facade."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from dsh_fluent.resources import SingleWorkerResourceGuard
from dsh_fluent.runner import FluentStateUncertainError
from dsh_fluent.history import atomic_json

from .job_store import JobSpec, JobState, JobStore, TERMINAL_JOB_STATES


class JobExecutor(Protocol):
    async def __call__(self, spec: JobSpec, transcript: Path) -> dict[str, Any]: ...


class SingleWorkerJobService:
    """Persist first, return ``job_id`` immediately, and execute one Job at a time."""

    def __init__(
        self,
        store: JobStore,
        executor: JobExecutor,
        *,
        resource_guard: SingleWorkerResourceGuard | None = None,
        admission: Callable[[JobSpec], None] | None = None,
    ):
        self.store = store
        self.executor = executor
        self.resource_guard = resource_guard
        self.admission = admission
        self._worker_lock = asyncio.Lock()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._confirmed_cancellations: set[str] = set()
        self._started_jobs: Counter[str] = Counter()
        self._campaign_started_at: dict[str, float] = {}
        self.orphaned_on_startup = self.store.recover_orphaned()

    async def submit_job(self, raw_spec: dict[str, Any]) -> dict[str, Any]:
        spec = JobSpec.from_dict(raw_spec)
        if self.admission:
            self.admission(spec)
        if not self.store.job_dir(spec.job_id).exists() and self._unconfirmed_orphans():
            raise ValueError('UNCONFIRMED_ORPHAN_BLOCKS_NEW_JOB')
        budget=(spec.experiment_spec.get('execution_contract') or {}).get('compute_budget')
        if budget is not None:
            grid=(spec.experiment_spec.get('execution_contract') or {}).get('fixed_grid') or {}
            maximum_seconds=21600 if grid.get('kind') in {
                '100w_fixed_grid_refinement.v1','100w_local_refinement.v1','100w_local_extension.v1'} else 14400
            from dsh_simulation_agent.capability_unlock import fixed_grid
            if fixed_grid.is_sweep(grid):
                contract=spec.experiment_spec['execution_contract']
                count=budget.get('evaluations') if isinstance(budget,dict) else None
                if (type(count) is not int or not 1<=count<=fixed_grid.SWEEP_MAX_POINTS
                        or grid!=fixed_grid.sweep_policy(count) or budget.get('seconds')!=grid['wall_budget_seconds']
                        or spec.timeout>fixed_grid.SWEEP_POINT_SECONDS
                        or contract.get('execution_context_mode')!='FRESH_CONTROLLED'):
                    raise ValueError('INVALID_SWEEP_BATCH_COMPUTE_BUDGET')
                guard=spec.experiment_spec['solver']['thermal_guard']
                fixed_grid.require_identity(spec.experiment_spec['connection']['baseline_sha256'],guard['data_sha256'])
                maximum_seconds=grid['wall_budget_seconds']
            if (not isinstance(budget,dict) or set(budget)!={'evaluations','seconds'}
                    or type(budget['evaluations']) is not int or not 1<=budget['evaluations']<=101
                    or type(budget['seconds']) is not int or not 1<=budget['seconds']<=maximum_seconds):
                raise ValueError('INVALID_PLAN_COMPUTE_BUDGET')
            # Count durable reservations, including failed/uncertain work after restart.
            peers=[json.loads(p.read_text(encoding='utf-8')) for p in self.store.jobs_root.glob('*/job.json')]
            peers=[d for d in peers if d['job_spec']['campaign_id']==spec.campaign_id]
            if any((d['job_spec']['experiment_spec'].get('execution_contract') or {}).get('compute_budget')!=budget for d in peers):
                raise ValueError('CAMPAIGN_BUDGET_CHANGED')
            if not self.store.job_dir(spec.job_id).exists() and len(peers)>=budget['evaluations']:
                raise ValueError('PLAN_EVALUATION_BUDGET_EXHAUSTED')
            if spec.timeout>budget['seconds']:raise ValueError('JOB_TIMEOUT_EXCEEDS_PLAN_BUDGET')
        document, created = self.store.create_or_get(spec)
        state = JobState(document["state"])
        if created:
            self._tasks[spec.job_id] = asyncio.create_task(self._run_job(spec))
        return {
            "job_id": spec.job_id,
            "state": state.value,
            "created": created,
            "idempotent": not created,
        }

    def _unconfirmed_orphans(self):
        documents = [json.loads(p.read_text(encoding='utf-8')) for p in self.store.jobs_root.glob('*/job.json')]
        return [d['job_id'] for d in documents if d['state']=='ORPHANED' and not d.get('retry_safe',False)]

    def _job_timeout(self, spec):
        timeout = spec.timeout
        if self.resource_guard is not None:
            timeout = min(timeout, self.resource_guard.policy.trial_timeout_seconds)
        budget=(spec.experiment_spec.get('execution_contract') or {}).get('compute_budget')
        if budget:
            documents=[json.loads(p.read_text(encoding='utf-8')) for p in self.store.jobs_root.glob('*/job.json')]
            starts=[datetime.fromisoformat(d['started_at']) for d in documents
                    if d['job_spec']['campaign_id']==spec.campaign_id and d.get('started_at')]
            if starts:
                remaining=budget['seconds']-max(0,(datetime.now(timezone.utc)-min(starts)).total_seconds())
                timeout=min(timeout,remaining)
        if timeout<=0:
            raise ValueError('PLAN_TIME_BUDGET_EXHAUSTED')
        return timeout

    async def _termination_proof(self, spec):
        verify=getattr(self.executor,'verify_termination',None)
        try:
            proof=await verify(spec) if verify else {'confirmed':False,'reason':'EXECUTOR_VERIFICATION_UNAVAILABLE'}
        except Exception as exc:
            proof={'confirmed':False,'reason':'TERMINATION_CHECK_FAILED','error_type':type(exc).__name__}
        if not isinstance(proof,dict) or type(proof.get('confirmed')) is not bool:
            proof={'confirmed':False,'reason':'INVALID_TERMINATION_PROOF'}
        proof.update(job_id=spec.job_id,payload_sha256=spec.payload_sha256)
        atomic_json(self.store.job_dir(spec.job_id)/'termination-check.json',proof)
        self.store.append_event(spec.job_id,'termination_checked',**{k:v for k,v in proof.items() if k!='job_id'})
        return proof

    async def recover_job(self, job_id):
        """Confirm termination of an orphan without executing or replaying it."""
        if not re.fullmatch(r'job-[a-f0-9]{20}',job_id):raise ValueError('INVALID_JOB_ID')
        document=self.store.load(job_id)
        if document['state']!='ORPHANED':raise ValueError('ONLY_ORPHANED_JOB_RECOVERY')
        if document.get('retry_safe'):
            return {'job_id':job_id,'state':'ORPHANED','termination_confirmed':True,'replayed':False}
        running=self._tasks.get(job_id)
        if running and not running.done():raise ValueError('JOB_EXECUTOR_STILL_ACTIVE')
        spec=JobSpec.from_dict(document['job_spec'])
        if spec.job_id!=job_id:raise ValueError('PERSISTED_JOB_IDENTITY_MISMATCH')
        proof=await self._termination_proof(spec)
        if proof.get('confirmed') is True:
            self.store.transition(job_id,JobState.ORPHANED,error=document.get('error'),retry_safe=True)
        return {'job_id':job_id,'state':'ORPHANED','termination_confirmed':proof.get('confirmed') is True,
                'proof':proof,'replayed':False}

    async def _run_job(self, spec: JobSpec) -> None:
        dispatched=False
        try:
            async with self._worker_lock:
                if JobState(self.store.load(spec.job_id)["state"]) == JobState.CANCELLED:
                    return
                if self._unconfirmed_orphans():
                    raise ValueError('UNCONFIRMED_ORPHAN_BLOCKS_NEW_JOB')
                if self.admission:
                    self.admission(spec)
                if self.resource_guard is not None:
                    started_at = self._campaign_started_at.setdefault(
                        spec.campaign_id, self.resource_guard.timestamp()
                    )
                    self.resource_guard.check(
                        self._started_jobs[spec.campaign_id],
                        campaign_started_at=started_at,
                    )
                self._started_jobs[spec.campaign_id] += 1
                self.store.transition(spec.job_id, JobState.RUNNING)
                timeout=self._job_timeout(spec)
                try:
                    dispatched=True
                    result = await asyncio.wait_for(
                        self.executor(spec, self.store.transcript_path(spec.job_id)),
                        timeout=timeout,
                    )
                except TimeoutError:
                    proof=await self._termination_proof(spec)
                    confirmed=proof.get('confirmed') is True
                    self.store.transition(
                        spec.job_id,
                        JobState.FAILED if confirmed else JobState.ORPHANED,
                        error=f"Job exceeded timeout of {timeout:g} seconds",
                        retry_safe=confirmed,
                    )
                    return
                self.store.save_result(spec.job_id, result)
                self.store.transition(spec.job_id, JobState.SUCCEEDED)
        except asyncio.CancelledError:
            current = JobState(self.store.load(spec.job_id)["state"])
            if current not in TERMINAL_JOB_STATES:
                confirmed=current==JobState.CREATED or spec.job_id in self._confirmed_cancellations
                if not confirmed:
                    try:confirmed=(await self._termination_proof(spec)).get('confirmed') is True
                    except Exception:confirmed=False
                self.store.transition(spec.job_id,JobState.CANCELLED if confirmed else JobState.ORPHANED,
                    error=None if confirmed else 'Job cancelled but Fluent termination is unconfirmed',retry_safe=confirmed)
            raise
        except FluentStateUncertainError as exc:
            current = JobState(self.store.load(spec.job_id)["state"])
            if current not in TERMINAL_JOB_STATES:
                self.store.transition(
                    spec.job_id,
                    JobState.ORPHANED,
                    error=str(exc),
                    retry_safe=False,
                )
        except Exception as exc:  # noqa: BLE001 - persist the worker failure
            current = JobState(self.store.load(spec.job_id)["state"])
            if current not in TERMINAL_JOB_STATES:
                confirmed=not dispatched
                if dispatched:
                    try:confirmed=(await self._termination_proof(spec)).get('confirmed') is True
                    except Exception:confirmed=False
                self.store.transition(
                    spec.job_id, JobState.FAILED if confirmed else JobState.ORPHANED,
                    error=str(exc), retry_safe=confirmed
                )
        finally:
            self._tasks.pop(spec.job_id, None)
            self._confirmed_cancellations.discard(spec.job_id)

    def job_status(self, job_id: str) -> dict[str, Any]:
        document=self.store.load(job_id)
        path=self.store.job_dir(job_id)/'termination-check.json'
        proof=json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}
        document['termination_confirmed']=(proof.get('confirmed') is True
            and proof.get('job_id')==job_id and proof.get('payload_sha256')==document['payload_sha256'])
        return document

    def job_result(self, job_id: str) -> dict[str, Any]:
        document = self.store.load(job_id)
        state = JobState(document["state"])
        return {
            "job_id": job_id,
            "state": state.value,
            "result": self.store.result(job_id),
            "error": document.get("error"),
        }

    async def cancel_job(self, job_id: str) -> dict[str, Any]:
        document = self.store.load(job_id)
        state = JobState(document["state"])
        if state in TERMINAL_JOB_STATES:
            return {
                "job_id": job_id,
                "cancelled": state == JobState.CANCELLED,
                "state": state.value,
            }
        task = self._tasks.get(job_id)
        if state == JobState.CREATED and task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            if JobState(self.store.load(job_id)["state"]) != JobState.CANCELLED:
                self.store.transition(job_id, JobState.CANCELLED)
            return {"job_id": job_id, "cancelled": True, "state": "CANCELLED"}

        cancel = getattr(self.executor, "cancel", None)
        confirmed = False
        if cancel is not None:
            outcome = cancel(job_id)
            confirmed = bool(await outcome) if inspect.isawaitable(outcome) else bool(outcome)
        if not confirmed:
            return {
                "job_id": job_id,
                "cancelled": False,
                "state": state.value,
                "reason": "worker stop was not confirmed; Job remains active",
            }
        if task is not None:
            self._confirmed_cancellations.add(job_id)
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        if JobState(self.store.load(job_id)["state"]) != JobState.CANCELLED:
            self.store.transition(job_id, JobState.CANCELLED)
        return {"job_id": job_id, "cancelled": True, "state": "CANCELLED"}

    def worker_health(self) -> dict[str, Any]:
        active = [
            job_id
            for job_id, task in self._tasks.items()
            if not task.done()
            and JobState(self.store.load(job_id)["state"]) == JobState.RUNNING
        ]
        queued = [
            job_id
            for job_id, task in self._tasks.items()
            if not task.done()
            and JobState(self.store.load(job_id)["state"]) == JobState.CREATED
        ]
        return {
            "healthy": True,
            "max_workers": 1,
            "active_job_id": active[0] if active else None,
            "queued_jobs": queued,
            "counts": self.store.counts(),
            "orphaned_on_startup": self.orphaned_on_startup,
            "blocked_by_unconfirmed_jobs": self._unconfirmed_orphans(),
        }
