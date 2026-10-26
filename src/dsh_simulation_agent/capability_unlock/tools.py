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
from .authorization import sha, safe_path, OPERATIONS, digest
from .native import discovery


G={'grant':STRING}


def verified_lease_authority(c,task,session,identifier,operation,*,reserved_deadline=None):
    """Server ledger only; no caller supplied duration or approval flags."""
    import time
    from .authorization import BeforeMutationError
    g=c.grants.check(identifier,task,session,operation);p=g['payload']
    state=c.app.state.store.task(task)
    resources={str(path):sha(path) for path in c.resources(task).values() if path}
    if (state['stopped'] or state['session_id']!=session or not g['actor']
            or g['status'] not in {'APPROVED','EXHAUSTED'}
            or any(p['files'].get(path)!=value for path,value in resources.items())):
        raise BeforeMutationError('CURRENT_TASK_RESOURCE_LEASE_REQUIRED')
    if p['level']=='R':
        if p.get('trust') or p['budget']['seconds']>600 or p['budget']['operations']>100 or p['budget']['iterations']:
            raise BeforeMutationError('BOUNDED_R_LEASE_REQUIRED')
        deadline=g['approved']+p['budget']['seconds']
    elif p['level']=='RD' and p.get('trust'):
        if reserved_deadline is None:raise BeforeMutationError('RESERVED_RD_LEASE_REQUIRED')
        deadline=min(reserved_deadline,p['trust']['expires_at'])
    elif p['level']=='E' and operation=='trial':
        deadline=g['approved']+p['budget']['seconds']
    else:raise BeforeMutationError('WRONG_LEASE_AUTHORITY_LEVEL')
    if deadline<=time.time():raise BeforeMutationError('APPROVED_LEASE_ALREADY_EXPIRED')
    return {'grant':identifier,'level':p['level'],'approved':g['approved'],'deadline':deadline,
        'actor':g['actor'],'code':p['code'],'resources':digest(resources),'task':task,'session':session}

