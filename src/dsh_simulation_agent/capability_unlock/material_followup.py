"""Linked material execution versions, retaining the original campaign and approvals."""

from copy import deepcopy
from dataclasses import replace
from pathlib import Path
import json
import re
import time
from uuid import NAMESPACE_URL, uuid5

from dsh_fluent.execution_validation import digest, execution_payload
from dsh_fluent.iteration_extension import IterationExtensionPolicy
from dsh_fluent.mapping_schema import ResolvedTaskObject
from dsh_fluent.material_study import SELECTOR
from dsh_fluent.spec import ExperimentSpec

from ..store import now
from .material_study_compile import _delegated
from .resources import safe_path, sha

def request(plan_object):
    value = plan_object.get("material_followup")
    required={"kind","groups","seconds","pseudo_courant","maximum_iterations"}
    if (not isinstance(value,dict) or not required.issubset(value) or set(value)-required-{"resource_retry_of"}
            or "resource_retry_of" in value and (not isinstance(value["resource_retry_of"],str)
                or not re.fullmatch(r'execution-[a-f0-9]{32}',value["resource_retry_of"]))):
        raise ValueError("INVALID_BOUNDED_MATERIAL_FOLLOWUP")
    kind,groups=value["kind"],value["groups"]
    if (kind not in ("independent_reload","correct_e") or not isinstance(groups,list)
            or not groups or any(group not in tuple("ABCDE") for group in groups)
            or groups!=sorted(set(groups)) or type(value["seconds"]) is not int
            or value["seconds"] != 1800 * len(groups)
            or type(value["pseudo_courant"]) not in (int,float)
            or type(value["maximum_iterations"]) is not int):
        raise ValueError("INVALID_BOUNDED_MATERIAL_FOLLOWUP")
    if kind=="independent_reload":
        if value["pseudo_courant"]!=1 or value["maximum_iterations"]!=2500 or len(groups)>2:
            raise ValueError("REPEAT_NUMERICS_MUST_MATCH_ORIGINAL")
    elif groups!=["E"] or not .1<=value["pseudo_courant"]<1 or value["maximum_iterations"]!=1000:
        raise ValueError("CORRECTION_NUMERICS_OUTSIDE_BOUNDS")
    return value


def _read(controller, plan_id):
    path=safe_path(controller.workspace,controller.workspace/'execution-plan-records'/(plan_id+'.json'),exists=True)
    return path,json.loads(path.read_text(encoding='utf-8'))


def parent(controller, task):
    broker=controller.execution
    runs=[run for run in broker.runs.values() if run['task']==task and not run.get('execution_version_id')]
    if len(runs)!=1 or runs[0]['status']!='FINISHED':
        raise ValueError('MATERIAL_FOLLOWUP_NEEDS_FINISHED_ORIGINAL')
    run=broker.status(task,runs[0]['plan'])
    path,plan=_read(controller,run['plan'])
    binding=plan['payload']['native_spec']['execution_contract'].get('material_study')
    state=controller.app.state.reviews.current(task)
    if (not binding or binding['task_id']!=task or binding['session_id']!=run['session']
            or binding['mapping_review_id']!=state['stages']['mapping']['review']['id']
            or digest(plan['payload'])!=plan['sha256']):
        raise ValueError('MATERIAL_FOLLOWUP_PARENT_CHANGED')
    with controller.app.state.store.db() as db:
        review=db.execute("""SELECT r.decision,a.payload,d.payload FROM ui_reviews r
            JOIN ui_review_authorities a ON a.review_id=r.id
            JOIN ui_drafts d ON d.task_id=r.task_id AND d.stage=r.stage AND d.sha=r.draft_sha
            WHERE r.id=? AND r.task_id=? AND r.stage='execution' ORDER BY d.version DESC LIMIT 1""",
            (run['review_id'],task)).fetchone()
    if (not review or review[0]!='accept'
            or json.loads(review[1]).get('study_sha256')!=binding['scope_sha256']
            or json.loads(review[2])['content'].get('compiled_contract',{}).get('material_study')!=binding):
        raise ValueError('MATERIAL_FOLLOWUP_PARENT_REVIEW_CHANGED')
    return run,plan,path,binding


