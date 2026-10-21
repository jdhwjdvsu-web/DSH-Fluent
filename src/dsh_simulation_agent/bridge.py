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

    async def start(self):
        if not os.environ.get("DSH_FLUENT_API_KEY"):
            raise RuntimeError("MODEL_CREDENTIAL_MISSING")
        self.directory.mkdir(parents=True, exist_ok=True)
        config = {"connection": self.connection, "session_id": self.task["session_id"],
                  "tools": self.tools.schemas(), "tool_endpoint": self.endpoint,
                  "tool_timeout_ms": self.tool_timeout_ms, "profile": self.task["route"]["profile"]}
        if 'dependency_security_sha256' in self.task['route']:
            config['dependency_security_sha256'] = self.task['route']['dependency_security_sha256']
        if 'context_release' in self.task['route']:
            config['context_release']=self.task['route']['context_release']
        (self.directory / "bridge-input.json").write_text(json.dumps(config, ensure_ascii=False), encoding="utf-8")
        # Credentials travel only through this owned process's environment.
        environment = {k: v for k, v in os.environ.items() if k.lower() in {
            "systemroot", "windir", "comspec", "pathext", "path", "temp", "tmp"}}
        environment.update(DSH_FLUENT_API_KEY=os.environ["DSH_FLUENT_API_KEY"], SIMULATION_TOOL_TOKEN=self.token)
        self.ready = asyncio.get_running_loop().create_future()
        node_executable = os.environ.get('DSH_SIMULATION_NODE') or shutil.which('node')
        if not node_executable:
            raise RuntimeError('NODE_RUNTIME_NOT_FOUND')
        self.proc = await asyncio.create_subprocess_exec(
            str(Path(node_executable)),
            str(self.root / "services/dsh-bridge/agent.mjs"), str(self.directory),
            cwd=self.directory, env=environment, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE, limit=4_000_000)
        self.reader = asyncio.create_task(self._read())
        self.stderr_reader = asyncio.create_task(self._stderr())
        try:
            await asyncio.wait_for(asyncio.shield(self.ready), 40)
        except BaseException:
            await self.close()
            raise

    async def _stderr(self):
        # The bridge emits stable codes; never persist provider diagnostics or credentials.
        async for line in self.proc.stderr:
            try:
                value = json.loads(line)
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
                if kind == "notification":
                    notification = value["notification"]
                    params = notification["params"]
                    if params.get("sessionId") != self.task["session_id"]:
                        raise RuntimeError("SESSION_IDENTITY_MISMATCH")
                    if notification["method"] == "session.event":
                        event = params["event"]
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
                    self.ready.set_result(value)
                if kind == "receipt":
                    self.store.set_message(value["id"], "enqueued", receipt=value["receipt"])
                if kind in {"idle", "error"}:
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
            for future in self.pending.values():
                if not future.done():
                    future.set_exception(failure)
            self.pending.clear()

    async def run(self, message_id, text):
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
