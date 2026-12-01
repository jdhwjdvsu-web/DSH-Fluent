"""Owned MCP lifecycle and trusted domain operations, reusing P4 identity checks."""
import asyncio
import json
import math
import os
import re
from pathlib import Path
import socket
import subprocess
import threading
import time
from uuid import uuid4

import psutil
from ..p4.native import NativeGateway, call, sha, save


class NativeOperationError(ValueError):
    """A failed trusted call with an immutable diagnostic receipt, never a PASS."""

    def __init__(self, message, diagnostic):
        self.native_diagnostic = diagnostic
        super().__init__(message + ' [phase=' + diagnostic['phase'] +
                         ' receipt_sha256=' + diagnostic['raw_sha256'] + ']')


from .resources import BeforeMutationError


class NativeConnectError(BeforeMutationError):
    def __init__(self, code, diagnostic):
        self.code=code
        self.native_diagnostic=diagnostic
        super().__init__(code)


def exception_chain(exc):
    result, seen = [], set()
    while exc is not None and id(exc) not in seen and len(result) < 8:
        seen.add(id(exc))
        result.append({'type': type(exc).__name__, 'message': str(exc)[:2000]})
        exc = exc.__cause__ or exc.__context__
    return result


def native_output_excerpt(result):
    """Bounded native diagnostic text, excluding the structured result arrays."""
    stdout=str(result.get('stdout','')).split('UNLOCK_RESULT=',1)[0]
    text=stdout+'\n'+str(result.get('stderr',''))
    text=re.sub(r'(?im)\b(authorization|cookie|set-cookie|api[_ -]?key|password|access[_ -]?token)\s*[:=]\s*[^\r\n]+',
                r'\1: [REDACTED]',text)
    text=re.sub(r'(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+','Bearer [REDACTED]',text)
    limit=8192
    truncated=len(text)>limit
    if truncated:text=text[:4096]+'\n[TRUNCATED; full native receipt retained]\n'+text[-4096:]
    return {'text':text.strip(),'truncated':truncated,'structured_result_excluded':True}


def discovery():
    installs = []
    for key, value in os.environ.items():
        if key.upper().startswith('AWP_ROOT'):
            root = Path(value)
            candidates = list(root.glob('fluent/ntbin/win64/fluent.exe'))
            installs.append({'environment': key, 'root': str(root), 'executables': [str(p) for p in candidates],
                             'exists': root.is_dir()})
    processes = []
    for p in psutil.process_iter(['pid','name','create_time']):
        if (p.info['name'] or '').lower() in {'fluent.exe','cortex.exe'}:
            processes.append(p.info)
    return {'installations': installs, 'processes': processes,
            'attachment_policy': 'Existing sessions require explicit ownership proof; process presence is not permission.'}


class ResearchGateway(NativeGateway):
    # Actual installed MCP metadata operations; none invokes a report command.
    REPORT_METADATA_TOOLS = frozenset({
        'get_help', 'probe_path', 'get_active_status', 'describe_path', 'get_allowed_values'})
    REPORT_DIAGNOSTIC_PATHS = frozenset({
        'solution', 'solution.report_definitions', 'solution.report_definitions.surface',
        'results.report.surface_integrals',
        'results.report.surface_integrals.area_weighted_avg',
        'results.report.surface_integrals.get_area_weighted_avg',
        'results.report.surface_integrals.facet_max',
        'results.report.surface_integrals.get_facet_max'})

    @staticmethod
    def canonical_path(path):
        import re
        if (not isinstance(path, str) or len(path) > 360 or '__' in path or
                not re.fullmatch(r'[A-Za-z0-9_./\[\]"\-\' ]+', path)):
            raise PermissionError('NATIVE_PATH_NOT_ALLOWED')
        canonical = path.replace('/', '.').replace('-', '_')
        if any(not part for part in canonical.split('.')):
            raise PermissionError('NATIVE_PATH_NOT_ALLOWED')
        return canonical

    @classmethod
    def check_path(cls, path):
        canonical = cls.canonical_path(path)
        if canonical in cls.REPORT_DIAGNOSTIC_PATHS:
            return
        # Keep existing engineering state scopes, with explicit segment boundaries.
        for prefix in ('setup', 'solution.report_definitions', 'solution.methods',
                       'solution.controls', 'solution.monitor.residual'):
            if canonical == prefix or canonical.startswith((prefix + '.', prefix + '[')):
                if canonical != 'setup':
                    return
        raise PermissionError('NATIVE_READ_SCOPE_NOT_ALLOWED')

    def research(self, name, arguments, *, task, session, code_sha256=None):
        paths = arguments.get('paths') or []
        if 'path' in arguments:
            paths = [*paths, arguments['path']]
        if name in self.REPORT_METADATA_TOOLS and not paths:
            raise PermissionError('BOUNDED_REPORT_DIAGNOSTICS_REQUIRED')
        diagnostics = False
        for path in paths:
            canonical = self.canonical_path(path)
            if canonical == 'solution' or canonical.startswith('results.'):
                diagnostics = True
                self.check_path(path)
                if name not in self.REPORT_METADATA_TOOLS:
                    raise PermissionError('REPORT_METADATA_ONLY_NO_STATE_OR_EXECUTION')
        if diagnostics and not 1 <= len(paths) <= 2:
            raise PermissionError('BOUNDED_REPORT_DIAGNOSTICS_REQUIRED')
        # Existing schema validation, tool allowlist, budgets, live identity and
        # evidence receipts run unchanged, including virtual check_path dispatch.
        return super().research(name, arguments, task=task, session=session,
                                code_sha256=code_sha256)


