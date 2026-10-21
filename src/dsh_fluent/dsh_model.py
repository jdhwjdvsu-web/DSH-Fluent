"""Structured inference through this platform's SDK-owned, source-built DSH."""
from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import urlparse
from uuid import uuid4

from jsonschema import Draft202012Validator
import psutil

from .model_port import ModelRuntimeSettings, ReasoningConfig


def load_connection(path: Path) -> dict:
    """Read non-secret connection settings; unknown fields fail explicitly."""
    raw = json.loads(path.read_text(encoding="utf-8"))
    allowed = {"provider", "protocol", "model", "base_url", "reasoning_effort", "reasoning_map",
               "reasoning_levels", "compat", "max_tokens", "context_window", "timeout_seconds"}
    if not isinstance(raw, dict) or set(raw) != allowed:
        raise ValueError("DSH 模型配置字段缺失或未知；请参考 model.example.json")
    if raw["protocol"] not in {"deepseek-messages", "openai-completions", "anthropic-messages"}:
        raise ValueError("不支持该模型协议")
    if not isinstance(raw["provider"], str) or not raw["provider"].strip():
        raise ValueError("provider 不能为空")
    if raw["protocol"] == "deepseek-messages" and raw["provider"] != "deepseek-official":
        raise ValueError("DeepSeek 专用协议须使用 deepseek-official provider")
    if not isinstance(raw["compat"], dict) or (raw["reasoning_levels"] is not False and not isinstance(raw["reasoning_levels"], dict)):
        raise ValueError("compat/reasoning_levels 配置无效")
    url = urlparse(raw["base_url"])
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password
        or url.query or url.fragment or (url.scheme == "http" and url.hostname not in {"127.0.0.1", "localhost", "::1"})):
        raise ValueError("模型地址须为 HTTPS 或本机回环测试地址，且不能含凭据或查询参数")
    if not isinstance(raw["model"], str) or not raw["model"].strip():
        raise ValueError("model 不能为空")
    efforts = ({"off", "low", "high", "max"} if raw["protocol"] == "deepseek-messages"
               else set(raw["reasoning_levels"]) if raw["reasoning_levels"] is not False else {"off"})
    if raw["reasoning_effort"] not in efforts or not isinstance(raw["reasoning_map"], dict):
        raise ValueError("DSH reasoning 配置无效")
    if set(raw["reasoning_map"]) != {"none", "low", "medium", "high", "xhigh", "max"} or any(
            value not in efforts for value in raw["reasoning_map"].values()):
        raise ValueError("reasoning_map 必须显式映射所有平台推理等级")
    for key, maximum in [("max_tokens", 256000), ("context_window", 2000000), ("timeout_seconds", 600)]:
        if type(raw[key]) is not int or not 1 <= raw[key] <= maximum:
            raise ValueError(f"{key} 超出支持范围")
    return raw