def checkpoint(run,binding):
    from .material_postprocessing import _source

    original=next(job for job in run['jobs'] if job['trial_id']=='E')
    data=_source(original,binding)
    iteration=original['result']['last_iteration_number']
    if type(iteration) is not int or iteration<=0:
        raise ValueError('MATERIAL_FOLLOWUP_SOURCE_ITERATION_REQUIRED')
    return {key:data[key] for key in ('case','data','case_sha256','data_sha256')} | {
        'iteration':iteration, 'job_id':original['job_id'],
    }


def admission(controller, task, followup):
    run,plan,path,binding = parent(controller,task)
    if (run['plan']!=followup['parent_plan_id'] or run['review_id']!=followup['parent_review_id']
            or sha(path)!=followup['parent_plan_file_sha256']):
        raise ValueError('MATERIAL_FOLLOWUP_PARENT_CHANGED')
    eligible={job['trial_id']:job for job in run['jobs']}
    for group,fingerprint in followup['source_results'].items():
        job=eligible[group]
        if (job.get('result_sha256')!=fingerprint or job.get('worker_state')!='SUCCEEDED'
                or bool(job['gate']['passed']) != (followup['kind']=='independent_reload')):
            raise ValueError('MATERIAL_FOLLOWUP_SOURCE_RESULT_CHANGED')
    if 'checkpoint' in followup and checkpoint(run,binding)!=followup['checkpoint']:
        raise ValueError('MATERIAL_FOLLOWUP_CHECKPOINT_CHANGED')
    if followup.get('resource_retry_of') and resource_rejection(controller,task,followup['resource_retry_of'])!=followup['resource_rejection']:
        raise ValueError('MATERIAL_FOLLOWUP_RESOURCE_REJECTION_CHANGED')
    return plan,binding


def resource_rejection(controller, task, previous):
    """Check the Worker refused admission before it acquired or changed Fluent."""
    run = controller.execution.status(task, previous)
    if run['status']!='FAILED_REQUIRES_REVIEW' or len(run['jobs'])!=1:
        raise ValueError('MATERIAL_RESOURCE_REPLACEMENT_NEEDS_PRESTART_REJECTION')
    job=run['jobs'][0]
    assets=json.loads((controller.root.parent/'runtime-assets.json').read_text(encoding='utf-8'))
    root=Path(assets['primary_jobs_root'])
    directory=safe_path(root,root/'jobs'/job['job_id'])
    document_path=safe_path(directory,directory/'job.json',exists=True)
    document=json.loads(document_path.read_text(encoding='utf-8'))
    events_path=safe_path(directory,directory/'events.jsonl',exists=True)
    events=[json.loads(line) for line in events_path.read_text(encoding='utf-8').splitlines()]
    if (document.get('job_id')!=job['job_id'] or document.get('state')!='FAILED'
            or document.get('started_at') is not None or document.get('retry_safe') is not True
            or not re.fullmatch(r'available memory [0-9.]+ GiB is below [0-9.]+ GiB',document.get('error',''))
            or (directory/'result.json').exists() or (directory/'solver_stdout').exists()
            or [event['state'] for event in events]!=['CREATED','FAILED']
            or any(event['job_id']!=job['job_id'] for event in events)):
        raise ValueError('MATERIAL_RESOURCE_REPLACEMENT_NEEDS_PRESTART_REJECTION')
    return {'job_id':job['job_id'],'job_sha256':sha(document_path),'events_sha256':sha(events_path),
            'deadline_utc':run['deadline_utc'],'reason':document['error']}


