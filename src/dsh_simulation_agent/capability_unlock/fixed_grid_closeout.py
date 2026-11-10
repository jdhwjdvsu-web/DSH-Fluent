"""Read-only scientific result projection from the reviewed plan and Job receipts."""

import math
import re

from dsh_fluent.verification import verification_is_trusted

from .fixed_grid import BASELINES, REFINEMENT_POLICY, is_extension, is_refinement, uses_local_comparison
from .resources import digest


def _job_evidence(job, spec, spec_sha, campaign):
    result = job.get('result') or {}
    worker = job.get('worker_binding') or {}
    context = result.get('execution_context') or {}
    capture = result.get('diagnostic_capture') or {}
    provenance = capture.get('provenance') or {}
    numerics = result.get('diagnostic_numerical_readback') or {}
    diagnostics = result.get('solver_diagnostics') or {}
    guard = spec['solver']['thermal_guard']
    contract = spec['execution_contract']
    approved_capture = contract['diagnostic_capture']
    identity = (bool(campaign) and worker.get('campaign_id') == job.get('campaign_id') == campaign
                and worker.get('job_id') == job['job_id'] == provenance.get('job_id')
                and worker.get('trial_id') == job['trial_id'] == provenance.get('trial_id')
                and provenance.get('campaign_id') == campaign
                and bool(worker.get('payload_sha256')) and worker['payload_sha256'] == provenance.get('job_payload_sha256')
                and contract.get('diagnostic_task_id') == provenance.get('task_id')
                and worker.get('spec_sha256') == spec_sha and result.get('parameters') == job.get('parameters'))
    paired = (identity and context.get('mode') == 'FRESH_CONTROLLED' and context.get('state') == 'VALID'
              and context.get('case_load_acknowledged') is True and context.get('data_load_acknowledged') is True
              and result.get('baseline_reloaded') is True
              and context.get('case_sha256') == spec['connection']['baseline_sha256'] == provenance.get('input_case_sha256')
              and context.get('data_sha256') == guard['data_sha256'] == provenance.get('input_data_sha256'))
    change = contract['diagnostic_request']['solver_changes']['thermal_guard.pseudo_courant']
    numerical_match = (numerics.get('initial_courant') == change['initial']
                       and numerics.get('pseudo_courant') == change['target']
                       and numerics.get('initialization_operation') == spec['solver']['initialization'])
    start, count = provenance.get('native_start'), result.get('iterations_actual')
    history = capture.get('history') or {}
    temperatures = history.get('records', [])
    residuals = diagnostics.get('residual_rows', [])
    range_valid = (type(start) is int and type(count) is int and count > 0
                   and start == contract['fixed_grid']['input_native_iteration']
                   and count == provenance.get('actual_added')
                   and start+count == result.get('last_iteration_number'))
    expected = set(range(start+1,start+count+1)) if range_valid else set()
    temperature_complete = (range_valid and history.get('complete') is True and len(temperatures) == count
        and all(row.get('added_iteration') == i and row.get('native_iteration') == start+i
                for i,row in enumerate(temperatures,1)))
    residual_complete = range_valid and expected <= {row.get('iteration') for row in residuals}
    files = capture.get('files') or {}
    saved = (provenance.get('save_phase') == 'AFTER_CONFIRMED_SOLVE'
             and all((files.get(name) or {}).get('path') and re.fullmatch('[a-f0-9]{64}', str(files[name].get('sha256')))
                     for name in ('final.cas.h5','final.dat.h5')))
    profile = provenance.get('native_profile_sha256')
    expected_profile = approved_capture.get('native_profile_sha256')
    if approved_capture.get('native_profile') or approved_capture.get('native_fields') or expected_profile:
        profile_status = ('RECORDED_MATCH' if profile and profile == expected_profile
                          else 'MISSING_OR_MISMATCHED')
    else:
        profile_status = 'NOT_APPLICABLE_REPORT_FILES_ONLY' if profile is None else 'UNEXPECTED_PROFILE'
    return {
        'job_id':job['job_id'], 'trial_id':job['trial_id'], 'result_sha256':job.get('result_sha256'), 'paired_load_attested':bool(paired),
        'compiled_contract_match':bool(identity), 'numerical_readback_match':numerical_match,
        'direct_solver_identity':result.get('session_identity_status','UNAVAILABLE'),
        'actual_added':count, 'native_start':start, 'native_end':result.get('last_iteration_number'),
        'temperature_history_complete':temperature_complete, 'residual_history_complete':residual_complete,
        'gate':(job.get('gate') or {}).get('status','NOT_RECORDED'), 'final_hashes_recorded':saved,
        'native_profile_status':profile_status, 'native_profile_sha256':profile,
        'residual_normalization':diagnostics.get('residual_normalization','UNKNOWN'),
        'residual_cross_trial_diagnostic':diagnostics.get('cross_trial_comparability','NOT_PROVEN'),
        'particle_mass_accounting':diagnostics.get('particle_mass_accounting','NOT_PROVEN'),
        'dpm_events_recorded':len(diagnostics.get('dpm_events',[])),
        'complete':bool(paired and numerical_match and temperature_complete and residual_complete and saved
                        and job.get('worker_state') == 'SUCCEEDED' and capture.get('status') == 'COMPLETE'
                        and profile_status in {'RECORDED_MATCH','NOT_APPLICABLE_REPORT_FILES_ONLY'}),
    }


