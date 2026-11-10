"""Thin development composition for the accepted v0.5 UI and Platform API."""
import asyncio
import json
from pathlib import Path
import shutil
import threading
from uuid import uuid4

from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .resources import digest, sha, safe_path
from .operations import Operations
from .native import OwnedNative, discovery






class ExecutionPrepare(BaseModel):
    model_config=ConfigDict(extra='forbid')
    plan: str
    seconds: int = Field(ge=1,le=14400)


class Controller:
    def __init__(self,root,workspace,evidence):
        self.root,self.workspace,self.evidence=map(Path,(root,workspace,evidence))
        self.config=json.loads((self.root/'config/development.json').read_text(encoding='utf-8'))
        self.operations=Operations(workspace)
        self.native_sessions={}
        self.resource_lock=threading.RLock()
        self.connection_lock=threading.Lock()
        assets_path=self.root.parent/'runtime-assets.json'
        assets=json.loads(assets_path.read_text(encoding='utf-8')) if assets_path.is_file() else {}
        self.single_solver_seat=(assets.get('primary_source')==str(self.root) and assets.get('primary_workspace')==str(self.workspace) and assets.get('max_native_sessions')==1)
        self.app=None
        self.tools=None
        from .execution import ExecutionBroker
        self.execution=ExecutionBroker(self)

    def code_identity(self):
        files={str(p.relative_to(self.root)):sha(p) for folder in ('src','plugins','services','config')
               for p in (self.root/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts}
        for rel in ('scripts/start_development.py','scripts/start_p2_observer.py','scripts/check_p3_security.py'):
            files[rel]=sha(self.root/rel)
        return digest(files)

    def native_for(self,task,session=None):
        current=self.app.state.store.task(task)
        if session is not None and session!=current['session_id']:
            raise ValueError('TASK_SESSION_RESOURCE_MISMATCH')
        key=(task,current['session_id'])
        with self.resource_lock:
            if key not in self.native_sessions:
                self.native_sessions[key]=OwnedNative(self.root,self.workspace,self.evidence,self.config['fluent_python'])
            return self.native_sessions[key]

    def resources(self,task):
        from .sessions import task_resources
        return task_resources(self,task)

    def check_release(self,task):
        from .resources import BeforeMutationError
        if any(r['task']==task and r['status']=='RUNNING' for r in self.execution.runs.values()):
            raise BeforeMutationError('TASK_EXECUTION_ACTIVE_NO_DISCONNECT')
        if self.native_for(task).unsaved_changes:
            raise BeforeMutationError('UNSAVED_NATIVE_STATE_PRESERVED')

    def connect_native(self,task,session,bound,seconds=600):
        from .resources import NativeResourceConflict
        native=self.native_for(task,session)
        from ..api import route_matches
        if not route_matches(self.app.state.store.task(task)['route'],self.app.state.route):
            from .resources import BeforeMutationError
            raise BeforeMutationError('HISTORICAL_TASK_USE_CURRENT_MODEL_TASK')
        with self.connection_lock:
            for (other_task,other_session),other in list(self.native_sessions.items()):
                if not self.single_solver_seat:break
                if other is native or other.gateway is None:continue
                with self.app.state.store.db() as db:
                    messages=db.execute("SELECT 1 FROM messages WHERE task_id=? AND status IN ('running','queued','enqueued')",(other_task,)).fetchone()
                with self.operations.db() as db:
                    pending=db.execute("SELECT 1 FROM operations WHERE task=? AND state IN ('RUNNING','UNCERTAIN')",(other_task,)).fetchone()
                active=any(r['task']==other_task and r['status']=='RUNNING' for r in self.execution.runs.values())
                if messages or pending or active or other.unsaved_changes:
                    raise NativeResourceConflict(owner={'task':other_task,'session':other_session,
                        'active':bool(messages or pending or active),'unsaved_changes':other.unsaved_changes},
                        requested={'task':task,'session':session})
                try:other.release_idle()
                except Exception as exc:
                    raise NativeResourceConflict(owner={'task':other_task,'session':other_session,'release_error':str(exc)},
                        requested={'task':task,'session':session}) from exc
                self.app.state.store.event(other_task,'ui.native.idle_released',{'next_task':task,'normal_release':True})
            extra={'combustion_table':bound['combustion_table']} if bound.get('combustion_table') else {}
            return native.connect(bound['case'],task=task,session=session,seconds=seconds,data=bound.get('data'),**extra)

    def resource_context(self, task, session):
        current = self.app.state.store.task(task)
        if current['session_id'] != session:
            raise ValueError('TASK_SESSION_STOPPED_OR_MISMATCH')
        with self.app.state.store.db() as db:
            row = db.execute('SELECT owner_id FROM ui_task_owners WHERE task_id=?', (task,)).fetchone()
        if row is None:
            raise ValueError('TASK_OWNER_REQUIRED')
        return {'owner': row[0], 'files': {p:sha(p) for p in self.resources(task).values()}}

    def project_model(self,model,task=None):
        native={'connection':'NOT_CONNECTED','native_scan':'NOT_RUN'}
        if task is not None:
            if self.app.state.reviews.binding(task)['model_id']!=model['model_id']:
                raise ValueError('TASK_MODEL_BINDING_MISMATCH')
            native=dict(self.native_for(task).status)
        loaded=native.get('connection')=='CONNECTED'
        return {**model,'connection':native['connection'],'loaded':loaded,'native':native,
                'native_evidence':native.get('native_scan','NOT_RUN'),
                'case_load_status':'LOADED' if loaded else 'NOT_LOADED',
                'data_load_status':'LOADED' if loaded and model.get('data_file') else 'NOT_LOADED','input_application_status':'NOT_APPLIED',
                'resource_state':'TASK_EXPERIMENT_COPY' if task else 'IMPORTED_INDEPENDENT_COPY'}

    def model_state(self,model_id,task=None):
        catalog=self.app.state.catalog
        model=catalog.get(model_id)
        return self.project_model({**catalog.public(model),'identity_status':'HASH_VERIFIED'},task)

    def task_output(self,task,call_id):
        out=safe_path(self.workspace,self.workspace/'outputs'/task/digest(call_id))
        out.mkdir(parents=True,exist_ok=True)
        return out

    def status(self,task):
        current = self.app.state.store.task(task)
        native=dict(self.native_for(task,current['session_id']).status)
        return {'configuration':'DEVELOPMENT_ONLY','native':native,
                'current_runtime':__import__('dsh_simulation_agent.api',fromlist=['route_matches']).route_matches(current['route'],self.app.state.route),
                'model':self.model_state(self.app.state.reviews.binding(task)['model_id'],task),
                'development':'NATIVE_STANDARD_WORKSPACE_WRITE' if self.app.state.route.get('native_standard') else 'APPCONTAINER_AVAILABLE' if self.tools and self.tools.development else 'SECURITY_CHECK_REQUIRED',
                'ordinary_tools':'AUTONOMOUS_PROFILE_CAPABILITIES',
                'native_mapping':'UNKNOWN_UNTIL_CURRENT_READBACK','solver':'PLAN_QUALIFICATION_REQUIRED',
                'execution_plans':self.execution.list(task),
                'execution_runs':[self.execution.status(task,r['plan']) for r in self.execution.runs.values() if r['task']==task],
                'production':'NOT_SWITCHED','P26':'NOT_RELEASED_EVIDENCE_EXCEPTION'}


    def mount(self,app):
        self.app=app;self.tools=app.state.tools

        def owned(task,request,allow_stopped=False):
            app.state.security.owns(app.state.security.owner(request),task)
            if getattr(self,'offline_native',False) and request.method=='POST' and ('/capability/connect/' in request.url.path or '/capability/execution/' in request.url.path):
                raise HTTPException(409,'OFFLINE_NATIVE_INSTANCE_FLUENT_DISABLED')
            result=app.state.store.task(task)
            if result['stopped'] and not allow_stopped:raise HTTPException(409,'TASK_STOPPED')
            return result

        @app.get('/api/ui/development')
        async def environment(request:Request,model_id:str|None=None):
            if model_id:app.state.security.owns_model(app.state.security.owner(request),model_id)
            model=self.model_state(model_id) if model_id else None
            return {'configuration':'DEVELOPMENT_ONLY','environment':discovery(),
                    'model':model,'native':model['native'] if model else {'connection':'NOT_CONNECTED','native_scan':'NOT_RUN'},
                    'solver_execution_enabled':True}

        @app.post('/api/ui/development/resources')
        async def register(request:Request):
            owner=app.state.security.owner(request)
            resources=self.config['resources']
            # Selection is local launcher configuration, never an arbitrary browser path reader.
            identity=digest({k:sha(v) for k,v in resources.items() if v})
            folder=safe_path(self.workspace,self.workspace/'copies'/identity)
            folder.mkdir(parents=True,exist_ok=True)
            bound={}
            for kind,path in resources.items():
                if not path:continue
                target=folder/({'case':'baseline.cas.h5','data':'baseline.dat.h5','input':'input.txt'}[kind])
                safe_path(self.workspace,target)
                if not target.exists():shutil.copy2(path,target)
                if sha(path)!=sha(target):raise ValueError('RESOURCE_COPY_CHANGED')
                bound[kind]=str(target)
            model=app.state.catalog.add(bound['case'],bound.get('data'),'所选 Fluent 研发副本',
                scope=owner,input_file=bound.get('input'),resource_names={k:Path(v).name for k,v in resources.items() if v})
            with app.state.store.db() as db:
                db.execute('INSERT OR IGNORE INTO ui_model_owners VALUES(?,?)',(model['model_id'],owner))
            return {'model':self.model_state(model['model_id']),'copies':bound,'source_unchanged':True}

        @app.get('/api/ui/tasks/{task}/capability')
        async def status(task:str,request:Request):
            owned(task,request);return self.status(task)









        @app.post('/api/ui/tasks/{task}/capability/connect')
        async def connect(task:str,request:Request):
            current=owned(task,request)
            result=await asyncio.to_thread(self.tools.call,'fluent_connect',{},task_id=task,
                session_id=current['session_id'],call_id='connect-'+uuid4().hex)
            if not result['ok']:raise HTTPException(409,result['error'])
            return result

        @app.post('/api/ui/tasks/{task}/capability/disconnect')
        async def disconnect(task:str,request:Request):
            current=owned(task,request,allow_stopped=True)
            self.check_release(task)
            native=self.native_for(task,current['session_id'])
            await asyncio.to_thread(self.operations.execute,task,'disconnect-'+uuid4().hex,
                'disconnect',{},lambda:native.close() or dict(native.status))
            return self.status(task)

        @app.post('/api/ui/tasks/{task}/capability/execution/{plan}/start')
        async def execution_start(task:str,plan:str,request:Request,resume:bool=False):
            current=owned(task,request)
            if resume:
                reviews=app.state.reviews
                approved=reviews.require(task,'execution')
                authority=app.state.diagnostic_delegations.resolve(request,task,'execution',approved['draft']['sha'])
                return await asyncio.to_thread(self.execution.resume,task,current['session_id'],plan,authority)
            return self.execution.start(task,current['session_id'],plan)

        from contextlib import asynccontextmanager
        previous_lifespan=app.router.lifespan_context
        @asynccontextmanager
        async def lifespan(application):
            try:
                async with previous_lifespan(application):yield
            finally:
                for (task,_),native in list(self.native_sessions.items()):
                    active=[self.execution.status(task,r['plan']) for r in self.execution.runs.values() if r['task']==task]
                    if not any(r['status']=='RUNNING' for r in active):
                        await asyncio.to_thread(native.close)
        app.router.lifespan_context=lifespan

    def setup_development(self):
        from ..p3.sandbox import prepare_runtime
        from .tools import Development
        import importlib.util
        binding=self.workspace/'development-binding.json'
        if binding.exists():
            previous=json.loads(binding.read_text(encoding='utf-8'))
            receipt=Path(previous['security_receipt']);work=Path(previous['workspace']);evidence=Path(previous['evidence'])
            if sha(receipt)!=previous['security_sha256']:raise ValueError('SANDBOX_SECURITY_CHANGED')
            self.tools.development=Development(self.root,work,evidence,security_receipt=receipt,snapshot=self.tools.path)
            return previous
        run='unlock-'+uuid4().hex
        work=self.root/'workspace/p3'/run
        evidence=self.root/'evidence/p3'/run
        work.mkdir(parents=True);evidence.mkdir(parents=True)
        prepare_runtime(work/'python')
        module_spec=importlib.util.spec_from_file_location('unlock_security',self.root/'scripts/check_p3_security.py')
        module=importlib.util.module_from_spec(module_spec);module_spec.loader.exec_module(module)
        receipt=module.run(work,evidence)
        self.tools.development=Development(self.root,work,evidence,security_receipt=receipt,snapshot=self.tools.path)
        result={'security_receipt':str(receipt),'security_sha256':sha(receipt),'workspace':str(work),'evidence':str(evidence)}
        binding.write_text(json.dumps(result,indent=2))
        return result
