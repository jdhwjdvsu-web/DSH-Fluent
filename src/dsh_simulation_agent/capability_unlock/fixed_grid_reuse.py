"""Qualify the explicitly reviewed completed grid without replaying any Job."""

import json
from pathlib import Path

from dsh_fluent.verification import verification_is_trusted

from .fixed_grid import ANGLES
from .resources import digest, safe_path, sha


def qualify(broker, experiment, policy, points):
    controller = broker.controller
    source_id = policy['reuse_execution_id']
    path = safe_path(controller.workspace,controller.workspace/'execution-plan-records'/(source_id+'.json'),exists=True)
    source_plan = json.loads(path.read_text(encoding='utf8'))
    old_payload = source_plan['payload']
    if source_plan['id']!=source_id or source_plan['sha256']!=policy['reuse_execution_sha256'] or digest(old_payload)!=source_plan['sha256']:
        raise ValueError('REFINEMENT_SOURCE_PLAN_CHANGED')
    original = old_payload['native_spec']
    current = experiment.native_spec.to_dict()
    old_solver = original['solver']
    old_solver['thermal_guard']['data_file'] = current['solver']['thermal_guard']['data_file']
    science_keys = ('parameters','parameter_constraints','reports','objective','constraints')
    runtime_keys = {'target_trials','trial_timeout_seconds','max_wall_time_seconds'}
    if (old_solver!=current['solver']
            or any(original[key]!=current[key] for key in science_keys)
            or {k:v for k,v in original['optimization'].items() if k not in runtime_keys}
               !={k:v for k,v in current['optimization'].items() if k not in runtime_keys}
            or original['execution_contract']['diagnostic_capture']!=current['execution_contract']['diagnostic_capture']):
        raise ValueError('REFINEMENT_SOURCE_SCIENTIFIC_CONTRACT_CHANGED')
    run = broker.status(source_plan['task'],source_id)
    closeout = run.get('closeout') or {}
    if (run['status']!='FINISHED' or closeout.get('status')!='COMPLETE'
            or closeout.get('independent_repeatability')!='BEST_VERIFIED'):
        raise ValueError('REFINEMENT_SOURCE_NOT_QUALIFIED')
    jobs = {j['job_id']:j for j in run['jobs']}
    if {jid:j.get('result_sha256') for jid,j in jobs.items()}!=policy['reuse_job_results']:
        raise ValueError('REFINEMENT_SOURCE_JOB_HASH_CHANGED')
    for job in jobs.values():
        result = job['result']
        if (job['worker_state']!='SUCCEEDED' or not job['gate']['passed']
                or job['gate']['status']!='PASS' or not result['baseline_reloaded']):
            raise ValueError('REFINEMENT_SOURCE_JOB_NOT_QUALIFIED')
        directory = Path(job['result_evidence']).parent
        cap = result['diagnostic_capture']
        for item in cap['files'].values():
            if sha(safe_path(directory,item['path'],exists=True))!=item['sha256']:
                raise ValueError('REFINEMENT_SOURCE_FINAL_ARTIFACT_CHANGED')
        report_dir=Path(cap['files']['final.cas.h5']['path']).parent
        reports=list(report_dir.glob('iterations*.out'))
        if len(reports)!=1 or sha(safe_path(directory,reports[0],exists=True))!=cap['history']['source_sha256']:
            raise ValueError('REFINEMENT_SOURCE_MONITOR_CHANGED')
    lookup = {tuple(row['angles_deg']):row for row in closeout['ranking']}
    rows = {}
    for i,angles in enumerate(ANGLES):
        source = lookup[angles]
        target = points[i]
        if target['parameters']!=source['parameters']:
            raise ValueError('REFINEMENT_SOURCE_POINT_MAPPING_CHANGED')
        job = jobs[source['job_id']]
        result = job['result']
        rows[target['name']] = {**target,'status':'completed','qualification':'PASS',
            'objective_value':result['objective_value'],'tavg_K':result['diagnostic_capture']['history']['records'][-1]['reports']['heater_avg_temperature'],
            'iterations_actual':result['iterations_actual'],'elapsed_seconds':result['elapsed_seconds'],'gate':job['gate'],
            'historical_provenance':{'task_id':source_plan['task'],'execution_id':source_id,'campaign_id':job['campaign_id'],
                                     'job_id':job['job_id'],'result_sha256':job['result_sha256']}}
    summary = run['result']['summary']
    verify = next(j for j in jobs.values() if j['trial_id']=='independent-best-verification')
    proof = summary['verification']
    if (not verification_is_trusted(proof,summary['best_params'],summary['best_value'])
            or verify['objective_value']!=proof['verification_objective']):
        raise ValueError('REFINEMENT_SOURCE_VERIFICATION_UNTRUSTED')
    return rows,{**proof,'historical_provenance':{'task_id':source_plan['task'],'execution_id':source_id,
        'campaign_id':verify['campaign_id'],'job_id':verify['job_id'],'result_sha256':verify['result_sha256']}}
