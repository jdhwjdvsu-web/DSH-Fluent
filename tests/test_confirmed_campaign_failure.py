import pytest
from dsh_simulation_agent.capability_unlock.operations import Operations


def test_reconciled_campaign_reuses_the_exact_existing_budget(tmp_path):
    import pytest
    ops=Operations(tmp_path)
    args=('task','key','campaign:original',{'plan':'original-sha'})
    def uncertain():
        raise RuntimeError('original stopped')
    with pytest.raises(RuntimeError):
        ops.execute(*args,uncertain,iterations=37500,iteration_limit=37500)
    with pytest.raises(ValueError,match='OPERATION_UNCERTAIN_NO_REPLAY'):
        ops.execute(*args,lambda:None,iterations=37500,iteration_limit=37500)
    with pytest.raises(ValueError,match='IDEMPOTENCY_CONFLICT'):
        ops.execute(*args[:3],{'plan':'changed'},lambda:None,iterations=37500,
                    iteration_limit=37500,resume_campaign=True)
    assert ops.execute(*args,lambda:{'resumed':True},iterations=37500,
                       iteration_limit=37500,resume_campaign=True)=={'resumed':True}
    with pytest.raises(ValueError,match='EXISTING_UNCERTAIN_CAMPAIGN_RESERVATION_REQUIRED'):
        ops.execute(*args,lambda:None,iterations=37500,iteration_limit=37500,resume_campaign=True)
    with ops.db() as db:
        assert [tuple(row) for row in db.execute('select iterations,state from operations')]==[(37500,'COMPLETED')]
from dsh_fluent.runner import FluentExperimentError


@pytest.mark.parametrize('confirmed',[True,False])
def test_only_confirmed_termination_releases_campaign_block_without_replay(tmp_path,confirmed):
    operations=Operations(tmp_path)
    def fail():
        error=FluentExperimentError('OFFLINE timed out Job')
        error.termination_confirmed=confirmed
        raise error
    with pytest.raises(FluentExperimentError):
        operations.execute('task','campaign-key','campaign:plan',{'plan':'OFFLINE'},fail,iterations=800)
    with operations.db() as db:
        row=db.execute('select state,iterations from operations').fetchone()
        assert row['state']==('FAILED_CONFIRMED' if confirmed else 'UNCERTAIN') and row['iterations']==800
    with pytest.raises(ValueError,match='NO_REPLAY'):
        operations.execute('task','campaign-key','campaign:plan',{'plan':'OFFLINE'},fail,iterations=800)
    if confirmed:
        assert operations.execute('task','new-read','research',{},lambda:{'read_only':True})=={'read_only':True}
    else:
        with pytest.raises(ValueError,match='PREVIOUS_OPERATION_UNCERTAIN_STOP'):
            operations.execute('task','new-read','research',{},lambda:{'read_only':True})


@pytest.mark.parametrize('matching',[True,False])
def test_status_preserves_failed_result_and_validates_termination_receipt(tmp_path,matching):
    import json
    from types import SimpleNamespace as NS
    from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker
    from dsh_fluent_worker.job_store import JobStore,JobSpec,JobState
    from tests.fluent.test_job_service import job_spec
    jobs=tmp_path/'worker';store=JobStore(jobs);spec=JobSpec.from_dict(job_spec())
    store.create_or_get(spec);store.transition(spec.job_id,JobState.ORPHANED,error='original timeout',retry_safe=False)
    proof={'confirmed':True,'job_id':spec.job_id,'payload_sha256':spec.payload_sha256 if matching else 'wrong'}
    (store.job_dir(spec.job_id)/'termination-check.json').write_text(json.dumps(proof))
    (tmp_path/'runtime-assets.json').write_text(json.dumps({'primary_jobs_root':str(jobs)}))
    output=tmp_path/'out';ledger=output/'trial_ledger/campaign';ledger.mkdir(parents=True)
    (ledger/'baseline.json').write_text(json.dumps({'job_id':spec.job_id,'state':'ORPHANED','result':None}))
    broker=ExecutionBroker(NS(root=tmp_path/'source',workspace=tmp_path))
    broker.runs['plan']={'task':'task','status':'FAILED_REQUIRES_REVIEW','output':str(output)}
    result=broker.status('task','plan');job=result['jobs'][0]
    assert result['status']=='FAILED_REQUIRES_REVIEW' and job['worker_state']=='ORPHANED'
    assert job['termination_confirmed'] is matching and job['objective_value'] is None
