"""Reconcile a completed baseline after the known execution-handle race."""
import asyncio
from dataclasses import replace
import json
import time
from pathlib import Path

from dsh_fluent.campaign import baseline_fingerprint, campaign_fingerprint, campaign_payload
from dsh_fluent.history import TrialLedger, TrialState, atomic_json
from dsh_fluent.job_client import FluentJobClient
from dsh_fluent.validity import evaluate_result_gate
from dsh_fluent_worker.job_store import JobSpec

from .fixed_grid import require_identity
from .fixed_grid_reuse import _archive
from .model_execution import collect_snapshot, verify_mapping
from .resources import digest, safe_path, sha


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def qualify(broker, run, plan, experiment):
    """Require a single proved-successful original Job and no further submission."""
    c = broker.controller
    output = safe_path(c.workspace,run['output'])
    manifest = read(safe_path(output,output/'campaign.json',exists=True))
    campaign = manifest['campaign_id']
    if (manifest['campaign_fingerprint']!=campaign_fingerprint(experiment.semantic_spec)
            or manifest['payload']!=campaign_payload(experiment.semantic_spec)
            or (output/'development-result.json').exists()):
        raise ValueError('RESUME_CAMPAIGN_MANIFEST_MISMATCH')
    ledger = TrialLedger(output/'native_execution',campaign,'baseline')
    submission_path = ledger.path.with_suffix('.attempt-0.submission.json')
    if set(output.rglob('trial_ledger/*/*.json'))!={ledger.path,submission_path}:
        raise ValueError('RESUME_BASELINE_ONLY_LEDGER_REQUIRED')
    document = ledger.load()
    submission = read(submission_path)
    job = JobSpec.from_dict(submission)
    baseline = plan['payload']['fixed_points'][0]
    native_initial = experiment.native_spec.design_points[0].values
    if (baseline['name']!='baseline' or baseline['parameters']!=experiment.semantic_spec.design_points[0].values
            or document['state']!=TrialState.RESULT_READY or document.get('gate') is not None
            or document['job_id']!=job.job_id or document['campaign_id']!=campaign
            or document['trial_id']!='baseline' or document['attempt']!=0 or job.attempt_id!=0
            or job.trial_id!='baseline' or job.session_id!=campaign or job.campaign_id!=campaign
            or job.parameters!=document['parameters'] or job.parameters!=native_initial
            or job.experiment_spec!=plan['payload']['native_spec']
            or job.baseline_fingerprint!=baseline_fingerprint(experiment.native_spec)):
        raise ValueError('RESUME_BASELINE_SUBMISSION_MISMATCH')
    root = c.root.parent/'runtime-assets.json'
    jobs = Path(read(root)['primary_jobs_root'])/'jobs'
    peers = [row for path in jobs.glob('*/job.json') if
             (row:=read(safe_path(jobs,path,exists=True)))['job_spec']['campaign_id']==campaign]
    if (len(peers)!=1 or peers[0]['job_id']!=job.job_id or peers[0]['state']!='SUCCEEDED'
            or peers[0]['job_spec']!=submission or peers[0]['payload_sha256']!=job.payload_sha256
            or not peers[0].get('finished_at')):
        raise ValueError('RESUME_WORKER_BASELINE_NOT_EXCLUSIVE_AND_FINISHED')
    path = safe_path(jobs,jobs/job.job_id/'result.json',exists=True)
    result = read(path)
    capture = result.get('diagnostic_capture') or {}
    provenance = capture.get('provenance') or {}
    if (result!=document['result'] or result.get('parameters')!=job.parameters
            or provenance.get('job_id')!=job.job_id or provenance.get('job_payload_sha256')!=job.payload_sha256
            or provenance.get('campaign_id')!=campaign or provenance.get('trial_id')!='baseline'
            or provenance.get('task_id')!=run['task'] or provenance.get('save_phase')!='AFTER_CONFIRMED_SOLVE'):
        raise ValueError('RESUME_BASELINE_RESULT_IDENTITY_MISMATCH')
    records = capture.get('history',{}).get('records',[])
    start = provenance.get('native_start')
    count = result.get('iterations_actual')
    if (type(count) is not int or count<=0 or start!=2500 or provenance.get('actual_added')!=count
            or result.get('last_iteration_number')!=start+count or len(records)!=count
            or any(r['native_iteration']!=start+i or r['added_iteration']!=i for i,r in enumerate(records,1))
            or not capture['history']['complete']):
        raise ValueError('RESUME_BASELINE_ACTUAL_SAMPLES_INCOMPLETE')
    gate = evaluate_result_gate(experiment.native_spec,result).to_dict()
    _archive({'worker_state':'SUCCEEDED','gate':gate,'result':result,'result_evidence':str(path)})
    if set(capture['files'])!={'final.cas.h5','final.dat.h5'}:
        raise ValueError('RESUME_BASELINE_FINAL_FILES_MISSING')

    async def check_worker():
        client=FluentJobClient(experiment.native_spec)
        await client.open_session()
        try:
            health=await client.health()
            response=await client.job_result(job.job_id)
            if (not health['healthy'] or health['active_job_id'] or health['queued_jobs']
                    or health['blocked_by_unconfirmed_jobs'] or response['job_id']!=job.job_id
                    or response['state']!='SUCCEEDED' or response['result']!=result):
                raise ValueError('RESUME_WORKER_LIVE_PROOF_FAILED')
        finally:
            await client.close_session()

    asyncio.run(check_worker())
    baseline_row={**result,**baseline,'gate':gate,'qualification':'PASS','fluent_parameters':job.parameters,
                  'tavg_K':records[-1]['reports']['heater_avg_temperature']}
    return ledger,baseline_row,{'campaign_id':campaign,'baseline_job_id':job.job_id,
        'baseline_result_sha256':sha(path),'baseline_gate':gate,'prior_error':run['error']}