def create(versions,task,request_id,base_sha,plan_object):
    c=versions.c; broker=versions.broker; reviews=c.app.state.reviews
    versions.db_ready()
    cfg=request(plan_object)
    if set(plan_object)!={"material_followup"}:
        raise ValueError("UNEXPECTED_MATERIAL_FOLLOWUP_INPUT")
    version='execution-version-'+uuid5(NAMESPACE_URL,task+':'+request_id).hex
    key=digest([base_sha,plan_object])
    with reviews.store.db() as db:
        old=db.execute("SELECT request_sha FROM ui_execution_versions WHERE version_id=?",(version,)).fetchone()
    if old:
        if old[0]!=key:raise ValueError("IDEMPOTENCY_CONFLICT")
        return versions.projection(task),False
    versions.ensure_available(task)
    state=reviews.current(task)
    latest=state["stages"]["execution"]
    if latest["status"]!="REVIEWED" or latest["draft"]["sha"]!=base_sha:
        raise ValueError("EXECUTION_VERSION_BASE_CHANGED")
    run,original,original_path,binding=parent(c,task)
    groups=cfg["groups"]
    sources={job["trial_id"]:job["result_sha256"] for job in run["jobs"] if job["trial_id"] in groups}
    choice={**cfg,"groups":list(groups),"parent_plan_id":run["plan"],"parent_review_id":run["review_id"],
            "parent_plan_file_sha256":sha(original_path),"source_results":sources}
    if set(sources)!=set(groups):
        raise ValueError("MATERIAL_FOLLOWUP_SOURCE_RESULT_REQUIRED")
    overlaps=[]
    for previous in broker.runs.values():
        if previous["task"]==task and previous.get("execution_version_id"):
            _, record=_read(c,previous["plan"])
            prior=record["payload"]["native_spec"]["execution_contract"].get("material_followup") or {}
            if prior.get("kind")==cfg["kind"] and set(prior["groups"]).intersection(groups):
                overlaps.append((previous,prior))
    if cfg.get("resource_retry_of"):
        previous_id=cfg["resource_retry_of"]
        initial=next(((run,prior) for run,prior in overlaps if run["plan"]==previous_id),None)
        abandoned_replacement=[run for run,prior in overlaps if run["plan"]!=previous_id
                                and prior.get("resource_retry_of")==previous_id
                                and run["status"]=="FAILED_REQUIRES_REVIEW"
                                and run.get("error")=="PREVIOUS_OPERATION_UNCERTAIN_STOP"
                                and not Path(run["output"]).exists()
                                and not broker.status(task,run["plan"])["jobs"]]
        if (not initial or initial[1].get("resource_retry_of")
                or len(overlaps)!=len(abandoned_replacement)+1 or len(abandoned_replacement)>1
                or any(initial[1].get(k)!=v for k,v in cfg.items() if k!="resource_retry_of")):
            raise ValueError("MATERIAL_RESOURCE_REPLACEMENT_SCOPE_CHANGED")
        choice["resource_rejection"]=resource_rejection(c,task,previous_id)
        if choice["resource_rejection"]["deadline_utc"]-time.time()<300:
            raise ValueError("MATERIAL_RESOURCE_REPLACEMENT_BUDGET_EXPIRED")
    elif overlaps:
        raise ValueError("MATERIAL_FOLLOWUP_ALREADY_DISPATCHED")
    if cfg["kind"]=="correct_e":
        choice.update(checkpoint=checkpoint(run,binding), consecutive_passes=2)
    else:
        choice.update(primary_step=1000, repeat_tolerance_K=0.1)
    choice["start_iterations"]={
        job["trial_id"]: (choice["checkpoint"]["iteration"] if cfg["kind"]=="correct_e"
            else job["result"]["last_iteration_number"]-job["result"]["iterations_actual"])
        for job in run["jobs"] if job["trial_id"] in groups}
    admission(c,task,choice)

    raw=deepcopy(original["payload"]["native_spec"])
    raw["design_points"]=[{"name":g,"values":{SELECTOR:"ABCDE".index(g)}} for g in groups]
    raw["optimization"].update(target_trials=len(groups),max_wall_time_seconds=cfg["seconds"],
                               trial_timeout_seconds=1800)
    contract=raw["execution_contract"]
    rebind={**binding,"code_sha256":c.code_identity()}
    rebind.pop("binding_sha256")
    contract.update(material_study={**rebind,"binding_sha256":digest(rebind)},material_followup=choice,
                    compute_budget={"evaluations":len(groups),"seconds":cfg["seconds"]})
    guard=raw["solver"]["thermal_guard"]
    guard["pseudo_courant"]=cfg["pseudo_courant"]
    policy=raw["solver"]["iteration_extension_policy"]
    if cfg["kind"]=="correct_e":
        bounded={**policy,"base_iterations":250,"maximum_iterations":cfg["maximum_iterations"]}
        raw["solver"]["iterations"]=bounded["base_iterations"]
        bounded["digest"]=IterationExtensionPolicy.fingerprint(bounded)
        raw["solver"]["iteration_extension_policy"]=IterationExtensionPolicy.model_validate(bounded).model_dump()
    task_doc=deepcopy(original["payload"]["resolved_task"])
    task_doc["task"]["solver_requirements"]["iterations"]=raw["solver"]["iterations"]
    task_doc["task"]["solver_requirements"]["thermal_guard"]["pseudo_courant"]=cfg["pseudo_courant"]
    task_doc["task"]["solver_requirements"]["iteration_extension_policy"]=raw["solver"]["iteration_extension_policy"]
    task_doc["task"]["termination"].update(max_trials=len(groups),max_wall_time_seconds=cfg["seconds"])
    _,old_exp,registry=broker.restore_plan(run["plan"])
    spec=ExperimentSpec.from_dict(raw)
    experiment=replace(old_exp,native_spec=spec,semantic_spec=spec,resolved_task=ResolvedTaskObject.model_validate(task_doc))
    payload=execution_payload(experiment,registry)
    payload["fixed_points"]=broker.checked_points(experiment,[point.values for point in spec.design_points])
    seconds=cfg["seconds"]
    plan_id='execution-'+uuid5(NAMESPACE_URL,version).hex
    plan={"id":plan_id,"task":task,"session":run["session"],"payload":payload,"sha256":digest(payload),
          "files":{**original["files"],str(original_path):sha(original_path)},
          "evaluations":len(groups),"trial_limit":len(groups),"verification_limit":0,
          "iterations":len(groups)*cfg["maximum_iterations"],"seconds":seconds,
          "execution_kind":"FIXED_POINTS","code":c.code_identity(),"status":"QUALIFIED",
          "recorded_evidence_only":True,"execution_version_id":version,
          "material_mapping_id":binding["mapping_proof_sha256"],
          "plan_object":{"material_study":original["plan_object"]["material_study"],"material_followup":cfg}}
    with reviews.store.db() as db:
        number=max(db.execute("SELECT COALESCE(MAX(number),0) FROM ui_execution_versions WHERE task_id=?",(task,)).fetchone()[0],
                   latest["draft"]["version"])+1
        fields={"plan_id":plan_id,"base_execution_sha":base_sha,"plan_object":plan_object,
                "created_at":now(),"status":"PREPARING",
                "prior_sha":state["stages"]["prior"]["draft"]["sha"],"mapping_sha":state["stages"]["mapping"]["draft"]["sha"],
                "inherited_reviews":{s:state["stages"][s]["review"]["id"] for s in ("prior","mapping")}}
        db.execute("INSERT INTO ui_execution_versions VALUES(?,?,?,?,?,?)",
                   (version,task,number,request_id,key,json.dumps(fields)))
    row=versions.get(task,version)
    broker.plans[plan_id]=(plan,experiment,registry)
    broker.admissions[plan_id]=lambda *_:admission(c,task,choice)
    try:
        broker.prepare(task,plan_id,seconds,recorded_only=True)
    except BaseException:
        row.update(status="COMPILE_FAILED")
        versions._save(row)
        raise
    draft=reviews.current(task)["stages"]["execution"]["draft"]
    row.update(execution_sha=draft["sha"],status="AWAITING_REVIEW")
    versions._save(row)
    c.app.state.store.event(task,"ui.execution_version.created",
        {"version_id":version,"number":number,"execution_sha":draft["sha"],"solver_started":False})
    return versions.projection(task),True


