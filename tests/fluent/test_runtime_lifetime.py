"""Lifetime regression checks; no real Fluent solve or license checkout."""
import asyncio
from dataclasses import replace
import json
import subprocess
import sys
import time

import pytest

from dsh_fluent_worker.runtime_host import RuntimeHost
from dsh_fluent_worker.job_service import SingleWorkerJobService
from dsh_fluent_worker.job_store import JobStore, JobSpec
from dsh_fluent_worker.fluent_worker import FluentJobExecutor
from dsh_fluent.runner import FluentExperimentRunner, FluentStateUncertainError, FluentExperimentError
from dsh_fluent.controller import FluentJobController
from dsh_fluent.history import TrialLedger
from dsh_fluent.campaign import baseline_fingerprint
from dsh_fluent.spec import ExperimentSpec
from .test_spec import minimal_spec
from .test_validity import optimization_spec
from .test_job_service import job_spec, wait_terminal, RecordingExecutor


def test_worker_exit_and_controller_completion_leave_services_alive(tmp_path):
    host = RuntimeHost(tmp_path)
    sleeping = [sys.executable, '-c', 'import time; time.sleep(60)']
    try:
        host.start('mcp', sleeping, tmp_path)
        host.start('job_service', sleeping, tmp_path)
        host.start('controller', [sys.executable, '-c', 'pass'], tmp_path)
        host.children['controller']['process'].wait(timeout=20)
        states = host.tick()
        assert states['controller']['exit_code'] == 0
        assert states['mcp']['alive'] and states['job_service']['alive']
        assert not host.failed
        with pytest.raises(RuntimeError): host.start('controller', sleeping, tmp_path)
    finally:
        for name in host.children: host.stop_owned(name)


def test_cleanup_only_uses_owned_process_handle(tmp_path):
    host = RuntimeHost(tmp_path)
    other = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
    try:
        with pytest.raises(KeyError): host.stop_owned(str(other.pid))
        host.start('mcp', [sys.executable, '-c', 'import time; time.sleep(60)'], tmp_path)
        host.stop_owned('mcp')
        assert other.poll() is None
    finally:
        other.terminate(); other.wait(timeout=20)


def test_host_captures_failure_without_restart_or_cascade_cleanup(tmp_path):
    host = RuntimeHost(tmp_path)
    try:
        host.start('job_service', [sys.executable, '-c', 'import time; time.sleep(60)'], tmp_path)
        host.start('mcp', [sys.executable, '-c', 'raise SystemExit(7)'], tmp_path)
        host.children['mcp']['process'].wait(timeout=20)
        states = host.tick()
        assert host.failed and states['mcp']['exit_code'] == 7
        assert states['job_service']['alive']
        with pytest.raises(RuntimeError): host.start('controller', [sys.executable, '-c', 'pass'], tmp_path)
        events = (tmp_path/'runtime_lifetime.jsonl').read_text()
        assert 'COMPONENT_EXITED' in events and '"exit_code": 7' in events
    finally:
        for name in host.children: host.stop_owned(name)


@pytest.mark.parametrize('runner_owned', [False, True])
def test_disconnect_false_closes_client_only(tmp_path, monkeypatch, runner_owned):
    raw = minimal_spec(); raw['connection']['disconnect_on_exit'] = False
    runner = FluentExperimentRunner(ExperimentSpec.from_dict(raw), tmp_path)
    runner._connected_by_runner = runner_owned
    runner._client = object()
    calls = []
    class Context:
        async def __aexit__(self, *args): calls.append('client closed')
    runner._client_context = Context()
    async def call(*args, **kw): raise AssertionError('No disconnect/solver.exit may be sent')
    monkeypatch.setattr(runner, '_call', call)
    assert asyncio.run(runner.close_session()) is None
    assert calls == ['client closed']