class DshModelPort:
    """One isolated process per call; EOF cancellation closes only its owned DSH."""

    def __init__(self, *, platform_root: Path, workspace: Path, connection_file: Path,
                 node_executable: Path, model_id: str | None = None):
        self.root = platform_root.resolve()
        self.workspace = workspace.resolve()
        self.node = node_executable.resolve()
        self.connection = load_connection(connection_file)
        if model_id and model_id != self.connection["model"]:
            raise ValueError("模型配置与 model_id 不一致")
        for path in [self.node, self.root / "services/dsh-bridge/infer.mjs",
                     self.root / "config/dsh/build-manifest.json",
                     self.root / "vendor/deepseek-harness/apps/cli/lib/bin.js"]:
            if not path.is_file():
                raise ValueError("本项目的 Node、DSH 构建或桥接入口缺失")
        if not os.environ.get("DSH_FLUENT_API_KEY", "").strip():
            raise RuntimeError("请在新平台启动环境设置 DSH_FLUENT_API_KEY；不会读取旧项目密钥")
        self.active: dict[str, dict] = {}
        self.last_call: dict | None = None

    def status(self) -> dict:
        return {"backend": "dsh", "model_id": self.connection["model"],
                "provider": self.connection["provider"], "protocol": self.connection["protocol"], "configured": True,
                "status": "running" if self.active else "ready", "active_calls": list(self.active.values()),
                "last_call": self.last_call, "reasoning_map": self.connection["reasoning_map"]}

    async def _stop(self, proc):
        # Closing stdin requests SDK-owned teardown even on Windows, where terminate() is abrupt.
        if proc.returncode is not None:
            return
        descendants = []
        try:
            descendants = psutil.Process(proc.pid).children(recursive=True)
        except psutil.NoSuchProcess:
            pass
        proc.stdin.close()
        try:
            await asyncio.wait_for(proc.wait(), 20)
        except asyncio.TimeoutError:
            # psutil retains each process creation identity, avoiding termination after PID reuse.
            for child in reversed(descendants):
                try:
                    child.kill()
                except psutil.NoSuchProcess:
                    pass
            proc.kill()
            await proc.wait()
        for child in descendants:
            if child.is_running() and child.status() != psutil.STATUS_ZOMBIE:
                child.kill()
                await asyncio.to_thread(child.wait, timeout=5)

    async def generate_json(self, prompt: str, *, schema: Mapping[str, Any], system_prompt: str,
                            model_id: str | None = None, reasoning: ReasoningConfig | None = None) -> dict:
        if model_id and model_id != self.connection["model"]:
            raise ValueError("不允许请求覆盖显式配置的模型")
        if reasoning and (reasoning.context == "all_turns" or reasoning.mode == "pro"):
            raise ValueError("当前 DSH 结构化节点使用传入上下文和 standard 模式")
        Draft202012Validator.check_schema(schema)
        request_id = str(uuid4())
        folder = self.workspace / "dsh_calls" / request_id
        folder.mkdir(parents=True)
        try:
            document = json.loads(prompt)
            identity = document.get("identity", {}) if isinstance(document, dict) else {}
            stage = document.get("stage") if isinstance(document, dict) else None
        except ValueError:
            identity, stage = {}, None
        record = {"request_id": request_id, "identity": identity, "stage": stage,
                  "status": "starting", "started_at": datetime.now(timezone.utc).isoformat()}
        effort = (self.connection["reasoning_map"][reasoning.effort]
                  if reasoning and reasoning.effort else self.connection["reasoning_effort"])
        payload = {"request_id": request_id, "identity": identity, "connection": self.connection,
                   "reasoning_effort": effort, "requested_reasoning": asdict(reasoning) if reasoning else None,
                   "request": {"prompt": prompt, "schema": dict(schema), "system_prompt": system_prompt}}
        (folder / "request.json").write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False), encoding="utf-8")
        env = {key: value for key, value in os.environ.items()
               if key.lower() in {"systemroot", "windir", "comspec", "pathext"}}
        env["DSH_FLUENT_API_KEY"] = os.environ["DSH_FLUENT_API_KEY"]
        self.active[request_id] = record
        proc = None
        readers = []
        try:
            proc = await asyncio.create_subprocess_exec(str(self.node), str(self.root / "services/dsh-bridge/infer.mjs"),
                str(folder), stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE, cwd=self.root, env=env)
            record.update(status="running", bridge_pid=proc.pid)
            readers = [asyncio.create_task(proc.stdout.read()), asyncio.create_task(proc.stderr.read())]
            await asyncio.wait_for(proc.wait(), self.connection["timeout_seconds"] + 30)
            output, _stderr = await asyncio.gather(*readers)
            response = json.loads(output)
            if response.get("error"):
                raise RuntimeError(response["error"]["code"] + ": " + response["error"]["message"])
            if proc.returncode != 0 or not isinstance(response.get("value"), dict):
                raise RuntimeError("DSH_BRIDGE_FAILED: 模型桥接未返回有效对象")
            value = json.loads(json.dumps(response["value"], allow_nan=False))
            Draft202012Validator(schema).validate(value)
            record.update(status="completed", dsh=response.get("runtime"), effective_reasoning=effort)
            return value
        except asyncio.CancelledError:
            record.update(status="cancelled")
            raise
        except Exception:
            record.update(status="failed")
            raise
        finally:
            try:
                if proc is not None:
                    await self._stop(proc)
            finally:
                for reader in readers:
                    if not reader.done():
                        reader.cancel()
                if readers:
                    await asyncio.gather(*readers, return_exceptions=True)
                record["finished_at"] = datetime.now(timezone.utc).isoformat()
                (folder / "call.json").write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
                self.last_call = record
                self.active.pop(request_id, None)


def create_runtime(settings: ModelRuntimeSettings) -> DshModelPort:
    options = dict(settings.options)
    required = {"platform_root", "workspace", "connection_file", "node_executable"}
    if set(options) != required:
        raise ValueError("DSH factory options 必须显式包含 platform_root/workspace/connection_file/node_executable")
    return DshModelPort(**{key: Path(value) for key, value in options.items()}, model_id=settings.model_id)
