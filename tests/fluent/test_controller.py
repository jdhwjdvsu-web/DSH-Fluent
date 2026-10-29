import asyncio
from dataclasses import asdict, replace

import pytest

from dsh_fluent.controller import FluentJobController
from dsh_fluent.history import TrialLedger
from dsh_fluent.runner import FluentStateUncertainError
from dsh_fluent.spec import ConnectionSpec
from dsh_fluent_worker.job_store import JobSpec

from .test_validity import optimization_spec


class FakeJobClient:
    def __init__(self):
        self.submissions = []

    async def open_session(self):
        return None

    async def submit_point(self, job_spec):
        self.submissions.append(job_spec)
        return {"job_id": JobSpec.from_dict(job_spec).job_id}

    async def job_status(self, job_id):
        if job_id == JobSpec.from_dict(self.submissions[0]).job_id:
            return {
                "job_id": job_id,
                "state": "ORPHANED",
                "error": "restart",
                "retry_safe": True,
            }
        return {"job_id": job_id, "state": "SUCCEEDED", "error": None}

    async def job_result(self, job_id):
        return {
            "job_id": job_id,
            "state": "SUCCEEDED",
            "result": {
                "status": "completed",
                "objective_value": 295.0,
                "mass_flow_in": 0.004,
                "mass_flow_out": 0.004,
                "reports": {},
                "constraints": [],
            },
        }

    async def cancel_job(self, job_id):
        return {"job_id": job_id, "cancelled": False}

    async def close_session(self):
        return None


def test_controller_retries_orphaned_job_and_persists_told_state(tmp_path):
    spec = optimization_spec()
    connection = ConnectionSpec.from_dict(
        {
            **asdict(spec.connection),
            "job_endpoint": "http://127.0.0.1:18001/mcp",
        }
    )
    spec = replace(spec, connection=connection)

    async def scenario():
        controller = FluentJobController(spec, tmp_path)
        fake = FakeJobClient()
        controller.client = fake
        await controller.open_session()
        result = await controller.evaluate_point(
            {"velocity": 1.0}, name="trial-0000"
        )
        assert result["objective_value"] == 295.0
        assert [item["attempt_id"] for item in fake.submissions] == [0, 1]
        controller.mark_gated("trial-0000", {"status": "PASS"})
        controller.mark_told("trial-0000")
        ledger = TrialLedger(
            tmp_path, controller.manifest.campaign_id, "trial-0000"
        ).load()
        assert ledger["state"] == "TOLD"
        await controller.close_session()

    asyncio.run(scenario())


def test_controller_refuses_unsafe_orphan_retry(tmp_path):
    spec = optimization_spec()
    connection = ConnectionSpec.from_dict(
        {
            **asdict(spec.connection),
            "job_endpoint": "http://127.0.0.1:18001/mcp",
        }
    )
    spec = replace(spec, connection=connection)

    class UnsafeOrphanClient(FakeJobClient):
        async def job_status(self, job_id):
            return {
                "job_id": job_id,
                "state": "ORPHANED",
                "error": "stop not confirmed",
                "retry_safe": False,
            }

    async def scenario():
        controller = FluentJobController(spec, tmp_path)
        fake = UnsafeOrphanClient()
        controller.client = fake
        await controller.open_session()
        with pytest.raises(FluentStateUncertainError, match="manual recovery"):
            await controller.evaluate_point({"velocity": 1.0}, name="trial-0000")
        assert len(fake.submissions) == 1

    asyncio.run(scenario())


@pytest.mark.parametrize('remaining',[500.0,5.0,0.0])
def test_controller_uses_shared_remaining_deadline_without_six_way_split(tmp_path,monkeypatch,remaining):
    from types import SimpleNamespace as NS
    import dsh_fluent.controller as module
    spec=optimization_spec()
    spec=replace(spec,connection=replace(spec.connection,job_endpoint='http://127.0.0.1:18001/mcp'),
                 optimization=replace(spec.optimization,trial_timeout_seconds=600,max_attempts_per_trial=1))
    class Completed(FakeJobClient):
        async def job_status(self,job_id):return {'state':'SUCCEEDED'}
    async def scenario():
        controller=FluentJobController(spec,tmp_path);client=Completed();controller.client=client
        controller.campaign_deadline=100+remaining
        monkeypatch.setattr(module,'time',NS(monotonic=lambda:100))
        if not remaining:
            with pytest.raises(module.FluentExperimentError,match='budget exhausted'):
                await controller.evaluate_point({'velocity':1.0},name='baseline')
            assert client.submissions==[]
        else:
            await controller.evaluate_point({'velocity':1.0},name='baseline')
            assert client.submissions[0]['timeout']==remaining
    asyncio.run(scenario())