def rebind(broker, run, plan, experiment, evidence):
    """Refresh only the native transport in memory under the original plan."""
    c=broker.controller
    task,session=run['task'],run['session']
    if time.time()>=run['deadline_utc']:
        raise ValueError('EXECUTION_TIME_BUDGET_EXHAUSTED')
    resources=c.resources(task)
    require_identity(sha(resources['case']),sha(resources['data']))
    native=c.native_for(task,session)
    try:
        c.connect_native(task,session,resources,seconds=600)
        scanned=collect_snapshot(native,resources=resources,code_identity=c.code_identity())
        original=read(next(Path(p) for p in plan['files'] if Path(p).name=='snapshot.json'))['profile']
        proof=verify_mapping(c,task,session,scanned['snapshot_id'],plan['plan_object'])
        if (proof['resolved']!=plan['payload']['resolved_task']
                or scanned['profile']['signature_sha256']!=original['signature_sha256']):
            raise ValueError('RESUME_CURRENT_NATIVE_MAPPING_CHANGED')
        endpoint=native.require(task,session).endpoint
        current=replace(experiment,semantic_spec=replace(experiment.semantic_spec,
            connection=replace(experiment.semantic_spec.connection,endpoint=endpoint)),
            native_spec=replace(experiment.native_spec,
            connection=replace(experiment.native_spec.connection,endpoint=endpoint)))
        if campaign_fingerprint(current.semantic_spec)!=campaign_fingerprint(experiment.semantic_spec):
            raise ValueError('RESUME_RUNTIME_CHANGED_CAMPAIGN_FINGERPRINT')
        evidence.update(snapshot_sha256=scanned['snapshot_id'],
                        runtime_native_spec_sha256=digest(current.native_spec.to_dict()))
        return current
    except BaseException:
        native.close()
        raise


def record_baseline(output, ledger, row, evidence):
    ledger.transition(TrialState.GATED,gate=row['gate'],gate_recovery='ORIGINAL_GATE_RECONCILED_FROM_WORKER_RESULT')
    atomic_json(Path(output)/'point_results/point-0000.json',row)
    atomic_json(Path(output)/'resume-baseline.json',evidence)
