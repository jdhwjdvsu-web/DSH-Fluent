"""Workspace provisioning and human transport for the native DSH Host.

Uses the existing local access and engineering approval services. It does not
implement a model loop, a sandbox runner, or a second permission authority.
"""
from pathlib import Path
import hashlib
import json
import re
import shutil
from uuid import uuid4
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict
from .ui_v05.security import protect_directory

def provision(root, task_directory, task_id):
    root, task_directory = Path(root), Path(task_directory)
    destination = (root.parent/'dev'/task_id).resolve()
    boundary = (root.parent/'dev').resolve()
    if not destination.is_relative_to(boundary) or destination == boundary:
        raise RuntimeError('NATIVE_WORKSPACE_BOUNDARY')
    if not destination.exists():
        boundary.mkdir(parents=True,exist_ok=True)
        from .p3.sandbox import create_work
        create_work(destination)
        protect_directory(destination)  # Newly owned directory; full control needed by native ACL runner.
        ignore=shutil.ignore_patterns('__pycache__','.git','.venv','node_modules','dist','*.pyc','network.json')
        for name in ('src','plugins','services','scripts','tests','apps/web','config'):
            if (root/name).exists():shutil.copytree(root/name,destination/name,ignore=ignore)
        for name in ('pyproject.toml','README.md','AGENTS.md'):
            if (root/name).exists():shutil.copy2(root/name,destination/name)
        # Existing frozen frontend dependencies, read-only outside the checkout;
        # materialize a private copy so normal Node tests/builds can work here.
        shutil.copytree(root/'apps/web/node_modules',destination/'apps/web/node_modules')
        (destination/'NATIVE_WORKSPACE.json').write_text(json.dumps({'task':task_id,'source':str(root),'scope':'ISOLATED_DEVELOPMENT_CHECKOUT','production_write':False}),encoding='utf-8')
    if destination.is_symlink():raise RuntimeError('NATIVE_WORKSPACE_REPARSE_FORBIDDEN')
    task_directory.mkdir(parents=True,exist_ok=True)
    protect_directory(task_directory)
    manifest=task_directory/'isolated-workspace-manifest.json'
    if not manifest.exists():
        hashes={str(p.relative_to(destination)):hashlib.sha256(p.read_bytes()).hexdigest() for p in destination.rglob('*') if p.is_file() and not any(k in p.parts for k in ('node_modules','__pycache__'))}
        manifest.write_text(json.dumps({'task':task_id,'cwd':str(destination),'initial_source_files':hashes,'frontend_lock':hashes.get('apps/web/package-lock.json')},indent=2),encoding='utf-8')
    return destination

class Answer(BaseModel):
    model_config=ConfigDict(extra='forbid')
    approval_id:str
    decision:str

class Policy(BaseModel):
    model_config=ConfigDict(extra='forbid')
    mode:str

class QuestionAnswer(BaseModel):
    model_config=ConfigDict(extra='forbid')
    question_id:str
    answers:list[dict]

def install(app, control, owned):
    def pending(task):
        bridge=app.state.bridges.get(task)
        return list(bridge.native_approvals.values()) if bridge else []

    async def answer(task, approval_id, decision, request, source):
        control(request);owned(task)
        if decision not in {'allowed-once','rejected'}:raise HTTPException(422,'NATIVE_DECISION_INVALID')
        bridge=app.state.bridges.get(task)
        if not bridge or approval_id not in bridge.native_approvals:raise HTTPException(409,'NATIVE_APPROVAL_NOT_PENDING')
        receipt=await bridge.native_control('native_approval',approval_id=approval_id,decision=decision)
        app.state.store.event(task,'ui.native_approval_answer',{'approval_id':approval_id,'decision':decision,'source':source,'channel':'DSH_NATIVE_APPROVAL_REQUEST','engineering_grant_created':False})
        return receipt

    @app.get('/api/ui/tasks/{task}/native')
    async def state(task:str):
        owned(task)
        bridge=app.state.bridges.get(task)
        return {'pending':pending(task),'questions':list(bridge.native_questions.values()) if bridge else [],'channel':'NATIVE_APPROVAL_REQUEST_WATERFALL','profile':'simulation-agent-native-development-v1','fixture':bool(getattr(app.state,'native_offline',False)),
                'tool_names':bridge.native_ready.get('tool_names',[]) if bridge else [],'cwd':bridge.native_ready.get('cwd') if bridge else None,
                'permission_mode':bridge.native_policy if bridge else 'workspace-write','windows_enforcement':'partial','read_isolation':'APPCONTAINER_PRIVATE_WORKSPACE_PLUS_NATIVE_PATH_GUARD','engineering_validation':'NATIVE_GATE_AND_COMPUTE_BUDGET'}

    @app.post('/api/ui/tasks/{task}/native/answer')
    async def respond(task:str,body:Answer,request:Request):
        return await answer(task,body.approval_id,body.decision,request,'button')

    @app.post('/api/ui/tasks/{task}/native/policy')
    async def policy(task:str,body:Policy,request:Request):
        control(request);owned(task)
        if body.mode not in {'read-only','workspace-write'}:raise HTTPException(422,'UNCONFINED_ESCALATION_DISABLED')
        bridge=app.state.bridges.get(task)
        if not bridge:raise HTTPException(409,'NATIVE_HOST_NOT_STARTED')
        if app.state.running.get(task) and not app.state.running[task].done():raise HTTPException(409,'TASK_BUSY')
        result=await bridge.native_control('native_policy',mode=body.mode)
        bridge.native_policy=body.mode
        app.state.store.event(task,'ui.native_policy',result)
        return result

    @app.post('/api/ui/tasks/{task}/native/question')
    async def question(task:str,body:QuestionAnswer,request:Request):
        control(request);owned(task)
        bridge=app.state.bridges.get(task)
        if not bridge or body.question_id not in bridge.native_questions:raise HTTPException(409,'NATIVE_QUESTION_NOT_PENDING')
        result=await bridge.native_control('native_question',question_id=body.question_id,answers=body.answers)
        app.state.store.event(task,'ui.native_question_answer',{'question_id':body.question_id,'source':'human_button','channel':'DSH_NATIVE_USER_QUESTIONS','engineering_grant_created':False})
        return result

    async def chat(task,message,request):
        match=re.fullmatch(r'\s*(批准|拒绝)原生操作\s+(\S+)\s*',message.text)
        if not match:return None
        key='native-chat:'+message.message_id
        previous=app.state.store.get_message(message.message_id) if _has_message(app.state.store,message.message_id) else None
        if previous:
            if previous['task_id']!=task or previous['text']!=message.text:raise HTTPException(409,'IDEMPOTENCY_CONFLICT')
            return {'duplicate':True,'message':previous}
        result=await answer(task,match[2],'allowed-once' if match[1]=='批准' else 'rejected',request,'human_chat')
        record,_=app.state.store.message(task,message.message_id,message.text,source='native_approval_human')
        app.state.store.set_message(message.message_id,'done',result=result)
        return {'message':record,'native_approval':result,'duplicate':False}
    app.state.native_chat=chat

def _has_message(store,identifier):
    try:store.get_message(identifier);return True
    except KeyError:return False