def project(run, record, campaign):
    payload = record.get('payload') or {}
    spec = payload.get('native_spec') or {}
    if (record.get('id') != run['plan'] or record.get('task') != run['task']
            or record.get('session') != run['session'] or not payload or digest(payload) != record.get('sha256')
            or not (spec.get('execution_contract') or {}).get('fixed_grid')):
        return {'status':'EVIDENCE_INCOMPLETE','execution_id':run['plan'],'campaign_id':campaign,'ranking':[]}
    spec_sha = digest(spec)
    recovery=run.get('recovery') or {}
    resumed_sha=recovery.get('runtime_native_spec_sha256')
    jobs = [_job_evidence(job,spec,resumed_sha if resumed_sha and job['job_id']!=recovery['baseline_job_id'] else spec_sha,
                         campaign) for job in run['jobs']]
    by_name = {job['trial_id']:job for job in jobs}
    summary = run['result']['summary']
    points = summary.get('points',[])
    approved = payload['fixed_points']
    bindings = record['plan_object']['bindings']
    inlet_keys = [next(key for key,binding in bindings.items() if binding.get('object_name')==name)
                  for name in ('ambient_inlet_plus','ambient_inlet_minus')]
    gate_results = {job['trial_id']:job for job in run['jobs']}
    grid = spec['execution_contract']['fixed_grid']
    refined = is_refinement(grid)
    local = uses_local_comparison(grid)
    def archived(provenance):
        continuation=grid.get('continuation') or {}
        if (refined and provenance and continuation and provenance.get('execution_id')==continuation['execution_id']
                and provenance.get('job_id')==continuation['completed_job_id']):
            return provenance.get('result_sha256')==continuation['completed_result_sha256']
        source_ids={grid.get('reuse_execution_id')}
        if is_extension(grid):source_ids.add(REFINEMENT_POLICY['reuse_execution_id'])
        return bool((refined or local) and provenance and provenance.get('execution_id') in source_ids
                    and provenance.get('job_id') in grid['reuse_job_results']
                    and provenance.get('result_sha256')==grid['reuse_job_results'][provenance['job_id']])
    ranked = []
    reused = set()
    for point in points:
        name = point['name']
        job = by_name.get(name)
        value = point.get('objective_value')
        provenance=point.get('historical_provenance')
        same_point=any(p['name']==name and p['parameters']==point['parameters'] for p in approved)
        historical=same_point and archived(provenance) and point.get('gate',{}).get('passed') is True
        if historical:reused.add(name)
        current=job and job['complete'] and job['gate']=='PASS' and value==gate_results[name].get('objective_value')
        if (point.get('qualification')=='PASS' and (current or historical)
                and same_point and type(value) in (int,float) and math.isfinite(value) and value>0):
            ranked.append({'name':name,'parameters':point['parameters'],
                           'angles_deg':[point['parameters'][k] for k in inlet_keys],
                           'tmax_K':value,'job_id':provenance['job_id'] if historical else job['job_id'],
                           **({'source':'REUSED_MEASURED' if historical else 'NEW_MEASURED'} if refined or local else {})})
    baseline = next((p['tmax_K'] for p in ranked if p['name']=='baseline'),None)
    ranking = []
    if baseline is not None:
        for rank,point in enumerate(sorted(ranked,key=lambda p:p['tmax_K']),1):
            change = point['tmax_K']-baseline
            ranking.append({**point,'rank':rank,'delta_tmax_K':change,'reduction_pct_of_baseline_K':-100*change/baseline})
    proof = summary.get('verification') or {}
    recompute = by_name.get('independent-best-verification') or {}
    winner = next((p for p in ranking if p['parameters'] == summary.get('best_params')
                   and p['tmax_K'] == summary.get('best_value')),None)
    archived_recheck=archived(proof.get('historical_provenance'))
    repeated = bool(winner and (archived_recheck or recompute.get('complete') and recompute.get('gate') == 'PASS')
                    and verification_is_trusted(proof,winner['parameters'],winner['tmax_K']))
    grid_complete = all(p['name'] in reused or (by_name.get(p['name']) or {}).get('complete') for p in approved)
    recompute_complete = archived_recheck and repeated or (recompute.get('complete') if recompute else proof.get('status')=='NOT_RUN')
    complete = grid_complete and recompute_complete
    result = {
        'status':'COMPLETE' if complete else 'EVIDENCE_INCOMPLETE',
        'execution_id':run['plan'], 'campaign_id':campaign, 'compiled_plan_sha256':record['sha256'],
        'worker_spec_sha256':spec_sha, 'jobs':jobs, 'ranking':ranking, 'baseline_tmax_K':baseline,
        'comparison_scope':'QUALIFIED_POINTS_IN_THIS_FIXED_GRID',
        'temperature_comparability':'MATCHED_APPROVED_JOB_CONTRACTS' if len(ranking) == len(approved) else 'INCOMPLETE',
        'association_status':'CONTROLLED_PAIRED_LOAD_ATTESTED' if jobs and all(j['paired_load_attested'] for j in jobs) else 'NOT_VERIFIED',
        'independent_repeatability':'BEST_VERIFIED' if repeated else 'NOT_VERIFIED',
        'improvement_verified':proof.get('improvement_verified'), 'improvement_status':proof.get('improvement_status','NOT_ASSESSED'),
        'particle_diagnostic_scope':'OUTSIDE_APPROVED_THERMAL_EVIDENCE; NATIVE_DPM_STATE_NOT_VERIFIED',
    }
    if refined:
        from .response_surface import fit
        result.update(design='REFINED_GRID',point_count=len(approved),reused_points=len(reused),response_surface=fit(ranking))
    if local:
        from .response_surface import fit
        improvement=summary.get('improvement') or {}
        samples=[p for p in ranking if p['name'] not in BASELINES]
        result.update(design='LOCAL_GRID',point_count=len(approved)-2,reused_points=len(reused),
                      response_samples=samples,response_surface=fit(samples,local=True),
                      improvement=improvement,improvement_status=improvement.get('status','NOT_ASSESSED'),
                      improvement_verified=improvement.get('verified',False))
    return result