EXTRA=[
 ('capability_operations','Offline discovery of exact grant operation IDs and registered tool JSON Schemas. No Fluent connection or grant needed. Tool names and grant operation IDs are distinct.',obj()),
 ('fluent_environment','Discover local installations and process presence without attaching or launching.',obj()),
 ('fluent_tools','Discover platform schemas offline; when connected also return actual installed MCP read schemas. Never launch Fluent for discovery.',obj()),
 ('fluent_connect','Launch/load only the dedicated copy specified by a current R or RD grant. A newly human-approved R grant may renew an already LIVE identical Task/Session/Case/code instance without reloading or initializing it. It never resurrects an expired instance or extends the same receipt absolute deadline. Prepare/approve a fresh R on the page before expiry when research or E review needs more time.',obj(G,['grant'])),
 ('fluent_research','Read actual Fluent with installed schema. Native/schema errors remain recoverable; no approval per safe read within grant.',obj({**G,'operation':STRING,'arguments':{'type':'object'}},['grant','operation','arguments'])),
 ('fluent_report_diagnose','Exact closed report metadata diagnostic with original exception phase and receipt SHA. R research only; never activate/create/compute reports or change Fluent settings.',obj(G,['grant'])),
 ('fluent_native_basic_inspect','R research: collect current 35-hole Point-Point state, K units, numerical settings, native Tagged Face status and coordinate frame. Produces a server-owned snapshot for the native-basic policy; per-hole enhanced mapping remains NOT_VERIFIED. No initialization, report creation or solver.',obj(G,['grant'])),
 ('fluent_native_marking_inspect','R-only bounded native Tagged Face metadata/surface/tag_export observations. associate collects fresh native surface/tag vectors, joins marked polygons bijectively to actual bound Case topology face IDs and independently validates 35 holes on both sides using the existing deterministic decomposition. No row/array order IDs, marking/mesh changes or solver. Baseline marking verification is not nonzero position qualification or CFD approval. tag_export only writes fixed observation evidence.',obj({**G,'phase':{'enum':['metadata','surface','tag_export','associate']}},['grant','phase'])),
 ('fluent_initialization_diagnose','R-only exact initialization prerequisites, current defaults/options, active standard/hybrid commands, data validity and main iteration counter. Produces server-owned snapshot hashes and approval template; never initializes.',obj(G,['grant'])),
 ('fluent_initialization_probe','Explicit single-use D initialization_probe grant only. Fixed method and initialization budget from approved contract; no arbitrary code, paths, parameters, main solver iterations or temperature result claim. Excluded from RD and adapter_test. Requires current server-owned diagnose receipt.',obj(G,['grant'])),
 ('fluent_input_inspect','Compare the bound ASCII input file against the live native full Perforated Wall definition. Does not import it.',obj(G,['grant'])),
 ('fluent_position_apply','Apply a candidate through the existing mesh-based position adapter, under a current D grant. Real native import/readback. Per-hole Tagged Face proof remains separate.',obj({**G,'values':{'type':'object','additionalProperties':{'type':'number'}}},['grant','values'])),
 ('fluent_objective','Inspect or create an exact area-mean or facet-maximum Static Temperature report in K. Creation needs a D contract matching name/surface/type; definition success is not a temperature result.',obj({**G,'name':STRING,'surface':STRING,'create':{'type':'boolean'},'report_type':{'enum':['surface-areaavg','surface-facetmax']}},['grant','name','surface','create'])),
 ('fluent_save_reload','Save one new copy and independently reload/compare native Perforated Wall and reports, under D grant.',obj(G,['grant'])),
 ('fluent_holes_inspect','Read and back up current native hole axes, count, diameter, Cd and wall pair. Returns baseline_sha256. Never imports external input.txt.',obj(G,['grant'])),
 ('fluent_hole_axis_apply','Translate both endpoints of one selected native hole by an approved SI displacement. Uses current native backup and mesh geometry checks; preserves all other conditions.',obj({**G,'baseline_sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'hole_index':{'type':'integer','minimum':0,'maximum':34},'translation_m':{'type':'array','items':{'type':'number'},'minItems':3,'maxItems':3}},['grant','baseline_sha256','hole_index','translation_m'])),
 ('fluent_disconnect','Release only this Task owned dedicated Fluent instance; never terminates unrelated processes.',obj(G,['grant'])),
 ('fluent_adapter_test','Run Agent-authored adapter in existing P4 zero-network AppContainer replay with approved native R/D mediation. Discover exact client operations using capability_operations. No arbitrary host or Fluent Python.',obj({**G,'project':STRING,'payload':{'type':'object'}},['grant','project','payload'])),
 ('capability_status','Read current task grants, live connection, budgets and actual evidence. Approval itself is not an Agent tool.',obj()),
 ('fluent_optimization_start','Start the existing bounded optimizer/Runner only with a current human-approved qualified E plan. Includes Gate and independent verification; never upgrades R/D.',obj(G,['grant'])),
 ('capability_propose_development','Prepare a D scope for human review; grants no permission. Bind current copies, code, operations, numeric domain, objective contract and finite budget.',obj({
     'operations':{'type':'array','items':{'enum':sorted(OPERATIONS['D'])},'minItems':1},'budget':{'type':'object'},
     'domain':{'type':'object'},'contract':{'type':'object'}},['operations','budget','domain','contract'])),
 ('fluent_execution_prepare','Compile and independently admit exactly baseline plus one nonzero candidate from a current native-basic snapshot, or prepare an existing plan. proposal uses the existing SimulationTaskObject schema (four complete native position variables with current initial values, metric keys, solver requirements, max_trials=2). candidate maps those semantic variable IDs to numbers. This creates a bounded E request, never approves it. Prior/mapping/execution reviews remain required. No arbitrary code/paths or Agent qualification flags.',obj({'plan':STRING,'snapshot_id':STRING,'proposal':{'type':'object'},'candidate':{'type':'object','additionalProperties':{'type':'number'}},'seconds':{'type':'integer','minimum':1,'maximum':14400}},['seconds'])),
]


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
        # Ordinary development uses a renewable rate window, not a Fluent grant
        # or an experiment lifetime. Renewal cannot authorize native operations.
        import time
        if time.time() - task['started'] >= 3600:
            self.db.execute('UPDATE tasks SET started=?,calls=0,tests=0,edits=0 WHERE task=?', (time.time(),task['task']))
            self.db.commit()
        elif task['calls'] >= 90:
            raise ValueError('DEVELOPMENT_HOURLY_RATE_LIMIT')

    def contract(self, kind):
        return {'interface':'adapter.py: adapt(client, payload: dict) -> dict, math/json only; test_*.py unittest with FakeClient',
                'client':'client.request(operation, arguments); schemas via capability_operations and fluent_tools. Scoped writes use registered platform tool names without grant; the host injects the approved session grant.',
                'scope':'Generic isolated adapter development with mediated native R/D operations. No arbitrary files/network/host or Fluent Python.',
                'qualification':'Self-tests and successful execution do not prove semantic mapping; independent domain verifier required.'}

    def schemas_for(self,kind):
        return {'input_schema':{'type':'object'},'output_schema':{'type':'object'}}

    def validate_project(self,source,row,*,independent):
        result=run_check(self.workspace/'python',self.workspace,source,'B',independent=False)
        if not independent or result['status']!='PASS':return result
        native=self.db.execute("SELECT id,result FROM tests WHERE project=? AND source_hash=? AND kind='native_adapter' AND status='PASS' ORDER BY rowid DESC LIMIT 1",(row['id'],source_hash(source))).fetchone()
        if not native:
            return {**result,'status':'NOT_VERIFIED','diagnostic':'Self-tests passed. Run fluent_adapter_test on current source under the approved session grant to establish mediated native evidence.'}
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
            'required_permissions':['CURRENT_SESSION_RD_GRANT','P3_APPCONTAINER'],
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
        return {'scope':'DEVELOPMENT_SCOPED_R_D_E','public_preview':False,'approval_is_not_tool':True}

    def call(self,name,arguments,*,task_id,session_id,call_id,stopped=False,_parent_key=None):
        common=dict(task_id=task_id,session_id=session_id,call_id=call_id,stopped=stopped)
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
        if getattr(self.controller,'offline_native',False) and name.startswith('fluent_') and name not in {'fluent_tools'}:
            return {'ok':False,'tool':name,'task_id':task_id,'session_id':session_id,'call_id':call_id,
                    'error':{'code':'OFFLINE_NATIVE_INSTANCE_FLUENT_DISABLED','recoverable':False},'source':{'solver_contacted':False}}
        development_tool=name.startswith(('development_','extension_')) or name in {'research_read','mapping_analyze','capabilities_report_gap'}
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
            result=super().call(name,arguments,**common)
            if name=='workbench_context' and result['ok']:
                result['data']['capabilities']=self.controller.status(task_id)
                result['data']['execution_scope']='R/D/E are separately scoped grants. Research may continue at prior/mapping reviews. Solver requires a fully qualified, reviewed and approved bounded execution plan.'
                result['data']['execution_authority_note']='The legacy Web/P2 execution_enabled and QUALIFIED_NOT_APPROVED plan labels do not replace capability E receipts. Check capabilities.grants plus capabilities.native.lease. Only the exact approved E with a LIVE E lease may use fluent_optimization_start; no new Session or old receipt recovery.'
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
            c=self.controller; native=c.native
            if name=='capability_status': data=c.status(task_id)
            elif name=='capability_operations':
                data={'grant_operation_ids':{k:sorted(v) for k,v in OPERATIONS.items()},
                      'tools':self.schemas(),'approval':'AUTHENTICATED_HUMAN_CHAT_OR_BUTTON; Agent cannot issue or approve grants',
                      'valid_D_example':{'operations':['objective_create','save_reload'],'budget':{'operations':30,'seconds':600,'iterations':0},'domain':{},'contract':{'objective':{'name':'wall_liner_avg_temp','surface':'wall-liner','type':'surface-areaavg','field':'temperature','unit':'K'}}},
                      'adapter_client':{'read':'client.request(installed_mcp_read_tool, arguments)',
                          'write':'client.request(platform_tool_name, arguments WITHOUT grant); host supplies this session grant',
                          'allowed_write_tools':['fluent_hole_axis_apply','fluent_objective','fluent_save_reload'],
                          'schemas':'Use corresponding registered tool parameters, omitting grant'},
                      'session_scope':'ResearchSessionGrant is server-prepared from selected Case; UI approves once'}
            elif name=='capability_propose_development':
                resources=c.resources(task_id)
                data=c.grants.prepare(task_id,session_id,'D',{p:sha(p) for p in resources.values() if p},
                    arguments['operations'],arguments['budget'],domain=arguments['domain'],contract=arguments['contract'])
                self.reviews.store.event(task_id,'ui.capability.proposed',data)
            elif name=='fluent_execution_prepare':
                if set(arguments)=={'seconds','snapshot_id','proposal','candidate'}:
                    plan=c.execution.compile_basic(task_id,session_id,arguments['snapshot_id'],arguments['proposal'],arguments['candidate'],arguments['seconds'])
                    data={'qualified_plan':c.execution.public_plan(plan),'approval_request':c.execution.prepare(task_id,plan['id'],arguments['seconds'])}
                elif set(arguments)=={'seconds','plan'}:
                    data=c.execution.prepare(task_id,arguments['plan'],arguments['seconds'])
                else:raise ValueError('USE_EXACT_PLAN_OR_SNAPSHOT_PROPOSAL_CANDIDATE_INPUT')
                self.reviews.store.event(task_id,'ui.capability.proposed',data)
            elif name=='fluent_optimization_start':
                data=c.execution.start(task_id,session_id,arguments['grant'])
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
                grant=arguments['grant'];g=c.grants.get(grant);p=g['payload']
                runtime_seconds=0
                bound=c.resources(task_id)
                if name=='fluent_connect':
                    operation='connect'
                    if p.get('trust'):runtime_seconds=p['contract']['connection_seconds']
                    def action():
                        remaining=runtime_seconds or max(1,int(p['budget']['seconds']-(__import__('time').time()-g['approved'])))
                        if p.get('trust'):
                            remaining=min(remaining,max(1,int(p['trust']['expires_at']-__import__('time').time())))
                        table_kwargs={'combustion_table':bound['combustion_table']} if bound.get('combustion_table') else {}
                        reserved_deadline=__import__('time').time()+remaining if p.get('trust') else None
                        def lease_guard():
                            return verified_lease_authority(c,task_id,session_id,grant,'connect',reserved_deadline=reserved_deadline)
                        authority=lease_guard()
                        result=native.connect(bound['case'],task=task_id,session=session_id,seconds=remaining,
                            lease_authority=authority,lease_guard=lease_guard,**table_kwargs)
                        c.app.state.store.event(task_id,'ui.native.lease_bound',{'grant':grant,'lease':result.get('lease'),
                            'same_live_instance':result.get('lease',{}).get('version',1)>1,'solver_started':False})
                        return result
                elif name=='fluent_research':
                    operation='research';action=lambda:native.research(arguments['operation'],arguments['arguments'],task_id,session_id)
                elif name=='fluent_report_diagnose':
                    operation='research';native.require(task_id,session_id);action=native.report_diagnose
                elif name=='fluent_native_basic_inspect':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.basic_snapshot(resources=bound,code_identity=c.code_identity(),grant_id=grant)
                elif name=='fluent_native_marking_inspect':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.marking_inspect(resources=bound,code_identity=c.code_identity(),grant_id=grant,phase=arguments['phase'])
                elif name=='fluent_initialization_diagnose':
                    operation='research';native.require(task_id,session_id)
                    action=lambda:native.initialization_diagnose(resources=bound,code_identity=c.code_identity())
                elif name=='fluent_initialization_probe':
                    from .authorization import validate_initialization_contract
                    validate_initialization_contract(p['level'],p['operations'],p['budget'],p['domain'],p['contract'])
                    operation='initialization_probe';native.require(task_id,session_id)
                    action=lambda:native.initialization_probe(resources=bound,code_identity=c.code_identity(),contract=p['contract']['initialization_probe'])
                elif name=='fluent_input_inspect':
                    if not bound.get('input'):raise ValueError('INPUT_RESOURCE_REQUIRED_ASSOCIATE_TXT_WITH_MODEL_FIRST')
                    operation='inspect';native.require(task_id,session_id);action=lambda:native.inspect_input(bound['input'])
                elif name=='fluent_holes_inspect':
                    from .research_session import inspect, contract
                    operation='inspect';native.require(task_id,session_id)
                    action=lambda:inspect(native,c.task_output(task_id,call_id),p['contract'] if p['level']=='RD' else contract())
                elif name=='fluent_hole_axis_apply':
                    from .research_session import apply_axis
                    operation='hole_axis_apply';native.require(task_id,session_id)
                    if p['contract'].get('kind')!='ResearchSessionGrant':raise ValueError('RESEARCH_SESSION_HOLE_CONTRACT_REQUIRED')
                    action=lambda:apply_axis(native,c.task_output(task_id,call_id),p['contract'],arguments['baseline_sha256'],arguments['hole_index'],arguments['translation_m'])
                elif name=='fluent_disconnect':
                    operation='disconnect';native.require(task_id,session_id)
                    def action():
                        native.close();return dict(native.status)
                elif name=='fluent_position_apply':
                    if not bound.get('input'):raise ValueError('INPUT_RESOURCE_REQUIRED_ASSOCIATE_TXT_WITH_MODEL_FIRST')
                    operation='position_apply';native.require(task_id,session_id)
                    action=lambda:native.position(bound['input'],arguments['values'],c.task_output(task_id,call_id),task_id,sha(bound['case']))
                elif name=='fluent_objective':
                    operation='objective_create' if arguments['create'] else 'inspect';native.require(task_id,session_id)
                    report_type=arguments.get('report_type','surface-areaavg')
                    if arguments['create'] and p['contract'].get('objective')!={'name':arguments['name'],'surface':arguments['surface'],'type':report_type,'field':'temperature','unit':'K'}:
                        raise ValueError('OBJECTIVE_OUTSIDE_APPROVED_SCOPE')
                    def action():
                        if arguments['create'] and p['level']=='RD':
                            from .research_session import inspect
                            inspect(native,c.task_output(task_id,call_id),p['contract'])
                        return native.objective(arguments['name'],arguments['surface'],create=arguments['create'],report_type=report_type)
                elif name=='fluent_save_reload':
                    operation='save_reload';native.require(task_id,session_id)
                    action=lambda:native.save_reload(c.task_output(task_id,call_id)/'modified.cas.h5')
                elif name=='fluent_adapter_test':
                    operation='adapter_test';native.require(task_id,session_id)
                    native_standard=bool(c.app.state.route.get('native_standard'))
                    if native_standard:
                        from .authorization import safe_path
                        from ..p3.sandbox import no_reparse_tree
                        checkout=c.root.parent/'dev'/task_id
                        source=safe_path(checkout,checkout/arguments['project'])
                        if not source.is_dir() or not (source/'adapter.py').is_file():raise ValueError('NATIVE_ADAPTER_DIRECTORY_WITH_ADAPTER_PY_REQUIRED')
                        no_reparse_tree(source)
                        adapter_runtime=c.root.parent/'execution-runtime'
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
                        if not isinstance(args,dict) or 'grant' in args:raise ValueError('ADAPTER_CANNOT_SELECT_GRANT')
                        if op in READ_TOOLS:
                            target='fluent_research';payload={'grant':grant,'operation':op,'arguments':args}
                        elif op in {'fluent_holes_inspect','fluent_hole_axis_apply','fluent_objective','fluent_save_reload'}:
                            target=op;payload={**args,'grant':grant}
                        else:raise ValueError('ADAPTER_OPERATION_NOT_REGISTERED_USE_CAPABILITY_OPERATIONS')
                        self.reviews.store.event(task_id,'tool.call',{'name':target,'arguments':payload,'adapter_source_sha256':code,'parent_call':call_id})
                        response=self.call(target,payload,task_id=task_id,session_id=session_id,
                            call_id=call_id+'-step-'+str(step[0]),_parent_key=call_id)
                        self.reviews.store.event(task_id,'tool.result',response)
                        if not response['ok']:raise ValueError(str(response['error']))
                        return response['data'].get('result',response['data'])
                    action=lambda:run_adapter(adapter_runtime,adapter_workspace,adapter_evidence,source,arguments['payload'],mediate)
                else:raise ValueError('TOOL_NOT_IMPLEMENTED')
                # Bound copies are server-selected; an Agent cannot substitute files in a grant.
                if any(p['files'].get(str(v))!=sha(v) for v in bound.values() if v):
                    raise ValueError('GRANT_BOUND_MODEL_MISMATCH')
                values=arguments.get('values')
                if name=='fluent_hole_axis_apply':values=dict(zip(('dx','dy','dz'),arguments['translation_m']))
                request=arguments if name!='fluent_adapter_test' else {**arguments,'source_hash':source_hash(source)}
                data=c.grants.execute(grant,task_id,session_id,operation,call_id,request,action,values=values,parent_key=_parent_key,runtime_seconds=runtime_seconds)
                if name=='fluent_adapter_test' and not native_standard:
                    tid=data['id']
                    with self.development.lock:
                        self.development.db.execute('INSERT OR IGNORE INTO tests VALUES(?,?,?,?,?,?)',
                            (tid,arguments['project'],data['source_hash'],'native_adapter',data['status'],json.dumps(data)))
                        self.development.db.commit()
                result['source']['live_solver_contacted']=(bool(data.get('transcript')) if name=='fluent_adapter_test' else True)
            # Only the new E contract's repeated compiled specs are projected.
            # Exact bytes stay in the server approval ledger/plan artifact, and
            # the existing Web approval view still sees the full contract.
            if name in {'capability_status','fluent_execution_prepare'}:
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
            fatal=any(word in str(exc) for word in ('UNCERTAIN','BUDGET_EXHAUSTED','CURRENT_APPROVAL_REQUIRED','CODE_OR_PLAN_CHANGED','CASE_DATA_OR_INPUT_CHANGED'))
            result['error']={'code':type(exc).__name__,'message':str(exc)[:2000],'recoverable':not fatal,
                             'capability_conclusion':'UNKNOWN','input_path':list(getattr(exc,'absolute_path',[]))}
            if hasattr(exc,'native_diagnostic'):
                result['error']['native_diagnostic']=exc.native_diagnostic
            if 'GRANT_OPERATION_SCOPE_INVALID' in str(exc) or (name=='capability_propose_development' and isinstance(exc,ValidationError)):
                result['error'].update(valid_D_operations=sorted(OPERATIONS['D']),discovery_tool='capability_operations')
        return result
