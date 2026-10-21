"""Provider-neutral single structured inference call; never an agent loop.

The application injects a runtime implementing StructuredModelPort. A configured
factory is an explicit extension point, not a dependency on a source checkout.
No catalog, .env, API key, SDK, or provider is loaded implicitly.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import inspect
import json
import os
from pathlib import Path
from typing import Any, Literal, Mapping, Protocol, runtime_checkable

from jsonschema import Draft202012Validator


@dataclass(frozen=True)
class ReasoningConfig:
    effort: Literal["none", "low", "medium", "high", "xhigh", "max"] | None = None
    context: Literal["auto", "current_turn", "all_turns"] | None = None
    mode: Literal["standard", "pro"] | None = None


@runtime_checkable
class StructuredModelPort(Protocol):
    async def generate_json(
        self, prompt: str, *, schema: Mapping[str, Any],
        system_prompt: str, model_id: str | None = None,
        reasoning: ReasoningConfig | None = None,
    ) -> Mapping[str, Any]: ...


class ValidatedModelPort:
    """Validate the same JSON contract regardless of the injected provider."""
    def __init__(self, delegate: StructuredModelPort):
        if not callable(getattr(delegate, "generate_json", None)):
            raise TypeError("Model runtime must implement async generate_json")
        self.delegate = delegate

    def status(self) -> dict:
        describe = getattr(self.delegate, "status", None)
        return describe() if callable(describe) else {"backend": "structured_model_port", "configured": True}

    async def generate_json(self, prompt: str, *, schema: Mapping[str, Any],
                            system_prompt: str, model_id: str | None = None,
                            reasoning: ReasoningConfig | None = None) -> Mapping[str, Any]:
        call = self.delegate.generate_json(prompt, schema=schema,
            system_prompt=system_prompt, model_id=model_id, reasoning=reasoning)
        if not inspect.isawaitable(call):
            raise TypeError("generate_json must return an awaitable")
        value = await call
        if not isinstance(value, dict):
            raise ValueError("Structured inference must return a JSON object")
        # Reject NaN, Infinity and non-JSON objects before validating the schema.
        value = json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
        Draft202012Validator(schema).validate(value)
        return value


@dataclass(frozen=True)
class ModelRuntimeSettings:
    factory: str | None = None
    model_id: str | None = None
    options: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def load(cls, path: Path | None = None) -> "ModelRuntimeSettings":
        raw = json.loads(Path(path).read_text(encoding="utf-8")) if path is not None else {}
        if not isinstance(raw, dict) or set(raw) - {"factory", "model_id", "options"}:
            raise ValueError("Model configuration accepts only factory, model_id and options")
        if not isinstance(raw.get("options", {}), dict):
            raise ValueError("Model factory options must be an object")
        return cls(factory=os.environ.get("DSH_FLUENT_MODEL_FACTORY") or raw.get("factory"),
                   model_id=os.environ.get("DSH_FLUENT_MODEL_ID") or raw.get("model_id"), options=raw.get("options", {}))

    def build(self) -> StructuredModelPort:
        if not self.factory:
            raise RuntimeError("未配置 DSH_FLUENT_MODEL_FACTORY；请注入 StructuredModelPort，或显式配置模型适配器")
        module_name, separator, name = self.factory.partition(":")
        if not separator or not module_name or not name or "." in name:
            raise ValueError("Model factory must use module:function syntax")
        if module_name == "vegapunk" or module_name.startswith("vegapunk."):
            raise ValueError("Legacy Vegapunk model factories are outside this package")
        factory = getattr(importlib.import_module(module_name), name)
        runtime = factory(self)
        if inspect.isawaitable(runtime):
            if inspect.iscoroutine(runtime):
                runtime.close()
            raise TypeError("Model factory must be synchronous; inference is asynchronous")
        return ValidatedModelPort(runtime)
