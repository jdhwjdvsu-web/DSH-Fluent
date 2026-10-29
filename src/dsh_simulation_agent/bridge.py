"""Owned Node/SDK transport; engineering tools stay in the Platform API."""
import asyncio
import json
import os
import shutil
from pathlib import Path


def public_event(event):
    """Keep action evidence, not provider replay state or hidden reasoning streams."""
    if event.get("type") not in {"assistant/message", "assistant/attempt"}:
        return event
    data = event.get("data", {})
    projected = {k: data[k] for k in ("turn", "step", "usage") if k in data}
    message = data.get("message")
    if isinstance(message, dict):
        projected["message"] = {k: message[k] for k in ("id", "role") if k in message}
        projected["message"]["content"] = [b for b in message.get("content", []) if b.get("type") in {"text", "tool-call"}]
    return {**event, "data": projected}


class NativeTurnError(RuntimeError):
    """A native terminal failure, distinct from SDK transport/process failure.

    Codes contain no provider response text or credentials. TRANSPORT does not
    identify DNS, proxy, TLS or provider as its cause; upstream flattened it.
    """
    def __init__(self, code):
        super().__init__(code)
        self.code = code
        self.category = ('PROVIDER_TRANSPORT' if code == 'TRANSPORT' else
                         'PROVIDER_TIMEOUT' if code == 'TIMEOUT' else
                         'PROVIDER_REJECTION' if code in {'AUTH', 'RATE_LIMIT', 'SERVER', 'INVALID_REQUEST', 'QUOTA_EXCEEDED'} else
                         'CONTEXT_LIMIT' if code == 'CONTEXT_WINDOW_EXCEEDED' else 'NATIVE_AGENT_FAILURE')


