"""Qualify the explicitly reviewed completed grid without replaying any Job."""

import json
from pathlib import Path

from dsh_fluent.verification import verification_is_trusted
from dsh_fluent_worker.job_store import JobSpec

from .fixed_grid import ANGLES, REFINEMENT_POLICY, evidence_complete, is_extension, is_local, is_refinement
from .resources import digest, safe_path, sha


def _plan(workspace, identifier, expected):
    path=safe_path(workspace,workspace/'execution-plan-records'/(identifier+'.json'),exists=True)
    value=json.loads(path.read_text(encoding='utf8'))
    if value['id']!=identifier or value['sha256']!=expected or digest(value['payload'])!=expected:
        raise ValueError('REFINEMENT_SOURCE_PLAN_CHANGED')
    return value


def _science(original,current):
    guard={**original['solver']['thermal_guard'],'data_file':current['solver']['thermal_guard']['data_file']}
    old_solver={**original['solver'],'thermal_guard':guard}
    science_keys = ('parameters','parameter_constraints','reports','objective','constraints')
    runtime_keys = {'target_trials','trial_timeout_seconds','max_wall_time_seconds'}
    if (old_solver!=current['solver']
            or any(original[key]!=current[key] for key in science_keys)
            or {k:v for k,v in original['optimization'].items() if k not in runtime_keys}
               !={k:v for k,v in current['optimization'].items() if k not in runtime_keys}
            or original['execution_contract']['diagnostic_capture']!=current['execution_contract']['diagnostic_capture']):
        raise ValueError('REFINEMENT_SOURCE_SCIENTIFIC_CONTRACT_CHANGED')


def _archive(job):
    if (job['worker_state']!='SUCCEEDED' or not job['gate']['passed'] or job['gate']['status']!='PASS'
            or not evidence_complete(job['result'])):
        raise ValueError('REFINEMENT_SOURCE_JOB_NOT_QUALIFIED')
    directory=Path(job['result_evidence']).parent
    cap=job['result']['diagnostic_capture']
    for item in cap['files'].values():
        if sha(safe_path(directory,item['path'],exists=True))!=item['sha256']:
            raise ValueError('REFINEMENT_SOURCE_FINAL_ARTIFACT_CHANGED')
    report_dir=Path(cap['files']['final.cas.h5']['path']).parent
    reports=list(report_dir.glob('iterations*.out'))
    if len(reports)!=1 or sha(safe_path(directory,reports[0],exists=True))!=cap['history']['source_sha256']:
        raise ValueError('REFINEMENT_SOURCE_MONITOR_CHANGED')


def _row(point,job,plan):
    result=job['result']
    return {**point,'status':'completed','qualification':'PASS',
            'objective_value':result['objective_value'],'tavg_K':result['diagnostic_capture']['history']['records'][-1]['reports']['heater_avg_temperature'],
            'iterations_actual':result['iterations_actual'],'elapsed_seconds':result['elapsed_seconds'],'gate':job['gate'],
            'historical_provenance':{'task_id':plan['task'],'execution_id':plan['id'],'campaign_id':job['campaign_id'],
                                     'job_id':job['job_id'],'result_sha256':job['result_sha256']}}


