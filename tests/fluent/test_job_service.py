import asyncio

import pytest

from dsh_fluent_worker.job_service import SingleWorkerJobService
from dsh_fluent_worker.job_store import JobSpec, JobState, JobStore


def job_spec(trial_id="trial-1", attempt_id=0):
    return {
        "campaign_id": "campaign-a",
        "trial_id": trial_id,
        "attempt_id": attempt_id,
        "idempotency_key": f"campaign-a:{trial_id}:{attempt_id}",
        "session_id": "session-a",
        "parameters": {"velocity": 1.0},
        "baseline_fingerprint": "abc123",
        "timeout": 2,
    }


class RecordingExecutor:
    def __init__(self):
        self.calls = 0
        self.active = 0
        self.max_active = 0

    async def __call__(self, spec, transcript):
        self.calls += 1
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        await asyncio.sleep(0.02)
        self.active -= 1
        return {"trial_id": spec.trial_id, "objective_value": 1.0}


async def wait_terminal(service, *job_ids):
    for _ in range(100):
        states = [service.job_status(job_id)["state"] for job_id in job_ids]
        if all(state in {"SUCCEEDED", "FAILED", "CANCELLED", "ORPHANED"} for state in states):
            return states
        await asyncio.sleep(0.01)
    raise AssertionError("Jobs did not reach a terminal state")


def test_job_service_is_idempotent_persistent_and_strictly_serial(tmp_path):
    async def scenario():
        executor = RecordingExecutor()
        service = SingleWorkerJobService(JobStore(tmp_path), executor)
        first = await service.submit_job(job_spec("trial-1"))
        duplicate = await service.submit_job(job_spec("trial-1"))
        second = await service.submit_job(job_spec("trial-2"))
        assert duplicate["job_id"] == first["job_id"]
        assert duplicate["idempotent"] is True
        await wait_terminal(service, first["job_id"], second["job_id"])
        assert executor.calls == 2
        assert executor.max_active == 1
        assert service.job_result(first["job_id"])["result"]["objective_value"] == 1.0
        job_dir = tmp_path / "jobs" / first["job_id"]
        assert (job_dir / "job.json").exists()
        assert (job_dir / "events.jsonl").exists()
        assert (job_dir / "result.json").exists()

    asyncio.run(scenario())


def test_same_trial_attempt_with_different_payload_is_rejected(tmp_path):
    store = JobStore(tmp_path)
    store.create_or_get(JobSpec.from_dict(job_spec()))
    changed = job_spec()
    changed["parameters"] = {"velocity": 1.5}
    with pytest.raises(ValueError, match="different payload"):
        store.create_or_get(JobSpec.from_dict(changed))


def test_restart_marks_nonterminal_jobs_orphaned(tmp_path):
    store = JobStore(tmp_path)
    document, _ = store.create_or_get(JobSpec.from_dict(job_spec()))
    store.transition(document["job_id"], JobState.RUNNING)
    recovered = JobStore(tmp_path)
    assert recovered.recover_orphaned() == [document["job_id"]]
    assert recovered.load(document["job_id"])["state"] == "ORPHANED"


@pytest.mark.parametrize('confirmed',[True,False])
def test_timeout_records_stop_proof_and_only_blocks_when_uncertain(tmp_path,confirmed):
    class Executor:
        active=False
        async def __call__(self,spec,path):
            self.active=True
            try:await asyncio.sleep(5)
            finally:self.active=False
        async def verify_termination(self,spec):
            assert not self.active
            return {'confirmed':confirmed,'reason':'OFFLINE_OBSERVATION'}
    async def scenario():
        service=SingleWorkerJobService(JobStore(tmp_path),Executor())
        raw=job_spec();raw['timeout']=.02
        job=await service.submit_job(raw);await wait_terminal(service,job['job_id'])
        row=service.job_status(job['job_id'])
        assert row['state']==('FAILED' if confirmed else 'ORPHANED')
        assert row['retry_safe'] is confirmed and service.job_result(job['job_id'])['result'] is None
        assert row['termination_confirmed'] is confirmed
        assert (service.store.job_dir(job['job_id'])/'termination-check.json').exists()
        if not confirmed:
            with pytest.raises(ValueError,match='UNCONFIRMED_ORPHAN'):
                await service.submit_job(job_spec('next'))
            service.executor.verify_termination=lambda spec:asyncio.sleep(0,result={'confirmed':True,'reason':'OFFLINE_RECOVERY'})
            result=await service.recover_job(job['job_id'])
            assert result['termination_confirmed'] and not result['replayed']
            assert service.job_status(job['job_id'])['state']=='ORPHANED'
            assert service.worker_health()['blocked_by_unconfirmed_jobs']==[]
            assert (await service.submit_job(raw))['idempotent']
            assert service._tasks=={}
    asyncio.run(scenario())