def preflight(versions,task,session,plan_id,run):
    from .sessions import native_for

    broker=versions.broker
    c=versions.c
    plan,exp,registry=broker._current(task,plan_id,recorded_only=True)
    versions.validate_inherited(versions.get(task,run['execution_version_id']))
    approved,_scope=_delegated(c,task,'execution')
    authorization=approved['review']['authority']
    choice=exp.native_spec.execution_contract['material_followup']
    if choice.get('resource_retry_of'):
        previous=choice['resource_retry_of']
        proof=resource_rejection(c,task,previous)
        if proof!=choice['resource_rejection']:
            raise ValueError('MATERIAL_FOLLOWUP_RESOURCE_REJECTION_CHANGED')
        _, prior=_read(c,previous)
        if c.operations.reconcile_prestart_rejection(task,previous,prior['sha256'],prior['iterations'],proof):
            c.app.state.store.event(task,'ui.execution.prestart_reconciled',
                {'plan':previous,'replacement_plan':plan_id,'review_id':approved['review']['id'],
                 'authority_id':authorization['id'],'worker_evidence':proof})
    native=native_for(c,task,session)
    if native.gateway is None:
        c.connect_native(task,session,c.resources(task),seconds=300)
    gateway=native.require(task,session)
    connection=replace(exp.native_spec.connection,endpoint=gateway.endpoint,job_endpoint=broker._worker_endpoint())
    current=replace(exp.native_spec,connection=connection)
    exp=replace(exp,native_spec=current,semantic_spec=current)
    payload=execution_payload(exp,registry)
    payload["fixed_points"]=plan["payload"]["fixed_points"]
    plan.update(payload=payload,sha256=digest(payload))
    broker.plans[plan_id]=(plan,exp,registry)
    broker._persist_plan(plan,registry)