def _continued_point(broker,current,policy,points):
    controller=broker.controller
    ref=policy['continuation']
    parent=_plan(controller.workspace,ref['execution_id'],ref['compiled_sha256'])
    original=parent['payload']['native_spec']
    old_grid=original['execution_contract']['fixed_grid']
    if (not is_refinement(old_grid) or old_grid.get('continuation')
            or old_grid['reuse_job_results']!=policy['reuse_job_results'] or parent['payload']['fixed_points']!=points):
        raise ValueError('REFINEMENT_CONTINUATION_SCOPE_CHANGED')
    _science(original,current)
    run=broker.status(parent['task'],parent['id'])
    if (run['status']!='FAILED_REQUIRES_REVIEW' or not str(run.get('error')).startswith('available memory ')
            or run.get('remaining_budget_seconds',0)<policy['wall_budget_seconds']):
        raise ValueError('REFINEMENT_CONTINUATION_NOT_ELIGIBLE')
    jobs={j['job_id']:j for j in run['jobs']}
    if set(jobs)!={ref['completed_job_id'],ref['blocked_job_id']}:
        raise ValueError('REFINEMENT_CONTINUATION_JOB_SET_CHANGED')
    completed=jobs[ref['completed_job_id']]
    blocked=jobs[ref['blocked_job_id']]
    first_new=points[len(ANGLES)]
    if (completed['trial_id']!=first_new['name'] or completed.get('result_sha256')!=ref['completed_result_sha256']
            or blocked['trial_id']!=points[len(ANGLES)+1]['name'] or blocked.get('worker_state')!='FAILED'
            or blocked.get('started_at') is not None or blocked.get('result')
            or not str(blocked.get('error')).startswith('available memory ')):
        raise ValueError('REFINEMENT_CONTINUATION_DISPATCH_NOT_PROVEN_SAFE')
    completed_dir=Path(completed['result_evidence']).parent
    for job,directory in ((completed,completed_dir),(blocked,completed_dir.parent/blocked['job_id'])):
        document=json.loads(safe_path(directory,directory/'job.json',exists=True).read_text(encoding='utf8'))
        worker=JobSpec.from_dict(document['job_spec'])
        if (worker.job_id!=job['job_id'] or worker.payload_sha256!=document['payload_sha256']
                or worker.experiment_spec!=original or worker.campaign_id!=job['campaign_id']
                or worker.trial_id!=job['trial_id']):
            raise ValueError('REFINEMENT_CONTINUATION_WORKER_IDENTITY_CHANGED')
        if job is blocked and (document.get('retry_safe') is not True or document.get('started_at') is not None
                               or (directory/'transcript.json').exists() or (directory/'generated_code').exists()):
            raise ValueError('REFINEMENT_CONTINUATION_DISPATCH_NOT_PROVEN_SAFE')
    _archive(completed)
    persisted=Path(run['output'])/'point_results'/f'point-{len(ANGLES):04d}.json'
    semantic=json.loads(safe_path(controller.workspace,persisted,exists=True).read_text(encoding='utf8'))
    if (semantic.get('parameters')!=first_new['parameters'] or semantic.get('fluent_parameters')!=completed['parameters']
            or semantic.get('objective_value')!=completed['objective_value'] or semantic.get('qualification')!='PASS'):
        raise ValueError('REFINEMENT_CONTINUATION_POINT_MAPPING_CHANGED')
    return _row(first_new,completed,parent)


def _original_baseline(broker, policy, target, current):
    original=_plan(broker.controller.workspace,REFINEMENT_POLICY['reuse_execution_id'],
                   REFINEMENT_POLICY['reuse_execution_sha256'])
    _science(original['payload']['native_spec'],current)
    prior=broker.status(original['task'],original['id'])
    reference=next(j for j in prior['jobs'] if j['job_id']==policy['baseline_reference_job_id'])
    if (reference['trial_id']!='baseline' or reference.get('result_sha256')!=policy['baseline_reference_result_sha256']
            or original['payload']['fixed_points'][0]!=target
            or prior['status']!='FINISHED' or (prior.get('closeout') or {}).get('status')!='COMPLETE'):
        raise ValueError('LOCAL_REFERENCE_BASELINE_EVIDENCE_CHANGED')
    _archive(reference)
    return original,prior,reference


