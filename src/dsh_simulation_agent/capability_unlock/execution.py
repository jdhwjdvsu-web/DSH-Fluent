"""Development admission/lease around the existing resolved optimizer, never a Runner.

Only a trusted qualification producer may call stage_qualified with compiled objects.
Neither HTTP nor Agent tools accept a caller's qualification flags or sealed approval.
This run has no qualified current-model producer output; plans therefore remain absent.
"""
import asyncio
from contextlib import contextmanager
from dataclasses import replace
import json
import math
from pathlib import Path
import threading
import time
from uuid import uuid4

from dsh_fluent.execution_approval import execution_payload, seal_execution, require_execution_approval
from dsh_fluent.experiment_orchestrator import run_resolved_optimization
from dsh_fluent.runner import FluentExperimentRunner, FluentStateUncertainError
from .authorization import digest, sha, safe_path


class ExecutionBroker:
    def __init__(self, controller):
        self.controller = controller
        self.plans = {}
        self.lock = threading.RLock()
        self.runs = {}
        self.run_file = controller.workspace/'development-executions.json'
        if self.run_file.exists():
            self.runs = json.loads(self.run_file.read_text(encoding='utf-8'))
            for run in self.runs.values():
                if run['status']=='RUNNING':run['status']='RECOVERY_REQUIRED_NO_AUTOMATIC_RETRY'

    def _save(self):
        from dsh_fluent.history import atomic_json
        atomic_json(self.run_file,self.runs)

    def _worker_endpoint(self):
        """Accept only the separately launched, protected, source-bound local Worker.

        This is maintenance launcher output, outside the Agent checkout, not a
        tool argument. Job/Runner code and Job persistence remain the original ones.
        """
        import psutil
        c=self.controller;path=c.root.parent/'worker-runtime.json'
        raw=json.loads(path.read_text(encoding='utf-8'))
        proc=psutil.Process(raw['pid'])
        if (Path(raw['source']).resolve()!=c.root.resolve() or
                abs(proc.create_time()-raw['create_time'])>.01 or
                Path(proc.exe()).resolve()!=Path(raw['python']).resolve() or
                proc.cmdline()!=raw['command'] or
                Path(raw['jobs_root']).resolve()!=c.root.parent/'jobs' or
                raw['endpoint']!='http://127.0.0.1:'+str(raw['port'])+'/mcp'):
            raise ValueError('DEDICATED_WORKER_IDENTITY_MISMATCH')
        safe_path(c.root.parent,path,exists=True)
        for rel,expected in raw['source_files'].items():
            p=safe_path(c.root,c.root/rel,exists=True)
            if sha(p)!=expected:raise ValueError('DEDICATED_WORKER_SOURCE_CHANGED')
        return raw['endpoint']

    def compile_basic(self,task,session,snapshot_id,proposal,candidate,seconds):
        """Closed trusted producer into the existing compiler and stage_qualified."""
        from dsh_fluent.position_qualification import admit_basic
        from dsh_fluent.perforated_wall_position import FIELDS, transform
        from dsh_fluent.parameter_rules import resolve_parameters
        from dsh_fluent.metric_catalog import resolve_metrics
        from dsh_fluent.capability_registry import CapabilityRegistry
        from dsh_fluent.task_schema import SimulationTaskObject
        from dsh_fluent.mapping_schema import ResolvedTaskObject, ResolvedVariable, VariableBinding
        from dsh_fluent.experiment_orchestrator import compile_resolved_experiment
        c=self.controller;gateway=c.native.require(task,session)
        entry=getattr(c.native,'basic_records',{}).get(snapshot_id)
        if not entry:raise ValueError('CURRENT_SERVER_NATIVE_BASIC_SNAPSHOT_REQUIRED')
        def admit(*unused):
            value=admit_basic(entry['folder'],allowed_root=c.workspace,task_id=task,session_id=session,
                code_sha256=c.code_identity(),generation=gateway.generation,trusted_receipts=entry['hashes'])
            binding=value['adapter']['native_evidence_binding']
            resources=c.resources(task)
            if (binding['resource_sha256']!=digest({k:sha(p) for k,p in resources.items() if p})
                    or time.time()-json.loads((Path(entry['folder'])/'native-basic.json').read_text())['observed_at']>1800):
                raise ValueError('NATIVE_BASIC_RESOURCE_OR_FRESHNESS_CHANGED_RECOLLECT')
            return value
        admitted=admit();profile=admitted['profile'];sig=profile['signature']
        params={p.key:p for p in resolve_parameters(sig)};metrics={m.key:m for m in resolve_metrics(sig)}
        registry=CapabilityRegistry(profile,params,metrics)
        # The generic registry's strict polygon text must not misrepresent this
        # explicitly selected native-basic branch. No registration/admit rules change.
        registry._capabilities={k:(replace(v,required_model_capabilities=('native_basic_35_point_point','four_linked_position_components'),
            assumptions=('Fluent native tagging is required; enhanced per-hole mapping is NOT_VERIFIED',))
            if any(params[i].native_control and params[i].native_control.get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1'
                   for i in v.available_parameter_ids) else v) for k,v in registry._capabilities.items()}
        intent=SimulationTaskObject.model_validate(proposal)
        if (intent.termination.max_trials!=2 or intent.termination.max_wall_time_seconds>seconds
                or intent.solver_requirements.iteration_extension_policy
                or intent.solver_requirements.initialization=='none' or len(intent.variables)!=4
                or intent.solver_requirements.thermal_guard or not intent.solver_requirements.residual_thresholds
                or not intent.solver_requirements.mass_balance_required):
            raise ValueError('TWO_POINT_FRESH_INITIALIZATION_RESIDUAL_MASS_AND_TIME_BUDGET_REQUIRED')
        target=metrics.get(intent.objective.metric_key)
        if (target is None or target.report_type!='surface-areaavg' or target.field_name!='temperature'
                or target.locations!=('wall-liner',) or target.unit!='K' or intent.objective.unit!='K'
                or intent.objective.direction!='minimize'):
            raise ValueError('EXACT_WALL_LINER_MEAN_STATIC_TEMPERATURE_K_REQUIRED')
        if not any(m.key in intent.diagnostic_metric_keys and m.report_type=='surface-facetmax'
                   and m.field_name=='temperature' and m.locations==('wall-liner',) and m.unit=='K' for m in metrics.values()):
            raise ValueError('WALL_LINER_MAX_STATIC_TEMPERATURE_DIAGNOSTIC_REQUIRED')
        position={p.native_control['field']:p for p in params.values() if p.native_control
                  and p.native_control.get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1'}
        if set(position)!=set(FIELDS) or {v.id for v in intent.variables}!=set(FIELDS):
            raise ValueError('USE_EXACT_FOUR_POSITION_COMPONENT_IDS')
        resolved=[]
        for v in intent.variables:
            p=position[v.id]
            if v.unit!=p.unit or v.initial_value!=p.default_value or v.minimum is None or v.maximum is None:
                raise ValueError('POSITION_UNIT_OR_CURRENT_INITIAL_VALUE_MISMATCH')
            p.validate_display_value(v.minimum,v.id);p.validate_display_value(v.maximum,v.id)
            resolved.append(ResolvedVariable(intent=v,executable=True,binding=VariableBinding(variable_id=v.id,
                classification='DIRECT',classification_reason='Current native-basic source receipt; enhanced mapping NOT_VERIFIED',
                candidate_parameter_ids=[p.key],confidence=1)))
        rt=ResolvedTaskObject(task=intent,variables=resolved,executable=True,capability_registry_version=registry.version)
        point0={v.id:v.initial_value for v in intent.variables}
        # Pure coordinate validation only; no import, native tagging or candidate PASS.
        transform(admitted['adapter'],candidate)
        template={'connection':{'job_endpoint':self._worker_endpoint(),
            'connect_kwargs':{'precision':'double','processor_count':2,'ui_mode':'no_gui','cleanup_on_exit':True,'start_timeout':180},
            'connect_timeout_seconds':240,'solve_timeout_seconds':seconds,'client_timeout_seconds':60,'tool_timeout_seconds':120},
            'optimization':{'max_attempts_per_trial':1,'trial_timeout_seconds':seconds/2,'heartbeat_seconds':2}}
        experiment=compile_resolved_experiment(template,profile,rt,registry,gateway.endpoint,task_id=task)
        pair=self.fixed_pair(experiment,[point0,candidate])
        output=c.workspace/'execution-artifacts'/uuid4().hex;output.mkdir(parents=True)
        artifact_paths={p['name']:str(output/(p['name']+'.cas.h5')) for p in pair}
        def bind(spec):
            contract={**spec.execution_contract,'execution_context_mode':'FRESH_CONTROLLED','native_basic_artifacts':artifact_paths,
                'native_basic_fixed_points':{p['name']:{position[k].key:v for k,v in p['parameters'].items()} for p in pair}}
            return replace(spec,connection=replace(spec.connection,reuse_existing_session=True),execution_contract=contract)
        experiment=replace(experiment,semantic_spec=bind(experiment.semantic_spec),native_spec=bind(experiment.native_spec))
        def evidence(*unused):
            value=admit();a=value['artifacts']
            return {'mapping':a['position-adapter.json'],'objective':a['profile.json'],'numerics':a['native-raw.json'],
                    'model_ready':a['native-basic.json'],'native_marking':a['native-raw.json']}
        return self.stage_qualified(task,experiment,registry,independent_admission=evidence,fixed_points=[point0,candidate])

    def start(self, task, session, grant_id):
        with self.lock:
            c = self.controller
            g = c.grants.check(grant_id,task,session,'trial')
            if g['payload']['level']!='E':raise ValueError('EXECUTION_GRANT_REQUIRED')
            self._current(task,g['payload']['contract']['execution_plan'])
            self._require_execution_lease(task,session,g)
            if grant_id in self.runs:return dict(self.runs[grant_id])
            run={'task':task,'session':session,'grant':grant_id,'status':'RUNNING'}
            self.runs[grant_id]=run;self._save()
            def worker():
                try:
                    result=self.dispatch(task,session,grant_id,'campaign-'+grant_id)
                    run.update(status='FINISHED',result=result)
                except BaseException as exc:
                    run.update(status='FAILED_REQUIRES_REVIEW',error=str(exc)[:2000])
                    c.app.state.store.event(task,'ui.execution.failed',{'grant':grant_id,'error':run['error']})
                finally:
                    with self.lock:self._save()
            threading.Thread(target=worker,name='development-'+grant_id,daemon=True).start()
            return dict(run)

    def stop(self):
        for grant,run in self.runs.items():
            if run['status']=='RUNNING':self.controller.grants.revoke(grant,run['task'])

    def _require_execution_lease(self,task,session,grant):
        native=self.controller.native
        with native.lock:
            native._live_lease(task,session)
            lease=native.lease
            if (lease['level']!='E' or lease['grant']!=grant['id']
                    or lease['deadline']!=grant['approved']+grant['payload']['budget']['seconds']):
                raise ValueError('EXACT_APPROVED_E_LEASE_REQUIRED')

    @contextmanager
    def approval_lease(self,task,session,grant):
        """Shared button/chat approval hook, no Job or solver side effect.

        Caller owns Grants.lock; network preflight precedes native.lock. Commit
        holds native.lock so expiry and approval have a single ordered outcome.
        """
        from .tools import verified_lease_authority
        c=self.controller;contract=grant['payload']['contract']
        if not {'execution_plan','compiled_payload_sha256','reviews'}<=contract.keys():
            raise ValueError('QUALIFIED_E_PLAN_AND_LIVE_LEASE_REQUIRED')
        plan,_,_=self._current(task,contract['execution_plan'])
        if (plan['session']!=session or grant['payload']['level']!='E'
                or contract['compiled_payload_sha256']!=plan['sha256']
                or contract['reviews']!=c.app.state.reviews.current(task)['review_chain_sha256']
                or grant['payload']['files']!=plan['files']):
            raise ValueError('E_HANDOFF_CURRENT_PLAN_AND_REVIEWS_REQUIRED')
        version=c.native.probe_lease(task,session)
        def guard():
            authority=verified_lease_authority(c,task,session,grant['id'],'trial')
            if contract['reviews']!=c.app.state.reviews.current(task)['review_chain_sha256']:
                raise ValueError('E_LEASE_REVIEW_CHAIN_CHANGED')
            return authority
        with c.native.lock:
            c.native._live_lease(task,session)
            if c.native.lease_version!=version:raise ValueError('E_HANDOFF_LIVE_LEASE_CHANGED')
            try:
                yield
                current=c.grants.check(grant['id'],task,session,'trial')
                authority=guard()
                lease=c.native.bind_live_lease(authority,guard,version=version)
                c.app.state.store.event(task,'ui.execution.lease_handoff',{'grant':grant['id'],
                    'plan':plan['id'],'plan_sha256':plan['sha256'],'lease':lease['lease'],'solver_started':False})
            except BaseException as exc:
                # A database commit crossing expiry cannot become runnable.
                # Preserve the approved+revoked row, never erase/reissue it.
                current=c.grants.get(grant['id'])
                if not grant['approved'] and current['approved']:
                    c.grants.revoke(grant['id'],task,session)
                    c.app.state.store.event(task,'ui.execution.lease_handoff_failed',{
                        'grant':grant['id'],'error':str(exc)[:500],'approval_compensated_by_revocation':True,
                        'solver_started':False})
                    c.native.close()
                raise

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

    def stage_qualified(self, task, experiment, registry, *, independent_admission, fixed_points=None):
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
        if experiment.execution_approval is not None:
            raise ValueError('OLD_EXECUTION_APPROVAL_REJECTED')
        basic=bool(spec.parameters) and all((p.native_control or {}).get('qualification',{}).get('policy')=='FLUENT_NATIVE_BASIC.v1' for p in spec.parameters)
        if spec.connection.job_endpoint and (not basic or spec.connection.job_endpoint!=self._worker_endpoint()):
            raise ValueError('DEDICATED_SOURCE_BOUND_WORKER_REQUIRED')
        if (spec.solver.iteration_extension_policy or (spec.solver.combustion_preset and not (basic and fixed_points)) or
                (spec.optimization and spec.optimization.max_attempts_per_trial != 1)
                or (fixed_points is None and not spec.optimization)):
            raise ValueError('FIXED_ITERATIONS_AND_NO_RETRY_REQUIRED_FOR_DEVELOPMENT_LEASE')
        if not spec.connection.disconnect_on_exit or not spec.connection.reuse_existing_session:
            raise ValueError('EXPLICIT_OWNED_SESSION_AND_CLEANUP_REQUIRED')
        kwargs = spec.connection.connect_kwargs
        if kwargs.get('processor_count') != 2 or kwargs.get('product_version') != '26.1':
            raise ValueError('APPROVED_DEVELOPMENT_RESOURCE_CLASS_REQUIRED')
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
        if pair and not {'model_ready','native_marking'}<=evidence.keys():
            raise ValueError('CURRENT_MODEL_READY_AND_NATIVE_MARKING_EVIDENCE_REQUIRED')
        files = {p:sha(p) for p in resources.values() if p}
        for path in evidence.values():
            if not isinstance(path,(str,Path)):
                raise ValueError('QUALIFICATION_ARTIFACT_PATH_REQUIRED_NOT_PASS_FLAG')
            path = str(safe_path(c.workspace, path, exists=True))
            files[path] = sha(path)
        trials = experiment.resolved_task.task.termination.max_trials
        if not experiment.resolved_task.variables or not 1 <= trials <= 100:
            raise ValueError('BOUNDED_VARIABLE_OPTIMIZATION_REQUIRED')
        if pair and trials!=2:
            raise ValueError('FIXED_PAIR_TASK_BUDGET_MUST_BE_TWO')
        if not pair and experiment.semantic_spec.optimization.target_trials != trials:
            raise ValueError('TRIAL_BUDGET_MISMATCH')
        payload = execution_payload(experiment, registry)
        if pair:payload['fixed_points']=pair
        if basic:
            for p in (spec.execution_contract or {}).get('native_basic_artifacts',{}).values():
                candidate=safe_path(c.workspace,p)
                if candidate.exists() or Path(str(candidate)[:-7]+'.dat.h5').exists():
                    raise ValueError('NATIVE_BASIC_OUTPUT_MUST_BE_NEW')
        identifier = 'execution-' + uuid4().hex
        plan = {'id':identifier,'task':task,'session':current['session_id'],
                'payload':payload,'sha256':digest(payload),'files':files,
                'evaluations':2 if pair else trials+1,'trial_limit':2 if pair else trials,'verification_limit':0 if pair else 1,
                'iterations':(2 if pair else trials+1)*spec.solver.iterations,
                'execution_kind':'FIXED_BASELINE_CANDIDATE' if pair else 'OPTIMIZATION_WITH_VERIFICATION',
                'code':c.code_identity(),'status':'QUALIFIED_NOT_APPROVED'}
        self.plans[identifier] = (plan, experiment, registry)
        c.app.state.store.event(task,'ui.execution.qualified',plan)
        return plan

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
            'solver':raw['solver'],'reports':raw['reports'],'objective':raw['objective'],
            'enhanced_geometry_analysis':'UNKNOWN','per_hole_mapping_verification':'NOT_VERIFIED'}

    def _current(self, task, identifier):
        if identifier not in self.plans:
            raise ValueError('CURRENT_QUALIFIED_EXECUTION_PLAN_REQUIRED')
        plan, experiment, registry = self.plans[identifier]
        c = self.controller
        task_state = c.app.state.store.task(task)
        if plan['task'] != task or plan['session'] != task_state['session_id'] or task_state['stopped']:
            raise ValueError('EXECUTION_TASK_SESSION_MISMATCH')
        payload=execution_payload(experiment,registry)
        if plan['execution_kind']=='FIXED_BASELINE_CANDIDATE':
            payload['fixed_points']=self.fixed_pair(experiment,[p['parameters'] for p in plan['payload']['fixed_points']])
        if (plan['code'] != c.code_identity() or digest(payload) != plan['sha256']
                or digest(plan['payload']) != plan['sha256']):
            raise ValueError('EXECUTION_CODE_OR_PAYLOAD_CHANGED')
        for path, expected in plan['files'].items():
            safe_path(c.workspace,path,exists=True)
            if sha(path) != expected:raise ValueError('EXECUTION_EVIDENCE_OR_MODEL_CHANGED')
        gateway = c.native.require(task,plan['session'])
        if experiment.native_spec.connection.endpoint != gateway.endpoint:
            raise ValueError('OWNED_MCP_ENDPOINT_CHANGED')
        if experiment.native_spec.connection.job_endpoint and experiment.native_spec.connection.job_endpoint!=self._worker_endpoint():
            raise ValueError('DEDICATED_WORKER_CHANGED')
        return plan, experiment, registry

    def prepare(self, task, identifier, seconds):
        plan, experiment, registry = self._current(task,identifier)
        c = self.controller
        state = c.app.state.reviews.current(task)
        if any(state['stages'][s]['status']!='REVIEWED' for s in ('prior','mapping')):
            raise ValueError('PRIOR_AND_MAPPING_REVIEW_REQUIRED')
        draft = state['stages']['execution']['draft']
        if not draft or state['stages']['execution']['status']=='STALE':
            raise ValueError('CURRENT_EXECUTION_REVIEW_REQUIRED')
        if draft['payload']['content'].get('blockers'):
            raise ValueError('EXECUTION_DRAFT_HAS_BLOCKERS')
        if type(seconds) is not int or not 1 <= seconds <= 14400:
            raise ValueError('BOUNDED_EXECUTION_SECONDS_REQUIRED')
        contract = {'case':experiment.native_spec.connection.baseline_sha256,
                    'data':c.resources(task).get('data'), 'mapping':plan['payload']['resolved_task'],
                    'objective':plan['payload']['native_spec']['objective'],
                    'gate':plan['payload']['gate_version'],'solver':plan['payload']['native_spec']['solver'],
                    'reviews':state['review_chain_sha256'],'verification':{'limit':plan['verification_limit'],'included_in_budget':True},
                    'execution_plan':identifier,'compiled_payload_sha256':plan['sha256'],
                    'evaluation_limit':plan['evaluations'],'full_execution_payload':plan['payload'],
                    'stop_on_failure':True,'independent_qualification_files':plan['files']}
        return c.grants.prepare(task,plan['session'],'E',plan['files'],['trial','verification'] if plan['verification_limit'] else ['trial'],
            {'operations':1,'seconds':seconds,'iterations':plan['iterations']},contract=contract)

    def dispatch(self, task, session, grant_id, call_id):
        c = self.controller
        grant = c.grants.check(grant_id,task,session,'trial')
        contract = grant['payload']['contract']
        plan, experiment, registry = self._current(task,contract['execution_plan'])
        if (contract['compiled_payload_sha256'] != plan['sha256'] or
                contract['reviews'] != c.app.state.reviews.current(task)['review_chain_sha256']):
            raise ValueError('EXECUTION_PLAN_OR_REVIEWS_CHANGED')
        # Only the external human approval recorded by Grants can reach this seal.
        approval = seal_execution(experiment,registry,approval_id=grant_id,
                                  approved_by=grant['actor'],mode='V3_APPROVED')
        approved = replace(experiment,execution_approval=approval)
        require_execution_approval(approved,registry)
        output = c.task_output(task,grant_id)/'campaign'
        def action():
            if output.exists():raise ValueError('CAMPAIGN_ALREADY_RESERVED_NO_AUTOMATIC_REPLAY')
            output.mkdir()
            remaining = grant['approved']+grant['payload']['budget']['seconds']-time.time()
            if remaining <= 0:raise ValueError('EXECUTION_TIME_BUDGET_EXHAUSTED')
            # Approval already atomically transferred the existing live lease.
            # Dispatch may neither revive it nor restart its approved clock.
            self._require_execution_lease(task,session,grant)
            state = {'trials':0,'verification':0,'failed':False,'names':set()}
            def guard():
                c.grants.check(grant_id,task,session,'trial')
                if c.app.state.store.task(task)['stopped'] or state['failed']:
                    raise FluentStateUncertainError('Execution stopped after task stop or failure')
                if c.app.state.reviews.current(task)['review_chain_sha256'] != contract['reviews']:
                    raise FluentStateUncertainError('Review chain changed; new approval required')
                require_execution_approval(approved,registry)
            def factory(spec,path):
                from dsh_fluent.controller import FluentJobController
                inner = FluentJobController(spec,path,campaign_spec=approved.semantic_spec,
                    execution_context=(approved,registry)) if spec.connection.job_endpoint else FluentExperimentRunner(spec,path,execution_context=(approved,registry))
                class Lease:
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
                        c.app.state.store.event(task,'ui.execution.submitted',{'grant':grant_id,'name':name,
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
                            if not gate.passed:state['failed']=True
                            c.app.state.store.event(task,'ui.execution.result',{'name':name,'gate':gate.to_dict()})
                            return value
                        except BaseException:
                            state['failed']=True
                            raise
                    def __getattr__(self,name):return getattr(inner,name)
                return Lease()
            try:
                if plan['execution_kind']=='FIXED_BASELINE_CANDIDATE':
                    result=asyncio.run(self._run_fixed_pair(approved,output,registry,plan['payload']['fixed_points'],factory))
                else:
                    result=asyncio.run(run_resolved_optimization(approved,output,registry,native_runner_factory=factory))
                (output/'development-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
                c.app.state.store.event(task,'ui.execution.finished',{'grant':grant_id,'output':str(output),
                    'best_status':result.get('best_status'),'solver_completed':True})
                # The complete native arrays remain in the persistent Job/results,
                # not in the model's context window or the event projection.
                summary={k:v for k,v in result.items() if k!='points'}
                summary['points']=[{k:v for k,v in row.items() if k in {'name','objective_value','reports','diagnostic_reports',
                    'parameters','gate','status','saved_case_data','solver_diagnostics','elapsed_seconds'}} for row in result.get('points',[])]
                return {'output':str(output),'summary':summary}
            finally:c.native.close()
        # Reserve the whole campaign including independent verification before any solve.
        return c.grants.execute(grant_id,task,session,'trial',call_id,{'plan':plan['sha256']},action,
                                iterations=plan['iterations'])

    @staticmethod
    async def _run_fixed_pair(experiment, output, registry, points, factory):
        """Use the existing semantic adapter/Runner/Gate for exactly two points.

        No optimizer, independent re-solve or automatic retry. A failed baseline
        prevents candidate execution. This entry is reached only by the bound
        server approval/lease above, not by accepting an Agent's PASS flag.
        """
        from dsh_fluent.experiment_orchestrator import MappingRunnerAdapter
        from dsh_fluent.validity import evaluate_result_gate
        from dsh_fluent.history import atomic_json
        approval=require_execution_approval(experiment,registry)
        checked=ExecutionBroker.fixed_pair(experiment,[p['parameters'] for p in points])
        if points!=checked:raise ValueError('FIXED_POINT_IDENTITIES_CHANGED')
        atomic_json(output/'execution_approval.json',approval.model_dump(mode='json'))
        atomic_json(output/'fixed-points.json',points)
        runner=MappingRunnerAdapter(experiment.semantic_spec,output,native_spec=experiment.native_spec,
            resolved_task=experiment.resolved_task,registry=registry,native_runner_factory=factory,execution_approval=approval)
        records=[]
        try:
            await runner.open_session()
            for i,point in enumerate(points):
                result=await runner.evaluate_point(point['parameters'],name=point['name'],artifact_stem=f'point-{i:04d}')
                gate=evaluate_result_gate(experiment.semantic_spec,result)
                row={**result,'name':point['name'],'gate':gate.to_dict()}
                records.append(row)
                atomic_json(output/'point_results'/f'point-{i:04d}.json',row)
                if not gate.passed:break
        finally:
            await runner.close_session()
        passed=len(records)==2 and all(row['gate']['passed'] for row in records)
        return {'execution_kind':'FIXED_BASELINE_CANDIDATE','optuna_executed':False,
            'solved_points':len(records),'points':records,'pair_gate_passed':passed,
            'independent_verification':'NOT_RUN_NOT_IN_THIS_BUDGET','best_status':'NOT_INDEPENDENTLY_VERIFIED'}