def _metrics(measurement):
    from statistics import fmean
    from .material_study_results import REPORTS

    series = measurement['temperature_window']
    ids = [row['iteration'] for row in series]
    if len(ids)!=201 or ids!=list(range(ids[-1]-200,ids[-1]+1)):
        raise ValueError('MATERIAL_FOLLOWUP_WINDOW_NOT_CONTIGUOUS')
    name = REPORTS['temperature_base_K']
    base = [row['reports'][name]['value'] for row in series]
    return {
        'window_start':ids[0], 'window_end':ids[-1],
        'T_base_K':measurement['observed_T_base_K'],
        'T_base_mean_201_K':fmean(base), 'T_base_span_201_K':max(base)-min(base),
        'T_housing_max_K':measurement['reports'][REPORTS['temperature_max_K']]['value'],
        'T_housing_mean_K':measurement['reports'][REPORTS['temperature_mean_K']]['value'],
        'R_th_K_W':measurement['thermal_resistance_K_per_W'],
    }


def assess_repeat(original, repeated, tolerance):
    required = ('A','B')
    if any(group not in repeated or group not in original for group in required):
        return {'status':'INSUFFICIENT_PAIRED_EVIDENCE'}
    if not all(repeated[g]['primary_gate_passed'] and repeated[g]['gate_passed'] for g in required):
        return {'status':'PRIMARY_WINDOW_NOT_QUALIFIED'}
    old, new = [original[g] for g in required], [repeated[g]['primary'] for g in required]
    key = 'T_base_mean_201_K'
    deviations = [b[key]-a[key] for a,b in zip(old,new)]
    historical, independent = old[1][key]-old[0][key], new[1][key]-new[0][key]
    end_difference = new[1]['T_base_K']-new[0]['T_base_K']
    heat_resistance_delta = new[1]['R_th_K_W']-new[0]['R_th_K_W']
    span = max(sum(m['T_base_span_201_K'] for m in pair) for pair in (old,new))
    resolved = (max(map(abs,deviations))<=tolerance and abs(independent-historical)<=tolerance
                and max(independent,historical,end_difference)<0
                and min(abs(independent),abs(historical),abs(end_difference))>max(span,tolerance))
    return {'status':'REPEATED_ON_FIXED_GRID' if resolved else 'NOT_RESOLVED_ON_FIXED_GRID',
            'tolerance_K':tolerance, 'paired_span_screen_K':span,
            'original_delta_K':historical,'repeat_delta_K':independent,'repeat_end_delta_K':end_difference,
            'repeat_delta_R_K_W':heat_resistance_delta,'within_group_deviation_K':dict(zip(required,deviations))}


