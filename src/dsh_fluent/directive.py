"""Human-approved Vegapunk-to-Fluent OptimizationDirective contract."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .history import atomic_json, utc_now


_ACTIONS = {"create_child", "increase_budget", "resume", "stop"}


@dataclass(frozen=True)
class OptimizationDirective:
    parent_campaign_id: str | None
    objective: dict[str, Any]
    search_space: list[dict[str, Any]]
    constraints: list[dict[str, Any]]
    budget: int
    action: str
    rationale: str
    fixed_baseline: bool = False



    schema_version: int = 1

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> OptimizationDirective:
        action = str(raw.get("action", "")).strip()
        if action not in _ACTIONS:
            raise ValueError(f"directive.action must be one of {sorted(_ACTIONS)}")
        budget = int(raw.get("budget", 0))
        if action != "stop" and budget < 1:
            raise ValueError("directive.budget must be positive")
        objective = raw.get("objective")
        search_space = raw.get("search_space")
        constraints = raw.get("constraints", [])
        if not isinstance(objective, dict):
            raise ValueError("directive.objective must be an object")
        fixed_baseline = raw.get("fixed_baseline", False)
        if not isinstance(fixed_baseline, bool):
            raise ValueError("directive.fixed_baseline must be a boolean")
        if not isinstance(search_space, list) or (not search_space and not fixed_baseline):
            raise ValueError("directive.search_space must be a non-empty list")
        if fixed_baseline and (search_space or budget != 1):
            raise ValueError("a fixed-baseline directive requires empty search_space and budget=1")
        if not isinstance(constraints, list):
            raise ValueError("directive.constraints must be a list")
        rationale = str(raw.get("rationale", "")).strip()
        if not rationale:
            raise ValueError("directive.rationale must be non-empty")
        return cls(
            parent_campaign_id=raw.get("parent_campaign_id"),
            objective=objective,
            search_space=search_space,
            constraints=constraints,
            budget=budget,
            action=action,
            rationale=rationale,
            fixed_baseline=fixed_baseline,



        )



    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_optimization_directive(path: str | Path) -> OptimizationDirective:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("OptimizationDirective must be a JSON object")
    return OptimizationDirective.from_dict(raw)


def save_optimization_directive(
    path: str | Path, directive: OptimizationDirective
) -> None:
    atomic_json(Path(path), directive.to_dict())
