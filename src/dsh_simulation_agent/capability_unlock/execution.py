"""Scientific qualification and budget enforcement around the existing optimizer.

Only a trusted qualification producer may call stage_qualified with compiled objects.
Neither HTTP nor Agent tools accept a caller's unverified qualification flags.
"""
from .sessions import native_for
from . import fixed_grid
import asyncio
from contextlib import contextmanager
from dataclasses import replace
import json
import math
from pathlib import Path
import threading
import time
from uuid import uuid4

from dsh_fluent.execution_validation import execution_payload, validate_experiment
from dsh_fluent.experiment_orchestrator import run_resolved_optimization
from dsh_fluent.runner import FluentExperimentRunner, FluentStateUncertainError
from .resources import digest, sha, safe_path


class ExecutionBroker:
    def __init__(self, controller):
        self.controller = controller
        self.plans = {}
        self.admissions = {}
        self.lock = threading.RLock()
        self.runs = {}
        self.recovering_tasks=set()
        from .versions import ExecutionVersions
        self.versions=ExecutionVersions(self)
        self.run_file = controller.workspace/'development-executions.json'
        if self.run_file.exists():
            self.runs = json.loads(self.run_file.read_text(encoding='utf-8'))
            for run in self.runs.values():
                if run['status']=='RUNNING':run['status']='RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY'

    def _save(self):
        from dsh_fluent.history import atomic_json
        atomic_json(self.run_file,self.runs)

    def _persist_plan(self,plan,registry):
        from dataclasses import asdict
        from dsh_fluent.history import atomic_json
        atomic_json(self.controller.workspace/'execution-plan-records'/(plan['id']+'.json'),plan)
        atomic_json(self.controller.workspace/'execution-plan-records'/(plan['id']+'.registry.json'),
                    {'profile':registry.profile,'parameters':{k:asdict(v) for k,v in registry.parameters.items()},
                     'metrics':{k:asdict(v) for k,v in registry.metrics.items()}})

    def restore_plan(self,identifier):
        if identifier in self.plans:return self.plans[identifier]
        import re
        if not re.fullmatch(r'execution-[a-f0-9]{32}',identifier):raise ValueError('INVALID_EXECUTION_PLAN_ID')
        from dsh_fluent.spec import ExperimentSpec
        from dsh_fluent.experiment_orchestrator import ResolvedExperiment
        from dsh_fluent.mapping_schema import ResolvedTaskObject
        from dsh_fluent.capability_registry import CapabilityRegistry
        from dsh_fluent.model_profile import UIParameter
        from dsh_fluent.metric_catalog import MetricCandidate
        c=self.controller;directory=c.workspace/'execution-plan-records'
        plan=json.loads(safe_path(c.workspace,directory/(identifier+'.json'),exists=True).read_text(encoding='utf-8'))
        saved=json.loads(safe_path(c.workspace,directory/(identifier+'.registry.json'),exists=True).read_text(encoding='utf-8'))
        if plan['id']!=identifier or digest(plan['payload'])!=plan['sha256']:raise ValueError('PERSISTED_PLAN_IDENTITY_MISMATCH')
        registry=CapabilityRegistry(saved['profile'],{k:UIParameter(**v) for k,v in saved['parameters'].items()},
            {k:MetricCandidate(**{**v,'locations':tuple(v['locations']),'roles':tuple(v['roles'])}) for k,v in saved['metrics'].items()})
        p=plan['payload'];experiment=ResolvedExperiment(ExperimentSpec.from_dict(p['semantic_spec']),
            ExperimentSpec.from_dict(p['native_spec']),ResolvedTaskObject.model_validate(p['resolved_task']))
        def admission(*unused):
            for path,expected in plan['files'].items():
                checked=self.versions.evidence_path(path) if plan.get('recorded_evidence_only') else self._evidence_path(path)
                if sha(checked)!=expected:raise ValueError('EXECUTION_EVIDENCE_OR_MODEL_CHANGED')
            if plan.get('recorded_evidence_only'):
                row=self.versions.get(plan['task'],plan['execution_version_id'])
                self.versions.validate_inherited(row)
                followup=p['native_spec'].get('execution_contract',{}).get('material_followup')
                if followup:
                    from .material_followup import admission
                    admission(c,plan['task'],followup)
                    return {str(i):path for i,path in enumerate(plan['files'])}
                path=Path(row['snapshot_path'])
                if sha(path)!=row['snapshot_sha256']:raise ValueError('EXECUTION_VERSION_EVIDENCE_INVALID')
                self.versions.validate_recorded(plan['task'],json.loads(path.read_text(encoding='utf-8')),path)
            elif plan.get('material_mapping_id'):
                from .material_study_compile import verify_mapping
                verify_mapping(c,plan['task'],plan['session'],plan['material_mapping_id'],plan['plan_object'])
            elif plan.get('snapshot_id'):
                from .model_execution import current_snapshot
                current_snapshot(c,plan['task'],plan['session'],plan['snapshot_id'])
            else:raise ValueError('RESTORED_PLAN_REQUIRES_FRESH_QUALIFICATION')
            return {str(i):path for i,path in enumerate(plan['files'])}
        self.plans[identifier]=(plan,experiment,registry);self.admissions[identifier]=admission
        return self.plans[identifier]

    def _worker_endpoint(self):
        """Accept only the separately launched, protected, source-bound local Worker.

        This is maintenance launcher output, outside the Agent checkout, not a
        tool argument. Job/Runner code and Job persistence remain the original ones.
        """
        import psutil
        c=self.controller;path=c.root.parent/'worker-runtime.json'
        raw=json.loads(path.read_text(encoding='utf-8'))
        assets_path=c.root.parent/'runtime-assets.json'
        assets=json.loads(assets_path.read_text(encoding='utf-8')) if assets_path.is_file() else {}
        jobs=Path(assets.get('primary_jobs_root',c.root.parent/'jobs-autonomous')).resolve()
        proc=psutil.Process(raw['pid'])
        if (Path(raw['source']).resolve()!=c.root.resolve() or
                abs(proc.create_time()-raw['create_time'])>.01 or
                Path(proc.exe()).resolve()!=Path(raw['python']).resolve() or
                proc.cmdline()!=raw['command'] or
                Path(raw['jobs_root']).resolve()!=jobs or
                raw['endpoint']!='http://127.0.0.1:'+str(raw['port'])+'/mcp'):
            raise ValueError('DEDICATED_WORKER_IDENTITY_MISMATCH')
        safe_path(c.root.parent,path,exists=True)
        for rel,expected in raw['source_files'].items():
            p=safe_path(c.root,c.root/rel,exists=True)
            if sha(p)!=expected:raise ValueError('DEDICATED_WORKER_SOURCE_CHANGED')
        return raw['endpoint']

    def compile_basic(self,task,session,snapshot_id,proposal,candidate,seconds):
        self.controller.app.state.reviews.require(task,'mapping')
        approved=self.controller.app.state.reviews.require(task,'mapping')['draft']['payload']['content']['plan_object']
        if proposal!=approved['proposal']:
            raise ValueError('APPROVED_MAPPING_CHANGED_REPUBLISH_MAPPING')
        from .position_execution import compile_basic
        return compile_basic(self,task,session,snapshot_id,proposal,candidate,seconds)

    def start(self, task, session, plan_id):
        with self.lock:
            c = self.controller
            approved=c.app.state.reviews.require(task,'execution')
            if approved['draft']['payload']['content'].get('plan_id')!=plan_id:
                raise ValueError('APPROVED_EXECUTION_PLAN_REQUIRED')
            for previous in self.runs.values():
                if previous.get('review_id')==approved['review']['id'] and previous['task']==task:
                    return dict(previous)
            raw=self.restore_plan(plan_id)[0]
            plan,_,_=(self._current(task,plan_id,recorded_only=True) if raw.get('recorded_evidence_only') else self._current(task,plan_id))
            if plan['session']!=session:raise ValueError('EXECUTION_TASK_SESSION_MISMATCH')
            if plan.get('material_mapping_id'):
                from .material_study_compile import _delegated
                _, scope = _delegated(c, task, 'execution')
                if scope != plan['payload']['native_spec']['execution_contract']['material_study']['scope_sha256']:
                    raise ValueError('MATERIAL_STUDY_EXECUTION_REVIEW_SCOPE_CHANGED')
            if 'seconds' not in plan:raise ValueError('BOUNDED_EXECUTION_SECONDS_REQUIRED')
            if plan_id in self.runs:return dict(self.runs[plan_id])
            run={'task':task,'session':session,'plan':plan_id,'status':'RUNNING',
                 'review_id':approved['review']['id'],
                 'output':str(c.task_output(task,plan_id)/'campaign')}
            contract=plan['payload']['native_spec'].get('execution_contract') or {}
            if contract.get('fixed_grid') or contract.get('material_study'):
                run.update(deadline_utc=time.time()+plan['seconds'], budget_seconds=plan['seconds'])
            if plan.get('execution_version_id'):
                run.update(execution_version_id=plan['execution_version_id'],phase='PREPARING',deadline_utc=time.time()+plan['seconds'])
            technical=(contract.get('material_followup') or {}).get('resource_rejection')
            if technical:
                run['deadline_utc']=min(run['deadline_utc'],technical['deadline_utc'])
                if time.time()>=run['deadline_utc']:
                    raise ValueError('MATERIAL_RESOURCE_REPLACEMENT_BUDGET_EXPIRED')
            self.runs[plan_id]=run;self._save()
            self._launch(task,session,plan_id,plan,run)
            return dict(run)

    def resume(self,task,session,plan_id,authority):
        """Resume only the locally reconciled baseline case, never replay a Job."""
        with self.lock:
            c=self.controller
            run=self.runs.get(plan_id)
            approval=c.app.state.reviews.require(task,'execution')
            if (not run or (run['task'],run['session'])!=(task,session)
                    or run['review_id']!=approval['review']['id']
                    or not authority or authority!=approval['review'].get('authority')):
                raise ValueError('RESUME_ORIGINAL_DELEGATED_APPROVAL_REQUIRED')
            recovery=run.get('recovery')
            preflight_retry=bool(recovery and run['status']=='FAILED_REQUIRES_REVIEW'
                and run.get('phase')=='RECONCILING_BASELINE' and run.get('error')=='PATH_OUTSIDE_WORKSPACE'
                and not recovery.get('baseline_job_id') and not recovery.get('preflight_errors'))
            if recovery and not preflight_retry:
                return dict(run)
            if not preflight_retry and (run['status']!='FAILED_REQUIRES_REVIEW'
                    or run.get('error')!='SCIENTIFIC_PLAN_CHANGED_DURING_EXECUTION'):
                raise ValueError('RESUME_HANDLE_RACE_REQUIRED')
            plan,experiment,_=self.restore_plan(plan_id)
            card=approval['draft']['payload']['content']
            alias=self.restore_plan(card['plan_id'])[0]
            grid=(experiment.native_spec.execution_contract or {}).get('fixed_grid')
            if (not fixed_grid.is_local(grid) or alias['id']==plan_id
                    or (alias['task'],alias['session'],alias['sha256'])!=(task,session,plan['sha256'])
                    or alias['payload']!=plan['payload'] or card['plan_object']!=plan['plan_object']
                    or self.scientific_contract(self.public_plan(plan))!=card['compiled_contract']
                    or (plan['task'],plan['session'])!=(task,session)
                    or run['budget_seconds']!=plan['seconds'] or time.time()>=run['deadline_utc']
                    or c.app.state.store.task(task)['stopped']):
                raise ValueError('RESUME_FROZEN_PLAN_OR_BUDGET_MISMATCH')
            if preflight_retry:
                recovery['preflight_errors']=[{'error':run['error'],'finished_utc':run['finished_utc']}]
            else:
                run['recovery']={'prior_error':run['error'],'prior_finished_utc':run['finished_utc'],
                    'approval_draft_sha256':approval['draft']['sha'],'approval_plan_handle':alias['id'],
                    'compiled_sha256':plan['sha256'],'authority':authority}
            run.pop('finished_utc')
            run.update(status='RUNNING',phase='RECONCILING_BASELINE',error=None)
            self._save()
            c.app.state.store.event(task,'ui.execution.resume_requested',{'plan':plan_id,**run['recovery']})
            self._launch(task,session,plan_id,plan,run,recover=True)
            return dict(run)

    def _launch(self,task,session,plan_id,plan,run,*,recover=False):
        c=self.controller
        def worker():
            try:
                if plan.get('recorded_evidence_only') or (run.get('execution_version_id') and run.get('phase')=='PREPARING'):
                    self.versions.preflight(task,session,plan_id,run)
                if run.get('execution_version_id'):
                    run['phase']='EXECUTING';self._save()
                result=self.dispatch(task,session,plan_id,'campaign-'+plan_id,**({'recover':True} if recover else {}))
                if recover:run.update(phase='RECOVERED_EXECUTION_FINISHED',error=None)
                run.update(status='FINISHED',result=result)
            except BaseException as exc:
                run.update(status='FAILED_REQUIRES_REVIEW',error=str(exc)[:2000])
                c.app.state.store.event(task,'ui.execution.failed',{'plan':plan_id,'error':run['error']})
            finally:
                if run.get('budget_seconds'):run['finished_utc']=time.time()
                with self.lock:self._save()
                callback=getattr(c.app.state,'scientific_execution_finished',None)
                if callback:callback(task,plan_id)
        threading.Thread(target=worker,name='development-'+plan_id,daemon=True).start()

    def stop(self):
        for run in self.runs.values():
            if run['status']=='RUNNING':self.controller.app.state.store.stop(run['task'])



    @staticmethod
    def fixed_pair(experiment, points):
        """Freeze two explicit semantic points; never sample or extend a budget."""
        variables={v.intent.id:v.intent for v in experiment.resolved_task.variables}
        if not variables or not isinstance(points,list) or len(points)!=2:
            raise ValueError('EXACT_BASELINE_AND_ONE_CANDIDATE_REQUIRED')
        result=[]
        for name, values in zip(('baseline','candidate'),points):
            if not isinstance(values,dict) or set(values)!=set(variables):
                raise ValueError('COMPLETE_FIXED_PARAMETER_VECTOR_REQUIRED')
            checked={}
            for key,var in variables.items():
                value=values[key]
                if (type(value) not in (float,int) or not math.isfinite(value)
                        or var.minimum is None or var.maximum is None
                        or not var.minimum<=value<=var.maximum):
                    raise ValueError('FIXED_POINT_OUTSIDE_QUALIFIED_DOMAIN')
                if name=='baseline' and (var.initial_value is None or value!=var.initial_value):
                    raise ValueError('FIXED_BASELINE_MUST_MATCH_QUALIFIED_INITIAL_VALUES')
                checked[key]=float(value)
            result.append({'name':name,'parameters':checked})
        if result[0]['parameters']==result[1]['parameters']:
            raise ValueError('NONZERO_FIXED_CANDIDATE_REQUIRED')
        return result

    def stage_qualified(self, task, experiment, registry, *, independent_admission, fixed_points=None, verification=None, recorded=False):
        """Trusted Python integration hook, not a remotely callable qualification API.

        independent_admission must re-read the current domain evidence and raise on
        missing mapping/objective/numerical qualification. Persist exact files it used.
        The compiled experiment alone, a human draft or a previous P4 PASS is insufficient.
        """
        c = self.controller
        current = c.app.state.store.task(task)
        if current['stopped'] or not experiment.resolved_task.executable:
            raise ValueError('EXECUTABLE_CURRENT_TASK_REQUIRED')
        resources = c.resources(task)
        spec = experiment.native_spec
        case = safe_path(c.workspace, spec.connection.connect_kwargs['case_file_name'], exists=True)
        if case != Path(resources['case']).resolve() or sha(case) != spec.connection.baseline_sha256:
            raise ValueError('EXECUTION_MODEL_BINDING_MISMATCH')
        if spec.connection.job_endpoint and spec.connection.job_endpoint!=self._worker_endpoint():
            raise ValueError('DEDICATED_SOURCE_BOUND_WORKER_REQUIRED')
        if spec.optimization and spec.optimization.max_attempts_per_trial != 1:
            raise ValueError('NO_AUTOMATIC_RETRY_REQUIRED')
        if not spec.connection.disconnect_on_exit or not spec.connection.reuse_existing_session:
            raise ValueError('EXPLICIT_OWNED_SESSION_AND_CLEANUP_REQUIRED')
        kwargs = spec.connection.connect_kwargs
        if type(kwargs.get('processor_count')) is not int or not 1<=kwargs['processor_count']<=64 or not kwargs.get('product_version'):
            raise ValueError('QUALIFIED_DEVELOPMENT_RESOURCE_CLASS_REQUIRED')
        # A compiler may not widen launch scope through arbitrary kwargs, remote server
        # information, or a journal, even when the numerical spec itself is valid.
        if set(kwargs) - {'case_file_name','dimension','precision','processor_count',
                          'product_version','ui_mode','cleanup_on_exit','start_timeout','cwd'}:
            raise ValueError('UNQUALIFIED_CONNECT_OPTIONS')
        if 'cwd' in kwargs:
            from dsh_fluent.auxiliary_files import verify_inventory
            verify_inventory(str(case),spec.connection.auxiliary_inventory)
            if kwargs['cwd']!=spec.connection.auxiliary_inventory['cwd']:raise ValueError('UNQUALIFIED_AUXILIARY_WORKING_DIRECTORY')
        evidence = independent_admission(experiment, registry)
        if not isinstance(evidence, dict) or not {'mapping','objective','numerics'} <= evidence.keys():
            raise ValueError('INDEPENDENT_MAPPING_OBJECTIVE_NUMERICS_EVIDENCE_REQUIRED')
        pair=self.fixed_pair(experiment,fixed_points) if fixed_points is not None else None
        files = {p:sha(p) for p in resources.values() if p}
        for path in evidence.values():
            if not isinstance(path,(str,Path)):
                raise ValueError('QUALIFICATION_ARTIFACT_PATH_REQUIRED_NOT_PASS_FLAG')
            path = str(self.versions.evidence_path(path) if recorded else self._evidence_path(path))
            files[path] = sha(path)
        trials = experiment.resolved_task.task.termination.max_trials
        if not 1 <= trials <= 100:
            raise ValueError('BOUNDED_VARIABLE_OPTIMIZATION_REQUIRED')
        if pair and trials!=2:
            raise ValueError('FIXED_PAIR_TASK_BUDGET_MUST_BE_TWO')
        if not pair and experiment.semantic_spec.optimization.target_trials != trials:
            raise ValueError('TRIAL_BUDGET_MISMATCH')
        payload = execution_payload(experiment, registry)
        if pair:payload['fixed_points']=pair
        verify = (0 if pair else 1) if verification is None else int(verification)
        maximum_iterations=(spec.solver.iteration_extension_policy or {}).get('maximum_iterations',spec.solver.iterations)
        identifier = 'execution-' + uuid4().hex
        plan = {'id':identifier,'task':task,'session':current['session_id'],
                'payload':payload,'sha256':digest(payload),'files':files,
                'evaluations':trials+verify,'trial_limit':trials,'verification_limit':verify,
                'iterations':(trials+verify)*maximum_iterations,
                'execution_kind':'FIXED_BASELINE_CANDIDATE' if pair else 'OPTIMIZATION_WITH_VERIFICATION',
                'code':c.code_identity(),'status':'QUALIFIED'}
        self.plans[identifier] = (plan, experiment, registry)
        self.admissions[identifier] = independent_admission
        self._persist_plan(plan,registry)
        c.app.state.store.event(task,'ui.execution.qualified',plan)
        return plan

    def _evidence_path(self,path):
        c=self.controller
        path=Path(path)
        if not path.is_absolute():raise ValueError('QUALIFICATION_ARTIFACT_PATH_REQUIRED_NOT_PASS_FLAG')
        if path.is_relative_to(c.workspace):return safe_path(c.workspace,path,exists=True)
        # Native scan receipts are written to the controller's separate evidence
        # tree.  They are immutable qualification artifacts, not execution input;
        # retain the same containment and reparse-point checks under that root.
        if path.is_relative_to(c.evidence):return safe_path(c.evidence,path,exists=True)
        if path.is_relative_to(c.root/'config/fluent/scientific-presets'):
            return safe_path(c.root/'config/fluent/scientific-presets',path,exists=True)
        if path.is_relative_to(c.root/'config/fluent/diagnostic-capture-profiles'):
            return safe_path(c.root/'config/fluent/diagnostic-capture-profiles',path,exists=True)
        return safe_path(c.workspace,path,exists=True)

    def compile(self,task,session,snapshot_id,plan_object):
        self.controller.app.state.reviews.require(task,'mapping')
        from .model_execution import compile_plan
        if snapshot_id in getattr(native_for(self.controller,task,session),'basic_records',{}):
            from .model_execution import PlanObject
            value=PlanObject.model_validate(plan_object)
            if value.mode!='fixed_points' or value.verify_best or not value.points or len(value.points)!=2:
                raise ValueError('POSITION_ADAPTER_CURRENT_FIXED_PAIR_CONTRACT_REQUIRED')
            if value.points[0]!={v['id']:v['initial_value'] for v in value.proposal.get('variables',[])}:
                raise ValueError('FIXED_BASELINE_MUST_MATCH_QUALIFIED_INITIAL_VALUES')
            plan=self.compile_basic(task,session,snapshot_id,value.proposal,value.points[1],value.seconds)
            plan['plan_object']=value.model_dump(mode='json')
            self.prepare(task,plan['id'],value.seconds)
            return self.public_plan(plan)
        return compile_plan(self,task,session,snapshot_id,plan_object)

    @staticmethod
    def checked_points(experiment,points,*,diagnostic=False):
        from dsh_fluent.validity import validate_parameter_values
        if not points:raise ValueError('AT_LEAST_ONE_POINT_REQUIRED')
        if diagnostic and len(points)!=1:raise ValueError('DIAGNOSTIC_REQUIRES_ONE_TARGET')
        output=[]
        contract=experiment.native_spec.execution_contract or {}
        grid=contract.get('fixed_grid')
        study=contract.get('material_study')
        if study:
            from dsh_fluent.material_study import SELECTOR
            groups=(contract.get('material_followup') or {}).get('groups',list("ABCDE"))
            if points!=[{SELECTOR:"ABCDE".index(g)} for g in groups]:
                raise ValueError('MATERIAL_STUDY_REQUIRES_ORDERED_APPROVED_GROUPS')
        for i,values in enumerate(points):
            normalized,gate=validate_parameter_values(experiment.semantic_spec,values)
            if not gate.passed:raise ValueError('FIXED_POINT_OUTSIDE_QUALIFIED_DOMAIN')
            if i==0 and not diagnostic and not fixed_grid.is_sweep(grid) and normalized!=experiment.semantic_spec.design_points[0].values:
                raise ValueError('FIXED_BASELINE_MUST_MATCH_QUALIFIED_INITIAL_VALUES')
            name='diagnostic' if diagnostic else 'baseline' if i==0 else 'candidate' if i==1 else 'candidate-'+str(i)
            if fixed_grid.is_sweep(grid):name=f'sweep-{i+1:02d}'
            if i==1 and fixed_grid.uses_local_comparison(grid):name='baseline-repeat'
            if study:name=groups[i]
            output.append({'name':name,'parameters':normalized})
        return output

    def status(self,task,plan_id):
        run=self.runs.get(plan_id)
        if run and run['task']!=task:raise ValueError('EXECUTION_TASK_SESSION_MISMATCH')
        if not run:
            plan,_,_=self._current(task,plan_id)
            return {'plan_id':plan_id,'status':'PREPARED','budget':{k:plan[k] for k in ('evaluations','iterations','trial_limit','verification_limit','seconds')}}
        value=dict(run)
        grid_summary=(run.get('result') or {}).get('summary',{})
        grid=grid_summary.get('experiment_mode')=='FIXED_GRID_OPTIMIZATION'
        if run.get('budget_seconds'):
            value['remaining_budget_seconds']=max(0,math.floor(
                run['deadline_utc']-(run.get('finished_utc') or time.time())))
        output=Path(value.get('output',''))
        value['jobs']=[]
        if output.is_dir() and output.is_relative_to(self.controller.workspace):
            for path in sorted(output.rglob('trial_ledger/*/*.json'))[:101]:
                if path.name.endswith('.submission.json'):continue
                row=json.loads(path.read_text(encoding='utf-8'))
                job={k:row.get(k) for k in ('campaign_id','trial_id','job_id','state','gate','parameters','result')}
                # Use only Job IDs from this Task's persistent trial ledger.
                identifier=job.get('job_id')
                assets=self.controller.root.parent/'runtime-assets.json'
                if identifier and __import__('re').fullmatch(r'job-[a-f0-9]+',identifier) and assets.is_file():
                    jobs_root=Path(json.loads(assets.read_text(encoding='utf-8'))['primary_jobs_root'])
                    folder=safe_path(jobs_root,jobs_root/'jobs'/identifier)
                    if (folder/'job.json').is_file():
                        persisted=json.loads((folder/'job.json').read_text(encoding='utf-8'))
                        job.update(worker_state=persisted['state'],error=persisted.get('error'),
                            **{k:persisted.get(k) for k in ('created_at','started_at','updated_at','finished_at')})
                        if grid:
                            worker_spec=persisted['job_spec']
                            job['worker_binding']={'job_id':persisted['job_id'],'payload_sha256':persisted['payload_sha256'],
                                'trial_id':worker_spec['trial_id'],'campaign_id':worker_spec['campaign_id'],
                                'spec_sha256':digest(worker_spec['experiment_spec'])}
                        proof_path=folder/'termination-check.json'
                        if proof_path.is_file():
                            proof=json.loads(proof_path.read_text(encoding='utf-8'))
                            confirmed=(proof.get('confirmed') is True and proof.get('job_id')==identifier
                                       and proof.get('payload_sha256')==persisted['payload_sha256'])
                            job.update(termination_confirmed=confirmed,
                                termination_status='CONFIRMED_STOPPED' if confirmed else 'UNCONFIRMED',
                                termination_evidence=str(proof_path),termination_evidence_sha256=sha(proof_path))
                    if (folder/'result.json').is_file():
                        result=json.loads((folder/'result.json').read_text(encoding='utf-8'))
                        job.update(result=result,result_evidence=str(folder/'result.json'),result_sha256=sha(folder/'result.json'))
                result=job.get('result') or {}
                job.update(iterations=result.get('iterations_actual',result.get('iterations')),
                           objective_value=result.get('objective_value'))
                value['jobs'].append(job)
        # The Worker owns the execution fact even after a Web process restart.
        value['jobs']=list({j['job_id']:j for j in value['jobs'] if j.get('job_id')}.values())
        if any(j.get('worker_state') in {'CREATED','RUNNING'} for j in value['jobs']):
            value['controller_state']=value['status'];value['status']='RUNNING'
        completed=output/'development-result.json'
        if value['status']=='RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY' and completed.is_file():
            result=json.loads(completed.read_text(encoding='utf-8'))
            value.update(status='FINISHED',result={'output':str(output),'summary':{k:v for k,v in result.items() if k not in {'points','trials','best_trial'}}})
        package = value.get('result') or {}
        summary = package.get('summary') or {}
        if summary.get('experiment_mode')=='HOUSING_MATERIAL_STUDY':
            from .material_postprocessing import add_saved_fields, receipt
            try:
                proof = receipt(self.controller, task, value)
                if proof:
                    value['result']={**package,'summary':add_saved_fields(summary,proof)}
            except (KeyError,OSError,ValueError) as exc:
                value['material_saved_fields_error']=str(exc)
        if grid:
            from .fixed_grid_closeout import project
            path=safe_path(self.controller.workspace,self.controller.workspace/'execution-plan-records'/(plan_id+'.json'))
            try:
                record=json.loads(path.read_text(encoding='utf-8'))
            except (OSError,ValueError):
                record={}
            value['closeout']=project(value,record,self.versions.campaign_id(run))
        return value

    def recover_prepared(self):
        """Refresh technical evidence, preserving the three real human decisions.

        Campaigns already reserved (including uncertain ones) are query-only.
        This never resubmits an existing campaign or adopts an unknown solver.
        """
        c=self.controller
        # New revisions only refresh resources after their own third-stage review.
        # A reserved/uncertain solve is never resubmitted. PREPARING has no campaign yet.
        self.versions.db_ready()
        with c.app.state.store.db() as db:
            version_tasks=[r[0] for r in db.execute('SELECT DISTINCT task_id FROM ui_execution_versions')]
        for task in version_tasks:
            state=c.app.state.reviews.current(task);item=state['stages']['execution']
            if item['status']!='REVIEWED':continue
            content=item['draft']['payload']['content'];vid=content.get('execution_version_id')
            if not vid:continue
            pid=content['plan_id'];run=self.runs.get(pid)
            if run:
                # A Web restart during preflight is explicit recovery, never a solve replay.
                if run.get('phase')=='PREPARING' and not Path(run['output']).exists() and run['status']=='RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY':
                    plan=self.restore_plan(pid)[0]
                    run.update(status='RUNNING');self._save()
                    self._launch(task,run['session'],pid,plan,run)
                continue
            self.start(task,c.app.state.store.task(task)['session_id'],pid)
        with c.app.state.store.db() as db:
            tasks=[r[0] for r in db.execute('SELECT task_id FROM ui_bindings')]
        for task in tasks:
            if task in version_tasks:continue
            if any(r['task']==task for r in self.runs.values()):continue
            state=c.app.state.reviews.current(task)
            if state['stages']['mapping']['status']!='REVIEWED' or c.app.state.store.task(task)['stopped']:continue
            content=state['stages']['mapping']['draft']['payload']['content']
            if not content.get('plan_object'):continue
            session=c.app.state.store.task(task)['session_id']
            self.recovering_tasks.add(task)
            try:
                # Reject a missing/mismatched paired Data before opening a solver;
                # a Case-only predecessor cannot borrow another Task's Data.
                from .model_execution import preset_for
                preset_for(c.root,c.resources(task))
                c.app.state.store.event(task,'ui.recovery.started',{'code':'APPROVED_PLAN_TECHNICAL_REFRESH','automatic_replay':False})
                for name,args in [('fluent_connect',{}),('simulation_scan',{})]:
                    result=c.tools.call(name,args,task_id=task,session_id=session,call_id='recovery-'+uuid4().hex)
                    c.app.state.store.event(task,'tool.result',result)
                    if not result.get('ok'):raise ValueError(result.get('error',{}).get('code','RECOVERY_FAILED'))
                result=c.tools.call('simulation_prepare',{'snapshot_id':result['data']['snapshot_id'],'plan_object':content['plan_object']},
                    task_id=task,session_id=session,call_id='recovery-'+uuid4().hex)
                c.app.state.store.event(task,'tool.result',result)
                if not result.get('ok'):raise ValueError(result.get('error',{}).get('code','RECOVERY_FAILED'))
                c.app.state.store.event(task,'ui.recovery.completed',{'code':'APPROVED_PLAN_RESTORED'})
            except Exception as exc:
                c.app.state.store.event(task,'ui.execution.diagnostic',{'code':'APPROVED_PLAN_RECOVERY_FAILED','error':str(exc)[:300],
                    'human_review_preserved':True,'automatic_retry':False})
            finally:self.recovering_tasks.discard(task)

    def results(self,task,plan_id):
        value=self.status(task,plan_id)
        if value['status'] not in {'FINISHED','FAILED_REQUIRES_REVIEW','RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY'}:
            return {'plan_id':plan_id,'status':value['status'],'results_available':False}
        return value

    def verification(self,task,plan_id):
        result=self.results(task,plan_id)
        summary=result.get('result',{}).get('summary',{})
        from dsh_fluent.verification import verification_is_trusted
        proof=summary.get('verification',{'status':'NOT_RUN','verified':False})
        valid=verification_is_trusted(proof,summary.get('best_params',{}),summary.get('best_value'))
        return {'plan_id':plan_id,'campaign_status':result['status'],
                'verification':proof,'receipt_valid':valid,'additional_job_submitted':False}

    @staticmethod
    async def _run_points(experiment,output,registry,plan,factory,*,deadline=None,reuse=None):
        from dsh_fluent.experiment_orchestrator import MappingRunnerAdapter
        from dsh_fluent.verification import run_independent_verification,verification_is_trusted
        def mapped(spec,path):
            return MappingRunnerAdapter(spec,path,native_spec=experiment.native_spec,
                resolved_task=experiment.resolved_task,registry=registry,native_runner_factory=factory)
        points=plan['payload']['fixed_points']
        execution_contract=getattr(getattr(experiment, "native_spec", None), "execution_contract", None) or {}
        grid=execution_contract.get('fixed_grid')
        study=execution_contract.get('material_study')
        local=fixed_grid.uses_local_comparison(grid)
        if fixed_grid.is_sweep(grid):
            rows=await ExecutionBroker._point_records(experiment,output,registry,points,factory)
            return {'experiment_mode':'FIXED_GRID_SWEEP','solved_points':len(rows),
                    'points':rows+[{**p,'status':'not_run'} for p in points[len(rows):]],
                    'best_status':'NOT_APPLICABLE_SWEEP'}
        if grid:
            reserve=grid['reserve_seconds_per_remaining_job']
            def can_start(jobs):
                return deadline is not None and deadline-time.monotonic()>=jobs*reserve
            options={'historical':reuse[0]} if reuse else {}
            rows=await ExecutionBroker._point_records(experiment,output,registry,points,factory,can_start=can_start,**options)
        else:
            rows=await ExecutionBroker._point_records(experiment,output,registry,points,factory)
        if plan['payload'].get('diagnostic_target'):
            from .diagnostic_workflow import summary
            return summary(plan['payload']['diagnostic_target'],rows)
        valid=[r for r in rows if r['gate']['passed']]
        summary={'points':rows,'solved_points':len(rows),'best_status':'NO_QUALIFIED_RESULT'}
        if reuse:
            summary['reused_points']=sum(bool(r.get('historical_provenance')) for r in rows)
            summary['solved_points']=sum(not r.get('historical_provenance') for r in rows)
        if grid:
            summary['experiment_mode']='FIXED_GRID_OPTIMIZATION'
            baseline=rows[0] if rows else None
            baseline_valid=bool(baseline and baseline['qualification']=='PASS'
                                and (not local or len(rows)>1 and rows[1]['qualification']=='PASS'))
            valid=[r for r in rows[1:] if baseline_valid and r['qualification']=='PASS'
                   and r['name'] not in fixed_grid.BASELINES]
            can_verify=len(rows)==len(points) and baseline_valid and all(
                r['qualification'] in {'PASS','TEMPERATURE_STABILITY_FAIL'} for r in rows[1:])
            summary['verification']={'status':'NOT_RUN','verified':False,
                'reason':'NO_QUALIFIED_CANDIDATE' if can_verify else 'GRID_INCOMPLETE_OR_BASELINE_UNQUALIFIED'}
            summary['points']=rows+[{**p,'qualification':'NOT_RUN','status':'not_run'}
                                    for p in points[len(rows):]]
        else:
            can_verify=len(valid)==len(points)
        if valid:
            best=(min if experiment.semantic_spec.objective.direction=='minimize' else max)(valid,key=lambda r:r['objective_value'])
            summary.update(best_params=best['parameters'],best_value=best['objective_value'],best_status='BEST_OBSERVED')
            if reuse and can_verify and best.get('historical_provenance'):
                proof=reuse[1]
                if not verification_is_trusted(proof,best['parameters'],best['objective_value']):
                    raise ValueError('REUSED_WINNER_HAS_NO_QUALIFIED_INDEPENDENT_RECHECK')
                summary.update(verification=proof,best_status='BEST_VERIFIED')
                can_verify=False
            elif grid and can_verify and not can_start(1):
                summary['verification']['reason']='INSUFFICIENT_VERIFICATION_BUDGET'
                can_verify=False
            if plan['verification_limit'] and can_verify:
                req=experiment.resolved_task.task.solver_requirements
                proof=await run_independent_verification(experiment.semantic_spec,output,best['parameters'],best['objective_value'],
                    relative_tolerance=req.verification_relative_tolerance,absolute_tolerance=req.verification_absolute_tolerance,
                    tolerance_mode=req.verification_tolerance_mode,reference_scale=req.verification_reference_scale,
                    policy_basis=req.verification_policy_basis,runner_factory=mapped)
                summary['verification']=proof
                if verification_is_trusted(proof,best['parameters'],best['objective_value']):summary['best_status']='BEST_VERIFIED'
        if study:
            from .material_study_results import project
            summary['experiment_mode']='HOUSING_MATERIAL_STUDY'
            summary['material_comparison']=project(rows, study, summary.get('verification'))
            if execution_contract.get('material_followup'):
                summary['material_followup']=execution_contract['material_followup']
        if local:
            from .local_improvement import assess
            summary['improvement']=assess(rows,reuse[2],summary.get('verification'),summary.get('best_params'),
                                          experiment.resolved_task.task.solver_requirements.verification_absolute_tolerance)
        return summary

    def list(self, task):
        return [self.public_plan(p) for p,_,_ in self.plans.values() if p['task']==task]

    def public_plan(self,plan):
        """Bounded engineering projection, not a Session/context compressor."""
        from dsh_fluent.history import atomic_json
        path=self.controller.workspace/'execution-plan-records'/(plan['id']+'.json')
        if not path.exists():atomic_json(path,plan)
        raw=plan['payload']['native_spec']
        return {k:v for k,v in plan.items() if k!='payload'}|{'full_plan_artifact':str(path),
            'full_plan_file_sha256':sha(path),'fixed_points':plan['payload'].get('fixed_points'),
            **({'diagnostic_target':plan['payload']['diagnostic_target']} if plan['payload'].get('diagnostic_target') else {}),
            **({'fixed_grid':raw['execution_contract']['fixed_grid']} if raw.get('execution_contract',{}).get('fixed_grid') else {}),
            **({'material_study':raw['execution_contract']['material_study']} if raw.get('execution_contract',{}).get('material_study') else {}),
            **({'material_followup':raw['execution_contract']['material_followup']} if raw.get('execution_contract',{}).get('material_followup') else {}),
            'solver':raw['solver'],'reports':raw['reports'],'objective':raw['objective'],
            **({'temperature_sampling':raw.get('execution_contract',{}).get('temperature_sampling')} if raw.get('execution_contract',{}).get('temperature_sampling') else {}),
            'plan_id':plan['id'],'budget':{k:plan.get(k) for k in ('evaluations','iterations','trial_limit','verification_limit','seconds')}}

    def _current(self, task, identifier, *, recorded_only=False):
        if identifier not in self.plans:
            try:self.restore_plan(identifier)
            except (OSError,KeyError):raise ValueError('CURRENT_QUALIFIED_EXECUTION_PLAN_REQUIRED') from None
        plan, experiment, registry = self.plans[identifier]
        c = self.controller
        task_state = c.app.state.store.task(task)
        if plan['task'] != task or plan['session'] != task_state['session_id'] or task_state['stopped']:
            raise ValueError('EXECUTION_TASK_SESSION_MISMATCH')
        payload=execution_payload(experiment,registry)
        if plan['execution_kind']=='FIXED_BASELINE_CANDIDATE':
            payload['fixed_points']=self.fixed_pair(experiment,[p['parameters'] for p in plan['payload']['fixed_points']])
        elif plan['execution_kind']=='FIXED_POINTS':
            payload['fixed_points']=self.checked_points(experiment,[p['parameters'] for p in plan['payload']['fixed_points']],diagnostic=bool(plan['payload'].get('diagnostic_target')))
            if plan['payload'].get('diagnostic_target'):
                payload['diagnostic_target']={'native_initial':experiment.semantic_spec.design_points[0].values,'target':payload['fixed_points'][0]['parameters'],'request':plan['payload']['diagnostic_target']['request']}
        if (plan['code'] != c.code_identity() or digest(payload) != plan['sha256']
                or digest(plan['payload']) != plan['sha256']):
            raise ValueError('EXECUTION_CODE_OR_PAYLOAD_CHANGED')
        for path, expected in plan['files'].items():
            (self.versions.evidence_path(path) if plan.get('recorded_evidence_only') else self._evidence_path(path))
            if sha(path) != expected:raise ValueError('EXECUTION_EVIDENCE_OR_MODEL_CHANGED')
        self.admissions[identifier](experiment,registry)
        if plan.get('recorded_evidence_only'):
            if not recorded_only:raise ValueError('EXECUTION_VERSION_REQUIRES_APPROVED_PREFLIGHT')
            return plan,experiment,registry
        gateway = native_for(c,task,plan['session']).require(task,plan['session'])
        if experiment.native_spec.connection.endpoint != gateway.endpoint:
            raise ValueError('OWNED_MCP_ENDPOINT_CHANGED')
        if experiment.native_spec.connection.job_endpoint and experiment.native_spec.connection.job_endpoint!=self._worker_endpoint():
            raise ValueError('DEDICATED_WORKER_CHANGED')
        return plan, experiment, registry

    @staticmethod
    def scientific_contract(public):
        return {k:public[k] for k in ('fixed_points','solver','reports','objective','budget','execution_kind','temperature_sampling','diagnostic_target','fixed_grid','material_study','material_followup') if k in public}

    def prepare(self, task, identifier, seconds, *, recorded_only=False):
        # Publishing a new technical handle and reserving an approved campaign
        # must be serialized. A recovery scan may race the approval request.
        with self.lock:
            current=self.controller.app.state.reviews.current(task)['stages']['execution']
            decision=(current.get('review') or {}).get('id')
            revision=recorded_only and self.restore_plan(identifier)[0].get('execution_version_id')
            if any(run['task']==task and (run['status']=='RUNNING' or
                       not revision and decision is not None and run.get('review_id')==decision)
                       for run in self.runs.values()):
                raise ValueError('RESERVED_CAMPAIGN_EXECUTION_DRAFT_IMMUTABLE')
            return self._prepare(task,identifier,seconds,recorded_only=recorded_only)

    def _prepare(self, task, identifier, seconds, *, recorded_only):
        self.controller.app.state.reviews.require(task,'mapping')
        plan, experiment, registry = self._current(task,identifier,recorded_only=recorded_only)
        c = self.controller
        grid=(experiment.native_spec.execution_contract or {}).get('fixed_grid')
        refined=fixed_grid.has_extended_budget(grid)
        sweep=fixed_grid.is_sweep(grid)
        maximum=fixed_grid.SWEEP_MAX_SECONDS if sweep else fixed_grid.REFINEMENT_SECONDS if refined else 14400
        if (type(seconds) is not int or not 1<=seconds<=maximum
                or (refined or sweep) and seconds!=grid['wall_budget_seconds']):
            raise ValueError('BOUNDED_EXECUTION_SECONDS_REQUIRED')
        if seconds<experiment.resolved_task.task.termination.max_wall_time_seconds:
            raise ValueError('EXECUTION_TIME_BUDGET_TOO_SMALL')
        plan['seconds']=seconds
        plan['status']='PREPARED'
        self._persist_plan(plan,registry)
        public=self.public_plan(plan)
        # Reuse the same draft/review ledger, displaying the actual compiled contract.
        mapped=c.app.state.reviews.require(task,'mapping')['draft']['payload']
        content={**mapped['content'],'summary':'完整执行计划：审批后自动提交现有通用 Runner',
            'plan_id':identifier,'plan_object':plan.get('plan_object',mapped['content']['plan_object']),
            'budget':json.dumps(public['budget'],ensure_ascii=False,sort_keys=True),
            'gate':json.dumps({'solver':public['solver'],'reports':public['reports']},ensure_ascii=False,sort_keys=True),
            'verification_strategy':str(plan['verification_limit'])+' budgeted independent verification(s)',
            'compiled_contract':self.scientific_contract(public)}
        if plan.get('execution_version_id'):
            row=self.versions.get(task,plan['execution_version_id'])
            # Reuse the reviewed mapping, not its historical execution narrative.
            # Every visible execution claim comes from this version's compiler.
            current_plan=content['plan_object'];solver=public['solver'];budget=public['budget']
            objective=next(r for r in public['reports'] if r['name']==public['objective']['report'])
            content={k:content[k] for k in ('plan_id','plan_object','budget','gate','compiled_contract')}
            content.update(summary=f"本执行版本：{plan['trial_limit']}次试验，每次固定新增{solver['iterations']}步；{seconds}秒共享硬预算，独立复算{plan['verification_limit']}次。",
                mode=current_plan.get('prior','NONE'),variables=[],
                objective={'report':objective['name'],'direction':public['objective']['direction'],'unit':objective.get('unit'),
                    'definition':json.dumps({k:objective.get(k) for k in ('report_type','field_name','locations')},ensure_ascii=False)},
                scope='仅执行本版本固定点：'+json.dumps(current_plan.get('points'),ensure_ascii=False) if current_plan.get('points') else '本版本有界试验次数：'+str(plan['trial_limit']),
                constraints=['保持绑定Case/Data及原物理条件。','保持原科学Gate；失败按原机制停止。','不执行本版本计划与预算外的候选或独立复算。'],
                uncertainties=['本卡发布时尚无本版本结果；Gate是否通过须由真实求解判定。','采样有额外开销；硬预算内不保证达到合格结果。'],
                blockers=[],approval_requirement='本版本须新的第三阶段正式审批；批准后自动提交原Runner，不增加第四次审批。',
                evidence=['复用未改变的先验与映射审批。','本版本以持久化原生扫描证据编译；正式审批后刷新原生资格。'],
                mapping_reference={'draft_sha':c.app.state.reviews.require(task,'mapping')['draft']['sha'],
                    'review_id':c.app.state.reviews.require(task,'mapping')['review']['id']},
                execution_parameters={'fixed_points':plan['trial_limit'],'iterations_per_fixed_point':solver['iterations'],
                    'independent_best_recompute':plan['verification_limit'],'total_budget_seconds':seconds,'total_runs':plan['evaluations'],
                    'initialization':solver['initialization'],'temperature_sampling':public.get('temperature_sampling')},
                verification_strategy='本版本不执行独立复算。' if not plan['verification_limit'] else str(plan['verification_limit'])+'次预算内独立复算。')
            followup=public.get('material_followup')
            if followup:
                groups="、".join(followup['groups'])
                content['summary']=f"材料关联复核 {groups}。{seconds} 秒共享硬预算，单组最多 {followup['maximum_iterations']} 步。"
                source='E 组归档检查点独立重载' if followup.get('checkpoint') else '原始输入独立重载'
                content['scope']=f"仅 {groups}。{source}。伪 Courant {followup['pseudo_courant']}。"
                rejection=followup.get('resource_rejection')
                if rejection:
                    content['summary']+=f" 资源拒绝作业 {rejection['job_id']} 从未开始求解。本版沿用该版本原截止时间。"
                content['verification_strategy']='本版各组作业即为独立重载复算。' if followup['kind']=='independent_reload' else '本版仅执行 304 数值纠错。'
            content.update(execution_version_id=row['version_id'],execution_version_number=row['number'],
                base_execution_sha=row['base_execution_sha'],compile_mode='RECORDED_EVIDENCE_NO_SOLVER',
                temperature_history_scope=plan['plan_object'].get('temperature_history_scope','window'))
        c.app.state.reviews.publish(task,'execution',content,mapped['evidence_event_ids'])
        # A refreshed technical snapshot with identical scientific content reuses
        # the existing human decision; failed preflight is diagnostic, no fourth review.
        if not recorded_only and c.app.state.reviews.current(task)['stages']['execution']['status']=='REVIEWED':
            self.start(task,plan['session'],identifier)
        return public

    def dispatch(self, task, session, plan_id, call_id, *, recover=False):
        c = self.controller
        approved=c.app.state.reviews.require(task,'execution')
        run=self.runs.get(plan_id,{})
        expected_handle=run['recovery']['approval_plan_handle'] if recover else plan_id
        if (approved['draft']['payload']['content'].get('plan_id')!=expected_handle
                or recover and (approved['review']['id']!=run['review_id']
                    or approved['draft']['sha']!=run['recovery']['approval_draft_sha256'])):
            raise ValueError('APPROVED_EXECUTION_PLAN_REQUIRED')
        stored=self.restore_plan(plan_id)[0]
        followup=stored['payload']['native_spec'].get('execution_contract',{}).get('material_followup')
        plan, experiment, registry = self.restore_plan(plan_id) if recover else self._current(task,plan_id,recorded_only=bool(followup))
        if plan['session']!=session:raise ValueError('EXECUTION_TASK_SESSION_MISMATCH')
        validate_experiment(experiment,registry)
        output = c.task_output(task,plan_id)/'campaign'
        contract=experiment.native_spec.execution_contract or {}
        grid=contract.get('fixed_grid')
        def action():
            if output.exists()!=recover:raise ValueError('CAMPAIGN_ALREADY_RESERVED_NO_AUTOMATIC_REPLAY')
            current=experiment
            reuse=None
            if fixed_grid.has_extended_budget(grid):
                from .fixed_grid_reuse import qualify
                reuse=qualify(self,experiment,grid,plan['payload']['fixed_points'])
            if recover:
                from . import local_grid_recovery
                if experiment.native_spec.connection.job_endpoint!=self._worker_endpoint():
                    raise ValueError('DEDICATED_WORKER_CHANGED')
                self.versions.recorded(task,plan)
                ledger,recovered_baseline,evidence=local_grid_recovery.qualify(self,run,plan,experiment)
                current=local_grid_recovery.rebind(self,run,plan,experiment,evidence)
                try:
                    if run['deadline_utc']-time.time() < (plan['evaluations']-1)*grid['reserve_seconds_per_remaining_job']:
                        raise ValueError('EXECUTION_TIME_BUDGET_TOO_SMALL_FOR_REMAINING_GRID')
                    local_grid_recovery.record_baseline(output,ledger,recovered_baseline,evidence)
                    reuse[0]['baseline']=recovered_baseline
                    run['recovery'].update(evidence)
                    run['phase']='EXECUTING_REMAINING_POINTS'
                    with self.lock:self._save()
                    c.app.state.store.event(task,'ui.execution.baseline_reconciled',{'plan':plan_id,**evidence})
                except BaseException:
                    native_for(c,task,session).close()
                    raise
            remaining=plan['seconds']
            if run.get('deadline_utc'):remaining=min(remaining,run['deadline_utc']-time.time())
            # OwnedNative takes bounded integer seconds. Round down so preflight
            # consumption never extends the original approved hard deadline.
            remaining=math.floor(remaining)
            if remaining < 1:raise ValueError('EXECUTION_TIME_BUDGET_EXHAUSTED')
            if not recover:output.mkdir()
            deadline=time.monotonic()+remaining
            native=native_for(c,task,session)
            if fixed_grid.is_sweep(grid):
                native.reserve_runtime(remaining, maximum=fixed_grid.SWEEP_MAX_SECONDS)
            else:
                native.reserve_runtime(remaining)
            # The validated campaign has a finite monotonic deadline.
            state = {'trials':int(recover),'verification':0,'failed':False,'names':{'baseline'} if recover else set()}
            def guard():
                current_review=c.app.state.reviews.require(task,'execution')
                if (current_review['review']['id']!=approved['review']['id'] or
                        current_review['draft']['sha']!=approved['draft']['sha'] or
                        current_review['draft']['payload']['content'].get('plan_id')!=expected_handle):
                    raise FluentStateUncertainError('SCIENTIFIC_PLAN_CHANGED_DURING_EXECUTION')
                if c.app.state.store.task(task)['stopped'] or state['failed']:
                    raise FluentStateUncertainError('Execution stopped after task stop or failure')
                if time.monotonic()>=deadline:raise FluentStateUncertainError('EXECUTION_TIME_BUDGET_EXHAUSTED')
                validate_experiment(current,registry)
            def factory(spec,path):
                from dsh_fluent.controller import FluentJobController
                inner = FluentJobController(spec,path,campaign_spec=current.semantic_spec,
                    execution_context=(current,registry)) if spec.connection.job_endpoint else FluentExperimentRunner(spec,path,execution_context=(current,registry))
                if spec.connection.job_endpoint:
                    inner.campaign_deadline = deadline
                class BudgetedRunner:
                    async def open_session(self):guard();return await inner.open_session()
                    async def close_session(self):return await inner.close_session()
                    async def evaluate_point(self,parameters,*,name,artifact_stem=None):
                        guard()
                        kind = 'verification' if name=='independent-best-verification' else 'trials'
                        limit = plan['verification_limit'] if kind=='verification' else plan['trial_limit']
                        if state[kind]>=limit or name in state['names']:
                            state['failed']=True
                            raise FluentStateUncertainError('Trial/verification budget exhausted; no retry')
                        state[kind]+=1;state['names'].add(name)
                        c.app.state.store.event(task,'ui.execution.submitted',{'plan':plan_id,'name':name,
                            'parameters':parameters,'kind':kind,'iteration_limit':spec.solver.iterations})
                        try:
                            value=await inner.evaluate_point(parameters,name=name,artifact_stem=artifact_stem)
                            guard()
                            from dsh_fluent.validity import evaluate_result_gate
                            gate=evaluate_result_gate(spec,value)
                            if hasattr(inner,'mark_gated'):inner.mark_gated(name,gate.to_dict())
                            saved=(spec.execution_contract or {}).get('native_basic_artifacts',{}).get(name)
                            if saved:
                                case=safe_path(c.workspace,saved,exists=True)
                                data=safe_path(c.workspace,str(case)[:-7]+'.dat.h5',exists=True)
                                value['saved_case_data']={'case':str(case),'case_sha256':sha(case),
                                    'data':str(data),'data_sha256':sha(data)}
                            if fixed_grid.is_sweep(grid):
                                if not fixed_grid.evidence_complete(value):
                                    raise ValueError('SWEEP_POINT_EVIDENCE_INCOMPLETE')
                            elif grid:
                                complete=fixed_grid.evidence_complete(value)
                                if not complete or not gate.passed and (
                                        kind=='verification' or name in fixed_grid.BASELINES
                                        or not fixed_grid.temperature_only_failure(value,gate,spec)):
                                    state['failed']=True
                                if kind=='verification' and not complete:
                                    raise ValueError('INDEPENDENT_VERIFICATION_EVIDENCE_INCOMPLETE')
                            elif not gate.passed and not (followup and followup['kind']=='independent_reload'):state['failed']=True
                            c.app.state.store.event(task,'ui.execution.result',{'name':name,'gate':gate.to_dict()})
                            return value
                        except BaseException:
                            state['failed']=True
                            raise
                    def __getattr__(self,name):return getattr(inner,name)
                return BudgetedRunner()
            try:
                if plan['execution_kind']=='FIXED_POINTS':
                    options={'deadline':deadline} if grid else {}
                    if reuse:options['reuse']=reuse
                    result=asyncio.run(self._run_points(current,output,registry,plan,factory,**options))
                elif plan['execution_kind']=='FIXED_BASELINE_CANDIDATE':
                    result=asyncio.run(self._run_fixed_pair(experiment,output,registry,plan['payload']['fixed_points'],factory))
                else:
                    result=asyncio.run(run_resolved_optimization(experiment,output,registry,native_runner_factory=factory))
                (output/'development-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
                c.app.state.store.event(task,'ui.execution.finished',{'plan':plan_id,'output':str(output),
                    'best_status':result.get('best_status'),'solver_completed':bool(result.get('solved_points',result.get('solved_trials',0)))})
                # The complete native arrays remain in the persistent Job/results,
                # not in the model's context window or the event projection.
                summary={k:v for k,v in result.items() if k not in {'points','trials','best_trial'}}
                summary['points']=[{k:v for k,v in row.items() if k in {'name','objective_value','reports','diagnostic_reports',
                    'parameters','gate','status','qualification','saved_case_data','solver_diagnostics','elapsed_seconds',
                    'tavg_K','iterations_actual','historical_provenance'}} for row in result.get('points',[])]
                return {'output':str(output),'summary':summary}
            finally:
                # A lost Controller transport must not terminate a Job that the
                # independent Worker is still executing against this owned MCP.
                actual=self.status(task,plan_id)
                if not any(j.get('worker_state') in {'CREATED','RUNNING'} for j in actual.get('jobs',[])):
                    native_for(c,task,session).close()
        # Reserve the whole campaign including independent verification before any solve.
        return c.operations.execute(task,call_id,'campaign:'+plan_id,{'plan':plan['sha256']},action,
            iterations=plan['iterations'],iteration_limit=plan['iterations'],resume_campaign=recover)

    @staticmethod
    async def _run_fixed_pair(experiment, output, registry, points, factory):
        """Use the existing semantic adapter/Runner/Gate for exactly two points.

        No optimizer, independent re-solve or automatic retry. A failed baseline
        prevents candidate execution. The prepared plan must pass independent
        scientific qualification before this entry is reached.
        """
        from dsh_fluent.experiment_orchestrator import MappingRunnerAdapter
        from dsh_fluent.validity import evaluate_result_gate
        from dsh_fluent.history import atomic_json
        validate_experiment(experiment,registry)
        checked=ExecutionBroker.fixed_pair(experiment,[p['parameters'] for p in points])
        if points!=checked:raise ValueError('FIXED_POINT_IDENTITIES_CHANGED')
        atomic_json(output/'fixed-points.json',points)
        records=await ExecutionBroker._point_records(experiment,output,registry,points,factory)
        passed=len(records)==2 and all(row['gate']['passed'] for row in records)
        return {'execution_kind':'FIXED_BASELINE_CANDIDATE','optuna_executed':False,
            'solved_points':len(records),'points':records,'pair_gate_passed':passed,
            'independent_verification':'NOT_RUN_NOT_IN_THIS_BUDGET','best_status':'NOT_INDEPENDENTLY_VERIFIED'}


    @staticmethod
    async def _point_records(experiment,output,registry,points,factory,*,can_start=None,historical=None):
        """Shared fixed-design evaluation using the original adapter and Gate."""
        from dsh_fluent.experiment_orchestrator import MappingRunnerAdapter
        from dsh_fluent.validity import evaluate_result_gate
        from dsh_fluent.history import atomic_json
        runner=MappingRunnerAdapter(experiment.semantic_spec,output,native_spec=experiment.native_spec,
            resolved_task=experiment.resolved_task,registry=registry,native_runner_factory=factory)
        records=[]
        contract=getattr(experiment.native_spec,'execution_contract',None) or {}
        independent_reloads=(fixed_grid.is_sweep(contract.get('fixed_grid'))
                             or contract.get('material_followup',{}).get('kind')=='independent_reload')
        historical=historical or {}
        remaining=sum(p['name'] not in historical for p in points)
        try:
            await runner.open_session()
            for i,point in enumerate(points):
                if point['name'] in historical:
                    records.append(historical[point['name']])
                    continue
                if can_start and not can_start(remaining+1):
                    break
                remaining-=1
                result=await runner.evaluate_point(point['parameters'],name=point['name'],artifact_stem=f'point-{i:04d}')
                gate=evaluate_result_gate(experiment.semantic_spec,result)
                row={**result,'name':point['name'],'gate':gate.to_dict()}
                if historical:
                    temperatures=(result.get('diagnostic_capture') or {}).get('history',{}).get('records',[])
                    row['tavg_K']=temperatures[-1]['reports']['heater_avg_temperature'] if temperatures else None
                if can_start:
                    if not fixed_grid.evidence_complete(result):
                        row['qualification']='EVIDENCE_INCOMPLETE'
                    elif gate.passed:
                        row['qualification']='PASS'
                    elif point['name'] not in fixed_grid.BASELINES and fixed_grid.temperature_only_failure(result,gate,experiment.semantic_spec):
                        row['qualification']='TEMPERATURE_STABILITY_FAIL'
                    else:
                        row['qualification']='FAIL'
                records.append(row)
                atomic_json(output/'point_results'/f'point-{i:04d}.json',row)
                if not independent_reloads and row.get('qualification','PASS' if gate.passed else 'FAIL') not in {'PASS','TEMPERATURE_STABILITY_FAIL'}:break
        finally:
            await runner.close_session()
        return records