def results(controller,task,session):
    from .material_postprocessing import _source

    candidates=[run for run in controller.execution.runs.values()
        if run['task']==task and run['session']==session and run.get('execution_version_id')]
    if not candidates:
        return None
    historical,_,_,binding=parent(controller,task)
    originals={job['trial_id']:_metrics(job['result']['material_study'])
               for job in historical['jobs'] if job.get('result')}
    runs=[]; repeated={}; e_status='NOT_RUN'
    for raw in candidates:
        _, plan = _read(controller,raw['plan'])
        contract=plan['payload']['native_spec']['execution_contract']
        followup=contract.get('material_followup')
        if not followup:
            continue
        admission(controller,task,followup)
        run=controller.execution.status(task,raw['plan'])
        row={key:run.get(key) for key in ('plan','review_id','status','error','execution_version_id')}
        row.update(followup=followup,code_sha256=contract['material_study']['code_sha256'],jobs=[])
        for job in run['jobs']:
            item={key:job.get(key) for key in ('trial_id','campaign_id','job_id','worker_state','gate','error','result_sha256')}
            result=job.get('result') or {}
            if result.get('material_study') and job['worker_state']=='SUCCEEDED':
                files=_source(job,contract['material_study'])
                proof=result['material_followup_readback']
                item.update(metrics=_metrics(result['material_study']),readback=proof,
                    iterations=result['iterations_actual'],stop_reason=result['stop_reason'],
                    material_sha256=result['material_study']['material_sha256'],
                    final_case_sha256=files['case_sha256'],final_data_sha256=files['data_sha256'],
                    input_case_sha256=result['execution_context']['case_sha256'],
                    input_data_sha256=result['execution_context']['data_sha256'],
                    gate_passed=bool((job.get('gate') or {}).get('passed')),
                    segments=[{k:part[k] for k in ('iterations_actual','native_last_iteration','gate_window_passed',
                               'thermal_guard','residuals','stop_reason','consecutive_passes')}
                              for part in result['iteration_checks']])
                if followup['kind']=='correct_e':
                    e_status='SUSTAINED_PASS' if item['gate_passed'] and proof['sustained'] else 'NOT_ESTABLISHED_WITHIN_BUDGET'
                else:
                    first=next(part for part in result['iteration_checks']
                               if part['iterations_actual']==followup['primary_step'])
                    item.update(primary_gate_passed=first['gate_window_passed'],
                                primary=_metrics(first['material_study']) if first.get('material_study') else None)
                    repeated[job['trial_id']]=item
            row['jobs'].append(item)
        if followup['kind']=='correct_e' and e_status=='NOT_RUN':
            e_status='AWAITING_RESULT' if run['status']=='RUNNING' else 'NO_QUALIFIED_WORKER_RESULT'
        runs.append(row)
    return {'historical_plan':historical['plan'],'runs':runs,'original_metrics':originals,
            '304_diagnosis':e_status,'paired_repeat':assess_repeat(originals,repeated,.1),
            'grid_independence':'NOT_TESTED'}
