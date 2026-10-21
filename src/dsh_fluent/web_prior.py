# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Task-local condition review and explanatory priors for the web workbench.

The V3 execution contract remains authoritative. A physics recommendation here
does not silently change its search domain or enqueue unapproved design points.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

from .execution_approval import digest
from .history import atomic_json


def read_record(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def conditions_view(profile: dict | None, graph: dict | None, *, task_id: str,
                    conversation_revision: int, output_dir: Path, expected_attempt: str | None = None,
                    manual_plan: dict | None = None) -> dict:
    profile, graph = profile or {}, graph or {}
    from .parameter_rules import resolve_parameters
    catalog = {item.key: item for item in resolve_parameters(profile.get("signature") or {})}
    resolved = graph.get("resolved_task") or {}
    task = resolved.get("task") or graph.get("task_object") or {}
    if manual_plan is not None:
        task = {
            "research_question": manual_plan.get("research_question", ""),
            "variables": [{"id": item["parameter_key"],
                           "name": catalog[item["parameter_key"]].label,
                           "unit": catalog[item["parameter_key"]].unit,
                           "minimum": item["range_min"], "maximum": item["range_max"],
                           "current_value": catalog[item["parameter_key"]].default_value}
                          for item in manual_plan.get("parameters", []) if item["parameter_key"] in catalog],
            "objective": manual_plan.get("objective"), "constraints": manual_plan.get("constraints", []),
            "solver_requirements": {**manual_plan.get("checks", {}), "iterations": manual_plan.get("budget", {}).get("iterations")},
            "termination": {"max_trials": manual_plan.get("budget", {}).get("target_trials")},
        }
    identity = {
        "task_id": task_id, "conversation_revision": conversation_revision,
        "model_id": profile.get("model_id"), "case_sha256": profile.get("case_sha256"),
        "model_signature_sha256": profile.get("signature_sha256"),
        "plan_revision": graph.get("plan_revision", 0),
        "planning_attempt_id": graph.get("planning_attempt_id"),
    }
    matching = all(graph.get(key) == value for key, value in identity.items()
                   if key in {"task_id", "conversation_revision", "model_id", "case_sha256", "model_signature_sha256"})
    available = bool(profile and resolved.get("executable") and matching
                     and (expected_attempt is None or graph.get("planning_attempt_id") == expected_attempt)
                     and not graph.get("validation_errors")
                     and not any(issue.get("status") == "open" and issue.get("severity") == "blocking"
                                 for issue in graph.get("active_issues", [])))
    if manual_plan is not None:
        available = bool(profile and task["variables"])
    fingerprint = digest({"identity": identity, "resolved_task": resolved,
                          "manual_plan": manual_plan,
                          "signature": profile.get("signature"),
                          "user_overrides": profile.get("user_overrides"),
                          "review_revision": read_record(output_dir / "web_review_revision.json"),
                          "case_file": profile.get("case_file"), "endpoint": profile.get("endpoint")})
    confirmation = read_record(output_dir / "conditions_confirmation.json")
    status = ("confirmed" if confirmation and confirmation.get("fingerprint") == fingerprint
              else "stale" if confirmation else "unconfirmed") if available else "blocked"
    signature = profile.get("signature") or {}
    facts = []
    for key, label in (("dimension", "模型维度"), ("solver_type", "求解器"),
                       ("physics", "物理模型"), ("materials", "材料"),
                       ("heat_sources", "热源"), ("mesh_summary", "网格"),
                       ("solver_readbacks", "模型求解设置")):
        if signature.get(key) not in (None, {}, []):
            facts.append({"id": key, "label": label, "value": signature[key],
                          "unit": None, "source": "case_scan", "source_label": "所选模型扫描"})
    zone_labels = {"velocity_inlet": "速度入口", "pressure_outlet": "压力出口",
                   "wall": "壁面", "fluid": "流体域", "solid": "固体域"}
    for key, label in (("boundaries", "边界区域"), ("cell_zones", "计算区域")):
        zones = signature.get(key) or []
        if isinstance(zones, list) and zones:
            facts.append({"id": key, "label": label,
                          "value": "；".join(f"{zone.get('name', '未命名')}（{zone_labels.get(zone.get('type'), zone.get('type', '未知类型'))}）"
                                             for zone in zones if isinstance(zone, dict)),
                          "source": "case_scan", "source_label": "所选模型扫描"})
    for item in signature.get("observations", []):
        if isinstance(item, dict):
            parameter = next((value for value in catalog.values()
                              if value.rule_id == item.get("rule_id")
                              and value.object_name == item.get("object_name")), None)
            facts.append({"id": item.get("key") or item.get("rule_id"),
                          "label": item.get("label") or (parameter.label if parameter else None) or item.get("rule_id") or "模型参数",
                          "value": parameter.default_value if parameter else item.get("value", item.get("current_value")),
                          "unit": item.get("unit") or (parameter.unit if parameter else None), "zone": item.get("zone") or item.get("object_name"),
                          "source": "case_scan", "source_label": "所选模型扫描"})
    missing = task.get("needs_information")
    if not isinstance(missing, list):
        missing = graph.get("clarification_questions") or task.get("questions") or []
    if not isinstance(missing, list):
        missing = [str(missing)]
    if task.get("needs_information") is True and not missing:
        missing = ["任务信息尚不完整，请返回任务对话补充条件。"]
    return {
        "status": status, "fingerprint": fingerprint, "identity": identity,
        "can_confirm": available, "facts": facts, "planning_mode": "manual" if manual_plan is not None else "agent_v3",
        "research_question": task.get("research_question", ""),
        "variables": task.get("variables", []), "objective": task.get("objective"),
        "fixed_conditions": task.get("fixed_conditions", []),
        "preserved_conditions": task.get("preserved_conditions", []),
        "constraints": task.get("constraints", []), "assumptions": task.get("assumptions", []),
        "missing_information": missing,
        "solver_requirements": task.get("solver_requirements", {}),
        "termination": task.get("termination", {}), "confirmation": confirmation,
        "notice": "请确认模型事实与任务理解；纠错后会重新生成条件和先验。",
    }


def invalidate_review(output_dir: Path, reason: str) -> None:
    atomic_json(output_dir / "web_review_revision.json", {"revision": uuid4().hex, "reason": reason})


def prior_view(output_dir: Path, conditions: dict, *, busy: bool = False) -> dict:
    record = read_record(output_dir / "web_prior.json")
    if not record:
        return {"status": "not_generated", "version": None, "ranges": [], "initial_points": []}
    result = deepcopy(record)
    if record.get("conditions_fingerprint") != conditions["fingerprint"] or conditions["status"] != "confirmed":
        result["status"] = "stale"
    elif record.get("status") == "generating" and not busy:
        result.update(status="failed", error="服务已重启或推理中断，请重新生成先验。")
    return result


def require_review(output_dir: Path, conditions: dict, *, prior_version: str | None = None,
                   conditions_fingerprint: str | None = None, approval: dict | None = None) -> dict | None:
    # Older API clients remain valid until a task explicitly enters this review flow.
    if not (output_dir / "conditions_confirmation.json").exists() and not (prior_version or conditions_fingerprint):
        return None
    prior = prior_view(output_dir, conditions)
    if conditions["status"] != "confirmed" or prior["status"] != "ready":
        raise PermissionError("请确认当前条件并完成先验范围审阅，再批准运行")
    binding = {"conditions_fingerprint": conditions["fingerprint"], "prior_version": prior["version"],
               "prior_sha256": digest(prior)}
    if approval is not None:
        if approval.get("web_review") != binding:
            raise PermissionError("审批关联的先验已改变，请重新审阅并批准")
    elif prior_version != prior["version"] or conditions_fingerprint != conditions["fingerprint"]:
        raise PermissionError("审批请求不是当前条件和先验版本，请刷新后重试")
    return binding


def conservative_prior(conditions: dict, *, reason: str, origin: str) -> dict:
    ranges = []
    for variable in conditions["variables"]:
        bounds = {"lower": variable["minimum"], "upper": variable["maximum"], "unit": variable.get("unit")}
        ranges.append({
            "variable": variable["id"], "label": variable.get("name", variable["id"]),
            "unit": variable.get("unit"), "current_value": variable.get("current_value"),
            "feasible_range": bounds, "recommended_range": dict(bounds), "search_range": dict(bounds),
            "evidence_status": "INSUFFICIENT", "reasoning": reason,
            "evidence": [{"source_type": "confirmed_task", "source_id": conditions["fingerprint"],
                          "fact": "当前已确认任务的参数边界；不证明区间内存在最优点", "verification": "VERIFIED"}],
            "assumptions": conditions["assumptions"], "missing_information": [reason],
            "application_mode": "NONE",
        })
    return {"origin": "conservative_bound_summary", "fallback_reason": reason, "fallback_kind": origin,
            "summary": "尚无足够依据缩小范围，保留完整可行范围。",
            "ranges": ranges, "initial_points": [], "initial_points_applied": False,
            "application_mode": "NONE", "simulation_executed": False,
            "notice": "实际搜索范围来自当前已确认任务；先验不是仿真结果或效果承诺。"}


async def generate_prior(conditions: dict, profile: dict, resolved_raw: dict, runtime: Any,
                         *, model_id: str | None, audit_dir: Path) -> dict:
    """Use existing reasoner/fusion on the confirmed scan; no solver or rescan."""
    if conditions.get("planning_mode") == "manual":
        return conservative_prior(conditions, reason="手动方案未提供可复用的 V3 语义推理路线，保留已确认的完整参数边界。",
                                  origin="manual_plan_bounds")
    if conditions.get('variables') == []:
        from .mapping_schema import ResolvedTaskObject
        baseline = ResolvedTaskObject.model_validate(resolved_raw)
        if (not baseline.executable or baseline.validation_errors or baseline.variables
                or baseline.mappings or baseline.task.variables
                or baseline.task.termination.max_trials != 1
                or baseline.task.solver_requirements.combustion_preset is None):
            raise ValueError('No-search prior requires an executable native fixed baseline')
        result = {
            'origin': 'native_fixed_baseline_no_search', 'application_mode': 'NONE',
            'evidence_status': 'NOT_APPLICABLE', 'ranges': [], 'initial_points': [],
            'initial_points_applied': False, 'simulation_executed': False,
            'summary': '原生固定基线没有搜索变量，不生成范围或初始搜索点先验。',
            'notice': '此记录仅说明搜索先验不适用，不证明收敛、优化、独立复核或授权求解。仍须单独审阅并封签完整原生实验。',
            'conditions_fingerprint': conditions['fingerprint'],
            'resolved_task_sha256': digest(baseline.model_dump(mode='json')),
        }
        atomic_json(audit_dir / 'reasoning.json', {'source': 'validated_native_fixed_baseline',
                    'execution_application': 'NONE', 'prior': result})
        return result
    if runtime is None:
        return conservative_prior(conditions, reason="未配置先验推理模型，尚未进行模型推理。",
                                  origin="conservative_no_runtime")
    from .mapping_schema import ResolvedTaskObject
    from .pre_simulation.model_inspector import ModelInspector, StateConsistencySnapshot
    from .pre_simulation.physics import PhysicsFeatureExtractor
    from .pre_simulation.prior import PriorFusion, RuntimePriorReasoner
    from .pre_simulation.relations import PhysicsRelationRegistry
    from .pre_simulation.schema import PriorReasoningRequest
    from .pre_simulation.variables import (VariablePlanner, VariableRouter, FeasibleRangeResolver,
                                          PlanningContractError, registry_snapshot)
    from .pre_simulation.workflow import intent_from_v3, registry_for_profile, adapt_approved_incidence_task

    resolved = ResolvedTaskObject.model_validate(resolved_raw)
    model = ModelInspector._from_signature(profile["signature"], StateConsistencySnapshot(
        case_fingerprint=profile["case_sha256"], structural_digest={"signature": profile["signature_sha256"]},
        local_digest=profile["signature_sha256"],
    ))
    registry = registry_for_profile(model)
    task = resolved.task
    aliases = {item.id: item.id for item in task.variables}
    try:
        if len(task.variables) == 1 and task.variables[0].id == "inletIncidenceAngle":
            task = adapt_approved_incidence_task(resolved, registry, model,
                                                approved_case_fingerprint=profile["case_sha256"])
            aliases = {"inlet_angle": "inletIncidenceAngle"}
        intent = intent_from_v3(task)
        snapshot = registry_snapshot(registry, model)
        candidates = VariablePlanner().plan(intent, model, snapshot)
        routes = [VariableRouter().route(item, model, snapshot) for item in candidates]
        feasible = [FeasibleRangeResolver().resolve(intent, item, route, model, snapshot)
                    for item, route in zip(candidates, routes, strict=True)]
        # Do not describe a smaller derived domain as what the unchanged executor uses.
        original = {item.id: item for item in resolved.task.variables}
        if any((item.feasible_range.lower, item.feasible_range.upper) !=
               (original[aliases[item.variable]].minimum, original[aliases[item.variable]].maximum)
               for item in feasible):
            raise ValueError("先验可行域与任务执行范围不一致，请返回条件页修正任务边界后重试")
    except PlanningContractError as exc:
        result = conservative_prior(conditions, reason="当前推理能力不足以对这个变量给出可靠的缩小范围，保留已确认的完整参数边界。",
                                    origin="conservative_unsupported_route")
        result["diagnostic"] = str(exc)
        return result
    physics = PhysicsFeatureExtractor().extract(model)
    relations = PhysicsRelationRegistry()
    request = PriorReasoningRequest(
        user_intent=intent, model_profile=model, physics_features=physics,
        candidate_variables=candidates, variable_routes=routes,
        capability_registry=snapshot, feasible_ranges=feasible,
        relation_candidates=[candidate for item in feasible for candidate in relations.candidates(
            model, physics, item.variable, intent, item.feasible_range)],
    )
    reasoner = RuntimePriorReasoner(runtime, model_id=model_id)
    proposals = await reasoner.propose(request)
    fused = PriorFusion(relations).fuse(request, proposals, point_budget=min(3, task.termination.max_trials))
    atomic_json(audit_dir / "reasoning.json", {"request": request.model_dump(mode="json"),
                "reasoner_audit": reasoner.last_audit, "prior": fused.model_dump(mode="json"),
                "source": "confirmed_model_scan", "execution_application": "EXPLANATION_ONLY"})
    result = conservative_prior(conditions, reason="", origin="runtime_prior_from_confirmed_scan")
    result["origin"] = "runtime_prior_from_confirmed_scan"
    result.pop("fallback_reason", None)
    result.pop("fallback_kind", None)
    result["summary"] = "基于已确认模型扫描完成先验推理。建议范围供审阅，实际搜索保留当前任务的完整可行域。"
    result["ranges"] = []
    for proposal in fused.proposals:
        item = proposal.model_dump(mode="json")
        variable_id = aliases[proposal.variable]
        result["ranges"].append({
            "variable": variable_id, "label": original[variable_id].name,
            "unit": item["unit"], "current_value": item["current_value"],
            "feasible_range": item["feasible_range"], "recommended_range": item["recommended_range"],
            "search_range": item["feasible_range"], "evidence_status": item["evidence_status"],
            "reasoning": item["reasoning_summary"], "evidence": item["evidence"],
            "assumptions": item["assumptions"], "missing_information": item["missing_information"],
            "application_mode": "NONE", "inference_application_mode": fused.applications[proposal.variable].application_mode.value,
        })
    result["initial_points"] = [{aliases[key]: value for key, value in point.items()}
                                for point in fused.initial_points]
    return result


def new_prior_record(conditions: dict) -> dict:
    return {"status": "generating", "version": "web-prior-" + uuid4().hex,
            "conditions_fingerprint": conditions["fingerprint"], "identity": conditions["identity"],
            "created_at": datetime.now(timezone.utc).isoformat(), "ranges": [], "initial_points": []}
