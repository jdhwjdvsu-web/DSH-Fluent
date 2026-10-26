"""Runtime tokens must protect the bound session without inventing Fluent IDs."""
import asyncio
import pytest

from dsh_fluent.session_identity import SessionObservation, continuity_error
from dsh_fluent.runner import FluentExperimentRunner, FluentStateUncertainError
from dsh_fluent.spec import ExperimentSpec
from .test_spec import minimal_spec


def status():
    return dict(connected=True, fluent_session_id=None, session_identity_status="UNAVAILABLE",
                mcp_server_epoch_id="server-epoch", connection_generation=1)


@pytest.mark.parametrize("change", ["restart", "reconnect", "missing_epoch", "missing_generation"])
def test_continuity_tokens_block_changes_without_fluent_id(change):
    first = SessionObservation.from_status(status())
    changed = status()
    if change == "restart": changed["mcp_server_epoch_id"] = "restarted"
    if change == "reconnect": changed["connection_generation"] = 2
    if change == "missing_epoch": changed.pop("mcp_server_epoch_id")
    if change == "missing_generation": changed.pop("connection_generation")
    assert continuity_error(first, SessionObservation.from_status(changed))
    assert first.fluent_session_id is None and first.identity_status == "UNAVAILABLE"


def test_attestation_consumption_does_not_manufacture_direct_identity():
    first = SessionObservation.from_status(status())
    after = {**status(), "controlled_load_attestation": None, "case_identity_assurance": "UNKNOWN"}
    assert continuity_error(first, SessionObservation.from_status(after)) is None
    assert SessionObservation.from_status(after).fluent_session_id is None


def test_runner_rechecks_bound_epoch_even_on_its_first_observation(tmp_path, monkeypatch):
    raw = minimal_spec()
    raw["execution_contract"] = {"pre_simulation": {"runtime_continuity_reference": {
        "mcp_endpoint": raw["connection"]["endpoint"], "mcp_server_epoch_id": "old-epoch", "connection_generation": 1}}}
    runner = FluentExperimentRunner(ExperimentSpec.from_dict(raw), tmp_path)
    async def call(*args, **kwargs): return status()
    monkeypatch.setattr(runner, "_call", call)
    with pytest.raises(FluentStateUncertainError, match="runtime continuity"):
        asyncio.run(runner._check_session("open_session"))
    assert runner._state_uncertain


def test_server_restart_during_solve_cannot_be_accepted_as_result(tmp_path, monkeypatch):
    raw = minimal_spec()
    raw["connection"]["connect_kwargs"] = {"case_file_name": "offline.cas.h5"}
    runner = FluentExperimentRunner(ExperimentSpec.from_dict(raw), tmp_path)
    runner._client = object()
    submitted = []
    async def call(client, name, args, **kwargs):
        if name == "session_status":
            return {**status(), "mcp_server_epoch_id": "restarted" if submitted else "server-epoch"}
        if name == "run_code":
            submitted.append(args)
            return {"status": "ok", "stdout": "A completed solver response cannot hide a continuity break"}
        return {"status": "ok"}
    monkeypatch.setattr(runner, "_call", call)
    with pytest.raises(FluentStateUncertainError, match="epoch changed") as error:
        asyncio.run(runner.evaluate_point({"velocity": .5}, name="trial-0000"))
    assert error.value.diagnosis['request_dispatched'] is True
    assert runner._state_uncertain and len(submitted) == 1
    assert not (tmp_path / "trial_results/trial-0000.json").exists()