def _qualified_local(broker, policy, points, source_plan, current, run):
    summary=run['result']['summary']
    winner=points[2]
    proof=summary['verification']
    if not verification_is_trusted(proof,winner['parameters'],summary['best_value']):
        raise ValueError('LOCAL_REFERENCE_VERIFICATION_UNTRUSTED')
    names={p['name'] for p in source_plan['payload']['fixed_points'] if p['parameters']==winner['parameters']}
    jobs={j['trial_id']:j for j in run['jobs']}
    if len(names)!=1 or not names<=jobs.keys():
        raise ValueError('LOCAL_REFERENCE_WINNER_MAPPING_CHANGED')
    best=jobs[next(iter(names))]
    verify=jobs['independent-best-verification']
    if (best['objective_value']!=proof['reference_objective']
            or verify['objective_value']!=proof['verification_objective']
            or best['parameters']!=verify['parameters']):
        raise ValueError('LOCAL_REFERENCE_WINNER_EVIDENCE_CHANGED')
    original,prior,reference=_original_baseline(broker,policy,points[0],current)
    sources=[(winner,best,source_plan)]
    if is_extension(policy):
        for target in points[:2]:
            if target not in source_plan['payload']['fixed_points']:
                raise ValueError('EXTENSION_BASELINE_MAPPING_CHANGED')
            job=jobs[target['name']]
            if job['parameters']!=reference['parameters']:
                raise ValueError('EXTENSION_BASELINE_NATIVE_VECTOR_CHANGED')
            sources.append((target,job,source_plan))
        target=points[-1]
        old_corner=next(row for row in prior['closeout']['ranking'] if row['angles_deg']==[45,45])
        if target['parameters']!=old_corner['parameters']:
            raise ValueError('EXTENSION_EXISTING_CORNER_MAPPING_CHANGED')
        corner=next(j for j in prior['jobs'] if j['job_id']==old_corner['job_id'])
        if corner['objective_value']!=old_corner['tmax_K'] or corner['objective_value']<=best['objective_value']:
            raise ValueError('EXTENSION_EXISTING_CORNER_RANK_CHANGED')
        sources.append((target,corner,original))
    reused=[job for _,job,_ in sources]+[verify]
    if {j['job_id']:j.get('result_sha256') for j in reused}!=policy['reuse_job_results']:
        raise ValueError('LOCAL_REFERENCE_JOB_HASH_CHANGED')
    for job in reused:_archive(job)
    return ({target['name']:_row(target,job,plan) for target,job,plan in sources},
            {**proof,'historical_provenance':_row(winner,verify,source_plan)['historical_provenance']},
            {'baseline':_row(points[0],reference,original),
             'previous_response_fit':{k:v for k,v in run['closeout']['response_surface'].items() if k!='contours'}})


def qualify(broker, experiment, policy, points):
    controller = broker.controller
    source_id = policy['reuse_execution_id']
    source_plan = _plan(controller.workspace,source_id,policy['reuse_execution_sha256'])
    current = experiment.native_spec.to_dict()
    _science(source_plan['payload']['native_spec'],current)
    run = broker.status(source_plan['task'],source_id)
    closeout = run.get('closeout') or {}
    if (run['status']!='FINISHED' or closeout.get('status')!='COMPLETE'
            or closeout.get('independent_repeatability')!='BEST_VERIFIED'):
        raise ValueError('REFINEMENT_SOURCE_NOT_QUALIFIED')
    if is_local(policy) or is_extension(policy):
        return _qualified_local(broker,policy,points,source_plan,current,run)
    jobs = {j['job_id']:j for j in run['jobs']}
    if {jid:j.get('result_sha256') for jid,j in jobs.items()}!=policy['reuse_job_results']:
        raise ValueError('REFINEMENT_SOURCE_JOB_HASH_CHANGED')
    for job in jobs.values():_archive(job)
    lookup = {tuple(row['angles_deg']):row for row in closeout['ranking']}
    rows = {}
    for i,angles in enumerate(ANGLES):
        source = lookup[angles]
        target = points[i]
        if target['parameters']!=source['parameters']:
            raise ValueError('REFINEMENT_SOURCE_POINT_MAPPING_CHANGED')
        job = jobs[source['job_id']]
        rows[target['name']] = _row(target,job,source_plan)
    if policy.get('continuation'):
        row=_continued_point(broker,current,policy,points)
        rows[row['name']]=row
    summary = run['result']['summary']
    verify = next(j for j in jobs.values() if j['trial_id']=='independent-best-verification')
    proof = summary['verification']
    if (not verification_is_trusted(proof,summary['best_params'],summary['best_value'])
            or verify['objective_value']!=proof['verification_objective']):
        raise ValueError('REFINEMENT_SOURCE_VERIFICATION_UNTRUSTED')
    return rows,{**proof,'historical_provenance':{'task_id':source_plan['task'],'execution_id':source_id,
        'campaign_id':verify['campaign_id'],'job_id':verify['job_id'],'result_sha256':verify['result_sha256']}}