class Bridge:
    def __init__(self, root, directory, task, connection, tools, endpoint, token, store, *, tool_timeout_ms=5000):
        self.root, self.directory, self.task = Path(root), Path(directory), task
        self.connection, self.tools, self.endpoint = connection, tools, endpoint
        self.token, self.store = token, store
        self.proc = None
        self.reader = self.stderr_reader = None
        self.ready = None
        self.pending = {}
        self.turn_errors = {}
        self.tool_timeout_ms = tool_timeout_ms
        self.closing = False
        self.native_approvals = {}
        self.native_questions = {}
        self.native_ready = {}
        self.native_policy = 'workspace-write'
        self.controls = {}
        self.native_processes = {}
        self.startup_error = None

    async def start(self):
        native = bool(self.task['route'].get('native_standard'))
        offline = native and bool(self.task['route'].get('offline_fixture'))
        if not offline and not os.environ.get("DSH_FLUENT_API_KEY"):
            raise RuntimeError("MODEL_CREDENTIAL_MISSING")
        self.directory.mkdir(parents=True, exist_ok=True)
        config = {"connection": self.connection, "session_id": self.task["session_id"],
                  "tools": self.tools.schemas(), "tool_endpoint": self.endpoint,
                  "tool_timeout_ms": self.tool_timeout_ms, "profile": self.task["route"]["profile"]}
        if native:
            from .native_standard import provision
            config['native_workspace']=str(await asyncio.to_thread(provision,self.root,self.directory,self.task['id']))
        if 'dependency_security_sha256' in self.task['route']:
            config['dependency_security_sha256'] = self.task['route']['dependency_security_sha256']
        if 'context_release' in self.task['route']:
            config['context_release']=self.task['route']['context_release']
        (self.directory / "bridge-input.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        # Credentials travel only through this owned process's environment.
        environment = {k: v for k, v in os.environ.items() if k.lower() in {
            "systemroot", "windir", "comspec", "pathext", "path", "temp", "tmp"}}
        environment.update(DSH_FLUENT_API_KEY=os.environ.get("DSH_FLUENT_API_KEY",''), SIMULATION_TOOL_TOKEN=self.token)
        if offline:environment['DSH_NATIVE_OFFLINE']='1'
        self.ready = asyncio.get_running_loop().create_future()
        node_executable = os.environ.get('DSH_SIMULATION_NODE') or shutil.which('node')
        if not node_executable:
            raise RuntimeError('NODE_RUNTIME_NOT_FOUND')
        self.proc = await asyncio.create_subprocess_exec(
            str(Path(node_executable)),
            str(self.root / ('services/dsh-bridge/native-standard.mjs' if native else 'services/dsh-bridge/agent.mjs')), str(self.directory),
            cwd=self.directory, env=environment, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=4_000_000)
        self.reader = asyncio.create_task(self._read())
        self.stderr_reader = asyncio.create_task(self._stderr())
        try:
            await asyncio.wait_for(asyncio.shield(self.ready), 40)
            if native:
                await asyncio.sleep(.25)
                if self.startup_error:raise RuntimeError(self.startup_error)
        except BaseException:
            await self.close()
            raise

    async def _stderr(self):
        # The bridge emits stable codes; never persist provider diagnostics or credentials.
        async for line in self.proc.stderr:
            try:
                value = json.loads(line)
                if value.get('kind')=='error' and value.get('code')=='NATIVE_PLUGIN_ACTIVATION_FAILED':
                    self.startup_error=value['code']
                code = value.get("code", "BRIDGE_STDERR")
                if not isinstance(code, str) or not code.replace("_", "").isalnum() or len(code) > 80:
                    code = "BRIDGE_STDERR"
                self.store.event(self.task["id"], "bridge.diagnostic", {"code": code})
            except (ValueError, TypeError):
                pass

    async def _read(self):
        try:
            async for line in self.proc.stdout:
                value = json.loads(line)
                kind = value["kind"]
                if kind=='error' and value.get('code')=='NATIVE_PLUGIN_ACTIVATION_FAILED':
                    self.startup_error=value['code']
                if kind == 'native.approval_pending':
                    self.native_approvals[value['approval']['id']]=value['approval']
                elif kind == 'native.approval_closed':
                    self.native_approvals.pop(value['approval']['id'],None)
                elif kind == 'native.question_pending':
                    self.native_questions[value['question']['id']]=value['question']
                elif kind == 'native.question_closed':
                    self.native_questions.pop(value['question']['id'],None)
                elif kind == 'native.process_result':
                    self.native_processes[value['result']['call_id']]=value['result']
                elif kind in {'control_result','control_error'}:
                    waiter=self.controls.pop(value.get('id'),None)
                    if waiter and not waiter.done():
                        if kind=='control_error':waiter.set_exception(RuntimeError(value.get('code','NATIVE_CONTROL_ERROR')))
                        else:waiter.set_result(value['result'])
                    continue
                if kind == "notification":
                    notification = value["notification"]
                    params = notification["params"]
                    if params.get("sessionId") != self.task["session_id"]:
                        raise RuntimeError("SESSION_IDENTITY_MISMATCH")
                    if notification["method"] == "session.event":
                        event = params["event"]
                        if event.get('type')=='tool/result':
                            call_id=event.get('data',{}).get('message',{}).get('toolCallId')
                            process=self.native_processes.pop(call_id,None)
                            if process is not None:
                                event={**event,'data':{**event['data'],'meta':{**(event['data'].get('meta') or {}),**process}}}
                        if event.get('type') == 'turn/end':
                            reason = event.get('data', {}).get('reason', {})
                            if reason.get('kind') == 'error':
                                raw_code = reason.get('error', {}).get('code', 'AGENT_TURN_FAILED')
                                code = raw_code if isinstance(raw_code, str) and raw_code.replace('_', '').isalnum() and len(raw_code) < 100 else 'AGENT_TURN_FAILED'
                                for message_id in self.pending:
                                    self.turn_errors[message_id] = code
                        key = f"sdk:{self.task['session_id']}:{event['seq']}"
                        self.store.event(self.task["id"], "session.event", public_event(event), key)
                    else:
                        self.store.event(self.task["id"], notification["method"], params)
                else:
                    self.store.event(self.task["id"], "bridge." + kind, value)
                if kind == "ready" and not self.ready.done():
                    self.native_ready=value
                    self.native_policy=value.get('permission_mode','workspace-write')
                    self.ready.set_result(value)
                if kind == "receipt":
                    self.store.set_message(value["id"], "enqueued", receipt=value["receipt"])
                if kind in {"idle", "error"}:
                    if kind=='error' and self.ready and not self.ready.done():
                        self.ready.set_exception(RuntimeError(value.get('code','NATIVE_HOST_START_FAILED')))
                    future = self.pending.pop(value.get("id"), None)
                    if future and not future.done():
                        if kind == "error":
                            future.set_exception(RuntimeError(value.get("code", "BRIDGE_ERROR")))
                        elif value.get('id') in self.turn_errors:
                            future.set_exception(NativeTurnError(self.turn_errors.pop(value['id'])))
                        else:
                            future.set_result(value)
        except Exception as exc:
            self.store.event(self.task["id"], "bridge.protocol_error", {"code": type(exc).__name__})
        finally:
            failure = RuntimeError("RUNTIME_LOST")
            self.store.event(self.task["id"], "RUNTIME_CLOSED" if self.closing else "RUNTIME_LOST", {"automatic_replay": False})
            if self.ready and not self.ready.done():
                self.ready.set_exception(failure)
            for message_id,future in self.pending.items():
                if not future.done():
                    outcome=self.store.native_outcome(self.task['id'],message_id)
                    if outcome and not outcome.get('error'):future.set_result(outcome)
                    elif outcome:future.set_exception(NativeTurnError(outcome['error']))
                    else:future.set_exception(failure)
            self.pending.clear()
            self.native_approvals.clear()
            self.native_questions.clear()
            for waiter in self.controls.values():
                if not waiter.done():waiter.set_exception(failure)
            self.controls.clear()

    async def native_control(self, method, **parameters):
        from uuid import uuid4
        identifier='native-control-'+uuid4().hex
        frozen=json.loads((self.directory/'native-profile-identity.json').read_text(encoding='utf-8'))
        waiter=asyncio.get_running_loop().create_future()
        self.controls[identifier]=waiter
        self.proc.stdin.write((json.dumps({'id':identifier,'method':method,'session_id':self.task['session_id'],'fingerprint':frozen['sha256'],**parameters})+'\n').encode())
        await self.proc.stdin.drain()
        try:return await asyncio.wait_for(waiter,15)
        finally:self.controls.pop(identifier,None)

    async def run(self, message_id, text):
        if self.startup_error:
            raise NativeTurnError(self.startup_error)
        future = asyncio.get_running_loop().create_future()
        self.pending[message_id] = future
        try:
            self.proc.stdin.write((json.dumps({"id": message_id, "method": "prompt", "text": text}, ensure_ascii=False) + "\n").encode())
            await self.proc.stdin.drain()
            return await future
        finally:
            self.pending.pop(message_id, None)
            self.turn_errors.pop(message_id, None)

    async def close(self):
        self.closing = True
        if self.proc and self.proc.returncode is None:
            self.proc.stdin.close()  # EOF => SDK-owned close; never stop external services.
            try:
                await asyncio.wait_for(self.proc.wait(), 25)
            except asyncio.TimeoutError:
                # Do not call this a cancellation success or spawn a replacement alongside it.
                raise RuntimeError("OWNED_RUNTIME_EXIT_UNCONFIRMED") from None
        if self.reader:
            await self.reader
        if self.stderr_reader:
            await self.stderr_reader
