"""Compose accepted Web tools, P3 sandbox, P4 replay and native domain adapters."""
import json
from pathlib import Path
from uuid import uuid4

from jsonschema import Draft202012Validator, ValidationError
from ..ui_v05.tools import WorkbenchTools
from ..tools import obj, STRING
from ..p3.tools import P3Tools
from ..p3.validation import run_check, source_hash
from ..p4.execution import run_adapter
from .resources import sha, safe_path, digest
from .native import discovery
from . import material_study_review


G={}



EXTRA=[
 ('capability_operations','Discover registered tool schemas and native operation IDs offline.',obj()),
 ('fluent_environment','Discover local installations and process presence without attaching or launching.',obj()),
 ('fluent_tools','Discover platform schemas offline; when connected also return actual installed MCP read schemas. Never launch Fluent for discovery.',obj()),
 ('fluent_connect','Connect and load the selected independent experiment copy. Optional seconds sets a finite connection/inspection runtime reservation (default 600, maximum 14400), not a hard scientific campaign limit. The separately reviewed simulation_prepare plan sets its own shared campaign seconds.',obj({'seconds':{'type':'integer','minimum':1,'maximum':14400}})),
 ('fluent_research','Read current native Fluent state using the installed schema. Safe schema failures are recoverable.',obj({**G,'operation':STRING,'arguments':{'type':'object'}},['operation','arguments'])),
 ('fluent_report_diagnose','Inspect native report metadata and preserve diagnostics without computing or changing reports.',obj()),
 ('fluent_native_basic_inspect','Collect current 35-hole state, units and numerical settings. No solve; scientific qualification remains independent.',obj()),
 ('fluent_native_marking_inspect','Read-only bounded native Tagged Face metadata/surface/tag_export observations. associate collects fresh native surface/tag vectors, joins marked polygons bijectively to actual bound Case topology face IDs and independently validates 35 holes on both sides using the existing deterministic decomposition. No row/array order IDs, marking/mesh changes or solver. Baseline marking verification is not nonzero position qualification or CFD validity. tag_export only writes fixed observation evidence.',obj({**G,'phase':{'enum':['metadata','surface','tag_export','associate']}},['phase'])),
 ('fluent_initialization_diagnose','Read-only exact initialization prerequisites, current defaults/options, active standard/hybrid commands, data validity and main iteration counter. Produces server-owned snapshot hashes and prerequisite diagnostics; never initializes.',obj()),
 ('fluent_initialization_probe','Compatibility diagnostic: scientific initialization is performed automatically inside the approved Runner budget. Standalone probe never bypasses the three scientific reviews; use fluent_initialization_diagnose for read-only prerequisites.',obj({'method':{'enum':['standard','hybrid']},'max_internal_iterations':{'type':'integer','minimum':0,'maximum':20}},['method','max_internal_iterations'])),
 ('fluent_input_inspect','Compare the bound ASCII input file against the live native full Perforated Wall definition. Does not import it.',obj()),
 ('fluent_position_apply','Apply validated candidate coordinates to the independent copy with native readback.',obj({**G,'values':{'type':'object','additionalProperties':{'type':'number'}}},['values'])),
 ('fluent_objective','Inspect or create a validated native temperature report in K. Creation does not prove a result.',obj({**G,'name':STRING,'surface':STRING,'create':{'type':'boolean'},'report_type':{'enum':['surface-areaavg','surface-facetmax']}},['name','surface','create'])),
 ('fluent_save_reload','Save a new experiment copy and independently reload and compare its native state.',obj()),
 ('fluent_holes_inspect','Read and back up current native hole axes, count, diameter, Cd and wall pair. Returns baseline_sha256. Never imports external input.txt.',obj()),
 ('fluent_hole_axis_apply','Translate one native hole within validated SI bounds and geometry constraints, preserving other conditions.',obj({**G,'baseline_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'hole_index':{'type':'integer','minimum':0,'maximum':34},'translation_m':{'type':'array','items':{'type':'number'},'minItems':3,'maxItems':3}},['baseline_sha256','hole_index','translation_m'])),
 ('fluent_disconnect','Release only this Task owned dedicated Fluent instance; never terminates unrelated processes.',obj()),
 ('fluent_adapter_test','Test an isolated adapter through mediated native operations and existing sandbox. Readback remains distinct from scientific validity.',obj({**G,'project':STRING,'payload':{'type':'object'}},['project','payload'])),
 ('capability_status','Read current connection, bounded execution plans and actual evidence.',obj()),
 ('fluent_optimization_start','Run a qualified plan through the existing bounded Runner, Gate and independent verification.',obj({'plan':STRING},['plan'])),
 ('fluent_execution_prepare','Compile a bounded execution plan from current qualified native evidence. Gate and independent verification remain active.',obj({'plan':STRING,'snapshot_id':STRING,'proposal':{'type':'object'},'candidate':{'type':'object','additionalProperties':{'type':'number'}},'seconds':{'type':'integer','minimum':1,'maximum':14400}},['seconds'])),
]
# Structured plan objects are accepted only here; every other execution tool takes a plan_id.
from .model_execution import PlanObject
# The review-only HTTP version API owns recording options. Preserve the existing
# native DSH tool contract/Session fingerprint; no native tool is added or changed.
_native_plan_schema=PlanObject.model_json_schema()
_native_plan_schema['properties'].pop('temperature_history_scope',None)
EXTRA += [
 ('simulation_scan','Read the current connected independent Case with the existing strict read-only scanner. Registers actual parameters, metrics, inlet-angle conventions and solver/Gate defaults from matching scientific configuration. Never initializes or solves. Use fluent_connect first. Query capability_operations for the complete proposal_schema before preparing a plan.',obj()),
 ('simulation_prepare','Compile a structured plan_object against a current snapshot_id. proposal is SimulationTaskObject; bindings map each variable ID to direct parameter_id or inlet_direction_angle_xy object_name. Modes fixed_points (baseline first) or optimization. Plan budgets include optional independent verification. Returns plan_id; never submits a Job.',obj({'snapshot_id':STRING,'plan_object':_native_plan_schema},['snapshot_id','plan_object'])),
 ('simulation_submit','Submit a prepared plan_id through the existing Worker, Runner and Gate. Includes the budgeted independent best verification. Idempotent; never pass prose or a plan object as plan_id.',obj({'plan_id':{'type':'string','pattern':'^execution-[a-f0-9]{32}$'}},['plan_id'])),
 ('simulation_status','Read this Task plan/campaign status and persistent Job IDs. Agent idle is not Job completion.',obj({'plan_id':STRING},['plan_id'])),
 ('simulation_results','Read available results and Gate evidence for this Task plan_id. Never creates a Job or substitutes historical results.',obj({'plan_id':STRING},['plan_id'])),
 ('simulation_verify','Read the independent verification included in this plan budget. Submit runs it once after qualified results; this tool never adds an unbudgeted recomputation.',obj({'plan_id':STRING},['plan_id'])),
]

# Keep the actual proposal contract discoverable in the registered tool schema.
from dsh_fluent.task_schema import SimulationTaskObject
_proposal_schema=SimulationTaskObject.model_json_schema()
_proposal_defs=_proposal_schema.pop('$defs',{})
_proposal_defs['SimulationTaskObject']=_proposal_schema
_prepare_schema=next(schema for name,_,schema in EXTRA if name=='simulation_prepare')
_prepare_schema['$defs']=_proposal_defs
_prepare_schema['properties']['plan_object']['properties']['proposal']={'$ref':'#/$defs/SimulationTaskObject'}



class Development(P3Tools):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        from .maintenance import Maintenance
        self.maintenance=Maintenance(self)

    def schemas(self):
        from .maintenance import DEFINITIONS
        return super().schemas()+[{'name':n,'description':d,'parameters':s} for n,d,s in DEFINITIONS]

    def execute(self,name,args,task):
        if name.startswith('development_source_'):
            return self.maintenance.call(name,args,task)
        return super().execute(name,args,task)

    def check_budget(self, task):
        # Ordinary development uses a renewable rate window
        # or an experiment lifetime. Renewal cannot authorize native operations.
        import time
        if time.time() - task['started'] >= 3600:
            self.db.execute('UPDATE tasks SET started=?,calls=0,tests=0,edits=0 WHERE task=?', (time.time(),task['task']))
            self.db.commit()
        elif task['calls'] >= 90:
            raise ValueError('DEVELOPMENT_HOURLY_RATE_LIMIT')

    def contract(self, kind):
        return {'interface':'adapter.py: adapt(client, payload: dict) -> dict, math/json only; test_*.py unittest with FakeClient',
                'client':'client.request(operation, arguments); discover exact native and platform schemas with capability_operations.',
                'scope':'Generic isolated adapter development with bounded native operations. No arbitrary files/network/host or Fluent Python.',
                'qualification':'Self-tests and successful execution do not prove semantic mapping; independent domain verifier required.'}

    def schemas_for(self,kind):
        return {'input_schema':{'type':'object'},'output_schema':{'type':'object'}}

    def validate_project(self,source,row,*,independent):
        result=run_check(self.workspace/'python',self.workspace,source,'B',independent=False)
        if not independent or result['status']!='PASS':return result
        native=self.db.execute("SELECT id,result FROM tests WHERE project=? AND source_hash=? AND kind='native_adapter' AND status='PASS' ORDER BY rowid DESC LIMIT 1",(row['id'],source_hash(source))).fetchone()
        if not native:
            return {**result,'status':'NOT_VERIFIED','diagnostic':'Self-tests passed. Run fluent_adapter_test on current source on the current independent experiment copy to establish mediated native evidence.'}
        evidence=json.loads(native['result'])
        if not evidence.get('transcript') or not any('response' in r for r in evidence['transcript']):
            return {**result,'status':'NOT_VERIFIED','diagnostic':'No successful mediated native request recorded.'}
        return {**result,'phase':'INDEPENDENT_MEDIATION_AUDIT','native_test_id':native['id'],
                'scope':'SELF_TESTS_AND_CURRENT_SOURCE_CAPABILITY_MEDIATION; NOT_GENERIC_PHYSICS_VALIDATION',
                'V1':'SELF_TEST_PASS','V2':'MEDIATED_NATIVE_CALL_VERIFIED',
                'V3':'SEE_PER_OPERATION_TRUSTED_READBACK','V4':'NOT_VERIFIED'}

    def validation_metadata(self,validated,task,row):
        return {k:validated.get(k) for k in ('V1','V2','V3','V4')}|{
            'software':'Task-local capability-mediated adapter; never production deployment',
            'case_conditions':'Bound to this Task and native test '+str(validated.get('native_test_id')),
            'native_readback':'SEE_PER_OPERATION_TRUSTED_EVIDENCE',
            'required_permissions':['P3_APPCONTAINER'],
            'validation_scope':validated.get('scope')}


class UnlockTools(WorkbenchTools):
    def __init__(self,catalog,controller):
        super().__init__(catalog)
        self.controller=controller
        self.extra={n:s for n,_,s in EXTRA}
        self.development=None

    def schemas(self):
        schemas=super().schemas()+[{'name':n,'description':d,'parameters':s} for n,d,s in EXTRA]
        if getattr(self,'source_changes',None):
            schemas += self.source_changes.schemas()
        for s in schemas:
            if s['name']=='capabilities_search':
                s['parameters']=obj({'query':STRING,'zone':STRING,'scope':{'enum':['software','case','both']}})
                s['description']='Search registered tools/software offline, and optionally recorded Case capabilities. Missing live scan never prevents software discovery.'
        if self.development:
            schemas += [s for s in self.development.schemas() if s['name'].startswith(('development_','extension_')) or s['name'] in {'research_read','mapping_analyze','capabilities_report_gap'}]
        if self.controller.app and self.controller.app.state.route.get('native_standard'):
            for schema in schemas:
                if schema['name']=='fluent_adapter_test':
                    schema['description']+=' In native Standard, project is a relative directory in this Task development checkout containing adapter.py, authored with native file tools. Source hash binds execution; no legacy development project creation is required.'
        return schemas

    def binding(self):
        return {'scope':'TASK_EXPERIMENT_COPIES','public_preview':False}

    def _material_source(self, module, name, argument, arguments, *, task_id, session_id, call_id, stopped):
        result = {
            'ok': False, 'tool': name, 'task_id': task_id,
            'session_id': session_id, 'call_id': call_id, 'read_only': True,
            'source': {'kind': 'MATERIAL_SOURCE', 'live_solver_contacted': False},
        }
        try:
            Draft202012Validator(obj({argument: STRING}, [argument])).validate(arguments)
            source_id = arguments[argument]
            current = self.reviews.store.task(task_id)
            if stopped or current['stopped'] or current['session_id'] != session_id:
                raise ValueError('TASK_SESSION_PERMISSION_REJECTED')
            c = self.controller
            if not c.app.state.route.get('native_standard') or c.offline_native:
                raise ValueError('ONLINE_NATIVE_RESEARCH_REQUIRED')
            evidence = c.task_output(task_id, call_id)
            data = c.operations.execute(
                task_id, call_id, 'research', arguments,
                lambda: module.read_source(source_id, evidence_dir=evidence, root=c.root),
            )
            if data.get('status') != 'RETRIEVED':
                raise ValueError('MATERIAL_SOURCE_EXTRACTION_INCOMPLETE')
            result['source'].update(id=source_id, grade=data['grade'], sha256=data['sha256'])
            result.update(ok=True,data=data,error=None)
        except (ValueError, RuntimeError, OSError, ValidationError) as exc:
            result['error']={'code':'MATERIAL_SOURCE_UNAVAILABLE','message':str(exc)[:450],'recoverable':True}
        return result

    def call(self,name,arguments,*,task_id,session_id,call_id,stopped=False,_parent_key=None):
        common=dict(task_id=task_id,session_id=session_id,call_id=call_id,stopped=stopped)
        if self.reviews and (name in {'simulation_scan','simulation_prepare'} or (name.startswith('fluent_') and name!='fluent_disconnect')):
            state=self.reviews.current(task_id);execution=state['stages']['execution']
            content=(execution.get('draft') or {}).get('payload',{}).get('content',{})
            if content.get('execution_version_id') and execution['status']!='REVIEWED':
                return {'ok':False,'tool':name,**common,'error':{'code':'EXECUTION_VERSION_REVIEW_REQUIRED','recoverable':False},
                    'source':{'solver_contacted':False,'execution_version_id':content['execution_version_id']}}
        if name in {'development_submit','development_changes_status'} and getattr(self,'source_changes',None):
            result={'ok':False,'tool':name,**common,'source':{'solver_contacted':False}}
            try:
                current=self.reviews.store.task(task_id)
                if current['session_id']!=session_id or current['stopped'] or stopped:
                    raise ValueError('TASK_SESSION_PERMISSION_REJECTED')
                Draft202012Validator(next(s['parameters'] for s in self.source_changes.schemas() if s['name']==name)).validate(arguments)
                result.update(ok=True,data=self.source_changes.submit(task_id,arguments) if name=='development_submit' else self.source_changes.public(self.source_changes.get(task_id)))
                if name=='development_submit' and result['data']['status']=='TESTS_FAILED':
                    result.update(ok=False,error={'code':'SOURCE_CHANGE_QUALIFICATION_FAILED','candidate':result['data']['id'],
                        'message':'Read development_changes_status and correct the isolated source/tests; application is blocked.','recoverable':True})
            except (ValueError,ValidationError,OSError) as exc:
                result['error']={'code':'SOURCE_CHANGE_REJECTED','message':str(exc)[:500],'recoverable':True}
            return result
        if getattr(self.controller,'offline_native',False) and name.startswith(('fluent_','simulation_')) and name not in {'fluent_tools','simulation_status','simulation_results','simulation_verify'}:
            return {'ok':False,'tool':name,'task_id':task_id,'session_id':session_id,'call_id':call_id,
                    'error':{'code':'OFFLINE_NATIVE_INSTANCE_FLUENT_DISABLED','recoverable':False},'source':{'solver_contacted':False}}
        development_tool=name.startswith(('development_','extension_')) or name in {'research_read','mapping_analyze','capabilities_report_gap'}
        source_argument = {'capabilities_describe': 'capability_id', 'research_read': 'document'}.get(name)
        material_operation = arguments.get('capability_id') if name == 'capabilities_describe' else None
        if material_operation in ('material_study_saved_field_review', 'material_study_scientific_report',
                                  'material_study_convergence_evidence', 'material_study_linked_results'):
            if set(arguments) != {'capability_id'}:
                return {'ok':False,'tool':name,**common,'error':{'code':'MATERIAL_REPORT_INPUT_INVALID'}}
            from .material_postprocessing import recover
            answer={'ok':False,'tool':name,**common,'source':{'kind':'MATERIAL_SAVED_FIELD_REVIEW','live_solver_contacted':False}}
            try:
                if stopped or self.reviews.store.task(task_id)['stopped']:
                    raise ValueError('TASK_STOPPED')
                if material_operation == 'material_study_scientific_report':
                    from .material_scientific_report import archive
                    data=archive(self.controller,task_id,session_id)
                elif material_operation == 'material_study_linked_results':
                    from .material_followup import results
                    data=results(self.controller,task_id,session_id)
                elif material_operation == 'material_study_convergence_evidence':
                    from .material_convergence import evidence
                    data=evidence(self.controller,task_id,session_id)
                else:
                    data=recover(self.controller,task_id,session_id,call_id)
                answer.update(ok=True,data=data,error=None)
            except (OSError, KeyError, ValueError, RuntimeError) as exc:
                answer['error']={'code':str(exc)[:300],'recoverable':True}
            return answer
        if source_argument:
            from ..ui_v05 import material_sources
            source_id = arguments.get(source_argument)
            if isinstance(source_id, str) and source_id in material_sources.SOURCE_IDS:
                return self._material_source(material_sources, name, source_argument, arguments, **common)
        if name in {'capabilities_search','math_evaluate'} or (name=='mapping_validate' and not arguments):
            current=self.reviews.store.task(task_id)
            if current['session_id']!=session_id or current['stopped'] or stopped:
                return {'ok':False,'error':{'code':'TASK_SESSION_PERMISSION_REJECTED'}}
            if name!='capabilities_search':return self.base.call(name,arguments,**common)
            try:
                Draft202012Validator(next(s['parameters'] for s in self.schemas() if s['name']==name)).validate(arguments)
                query=arguments.get('query','').lower()
                registered=[s for s in self.schemas() if query in (s['name']+' '+s['description']).lower()]
                state=self.reviews.current(task_id)
                base=self.catalog.scans.get(state['binding']['model_id'])
                case=base.call(name,{k:v for k,v in arguments.items() if k!='scope'},**common) if base and arguments.get('scope')!='software' else None
                return {'ok':True,'tool':name,'task_id':task_id,'session_id':session_id,'call_id':call_id,
                    'data':{'software_capabilities':P3Tools.software(),'registered_tools':registered,
                            'case_capabilities':case,'case_status':'RECORDED_SCAN' if base else 'NOT_LOADED'},
                    'source':{'live_solver_contacted':False,'scope':'OFFLINE_DISCOVERY'}}
            except ValidationError as exc:
                return {'ok':False,'tool':name,'error':{'code':'INVALID_TOOL_INPUT','message':str(exc),'discovery_tool':'capability_operations'}}
        if name not in self.extra and not development_tool:
            if name=='workbench_publish':
                try:
                    stage=arguments.get('stage');content=arguments.get('content',{})
                    self.reviews.dependency(self.reviews.current(task_id),stage)
                    if stage=='execution':
                        raise ValueError('EXECUTION_REVIEW_IS_GENERATED_BY_SIMULATION_PREPARE')
                    if stage=='mapping':
                        material_plan = material_study_review.from_content(content)
                        if material_plan is not None:
                            from .material_study_compile import verify_mapping
                        else:
                            from .model_execution import verify_mapping
                        proof=verify_mapping(self.controller,task_id,session_id,
                            content['native_snapshot_id'],content['plan_object'])
                        # Server evidence, not an Agent-authored PASS flag.
                        arguments={**arguments,'content':{**content,'native_verification':proof}}
                except (ValueError,KeyError) as exc:
                    return {'ok':False,'tool':name,**common,'error':{'code':str(exc),'recoverable':True}}
            result=super().call(name,arguments,**common)
            if name=='workbench_context' and result['ok']:
                result['data']['operations']=[{k:r[k] for k in ('call_id','name','state','updated_at')}
                    for r in self.reviews.store.tool_receipts(task_id)[-50:]]
                result['data']['capabilities']=self.controller.status(task_id)
                result['data']['execution_scope']='Exactly THREE server-enforced human UI reviews: publish prior and stop; after prior approval scan and publish mapping with plan_object/native_snapshot_id and stop; after mapping approval simulation_prepare publishes the canonical execution review and stop. The THIRD UI approval automatically starts the existing generic Runner. Do not ask for a fourth approval or Run click. Connect, scan, resource recovery, validation are automatic; failures are diagnostics. Use only this Task model/goal and current evidence. No other Task history is authority.'
                reference=self.catalog.workspace/'research-reference.json'
                if reference.is_file():
                    value=json.loads(reference.read_text(encoding='utf-8'))
                    result['data']['research_reference']={k:value[k] for k in ('origin_task','origin_session','origin_url','origin_code','goal','research_sha256','policy')}
                    result['data']['research_reference']['prior_stages']=(value.get('reviews') or {}).get('stages',{})
                    result['data']['research_reference']['prior_stages_status']='HISTORICAL_ONLY' if value.get('reviews') else 'NOT_AVAILABLE_IN_HANDOVER'
                    result['data']['research_reference']['recent_messages']=[{'text':m['text'][:2000],'historical':True} for m in value['messages'][-10:]]
            return result
        result={'ok':False,'tool':name,'task_id':task_id,'session_id':session_id,'call_id':call_id,
                'source':{'kind':'CAPABILITY_UNLOCK_DEVELOPMENT','live_solver_contacted':False}}
        try:
            task=self.reviews.store.task(task_id)
            if task['session_id']!=session_id or task['stopped'] or stopped:
                raise ValueError('TASK_SESSION_STOPPED_OR_MISMATCH')
            if development_tool:
                if not self.development:
                    raise ValueError('SANDBOX_SECURITY_RECEIPT_REQUIRED')
                if not self.development.db.execute('SELECT 1 FROM tasks WHERE task=?',(task_id,)).fetchone():
                    self.development.assign(task_id,'B')
                return self.development.call(name,arguments,**common)
            Draft202012Validator(self.extra[name]).validate(arguments)
            c=self.controller; native=c.native_for(task_id,session_id)
            if name=='capability_status': data=c.status(task_id)
            elif name=='capability_operations':
                data={'tools':self.schemas(),'adapter_client':{'read':'client.request(installed_mcp_read_tool, arguments)','write':'client.request(platform_tool_name, arguments)','allowed_write_tools':['fluent_hole_axis_apply','fluent_objective','fluent_save_reload']},'proposal_schema':__import__('dsh_fluent.task_schema',fromlist=['SimulationTaskObject']).SimulationTaskObject.model_json_schema(),'plan_object_schema':PlanObject.model_json_schema()}
                if c.app.state.route.get('native_standard') and not c.offline_native:
                    from ..ui_v05.material_sources import catalog
                    from .material_study_compile import discovery_for
                    data['materials_source_catalog']=catalog()
                    data['materials_source_tool']={'name':'capabilities_describe','arguments':{'capability_id':'exact catalog source_id'}}
                    study=discovery_for(c,task_id)
                    if study is not None:
                        from .material_postprocessing import CAPABILITY
                        data['material_study']=study
                        study['saved_field_review']={'tool':'capabilities_describe','arguments':{'capability_id':CAPABILITY},
                            'purpose':'Verify and display saved native solved fields after the campaign ends. No solver or iterations.'}
                        from .material_scientific_report import CAPABILITY as REPORT_CAPABILITY
                        study['scientific_report']={'tool':'capabilities_describe',
                            'arguments':{'capability_id':REPORT_CAPABILITY},
                            'purpose':'Archive and return the workbench scientific report from the immutable campaign and evidence.'}
            elif name=='fluent_adapter_test' and arguments.get('project')==material_study_review.PROJECT:
                if arguments['payload'] == {'action': 'read_baseline'}:
                    from .material_study import observe_baseline
                    data=observe_baseline(c,task_id,session_id)
                    result['source'].update(kind='MATERIAL_BASELINE',sha256=data['evidence_sha256'])
                else:
                    from .material_study_compile import qualify_mapping
                    data=qualify_mapping(c,task_id,session_id,arguments['payload'],call_id)
                result['source']['live_solver_contacted']=True
            elif name=='simulation_prepare':
                data=c.execution.compile(task_id,session_id,arguments['snapshot_id'],arguments['plan_object'])
                data['plan_id']=data['id']
            elif name=='simulation_submit':data=c.execution.start(task_id,session_id,arguments['plan_id'])
            elif name=='simulation_status':data=c.execution.status(task_id,arguments['plan_id'])
            elif name=='simulation_results':data=c.execution.results(task_id,arguments['plan_id'])
            elif name=='simulation_verify':data=c.execution.verification(task_id,arguments['plan_id'])
            elif name=='fluent_execution_prepare':
                if set(arguments)=={'seconds','snapshot_id','proposal','candidate'}:
                    plan=c.execution.compile_basic(task_id,session_id,arguments['snapshot_id'],arguments['proposal'],arguments['candidate'],arguments['seconds'])
                    data={'qualified_plan':c.execution.public_plan(plan),'execution_plan':c.execution.prepare(task_id,plan['id'],arguments['seconds'])}
                elif set(arguments)=={'seconds','plan'}:
                    if arguments['plan']==material_study_review.PROJECT:
                        from .material_study_compile import compile_material_study
                        data=compile_material_study(c.execution,task_id,session_id,arguments['seconds'])
                    else:
                        data=c.execution.prepare(task_id,arguments['plan'],arguments['seconds'])
                else:raise ValueError('USE_EXACT_PLAN_OR_SNAPSHOT_PROPOSAL_CANDIDATE_INPUT')
                self.reviews.store.event(task_id,'ui.capability.proposed',data)
            elif name=='fluent_optimization_start':
                data=c.execution.start(task_id,session_id,arguments['plan'])
            elif name=='fluent_environment':data=discovery()
            elif name=='fluent_tools':
                from ..p4.native import READ_TOOLS
                data={'platform_schemas':self.schemas(),'native_read_operation_ids':sorted(READ_TOOLS),
                      'installed_mcp_schemas':None,'native_schema_status':'NOT_CONNECTED_USE_PLATFORM_SCHEMAS',
                      'documentation':'https://fluent.docs.pyansys.com/version/stable/'}
                if native.task==task_id and native.status.get('connection')=='CONNECTED':
                    gateway=native.require(task_id,session_id)
                    data.update(installed_mcp_schemas={n:s for n,s in gateway.schemas.items() if n in READ_TOOLS},native_schema_status='CURRENT_CONNECTED_SCHEMA')
            else:
                bound=c.resources(task_id)
                if name=='simulation_scan':
                    from .model_execution import collect_snapshot, preset_for
                    operation='research'
                    def action():
                        value=collect_snapshot(native,resources=bound,code_identity=c.code_identity())
                        model=self.catalog.get(self.reviews.binding(task_id)['model_id'])
                        from ..tools import Tools
                        self.catalog.scans[model['model_id']]=Tools(Path(value['snapshot_path']))
                        model.update(snapshot=value['snapshot_path'],snapshot_sha256=sha(value['snapshot_path']),native_evidence='CURRENT_NATIVE_SCAN')
                        self.catalog.profiles.save(model)
                        native.status['native_scan']='CURRENT_NATIVE_MODEL_SCAN'
                        matched=preset_for(c.root,bound)
                        if matched:
                            value['scientific_defaults']={'solver_requirements':{k:v for k,v in matched['spec']['solver'].items() if k in {'iterations','initialization','residual_thresholds','iteration_extension_policy','thermal_guard'}},
                                'objective':matched['spec']['objective'],'reports':matched['spec']['reports'],
                                'mass_balance_relative_tolerance':matched['spec']['optimization']['mass_balance_relative_tolerance'],
                                'source':matched['path'],'source_sha256':matched['sha256'],'contains_historical_results':False}
                            if value['scientific_defaults']['solver_requirements'].get('thermal_guard'):
                                value['scientific_defaults']['solver_requirements']['thermal_guard']['data_file']='paired-case-data'
                        profile=value.pop('profile')
                        from .position_execution import inspect_if_supported
                        position=inspect_if_supported(native,profile,bound,c.code_identity())
                        if position is not None:
                            value['model_adapter']=position
                            if position.get('snapshot_id'):
                                value['model_snapshot_id']=value['snapshot_id']
                                value['snapshot_id']=position['snapshot_id']
                        value.update(parameters=profile['parameter_candidates'],metrics=profile['metric_candidates'],
                            case_sha256=profile['case_sha256'],native_summary={k:profile['signature'].get(k) for k in ('solver_type','time_regime','physics','solver_readbacks','heat_sources')},
                            full_snapshot_sha256=sha(value['snapshot_path']))
                        return value
                elif name=='fluent_connect':
                    operation='connect'
                    def action():
                        return c.connect_native(task_id,session_id,bound,seconds=arguments.get('seconds',600))
                elif name=='fluent_research':
                    operation='research';action=lambda:native.research(arguments['operation'],arguments['arguments'],task_id,session_id)
                elif name=='fluent_report_diagnose':
                    operation='research';native.require(task_id,session_id);action=native.report_diagnose
                elif name=='fluent_native_basic_inspect':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.basic_snapshot(resources=bound,code_identity=c.code_identity(),context_id=call_id)
                elif name=='fluent_native_marking_inspect':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.marking_inspect(resources=bound,code_identity=c.code_identity(),context_id=call_id,phase=arguments['phase'])
                elif name=='fluent_initialization_diagnose':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.initialization_diagnose(resources=bound,code_identity=c.code_identity())
                elif name=='fluent_initialization_probe':
                    self.reviews.require(task_id,'execution')
                    raise ValueError('INITIALIZATION_RUN_BY_APPROVED_RUNNER_ONLY')
                elif name=='fluent_input_inspect':
                    if not bound.get('input'):raise ValueError('INPUT_RESOURCE_REQUIRED_ASSOCIATE_TXT_WITH_MODEL_FIRST')
                    operation='inspect';native.require(task_id,session_id);action=lambda:native.inspect_input(bound['input'])
                elif name=='fluent_holes_inspect':
                    from .research_session import inspect, contract
                    operation='inspect';native.require(task_id,session_id)
                    action=lambda:inspect(native,c.task_output(task_id,call_id),contract())
                elif name=='fluent_hole_axis_apply':
                    from .research_session import apply_axis, contract
                    operation='hole_axis_apply';native.require(task_id,session_id)
                    action=lambda:apply_axis(native,c.task_output(task_id,call_id),contract(),arguments['baseline_sha256'],arguments['hole_index'],arguments['translation_m'])
                elif name=='fluent_disconnect':
                    operation='disconnect';c.check_release(task_id)
                    def action():
                        native.close();return dict(native.status)
                elif name=='fluent_position_apply':
                    if not bound.get('input'):raise ValueError('INPUT_RESOURCE_REQUIRED_ASSOCIATE_TXT_WITH_MODEL_FIRST')
                    operation='position_apply';native.require(task_id,session_id)
                    action=lambda:native.position(bound['input'],arguments['values'],c.task_output(task_id,call_id),task_id,sha(bound['case']))
                elif name=='fluent_objective':
                    operation='objective_create' if arguments['create'] else 'inspect';native.require(task_id,session_id)
                    report_type=arguments.get('report_type','surface-areaavg')
                    action=lambda:native.objective(arguments['name'],arguments['surface'],create=arguments['create'],report_type=report_type)
                elif name=='fluent_save_reload':
                    operation='save_reload';native.require(task_id,session_id)
                    action=lambda:native.save_reload(c.task_output(task_id,call_id)/'modified.cas.h5')
                elif name=='fluent_adapter_test':
                    operation='adapter_test';native.require(task_id,session_id)
                    native_standard=bool(c.app.state.route.get('native_standard'))
                    if native_standard:
                        from .resources import safe_path
                        from ..p3.sandbox import no_reparse_tree
                        checkout=c.root.parent/'dev'/task_id
                        source=safe_path(checkout,checkout/arguments['project'])
                        if not source.is_dir() or not (source/'adapter.py').is_file():raise ValueError('NATIVE_ADAPTER_DIRECTORY_WITH_ADAPTER_PY_REQUIRED')
                        no_reparse_tree(source)
                        adapter_runtime=Path(json.loads((c.root.parent/'runtime-assets.json').read_text(encoding='utf-8'))['execution_runtime'])
                        adapter_workspace=c.root.parent/'adapter-runs';adapter_workspace.mkdir(exist_ok=True)
                        adapter_evidence=c.evidence
                    else:
                        if not self.development:raise ValueError('SANDBOX_REQUIRED')
                        row,_,source=self.development.project({'task':task_id},arguments['project'])
                        adapter_runtime,adapter_workspace,adapter_evidence=self.development.workspace/'python',self.development.workspace,self.development.evidence
                    step=[0]
                    def mediate(request,code):
                        from ..p4.native import READ_TOOLS
                        op=request['operation'];args=request['arguments'];step[0]+=1
                        if not isinstance(args,dict):raise ValueError('ADAPTER_ARGUMENTS_MUST_BE_OBJECT')
                        if op in READ_TOOLS:
                            target='fluent_research';payload={'operation':op,'arguments':args}
                        elif op in {'fluent_holes_inspect','fluent_hole_axis_apply','fluent_objective','fluent_save_reload'}:
                            target=op;payload=args
                        else:raise ValueError('ADAPTER_OPERATION_NOT_REGISTERED_USE_CAPABILITY_OPERATIONS')
                        self.reviews.store.event(task_id,'tool.call',{'name':target,'arguments':payload,'adapter_source_sha256':code,'parent_call':call_id})
                        response=self.call(target,payload,task_id=task_id,session_id=session_id,
                            call_id=call_id+'-step-'+str(step[0]),_parent_key=call_id)
                        self.reviews.store.event(task_id,'tool.result',response)
                        if not response['ok']:raise ValueError(str(response['error']))
                        return response['data'].get('result',response['data'])
                    action=lambda:run_adapter(adapter_runtime,adapter_workspace,adapter_evidence,source,arguments['payload'],mediate)
                else:raise ValueError('TOOL_NOT_IMPLEMENTED')
                request=arguments if name!='fluent_adapter_test' else {**arguments,'source_hash':source_hash(source)}
                data=c.operations.execute(task_id,call_id,operation,request,action,parent_key=_parent_key)
                if name=='fluent_adapter_test' and not native_standard:
                    tid=data['id']
                    with self.development.lock:
                        self.development.db.execute('INSERT OR IGNORE INTO tests VALUES(?,?,?,?,?,?)',
                            (tid,arguments['project'],data['source_hash'],'native_adapter',data['status'],json.dumps(data)))
                        self.development.db.commit()
                result['source']['live_solver_contacted']=(bool(data.get('transcript')) if name=='fluent_adapter_test' else True)
            if name in {'simulation_status','simulation_results'} and (
                    ((data.get('result') or {}).get('summary') or {}).get('experiment_mode')=='HOUSING_MATERIAL_STUDY'
                    or any((job.get('result') or {}).get('material_job_binding') for job in data.get('jobs',[]))):
                from ..ui_v05.observability import compact_runs
                data=compact_runs([data])[0]
            # Repeated compiled specs are projected to bound model context size.
            # Exact bytes remain in the persisted execution plan artifact.
            if name in {'capability_status','fluent_execution_prepare','simulation_prepare'}:
                data=json.loads(json.dumps(data))
                def project(value):
                    if isinstance(value,dict):
                        if 'full_execution_payload' in value:
                            full=value['full_execution_payload']
                            value['full_execution_payload']={'projection':'SERVER_LEDGER_AND_EXECUTION_PLAN_ARTIFACT',
                                'sha256':digest(full),'compiled_payload_sha256':value.get('compiled_payload_sha256')}
                        for child in value.values():project(child)
                    elif isinstance(value,list):
                        for child in value:project(child)
                project(data)
            result.update(ok=True,data=data,error=None)
            if isinstance(data,dict) and data.get('native_error'):
                result.update(ok=False,error={'code':data['native_error'],'message':data['message'],
                    'recoverable':True,'capability_conclusion':'UNKNOWN','schema':data.get('schema'),
                    **({'native_diagnostic':data['native_diagnostic']} if 'native_diagnostic' in data else {})})
        except Exception as exc:
            fatal=any(word in str(exc) for word in ('UNCERTAIN','BUDGET_EXHAUSTED','MODEL_IDENTITY_CHANGED','OWNED_BY_OTHER_RESOURCE','TASK_SESSION_RESOURCE_MISMATCH','FLUENT_LICENSE','OWNED_CONTROLLED_CONNECT_FAILED','UNSAVED_NATIVE'))
            code=str(exc) if isinstance(exc,ValueError) and __import__('re').fullmatch(r'[A-Z][A-Z0-9_]{1,180}',str(exc)) else getattr(exc,'code',type(exc).__name__)
            result['error']={'code':code,'message':str(exc)[:2000],'recoverable':not fatal,
                             'capability_conclusion':'UNKNOWN','input_path':list(getattr(exc,'absolute_path',[]))}
            if hasattr(exc,'resource_conflict'):
                result['error'].update(resource_conflict=exc.resource_conflict,retry_policy='ONLY_AFTER_RESOURCE_STATE_CHANGES')
            if hasattr(exc,'native_diagnostic'):
                result['error']['native_diagnostic']=exc.native_diagnostic

        return result