def test_plan_wall_budget_survives_restart_and_prevents_late_execution(tmp_path):
    import json
    from datetime import datetime,timedelta,timezone
    async def scenario():
        executor=RecordingExecutor();store=JobStore(tmp_path);service=SingleWorkerJobService(store,executor)
        raw=job_spec();raw['timeout']=10
        raw['experiment_spec']={'execution_contract':{'compute_budget':{'evaluations':3,'seconds':10}}}
        first=await service.submit_job(raw);await wait_terminal(service,first['job_id'])
        path=store.job_dir(first['job_id'])/'job.json';doc=json.loads(path.read_text())
        doc['started_at']=(datetime.now(timezone.utc)-timedelta(seconds=8)).isoformat();path.write_text(json.dumps(doc))
        restarted=SingleWorkerJobService(store,executor);assert 0<restarted._job_timeout(JobSpec.from_dict(raw))<2.1
        doc['started_at']=(datetime.now(timezone.utc)-timedelta(seconds=11)).isoformat();path.write_text(json.dumps(doc))
        next_raw={**raw,'trial_id':'second','idempotency_key':'second'}
        second=await restarted.submit_job(next_raw);await wait_terminal(restarted,second['job_id'])
        assert restarted.job_status(second['job_id'])['error']=='PLAN_TIME_BUDGET_EXHAUSTED'
        assert executor.calls==1
    asyncio.run(scenario())


def test_cleanup_receipt_failure_never_claims_safe_retry(tmp_path,monkeypatch):
    async def scenario():
        async def executor(job,path):raise RuntimeError('OFFLINE dispatch failed')
        service=SingleWorkerJobService(JobStore(tmp_path),executor)
        async def no_receipt(spec):raise OSError('OFFLINE receipt unavailable')
        monkeypatch.setattr(service,'_termination_proof',no_receipt)
        job=await service.submit_job(job_spec());await wait_terminal(service,job['job_id'])
        result=service.job_status(job['job_id'])
        assert result['state']=='ORPHANED' and result['retry_safe'] is False
        assert result['termination_confirmed'] is False
    asyncio.run(scenario())


def test_global_sweep_worker_admits_nineteen_serial_jobs_and_preserves_caps(tmp_path):
    from dsh_simulation_agent.capability_unlock import fixed_grid

    async def scenario():
        executor = RecordingExecutor()
        service = SingleWorkerJobService(JobStore(tmp_path), executor)
        experiment_spec = {
            'connection': {'baseline_sha256': fixed_grid.CASE},
            'solver': {'thermal_guard': {'data_sha256': fixed_grid.DATA}},
            'execution_contract': {
                'fixed_grid': fixed_grid.sweep_policy(19),
                'compute_budget': {'evaluations':19, 'seconds':51300},
                'execution_context_mode': 'FRESH_CONTROLLED',
            },
        }
        jobs = [await service.submit_job({**job_spec(f'sweep-{i:02d}'), 'experiment_spec': experiment_spec})
                for i in range(1, 20)]
        states = await wait_terminal(service, *(job['job_id'] for job in jobs))
        assert states == ['SUCCEEDED'] * 19
        assert executor.calls == 19 and executor.max_active == 1
        last = {**job_spec('sweep-20'), 'experiment_spec': experiment_spec}
        with pytest.raises(ValueError, match='PLAN_EVALUATION_BUDGET_EXHAUSTED'):
            await service.submit_job(last)
        with pytest.raises(ValueError, match='INVALID_SWEEP_BATCH_COMPUTE_BUDGET'):
            await service.submit_job({**last, 'timeout': 2701})

    asyncio.run(scenario())