def test_shared_session_worker_finally_cannot_exit_fluent(tmp_path, monkeypatch):
    raw = minimal_spec(); raw['connection'].update(reuse_existing_session=True, disconnect_on_exit=False)
    spec = ExperimentSpec.from_dict(raw)
    calls = []
    async def opening(self):
        self._client = object(); self._connected_by_runner = False
    async def evaluating(self, *a, **kw): return {'status':'completed','objective_value':1.0}
    async def call(*a, **kw): calls.append(a); raise AssertionError('Shared session cleanup')
    monkeypatch.setattr(FluentExperimentRunner,'open_session',opening)
    monkeypatch.setattr(FluentExperimentRunner,'evaluate_point',evaluating)
    monkeypatch.setattr(FluentExperimentRunner,'_call',call)
    raw_job = job_spec(); raw_job.update(experiment_spec=spec.to_dict(),baseline_fingerprint=baseline_fingerprint(spec))
    result = asyncio.run(FluentJobExecutor()(JobSpec.from_dict(raw_job), tmp_path/'transcript.log'))
    assert result['status']=='completed' and not calls


def test_job_completion_leaves_service_and_controller_usable(tmp_path):
    async def scenario():
        service = SingleWorkerJobService(JobStore(tmp_path/'jobs'), RecordingExecutor())
        class Client:
            async def submit_point(self, raw): return await service.submit_job(raw)
            async def job_status(self, jid): return service.job_status(jid)
            async def job_result(self, jid): return service.job_result(jid)
        base = optimization_spec()
        spec = replace(base, connection=replace(base.connection, job_endpoint='http://offline/mcp'),
                       optimization=replace(base.optimization, heartbeat_seconds=.01))
        controller = FluentJobController(spec, tmp_path/'controller'); controller.client = Client()
        result = await controller.evaluate_point({'velocity':1.0}, name='first')
        assert result['objective_value']==1.0 and service.worker_health()['healthy']
        second = await controller.evaluate_point({'velocity':1.0}, name='second')
        assert second['objective_value']==1.0 and service.worker_health()['active_job_id'] is None
        assert not asyncio.current_task().done()
    asyncio.run(scenario())


@pytest.mark.parametrize('error,expected,confirmed', [(FluentStateUncertainError('MCP died after dispatch'),'ORPHANED',False),
    (FluentExperimentError('Fluent rejected before solve'),'ORPHANED',False),
    (FluentExperimentError('Fluent rejected before solve'),'FAILED',True)])
def test_worker_error_never_becomes_success(tmp_path,error,expected,confirmed):
    async def scenario():
        async def execute(*args): raise error
        async def verify(spec):return {'confirmed':confirmed,'reason':'OFFLINE_OBSERVATION'}
        execute.verify_termination=verify
        service = SingleWorkerJobService(JobStore(tmp_path), execute)
        submitted = await service.submit_job(job_spec())
        assert await wait_terminal(service,submitted['job_id']) == [expected]
        assert service.job_result(submitted['job_id'])['result'] is None
        if expected=='ORPHANED': assert not service.job_status(submitted['job_id'])['retry_safe']
    asyncio.run(scenario())


def test_controller_exception_cannot_fabricate_result(tmp_path):
    class Client:
        async def submit_point(self, raw):
            from dsh_fluent_worker.job_store import JobSpec
            return {'job_id':JobSpec.from_dict(raw).job_id}
        async def job_status(self, jid): raise ConnectionResetError('service gone')
    base = optimization_spec()
    spec = replace(base, connection=replace(base.connection, job_endpoint='http://offline/mcp'))
    controller = FluentJobController(spec,tmp_path); controller.client=Client()
    with pytest.raises(ConnectionResetError):
        asyncio.run(controller.evaluate_point({'velocity':1.0},name='third'))
    ledger=TrialLedger(controller.ledger_root,controller.manifest.campaign_id,'third').load()
    assert ledger['result'] is None and ledger['state']=='SUBMITTED'


def test_completed_results_survive_subsequent_service_restart(tmp_path):
    async def scenario():
        store = JobStore(tmp_path)
        service = SingleWorkerJobService(store, RecordingExecutor())
        submitted = await service.submit_job(job_spec('complete'))
        await wait_terminal(service,submitted['job_id'])
        before=(store.job_dir(submitted['job_id'])/'result.json').read_bytes()
        restarted=SingleWorkerJobService(JobStore(tmp_path),RecordingExecutor())
        assert restarted.job_status(submitted['job_id'])['state']=='SUCCEEDED'
        assert (store.job_dir(submitted['job_id'])/'result.json').read_bytes()==before
    asyncio.run(scenario())