class OwnedNative:
    def __init__(self, root, workspace, evidence, python):
        self.root, self.workspace, self.evidence = map(Path, (root, workspace, evidence))
        self.python = Path(python)
        self.gateway = None
        self.proc = None
        self.timer = None
        self.task = None
        self.session = None
        self.status = {'connection': 'NOT_CONNECTED', 'native_scan': 'NOT_RUN'}
        self.lock = threading.RLock()
        self.connect_lock = threading.Lock()
        self.cleanup_lock = threading.Lock()
        self.closing = False
        self.unsaved_changes = False
        self.loading_inputs = False








    def connect(self, case, *, task, session, seconds, data=None, combustion_table=None):
        # Serialize startup for this resource while retaining deadline cleanup.
        with self.connect_lock:
            return self._connect(case,task=task,session=session,seconds=seconds,
                                 data=data,combustion_table=combustion_table)

    def _connect(self, case, *, task, session, seconds, data=None, combustion_table=None):
        if type(seconds) is not int or not 1<=seconds<=14400:
            raise ValueError('BOUNDED_RUNTIME_SECONDS_REQUIRED')
        with self.lock:
            from .combustion_resources import APPROVED_TABLES, validate_bundle
            from .resources import BeforeMutationError, safe_path
            table_identity = None
            if combustion_table or sha(case) in APPROVED_TABLES:
                try:
                    if not combustion_table:raise ValueError('BOUND_COMBUSTION_TABLE_REQUIRED')
                    table_identity = validate_bundle(case,combustion_table)
                except (ValueError,OSError) as exc:
                    raise BeforeMutationError(str(exc)) from exc
            if self.status.get('cleanup_unconfirmed'):
                raise BeforeMutationError('OWNED_CLEANUP_UNCONFIRMED_NO_NEW_CONNECTION')
            existing=self.gateway
            if existing is not None:
                if self.task!=task or self.session!=session or existing.case!=Path(case).resolve():
                    from .resources import NativeResourceConflict
                    raise NativeResourceConflict(
                        owner={'task':self.task,'session':self.session,'case':str(existing.case)},
                        requested={'task':task,'session':session,'case':str(Path(case).resolve())})
                return dict(self.status)
            # This configured Student installation has one observed solver seat.
            # Never attach to or terminate a process merely to obtain its seat.
            if 'student' in os.environ.get('AWP_ROOT261','').lower():
                occupied=discovery()['processes']
                if occupied:
                    raise NativeConnectError('FLUENT_LICENSE_SESSION_BUSY',
                        {'phase':'resource_preflight','processes':occupied,
                         'next_action':'Wait for a verified normal owner release; do not repeat connect or adopt an unknown session.'})
        with self.lock:
            safe_path(self.workspace,case,exists=True)
            if data:safe_path(self.workspace,data,exists=True)
            run = self.workspace / ('native-' + uuid4().hex)
            out = self.evidence / run.name
            run.mkdir(); out.mkdir()
            self.unsaved_changes=False
            self.runtime_directory=run
            self.combustion_table=combustion_table
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0)); port = sock.getsockname()[1]
            env = {k:v for k,v in os.environ.items() if k.lower() in {
                'systemroot','windir','comspec','pathext','path','temp','tmp','awp_root261','ansyslmd_license_file','ansyslic_dir'}}
            for name in ('home','tmp'):
                (run/name).mkdir()
            env.update(HOME=str(run/'home'),USERPROFILE=str(run/'home'),TEMP=str(run/'tmp'),TMP=str(run/'tmp'),
                       LOCALAPPDATA=str(run/'home/AppData/Local'),APPDATA=str(run/'home/AppData/Roaming'),
                       FLUIDS_AGENT_MAX_STATE_BYTES='65536',PYTHONDONTWRITEBYTECODE='1')
            command = [str(self.python),'-I','-B',str(self.root/'scripts/start_p2_observer.py'),'--port',str(port)]
            self.streams = [(out/'stdout.log').open('xb'),(out/'stderr.log').open('xb')]
            self.proc = subprocess.Popen(command,cwd=run,env=env,stdout=self.streams[0],stderr=self.streams[1],creationflags=subprocess.CREATE_NO_WINDOW)
            ownership = {'pid':self.proc.pid,'created':psutil.Process(self.proc.pid).create_time(),'endpoint':f'http://127.0.0.1:{port}/mcp',
                         'task':task,'session':session,'case':str(case),'case_sha256':sha(case),
                         'data':str(data) if data else None,'data_sha256':sha(data) if data else None}
            self.process_created=ownership['created']
            save(out/'ownership.json',ownership)
            self.task,self.session=task,session
            self.status={'connection':'STARTING','native_scan':'NOT_RUN'}
            self.reserve_runtime(seconds)
            process=self.proc
            gateway=ResearchGateway(ownership['endpoint'],case,out,ownership)
            self.gateway=gateway
        # Do not hold native.lock over Fluent startup; deadline cleanup remains
        # able to terminate this owned process even when connect is waiting.
        try:
            for _ in range(200):
                if process.poll() is not None:
                    raise RuntimeError('OWNED_MCP_START_FAILED')
                with socket.socket() as probe:
                    if probe.connect_ex(('127.0.0.1',port))==0:
                        break
                time.sleep(.1)
            identity=asyncio.run(gateway.initialize())
            if data:
                self.loading_inputs=True
                try:self.host('import json\nsolver.settings.file.read_data(file_name='+repr(str(data))+')\nprint("UNLOCK_RESULT="+json.dumps({"data_loaded":True}))\n',mutates=True)
                finally:self.loading_inputs=False

            with self.lock:
                if time.time()>=self.runtime_deadline or self.gateway is not gateway or process.poll() is not None:
                    raise ValueError('RESOURCE_TIME_BUDGET_EXHAUSTED')
                self.status={'connection':'CONNECTED','native_scan':'CONNECTED_NOT_SCANNED','case_copy':str(case),
                             'case_sha256':sha(case),'task':task,'session':session,'identity':identity,
                             'identity_assurance':'CONTROLLED_ATTESTED','direct_session_identity':'UNKNOWN',
                             'solver_iterations_requested':0,'resource_seconds':seconds,'unsaved_changes':False}
                self.status['combustion_table']=table_identity
                self.status['physical_model_ready']='NOT_VERIFIED'
                return self.status
        except Exception as exc:
            self.close()
            if self.status.get('cleanup_unconfirmed'):raise
            licensed=[]
            for path in run.rglob('licdebug*FLUENT*'):
                if 'Maximum licensed number of demo users already reached' in path.read_text(errors='replace'):
                    licensed.append(str(path))
            code='FLUENT_LICENSE_IN_USE' if licensed else 'OWNED_CONTROLLED_CONNECT_FAILED'
            diagnostic={'phase':'connect','upstream_error':type(exc).__name__+': '+str(exc)[:500],
                        'license_logs':licensed,'observer_log':str(out/'stderr.log'),
                        'cleanup_confirmed':True,'next_action':'Inspect owned logs and retry only after resource state changes.'}
            save(out/'connect-failure.json',diagnostic)
            raise NativeConnectError(code,diagnostic) from exc

    def reserve_runtime(self, seconds, *, maximum=21600):
        """Apply the computation's finite runtime budget for the current task."""
        if type(seconds) is not int or not 1 <= seconds <= maximum:
            raise ValueError('BOUNDED_RUNTIME_SECONDS_REQUIRED')
        with self.lock:
            if self.timer:
                self.timer.cancel()
            deadline=time.time()+seconds
            self.runtime_deadline=deadline
            def exhausted():
                with self.lock:
                    if self.runtime_deadline==deadline and time.time()>=deadline:
                        self.close()
            self.timer=threading.Timer(seconds,exhausted)
            self.timer.daemon=True
            self.timer.start()
            self.status['resource_seconds']=seconds

    def require(self, task, session):
        if self.gateway is None or (task,session)!=(self.task,self.session) or self.closing:
            raise ValueError('OWNED_NATIVE_SESSION_REQUIRED')
        if getattr(self,'combustion_table',None):
            from .combustion_resources import validate_bundle
            validate_bundle(self.gateway.case,self.combustion_table)
        return self.gateway

    def research(self, operation, arguments, task, session):
        gateway=self.require(task,session)
        try:
            result=gateway.research(operation,arguments,task=task,session=session,code_sha256=sha(__file__))
            self.status['native_scan']='REAL_NATIVE_QUERY_RECORDED'
            diagnostic=result.get('result')
            if (operation in ResearchGateway.REPORT_METADATA_TOOLS and isinstance(diagnostic,dict)
                    and (diagnostic.get('status')=='error' or diagnostic.get('error_code') or diagnostic.get('error'))):
                return {**result,'native_error':diagnostic.get('error_code') or 'NATIVE_DIAGNOSTIC_FAILED',
                        'message':str(diagnostic.get('message') or diagnostic.get('error') or 'Native metadata probe failed')[:2000],
                        'recoverable':True,'capability_conclusion':'UNKNOWN'}
            return result
        except Exception as exc:
            # Schema errors are actionable, not evidence of unsupported physics.
            return {'native_error':type(exc).__name__,'message':str(exc)[:2000],
                    'input_path':list(getattr(exc,'absolute_path',[])),
                    'schema':gateway.schemas.get(operation,{}).get('inputSchema'),
                    'recoverable':True,'capability_conclusion':'UNKNOWN'}

    def host(self, expression, *, mutates=False):
        """Private trusted-host entry; never an Agent schema or generated Python sink."""
        gateway=self.require(self.task,self.session)
        with gateway.lock:
            if mutates and not self.loading_inputs:
                self.unsaved_changes=True
                self.status['unsaved_changes']=True
            if gateway.requests>=100:raise ValueError('NATIVE_REQUEST_BUDGET_EXHAUSTED')
            gateway.requests+=1
            phase = 'identity_before'
            record={'code':expression,'task':self.task,'session':self.session,
                    'case_sha256':gateway.case_sha,'mutates_model':mutates,
                    'kind':'TRUSTED_HOST_DOMAIN_OPERATION'}
            path=gateway.evidence/('host-'+uuid4().hex+'.json')
            try:
                before=asyncio.run(call(gateway.endpoint,'session_status',{}))
                record['before']=before
                gateway.check_identity(before)
                phase='native_call'
                result=asyncio.run(call(gateway.endpoint,'run_code',{'code':expression},timeout=180))
                record['result']=result
                phase='identity_after'
                after=asyncio.run(call(gateway.endpoint,'session_status',{}))
                record['after']=after
            except Exception as exc:
                record.update(status='ERROR',phase=phase,exception_chain=exception_chain(exc))
                save(path,record)
                diagnostic={'phase':phase,'exception_chain':record['exception_chain'],
                            'raw_path':str(path),'raw_sha256':sha(path),
                            'mutates_model':mutates,'capability_conclusion':'UNKNOWN'}
                raise NativeOperationError('NATIVE_HOST_ERROR:'+str(exc)[:1200],diagnostic) from exc
            save(path,record)
            # The observable MCP invalidates its no-run_code attestation even for trusted reads.
            identity=lambda s:(s['mcp_server_epoch_id'],s['connection_generation'],s['case_load_generation'])
            try:
                changed=identity(before)!=identity(after)
                generation=[*identity(after),after['context_generation']]
            except (KeyError,TypeError) as exc:
                raise NativeOperationError('OWNED_SESSION_IDENTITY_MISSING',
                    {'phase':'continuity_after','exception_chain':exception_chain(exc),
                     'raw_path':str(path),'raw_sha256':sha(path),'mutates_model':mutates,
                     'capability_conclusion':'UNKNOWN'}) from exc
            if changed:
                raise NativeOperationError('OWNED_SESSION_CONTINUITY_LOST',
                    {'phase':'continuity_after','raw_path':str(path),'raw_sha256':sha(path),
                     'mutates_model':mutates,'capability_conclusion':'UNKNOWN'})
            gateway.owned_mutation={'generation':generation,
                                        'scope':'TRUSTED_HOST_CALL','evidence':str(path)}
            if not isinstance(result,dict) or result.get('status')!='ok':
                diagnostic={'phase':'native_result','upstream_error':result,
                            'raw_path':str(path),'raw_sha256':sha(path),
                            'mutates_model':mutates,'capability_conclusion':'UNKNOWN'}
                message=result.get('message',result) if isinstance(result,dict) else result
                raise NativeOperationError('NATIVE_HOST_ERROR:'+str(message)[:1200],diagnostic)
            for line in reversed(str(result.get('stdout','')).splitlines()):
                if line.startswith('UNLOCK_RESULT='):
                    try:
                        value=json.loads(line[len('UNLOCK_RESULT='):])
                    except (ValueError,TypeError) as exc:
                        raise NativeOperationError('NATIVE_HOST_READBACK_INVALID',
                            {'phase':'readback_decode','exception_chain':exception_chain(exc),
                             'raw_path':str(path),'raw_sha256':sha(path),'mutates_model':mutates,
                             'capability_conclusion':'UNKNOWN'}) from exc
                    return {'value':value,'evidence':str(path),'sha256':sha(path),
                            'native_output':native_output_excerpt(result)}
            raise NativeOperationError('NATIVE_HOST_READBACK_MISSING',
                {'phase':'readback_decode','raw_path':str(path),'raw_sha256':sha(path),
                 'mutates_model':mutates,'capability_conclusion':'UNKNOWN'})

    def report_diagnose(self):
        """Closed metadata probe; never computes, creates or activates a report."""
        paths=sorted(ResearchGateway.REPORT_DIAGNOSTIC_PATHS)
        code=('import json\n'
              'observations=[]\n'
              'for path in '+repr(paths)+':\n'
              '    row={"path":path,"active":None,"errors":[]}\n'
              '    node=solver.settings\n'
              '    visited=[]\n'
              '    try:\n'
              '        for part in path.split("."):\n'
              '            visited.append(part)\n'
              '            node=getattr(node,part)\n'
              '        row["exists"]=True\n'
              '        row["class_name"]=type(node).__name__\n'
              '        row["doc"]=str(type(node).__doc__ or "")[:6000]\n'
              '        row["active"]=bool(node.is_active())\n'
              '    except Exception as exc:\n'
              '        row["errors"].append({"phase":"resolve_or_active","native_path":".".join(visited),"type":type(exc).__name__,"message":str(exc)[:2000]})\n'
              '    observations.append(row)\n'
              'print("UNLOCK_RESULT="+json.dumps({"scope":"EXACT_REPORT_METADATA_ONLY","computed":False,"observations":observations}))\n')
        result=self.host(code)
        errors=[error for row in result['value']['observations'] for error in row['errors']]
        from .combustion_resources import observe_load
        resource_load=observe_load(getattr(self,'runtime_directory',None))
        return {**result,'raw_path':result['evidence'],'raw_sha256':result['sha256'],
                'resource_load':resource_load,
                'capability_conclusion':'UNKNOWN','live_solver_contacted':True,
                **({'native_error':'NATIVE_REPORT_DIAGNOSTIC_ERROR',
                    'message':errors[0]['message'],'native_diagnostic':{'phase':'report_metadata',
                    'errors':errors,'raw_path':result['evidence'],'raw_sha256':result['sha256']}}
                   if errors else {})}

    def _initialization_snapshot(self):
        return self.host('''import json
errors=[]
def observe(label,action):
    try:return action()
    except Exception as exc:
        errors.append({"phase":label,"type":type(exc).__name__,"message":str(exc)[:2000]})
        return None
s=solver.settings
i=s.solution.initialization
protected={"setup":s.setup.get_state(),"reports":s.solution.report_definitions.get_state()}
for key,node in [("methods",s.solution.methods),("controls",s.solution.controls),("residual",s.solution.monitor.residual)]:
    protected[key]={"active":node.is_active(),"state":node.get_state() if node.is_active() else None}
v={"protected":protected,"initialization":i.get_state(),
   "data_valid":observe("data_valid",lambda:solver.fields.field_data.is_data_valid()),
   "case_iteration_metadata":observe("case_iteration_metadata",lambda:solver.rp_vars("number-of-iterations")),
   "iteration_metadata_source":"RP number-of-iterations; installed PyFluent CaseFile.iter_count uses this variable. Not proof of current-session solved iterations.",
   "hybrid_internal_iterations":observe("hybrid_internal_iterations",lambda:i.hybrid_init_options.general_settings.iter_count.get_state()),
   "standard_active":observe("standard_active",lambda:i.standard_initialize.is_active()),
   "hybrid_active":observe("hybrid_active",lambda:i.hybrid_initialize.is_active()),"errors":errors}
print("UNLOCK_RESULT="+json.dumps(v,allow_nan=False))
''')

    def initialization_diagnose(self, *, resources, code_identity):
        from .resources import digest
        gateway=self.require(self.task,self.session)
        result=self._initialization_snapshot();v=result['value']
        binding={'task':self.task,'session':self.session,'code':code_identity,
            'generation':list(gateway.generation),'resources':{k:sha(p) for k,p in resources.items() if p}}
        model=v['protected']['setup']['boundary_conditions']['perforated_wall']
        record={'binding':binding,'raw_path':result['evidence'],'raw_sha256':result['sha256'],'snapshot':v}
        observations=getattr(self,'initialization_observations',{})
        observations[result['sha256']]=record;self.initialization_observations=observations
        fields={'source_receipt_sha256':result['sha256'],'generation':binding['generation'],
                'holes_sha256':digest(model),'protected_state_sha256':digest(v['protected']),
                'initialization_state_sha256':digest(v['initialization'])}
        proposals=[]
        for method in ('standard','hybrid'):
            internal=0 if method=='standard' else v['hybrid_internal_iterations']
            if v[method+'_active'] is True and type(internal) is int and 0<=internal<=20:
                proposals.append({'operations':['initialization_probe'],
                    'budget':{'operations':1,'seconds':600,'iterations':0},'domain':{},
                    'contract':{'initialization_probe':{**fields,'method':method,'max_internal_iterations':internal},
                                'operation_limits':{'initialization_probe':1}}})
        return {'status':'OBSERVATION_ONLY_NOT_QUALIFIED','binding':binding,
            'raw_path':result['evidence'],'raw_sha256':result['sha256'],
            'initialization':v['initialization'],'data_valid':v['data_valid'],
            'case_iteration_metadata':v['case_iteration_metadata'],'iteration_metadata_source':v['iteration_metadata_source'],
            'main_solve_api_calls_allowed':0,'hybrid_internal_iterations':v['hybrid_internal_iterations'],
            'standard_active':v['standard_active'],'hybrid_active':v['hybrid_active'],'errors':v['errors'],
            'contract_fields':fields,'available_proposal_shapes':proposals,
            'initialization_note':'Choose an active method with bounded internal iterations; initialization does not prove a CFD result.'}

    def initialization_probe(self, *, resources, code_identity, contract):
        from .resources import BeforeMutationError,digest
        from .research_session import verify_native
        from dsh_fluent.perforated_wall_position import match_input
        try:
            gateway=self.require(self.task,self.session)
            old=getattr(self,'initialization_observations',{}).get(contract['source_receipt_sha256'])
            binding={'task':self.task,'session':self.session,'code':code_identity,
                'generation':list(gateway.generation),'resources':{k:sha(p) for k,p in resources.items() if p}}
            if not old or old['binding']!=binding or sha(old['raw_path'])!=old['raw_sha256']:
                raise ValueError('CURRENT_SERVER_INITIALIZATION_RECEIPT_REQUIRED')
            if binding['generation']!=contract['generation']:raise ValueError('INITIALIZATION_GENERATION_CHANGED')
            pre=self._initialization_snapshot();v=pre['value']
            model=v['protected']['setup']['boundary_conditions']['perforated_wall']
            # An explicitly disabled perforated wall has no discrete-hole fields
            # or input file. Keep the existing checks for enabled hole models;
            # all models still require the complete protected-state readback.
            if model.get('setup_method')!='None':
                scope={'holes':{'count':35,'diameter_m':.002,'cd':.4,'method':'Point-Point',
                    'injection':'wall-liner','extraction':'wall-liner-cold'}}
                verify_native(model,scope)
                if not resources.get('input'):raise ValueError('BOUND_INPUT_REQUIRED')
                match_input(Path(resources['input']).read_text(encoding='ascii'),model)
            if (digest(model)!=contract['holes_sha256'] or digest(v['protected'])!=contract['protected_state_sha256']
                    or digest(v['initialization'])!=contract['initialization_state_sha256']):
                raise ValueError('INITIALIZATION_APPROVED_NATIVE_STATE_CHANGED')
            counter=v['case_iteration_metadata']
            if (v['data_valid'] is not False or type(counter) is not int or counter<0
                    or counter!=old['snapshot']['case_iteration_metadata']):
                raise ValueError('UNINITIALIZED_STABLE_CASE_ITERATION_METADATA_REQUIRED')
            method=contract['method']
            if method not in {'standard','hybrid'} or type(contract['max_internal_iterations']) is not int or not 0<=contract['max_internal_iterations']<=20:
                raise ValueError('INVALID_INITIALIZATION_BUDGET')
            internal=0 if method=='standard' else v['hybrid_internal_iterations']
            if (v[method+'_active'] is not True or type(internal) is not int
                    or not 0<=internal<=contract['max_internal_iterations']):
                raise ValueError('INITIALIZATION_METHOD_OR_INTERNAL_BUDGET_UNVERIFIED')
        except Exception as exc:
            raise BeforeMutationError(str(exc)) from exc
        # Beyond this boundary errors are UNCERTAIN under the existing broker.
        try:
            command='standard_initialize' if method=='standard' else 'hybrid_initialize'
            native=self.host('import json\nsolver.settings.solution.initialization.'+command+'()\n'
                'print("UNLOCK_RESULT="+json.dumps({"initialization_called":True}))\n',mutates=True)
            post=self._initialization_snapshot();after=post['value']
            if (after['protected']!=v['protected'] or after['data_valid'] is not True
                    or type(after['case_iteration_metadata']) is not int
                    or after['case_iteration_metadata'] not in (0,counter)
                    or any(sha(p)!=binding['resources'][k] for k,p in resources.items() if p)):
                raise ValueError('INITIALIZATION_POSTCONDITION_UNCERTAIN')
            receipt={'schema':'initialization-probe.v1','status':'INITIALIZED_NOT_QUALIFIED',
                'binding':binding,'contract':contract,'method':method,
                'configured_internal_iterations':internal,'actual_internal_iterations':'SEE_NATIVE_STDOUT_NOT_INFERRED',
                'main_solver_iterations':0,'data_valid':True,'protected_state_unchanged':True,
                'main_solver_iterations_evidence':'Fixed trusted initialization-only code; zero main-solve API calls. Not inferred from Case iteration metadata.',
                'case_iteration_metadata_before':counter,'case_iteration_metadata_after':after['case_iteration_metadata'],
                'pre':{'path':pre['evidence'],'sha256':pre['sha256']},
                'native':{'path':native['evidence'],'sha256':native['sha256'],
                          'diagnostic_output':native.get('native_output')},
                'post':{'path':post['evidence'],'sha256':post['sha256']},
                'native_marking_qualified':False,'cfd_result_valid':False}
            path=gateway.evidence/('initialization-probe-'+uuid4().hex+'.json');save(path,receipt)
            return {**receipt,'receipt_path':str(path),'receipt_sha256':sha(path)}
        except BaseException:
            self.close()
            raise

    def marking_inspect(self, *, resources, code_identity, context_id, phase='metadata'):
        """Closed native read collector. Raw arrays never become invented face IDs.

        This collects observations, not admission. Only independently validated
        identities and complete current receipts may enter qualification later.
        Agent input selects one of two fixed read operations, never Python/paths.
        """
        if phase not in {'metadata', 'surface', 'tag_export','associate'}:
            raise ValueError('MARKING_READ_PHASE_NOT_ALLOWED')
        gateway=self.require(self.task,self.session)
        binding={'task_id':self.task,'session_id':self.session,
                 'case_sha256':gateway.case_sha,'code_sha256':code_identity,
                 'context_id':context_id,'generation':list(gateway.generation),
                 'resource_sha256':{k:sha(v) for k,v in resources.items() if v}}
        code='''import json
errors=[]
def observe(label, action):
    try:return action()
    except Exception as exc:
        errors.append({"phase":label,"type":type(exc).__name__,"message":str(exc)[:2000]})
        return None
before=solver.settings.setup.boundary_conditions.perforated_wall.get_state()
groups=before.get("model_setup",{}).get("injection",[])
assert len(groups)==1,"SINGLE_BOUND_PERFORATED_GROUP_REQUIRED"
group=groups[0]
walls=[group["injection_thread"],group["extraction_thread"]]
assert set(walls)=={"wall-liner","wall-liner-cold"},"BOUND_WALL_PAIR_REQUIRED"
info=solver.fields.field_data
fields=observe("scalar_field_catalog",lambda:info.scalar_fields())
surfaces=observe("surface_catalog",lambda:info.surfaces())
catalog_shape=type(fields).__name__
field_map=fields if isinstance(fields,dict) else {k:{"metadata":"UNAVAILABLE_NAME_ONLY"} for k in (fields or [])}
tag_fields={k:v for k,v in field_map.items() if "tag" in (k+" "+str(v)).lower() and "face" in (k+" "+str(v)).lower()}
export_quantities=observe("ascii_export_quantity_metadata",lambda:solver.settings.file.export.ascii.quantities.allowed_values())
export_tags=[k for k in (export_quantities or []) if "tag" in str(k).lower() and "face" in str(k).lower()]
export_active=observe("ascii_export_active",lambda:solver.settings.file.export.ascii.is_active())
data_valid=observe("public_data_valid",lambda:info.is_data_valid())
surface_map=surfaces if isinstance(surfaces,dict) else {k:{"metadata":"UNAVAILABLE_NAME_ONLY"} for k in (surfaces or [])}
surface_info={w:surface_map.get(w) for w in walls}
result={"phase":"metadata","native_definition":before,"walls":surface_info,"tag_fields":tag_fields,"errors":errors,
        "direct_per_hole_interface":"UNKNOWN","face_id_association":"UNKNOWN","qualified":False,
        "available_field_metadata_count":len(fields or {}),"catalog_shape":catalog_shape,"surface_catalog_shape":type(surfaces).__name__,"data_valid":data_valid,
        "available_names":list(field_map),"export_tag_quantities":export_tags,"export_command_active":export_active,
        "export_executed":False}
'''
        if phase in {'surface','associate'}:
            code+='''from ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest,SurfaceDataType,ScalarFieldDataRequest
field=list(tag_fields)[0] if len(tag_fields)==1 else None
result["phase"]="surface"
result["surface_samples"]={}
for wall in walls:
    mesh=observe("geometry:"+wall,lambda:solver.fields.field_data.get_field_data(SurfaceFieldDataRequest(surfaces=[wall],data_types=[SurfaceDataType.Vertices,SurfaceDataType.FacesConnectivity,SurfaceDataType.FacesNormal,SurfaceDataType.FacesCentroid]))[wall])
    values=observe("tagged_face:"+wall,lambda:solver.fields.field_data.get_field_data(ScalarFieldDataRequest(field_name=field,surfaces=[wall],node_value=False,boundary_value=True))[wall]) if field is not None else None
    row={"field":field,"face_ids":None,"identity_status":"UNKNOWN_NOT_ARRAY_INDEX"}
    if mesh is not None:
        assert len(mesh.connectivity)<=200000 and len(mesh.vertices)<=1200000,"SURFACE_SIZE_LIMIT"
        row.update(vertices=mesh.vertices.reshape((-1,3)).tolist(),connectivity=[f.tolist() for f in mesh.connectivity],normals=mesh.face_normals.reshape((-1,3)).tolist(),centroids=mesh.face_centroids.reshape((-1,3)).tolist())
    if values is not None:
        assert len(values)<=200000,"FIELD_SIZE_LIMIT"
        row["tagged_face_values"]=values.tolist()
    result["surface_samples"][wall]=row
'''
        exports={}
        if phase=='tag_export':
            # Observation output only: the Agent cannot choose a path, quantity,
            # surface or command. No Case/Data save, report creation or solve.
            evidence_root=gateway.evidence.resolve(strict=True)
            if gateway.evidence.is_symlink():raise ValueError('MARKING_EVIDENCE_LINK_REFUSED')
            export_dir=evidence_root/('tag-export-'+uuid4().hex)
            export_dir.mkdir(exist_ok=False)
            exports={w:export_dir/(w+'.csv') for w in ('wall-liner','wall-liner-cold')}
            if any(not p.resolve().is_relative_to(evidence_root) or p.exists() for p in exports.values()):
                raise ValueError('MARKING_EXPORT_PATH_REFUSED')
            code+='''assert export_active is True and "tagged-face" in export_tags,"NATIVE_TAG_EXPORT_UNAVAILABLE"
result["phase"]="tag_export"
result["export_attempted"]=True
result["export_results"]={}
'''
            for wall,path in exports.items():
                code+='observe('+repr('tag_export:'+wall)+',lambda:solver.settings.file.export.ascii(file_name='+repr(str(path))+',surface_name_list=['+repr(wall)+'],delimiter="comma",quantities=["tagged-face"],location="cell-center"))\n'
            code+='result["export_executed"]=not any(e["phase"].startswith("tag_export:") for e in errors)\n'
        code+='''after=solver.settings.setup.boundary_conditions.perforated_wall.get_state()
assert before==after,"NATIVE_DEFINITION_DRIFT_DURING_COLLECTION"
result["definition_stable"]=True
print("UNLOCK_RESULT="+json.dumps(result,allow_nan=False))
'''
        result=self.host(code)
        if any(sha(v)!=binding['resource_sha256'][k] for k,v in resources.items() if v):
            raise ValueError('MARKING_RESOURCE_DRIFT')
        value=result['value']
        # The outer RuntimeError may omit a more precise Fluent precondition
        # printed by compute nodes. Keep that bounded text visible to the Agent,
        # while the complete original transcript remains SHA-bound in the receipt.
        if result.get('native_output',{}).get('text'):
            value['native_diagnostic_output']={**result['native_output'],
                'raw_path':result['evidence'],'raw_sha256':result['sha256']}
        export_receipts={}
        for wall,path in exports.items():
            row={'path':str(path),'status':'NOT_PRODUCED','native_face_identity':'UNKNOWN'}
            if path.exists():
                if path.is_symlink() or not path.resolve().is_relative_to(evidence_root):
                    raise ValueError('MARKING_EXPORT_ESCAPE_REFUSED')
                size=path.stat().st_size
                if size>64*1024*1024:raise ValueError('MARKING_EXPORT_SIZE_LIMIT')
                with path.open('r',encoding='ascii',errors='strict') as stream:
                    preview=[stream.readline().strip()[:500] for _ in range(4)]
                row.update(status='OBSERVATION_ONLY_NOT_QUALIFIED',sha256=sha(path),size_bytes=size,preview=preview)
            export_receipts[wall]=row
        receipt={'schema':'native-marking-observation.v1','binding':binding,
                 'raw_path':result['evidence'],'raw_sha256':result['sha256'],
                 'phase':phase,'status':'OBSERVED_NOT_QUALIFIED','qualified':False,
                 'direct_per_hole_interface':'UNKNOWN','face_id_association':'UNKNOWN',
                 'reason':'Raw surface arrays/export row numbers are not stable global face IDs; independent identity/coverage validation required.',
                 'export_artifacts':export_receipts}
        path=gateway.evidence/('marking-observation-'+uuid4().hex+'.json')
        save(path,receipt)
        observations=getattr(self,'marking_observations',{})
        observations[sha(path)]=str(path)
        self.marking_observations=observations
        association={}
        if phase=='associate':
            from .research_session import verify_native
            from dsh_fluent.perforated_wall_position import match_input
            try:
                verify_native(value['native_definition'],{'holes':{'count':35,'diameter_m':.002,'cd':.4,
                    'method':'Point-Point','injection':'wall-liner','extraction':'wall-liner-cold'}})
                if not resources.get('input'):raise ValueError('BOUND_INPUT_REQUIRED')
                match_input(Path(resources['input']).read_text(encoding='ascii'),value['native_definition'])
                association=self._associate_native_faces(value,resources,binding,result)
            except Exception as exc:
                rejected={'schema':'native-face-association.v1','binding':binding,'qualified':False,
                    'status':'REJECTED_UNKNOWN','reason':str(exc)[:4000],
                    'raw_path':result['evidence'],'raw_sha256':result['sha256']}
                rejected_path=gateway.evidence/('association-rejected-'+uuid4().hex+'.json');save(rejected_path,rejected)
                association={'native_error':'NATIVE_FACE_ASSOCIATION_REJECTED','message':str(exc)[:2000],
                    'association_status':'REJECTED_UNKNOWN','association_path':str(rejected_path),
                    'association_sha256':sha(rejected_path)}
        summary={k:v for k,v in value.items() if k!='surface_samples'}
        if 'surface_samples' in value:
            summary['surface_samples']={w:{'vertices':len(r.get('vertices',[])),
                'faces':len(r.get('connectivity',[])),'values':len(r.get('tagged_face_values',[])),
                'field':r['field'],'unique_values':sorted(set(r.get('tagged_face_values',[])))[:12],
                'face_id_association':r['identity_status']} for w,r in value['surface_samples'].items()}
        return {**receipt,'receipt_path':str(path),'receipt_sha256':sha(path),'observations':summary,
                'live_solver_contacted':True,'solver_iterations':0,'model_modified':False,**association}

    def _associate_native_faces(self, value, resources, binding, raw):
        """Trusted file-only reader; no Fluent connection/SDK execution in child.

        Reuse the installed Fluent Python's h5py/Case Mesh reader, avoiding any
        dependency or environment change. Agent cannot supply source or paths.
        """
        program='''import sys,json,h5py
sys.path.insert(0,sys.argv[1])
from ansys.fluent.core.filereader.case_file import Mesh
from dsh_fluent.pre_simulation.native_hole_tags import join_native_tagged_faces,position_native_decomposition
v=json.load(sys.stdin)
with h5py.File(sys.argv[2],"r") as handle:
    sides=join_native_tagged_faces(Mesh(handle),v["observation"]["surface_samples"],v["observation"]["walls"])
holes=v["observation"]["native_definition"]["model_setup"]["injection"][0]["holes_setup"]["injection_hole"]
proof=position_native_decomposition(holes,sides,context=v["context"])
print(json.dumps({"sides":sides,"proof":proof},allow_nan=False))
'''
        from .resources import digest
        payload={'observation':value,'context':{'source_api':'OFFICIAL_FIELD_DATA_TAGGED_FACE_PLUS_BOUND_CASE_MESH',
            'runtime_generation':digest(binding['generation']),'case_digest':binding['case_sha256'],
            'export_digest':raw['sha256']}}
        env={k:v for k,v in os.environ.items() if k.lower() in {'systemroot','windir','path','temp','tmp'}}
        home=self.workspace/('case-reader-'+uuid4().hex)
        (home/'AppData/Local').mkdir(parents=True);(home/'AppData/Roaming').mkdir()
        env.update(HOME=str(home),USERPROFILE=str(home),LOCALAPPDATA=str(home/'AppData/Local'),
                   APPDATA=str(home/'AppData/Roaming'))
        child=subprocess.run([str(self.python),'-I','-B','-X','utf8','-c',program,str(self.root/'src'),str(resources['case'])],
            input=json.dumps(payload,allow_nan=False),text=True,encoding='utf-8',capture_output=True,
            timeout=90,env=env,cwd=self.workspace,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if child.returncode!=0:raise ValueError('NATIVE_FACE_IDENTITY_OR_POSITION_CHECK_FAILED: '+child.stderr[-3500:])
        if len(child.stdout)>16*1024*1024:raise ValueError('NATIVE_ASSOCIATION_RESULT_SIZE_LIMIT')
        verified=json.loads(child.stdout)
        if (self.gateway is None or self.gateway.generation!=tuple(binding['generation'])
                or any(sha(p)!=binding['resource_sha256'][k] for k,p in resources.items() if p)):
            raise ValueError('NATIVE_ASSOCIATION_RESOURCE_OR_GENERATION_DRIFT')
        current=self.host('import json\nprint("UNLOCK_RESULT="+json.dumps(solver.settings.setup.boundary_conditions.perforated_wall.get_state()))\n')
        if current['value']!=value['native_definition']:raise ValueError('NATIVE_DEFINITION_DRIFT_AFTER_ASSOCIATION')
        for side in verified['sides'].values():side['binding']=binding
        record={'schema':'native-face-association.v1','binding':binding,
            'provenance':'NATIVE_TAGS + DETERMINISTIC_DECOMPOSITION',
            'native_source':{'raw_path':raw['evidence'],'raw_sha256':raw['sha256']},
            'native_definition':value['native_definition'],'sides':verified['sides'],'proof':verified['proof'],
            'current_readback':{'path':current['evidence'],'sha256':current['sha256']},
            'status':'BASELINE_MARKING_VERIFIED_NOT_POSITION_QUALIFIED','solver_executed':False}
        path=self.gateway.evidence/('native-face-association-'+uuid4().hex+'.json');save(path,record)
        records=getattr(self,'native_marking_records',{});records[sha(path)]=str(path);self.native_marking_records=records
        return {'association_status':record['status'],'association_path':str(path),'association_sha256':sha(path),
            'face_id_association':'VERIFIED_DETERMINISTIC_CASE_TOPOLOGY_JOIN',
            'provenance':record['provenance'],'verified_holes_per_side':{s:x['verified_holes'] for s,x in verified['proof']['sides'].items()},
            'marked_faces_per_side':{s:x['marked_face_count'] for s,x in verified['sides'].items()},
            'position_qualification':'NONZERO_PROBE_AND_RESTORE_NOT_RUN','solver_executed':False}

    def inspect_input(self, path):
        # File parsing stays on the trusted host. Official MCP does not allow pathlib/domain imports.
        from dsh_fluent.perforated_wall_position import match_input, parse_input
        path=Path(path);text=path.read_bytes().decode('ascii');parsed=parse_input(text)
        query=self.research('get_state',{'paths':['setup.boundary_conditions.perforated_wall']},self.task,self.session)
        state=query.get('result',{}).get('setup.boundary_conditions.perforated_wall')
        if not isinstance(state,dict):raise ValueError('COMPLETE_NATIVE_STATE_REQUIRED')
        comparison=None
        try:match_input(text,state);equal=True
        except ValueError as exc:equal=False;comparison=str(exc)
        result={'file_native_definition_equal':equal,'comparison_error':comparison,'encoding':'ASCII',
                'input_sha256':sha(path),'file_record_count':sum(len(g['rows']) for g in parsed['groups']),
                'native_definition':state,'native_receipt':query['native_receipt'],
                'application_status':'EXISTING_DEFINITION_MATCH' if equal else 'NOT_CURRENT_NATIVE_DEFINITION',
                'tagged_face_per_hole':'UNKNOWN','new_file_applied':False}
        save(self.gateway.evidence/('input-compare-'+uuid4().hex+'.json'),result)
        return result

    def position(self, input_file, values, output, task, case_sha):
        from dsh_fluent.perforated_wall_position import discover, apply_candidate, digest
        from .proxy import SolverProxy
        solver=SolverProxy(self)
        state=solver.settings.setup.boundary_conditions.perforated_wall.get_state()
        group=state['model_setup']['injection'][0]
        meshes={side:solver.mesh(group[key]) for side,key in [('injection','injection_thread'),('extraction','extraction_thread')]}
        adapter,meshes,baseline=discover(solver,Path(input_file).read_text(encoding='ascii'),case_sha,task,meshes=meshes)
        adapter['adapter_sha256']=digest(adapter)
        result=apply_candidate(solver,adapter,values,output,task_id=task,case_sha256=case_sha,qualification_probe=True,meshes=meshes)
        result['tagged_face_per_hole']='UNKNOWN'
        return result

    def basic_snapshot(self, *, resources, code_identity, context_id):
        """Current closed R collector/producer, no initialization or writes."""
        from dsh_fluent.perforated_wall_position import (BASIC_POLICY, KIND, match_input,
            cylinder_frame,local_cylinder_patch,array_layout,digest as position_digest)
        from dsh_fluent.auxiliary_files import companion_inventory
        gateway=self.require(self.task,self.session)
        result=self.host('''import json
from ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest,SurfaceDataType,ScalarFieldDataRequest
errors=[]
def observe(label, action):
    try:return action()
    except Exception as exc:
        errors.append({"phase":label,"type":type(exc).__name__,"message":str(exc)[:2000]})
        return None
setup=solver.settings.setup.get_state()
model=solver.settings.setup.boundary_conditions.perforated_wall.get_state()
v={"setup":setup,"model":model,"errors":errors,
   "native_model_on":observe("native_model_on",lambda:solver.rp_vars("perforated/model-on?")),
   "native_model_valid":observe("native_model_valid",lambda:solver.rp_vars("perforated/model-setup-valid?")),
   "data_valid":observe("data_valid",lambda:solver.fields.field_data.is_data_valid()),
   "temperature_unit":observe("temperature_unit",lambda:solver.settings.setup.general.units_settings.units["temperature"].get_state()),
   "reports":observe("report_definitions",lambda:solver.settings.solution.report_definitions.get_state()),
   "pressure":observe("operating_pressure",lambda:solver.settings.setup.general.operating_conditions.operating_pressure.get_state()),
   "surfaces":{},"numerics":{}}
v["boundary_inventory"]=[]
for kind,items in setup["boundary_conditions"].items():
    # These are configuration Groups, not mesh-zone NamedObject collections.
    if kind in {"perforated_wall","settings","non_reflecting_bc"} or not items:continue
    node=getattr(solver.settings.setup.boundary_conditions,kind)
    names=observe("boundary_names:"+kind,lambda:node.get_object_names())
    if not isinstance(items,dict) or names is None or set(names)!=set(items):
        errors.append({"phase":"boundary_inventory:"+kind,"type":"IncompleteNativeInventory","message":"NamedObject/state identity mismatch"})
        continue
    v["boundary_inventory"].extend({"name":name,"type":kind,"definition":items[name]} for name in names)
for key in ["methods","controls","monitor.residual"]:
    node=solver.settings.solution
    for part in key.split("."):node=getattr(node,part)
    v["numerics"][key]=observe("numerics:"+key,lambda:node.get_state())
for wall in ["wall-liner","wall-liner-cold"]:
    mesh=observe("mesh:"+wall,lambda:solver.fields.field_data.get_field_data(SurfaceFieldDataRequest(surfaces=[wall],data_types=[SurfaceDataType.Vertices,SurfaceDataType.FacesConnectivity,SurfaceDataType.FacesNormal]))[wall])
    row={}
    if mesh is not None:row.update(vertices=mesh.vertices.reshape((-1,3)).tolist(),faces=[f.tolist() for f in mesh.connectivity],normals=mesh.face_normals.reshape((-1,3)).tolist())
    tags=observe("tags:"+wall,lambda:solver.fields.field_data.get_field_data(ScalarFieldDataRequest(field_name="tagged-face",surfaces=[wall],node_value=False,boundary_value=True))[wall]) if v["data_valid"] else None
    row["tagged_face_values"]=tags.tolist() if tags is not None else []
    v["surfaces"][wall]=row
assert model==solver.settings.setup.boundary_conditions.perforated_wall.get_state(),"BASIC_COLLECTION_DRIFT"
print("UNLOCK_RESULT="+json.dumps(v,allow_nan=False))
''')
        v=result['value']
        if not v.get('data_valid'):
            return {'native_basic_validation':'UNKNOWN','reason':'CURRENT_INITIAL_FIELD_REQUIRED_USE_EXPLICIT_D_INITIALIZATION_PLAN',
                'raw_path':result['evidence'],'raw_sha256':result['sha256'],'solver_executed':False}
        if v.get('errors'):
            return {'native_basic_validation':'UNKNOWN','native_error':'NATIVE_BASIC_COLLECTION_ERROR',
                'message':str(v['errors'])[:2000],'raw_path':result['evidence'],'raw_sha256':result['sha256'],'solver_executed':False}
        text=Path(resources['input']).read_bytes().decode('ascii');match_input(text,v['model'])
        group=v['model']['model_setup']['injection'][0];holes=group['holes_setup']['injection_hole']
        frame=cylinder_frame(local_cylinder_patch(v['surfaces']['wall-liner'],holes))
        frame['scope']='NATIVE_LOCAL_COORDINATE_TRANSFORM_ONLY_NOT_PER_HOLE_MESH_MAPPING'
        layout=array_layout(group,frame,[7,5])
        from .resources import digest
        binding={'task_id':self.task,'session_id':self.session,'case_sha256':sha(resources['case']),
            'source_input_sha256':sha(resources['input']),'code_sha256':code_identity,'context_id':context_id,
            'generation':list(gateway.generation),'resource_sha256':digest({k:sha(p) for k,p in resources.items() if p}),
            'frame_sha256':position_digest(frame),'raw_receipt_sha256':result['sha256']}
        folder=self.workspace/'native-basic'/uuid4().hex;folder.mkdir(parents=True)
        import shutil
        shutil.copyfile(result['evidence'],folder/'native-raw.json')
        adapter={'kind':KIND,'index':0,'state':group,'model_state':v['model'],'frame':frame,'layout':layout,
            'source_text':text,'source_input_sha256':sha(resources['input']),'case_sha256':binding['case_sha256'],
            'task_id':self.task,'surface':'wall-liner','mesh_sha256':{},'artifact_directory':str(folder/'candidates'),
            'reference':'SI axial coordinates and deg rigid rotation about current mesh-verified cylinder axis; NOT per-hole mapping',
            'native_evidence_binding':binding,'qualification':{'policy':BASIC_POLICY,
                'status':'PREPARED_FOR_GUARDED_EXECUTION','native_basic_source_pass':True,
                'enhanced_geometry_analysis':'UNKNOWN','per_hole_mapping_verification':'NOT_VERIFIED'}}
        adapter['adapter_sha256']=position_digest(adapter)
        s=v['setup'];models=s['models'];species=models['species']['model']
        signature={'fluent_version':'Ansys Fluent 2026 R1','product_version':'26.1','dimension':3,
            'physics':{'energy':models['energy']['enabled'],'species':species.get('option') if isinstance(species,dict) else species},
            'reports':v['reports'],'cell_zones':[{'name':name,'type':kind,'definition':definition} for kind,items in s['cell_zone_conditions'].items() for name,definition in items.items()],
            'boundaries':v['boundary_inventory'],
            'native_controls':{'perforated_wall':v['model'],'position_groups':[adapter]},
            'solver_readbacks':v['numerics'],
            'pressure_reference':{'kind':'static_gauge','unit':'Pa','operating_pressure_pa':v['pressure'],
                'source':'native operating_pressure.get_state','verification':'VERIFIED'}}
        profile={'case_file':str(resources['case']),'case_sha256':binding['case_sha256'],'dimension':3,
            'product_version':'26.1','signature':signature,'signature_sha256':position_digest(signature),
            'auxiliary_inventory':companion_inventory(str(resources['case']))}
        record={'policy':BASIC_POLICY,'binding':binding,'collector_code_sha256':__import__('hashlib').sha256(
            json.loads(Path(result['evidence']).read_text())['code'].encode()).hexdigest(),
            'raw_receipt_sha256':result['sha256'],'observed_at':__import__('time').time(),
            'enhanced_geometry_analysis':'UNKNOWN','per_hole_mapping_verification':'NOT_VERIFIED','solver_executed':False}
        save(folder/'native-basic.json',record);save(folder/'position-adapter.json',adapter);save(folder/'profile.json',profile)
        hashes={name:sha(folder/name) for name in ('native-basic.json','native-raw.json','position-adapter.json','profile.json')}
        from dsh_fluent.position_qualification import admit_basic
        admit_basic(folder,allowed_root=self.workspace,task_id=self.task,session_id=self.session,
            code_sha256=code_identity,generation=gateway.generation,trusted_receipts=hashes)
        records=getattr(self,'basic_records',{});records[sha(folder/'native-basic.json')]={'folder':str(folder),'hashes':hashes};self.basic_records=records
        from dsh_fluent.parameter_rules import resolve_parameters
        from dsh_fluent.metric_catalog import resolve_metrics
        params=resolve_parameters(signature);metrics=resolve_metrics(signature)
        return {'native_basic_validation':'PASS','snapshot_id':sha(folder/'native-basic.json'),'folder':str(folder),
            'binding':binding,'frame':frame,'layout':layout,'parameters':[x.public_dict() for x in params if x.native_control],
            'metrics':[x.public_dict() for x in metrics if 'wall-liner' in x.locations or x.kind=='flux'],
            'combustion_preset_catalog':__import__('dsh_fluent.capability_registry',fromlist=['CapabilityRegistry']).CapabilityRegistry(
                profile,{p.key:p for p in params},{m.key:m for m in metrics}).llm_context()['case_evidence']['combustion_preset_catalog'],
            'numerical_readback':v['numerics'],'physics':signature['physics'],
            'enhanced_geometry_analysis':'UNKNOWN','per_hole_mapping_verification':'NOT_VERIFIED','solver_executed':False}

    def objective(self, name, surface, *, create=False, report_type='surface-areaavg'):
        if report_type not in {'surface-areaavg','surface-facetmax'}:
            raise ValueError('EXACT_MEAN_OR_FACET_MAX_REPORT_REQUIRED')
        from .resources import BeforeMutationError
        from .research_session import snapshot
        before=None
        try:
            probe_receipt=self.host('import json\nr=solver.settings.solution.report_definitions.surface\n'
                'unit=solver.settings.setup.general.units_settings.units["temperature"].get_state()\n'
                'assert unit["unit_name"]=="K" and unit["scale_factor"]==1 and unit["offset"]==0,"NATIVE_KELVIN_UNIT_REQUIRED"\n'
                'assert '+repr(surface)+' in solver.settings.setup.boundary_conditions.wall.get_object_names(),"TARGET_WALL_NOT_FOUND"\n'
                'exists='+repr(name)+' in r.get_object_names()\n'
                'print("UNLOCK_RESULT="+json.dumps({"exists":exists,"state":r['+repr(name)+'].get_state() if exists else None}))\n')
            probe=probe_receipt['value']
            if probe['exists']:
                state=probe['state']
                if state.get('report_type')!=report_type or state.get('field')!='temperature' or state.get('surface_names')!=[surface]:
                    raise ValueError('EXISTING_REPORT_CONTRACT_MISMATCH_NO_OVERWRITE')
                create=False
            elif not create:raise ValueError('REPORT_NOT_FOUND_USE_APPROVED_OBJECTIVE_CREATE')
            if create:before=snapshot(self)
        except Exception as exc:
            error=BeforeMutationError(str(exc))
            if hasattr(exc,'native_diagnostic'):
                error.native_diagnostic={**exc.native_diagnostic,'operation_phase':'objective_preflight'}
            elif 'probe_receipt' in locals():
                error.native_diagnostic={'phase':'objective_contract','operation_phase':'objective_preflight',
                    'exception_chain':exception_chain(exc),'raw_path':probe_receipt['evidence'],
                    'raw_sha256':probe_receipt['sha256'],'mutates_model':False,'capability_conclusion':'UNKNOWN'}
            raise error from exc
        # Fail before writing if the requested Kelvin unit is not the active native unit.
        code=('import json\nr=solver.settings.solution.report_definitions.surface\n'
              'unit=solver.settings.setup.general.units_settings.units["temperature"].get_state()\n'
              'assert unit["unit_name"]=="K" and unit["scale_factor"]==1 and unit["offset"]==0,"NATIVE_KELVIN_UNIT_REQUIRED"\n'
              'walls=solver.settings.setup.boundary_conditions.wall.get_object_names()\n'
              'assert '+repr(surface)+' in walls,"TARGET_WALL_NOT_FOUND"\n')
        if create:
            code+=('assert '+repr(name)+' not in r.get_object_names(),"REPORT_ALREADY_EXISTS_INSPECT_FIRST"\n'
                   'r['+repr(name)+']={"report_type":'+repr(report_type)+',"field":"temperature","surface_names":['+repr(surface)+']}\n')
        code+=('state=r['+repr(name)+'].get_state()\n'
               'assert state.get("report_type")=='+repr(report_type)+',"EXACT_TEMPERATURE_REPORT_TYPE_REQUIRED"\n'
               'assert state.get("field")=="temperature","STATIC_TEMPERATURE_READBACK_REQUIRED"\n'
               'assert state.get("surface_names")==['+repr(surface)+'],"EXACT_SURFACE_READBACK_REQUIRED"\n'
               'print("UNLOCK_RESULT="+json.dumps({"name":'+repr(name)+',"definition":state,"unit":unit,"scope":"REPORT_DEFINITION_ONLY","physical_validity":"NOT_VERIFIED"}))\n')
        result=self.host(code,mutates=create)
        if before is not None:
            after=snapshot(self)
            if name not in after['reports'].get('surface',{}):raise ValueError('REPORT_COLLECTION_READBACK_MISSING')
            after['reports']['surface'].pop(name)
            if after!=before:raise ValueError('REPORT_CREATION_CHANGED_UNAPPROVED_CONDITIONS')
        return {**result,'created':create,'existing_verified':probe['exists'],'protected_conditions_unchanged':before is not None}

    def save_reload(self, output):
        gateway=self.require(self.task,self.session)
        if Path(output).exists():
            raise ValueError('FRESH_OUTPUT_REQUIRED')
        from .research_session import snapshot
        before=snapshot(self)
        self.host('import json\nsolver.settings.file.write_case(file_name='+repr(str(output))+')\nprint("UNLOCK_RESULT="+json.dumps({"saved":True}))\n',mutates=True)
        asyncio.run(call(gateway.endpoint,'disconnect',{},timeout=60))
        folder=gateway.evidence/('reload-'+uuid4().hex);folder.mkdir()
        fresh=ResearchGateway(gateway.endpoint,output,folder,gateway.ownership)
        asyncio.run(fresh.initialize());self.gateway=fresh
        after=snapshot(self)
        save(folder/'full-protected-readback.json',{'before':before,'after':after})
        if before!=after:
            raise ValueError('INDEPENDENT_RELOAD_MISMATCH')
        self.status.update(case_copy=str(output),case_sha256=sha(output),native_scan='INDEPENDENT_RELOAD_VERIFIED')
        self.unsaved_changes=False
        self.status['unsaved_changes']=False
        return {'readback_equal':True,'evidence':str(folder/'full-protected-readback.json'),'output_case':str(output),'sha256':sha(output),
                'scope':'FULL_SETUP_REPORTS_ACTIVE_METHODS_CONTROLS_RESIDUAL_PERSISTENCE','tagged_face_per_hole':'NOT_VERIFIED'}

    def release_idle(self):
        """Normal release only after caller checked Task/Job and pending writes."""
        from .resources import NativeResourceConflict
        with self.connect_lock:
            if self.unsaved_changes:raise ValueError('UNSAVED_NATIVE_STATE_PRESERVED')
            gateway=self.require(self.task,self.session)
            with gateway.lock:
                gateway.check_identity(asyncio.run(call(gateway.endpoint,'session_status',{})))
            self.close(normal_only=True)
            if self.status.get('cleanup_unconfirmed'):raise ValueError('OWNED_CLEANUP_UNCONFIRMED_NO_NEW_CONNECTION')

    def close(self, *, normal_only=False):
        # Cleanup is a resource obligation, required even when the compute budget has expired.
        with self.lock, self.cleanup_lock:
            self.closing=True
            try:self._close_owned(normal_only=normal_only)
            finally:
                self.closing=False

    def _close_owned(self, *, normal_only=False):
        children=[]
        if self.proc and self.proc.poll() is None:
            try:
                parent=psutil.Process(self.proc.pid)
                if parent.create_time()==self.process_created:
                    children=[(p.pid,p.create_time()) for p in parent.children(recursive=True)]
            except psutil.Error:pass
        gateway=self.gateway
        if normal_only and gateway:
            try:
                result=asyncio.run(call(gateway.endpoint,'disconnect',{},timeout=30))
                if result.get('status')!='ok':raise ValueError('NORMAL_DISCONNECT_NOT_CONFIRMED')
            except Exception:
                self.status['cleanup_unconfirmed']=['MCP disconnect not confirmed; session preserved']
                return
        if self.timer:
            self.timer.cancel()
        self.gateway=None
        if gateway and not normal_only:
            try:asyncio.run(call(gateway.endpoint,'disconnect',{},timeout=30))
            except Exception:pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:self.proc.kill()
        for stream in getattr(self,'streams',[]):
            stream.close()
        # A failed MCP disconnect must not leave our own solver running beyond its lease.
        stopped=[];unconfirmed=[]
        for pid,created in reversed(children):
            try:
                child=psutil.Process(pid)
                if child.create_time()!=created:continue
                if normal_only and any(word in child.name().lower() for word in ('fluent','cortex','fl_mpi')):
                    try:child.wait(timeout=5)
                    except psutil.TimeoutExpired:unconfirmed.append(pid)
                    continue
                child.terminate()
                try:child.wait(timeout=2)
                except psutil.TimeoutExpired:child.kill();child.wait(timeout=2)
                stopped.append(pid)
            except psutil.NoSuchProcess:pass
            except psutil.Error:unconfirmed.append(pid)
        self.status.update(connection='DISCONNECTED',resource_released=not unconfirmed,
                           cleanup_terminated_owned_children=stopped,cleanup_unconfirmed=unconfirmed)
