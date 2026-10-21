# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""LLM proposal boundary and deterministic physics-informed fusion (no solve)."""

from __future__ import annotations

import asyncio
from copy import deepcopy
import hashlib
import json
import math
import re
from typing import Any
from uuid import uuid4

from pydantic import Field, ValidationError

from ..model_port import ReasoningConfig, StructuredModelPort

from .schema import (
    EvidenceStatus,
    ModelProfile,
    OptimizationPrior,
    PriorProposal,
    PriorReasoningRequest,
    StrictContract,
    VariableRoute,
)
from .variables import _catalog
from .evidence import evidence_catalog, profile_evidence_ids, validate_fact_citations, validate_range_inference
from .relations import PhysicsRelationRegistry
from .physics import PhysicsFeatureExtractor


FUSION_POLICY_VERSION = "3"
_EXECUTABLE_TEXT = re.compile(
    r"\b(?:import|exec|eval)\s*(?:\(|\s)|solver\.settings|"
    r"\b(?:solve|iterate|initialize|set_state)\s*\(", re.IGNORECASE,
)


class PriorProposalError(ValueError):
    pass


class PriorProposalEnvelope(StrictContract):
    proposals: list[PriorProposal] = Field(min_length=1)


def _allowed_evidence_refs(request: PriorReasoningRequest) -> set[tuple[str, str]]:
    return {(ref.source_type, ref.source_id) for ref in evidence_catalog(
        request.model_profile, request.feasible_ranges, request.capability_registry, request.physics_features,
    )}


def _current_value(request: PriorReasoningRequest, variable: str) -> float | None:
    route = next(item for item in request.variable_routes if item.variable == variable)
    catalog = _catalog(request.model_profile)
    if route.route == VariableRoute.DIRECT and len(route.parameter_ids) == 1:
        parameter = catalog.get(route.parameter_ids[0])
        return parameter.default_value if parameter else None
    if route.route == VariableRoute.MAPPED:
        groups = {}
        for key in route.parameter_ids:
            if key in catalog:
                parameter = catalog[key]
                groups.setdefault(parameter.zone, {})[parameter.rule_id] = parameter.default_value
        angles = []
        for components in groups.values():
            if not {"flow_direction_x", "flow_direction_y", "flow_direction_z"} <= components.keys():
                return None
            if abs(components["flow_direction_z"]) > 1e-9:
                return None
            angles.append(math.degrees(math.atan2(components["flow_direction_y"], components["flow_direction_x"])))
        if angles and all(math.isclose(value, angles[0], abs_tol=1e-6) for value in angles):
            return angles[0]
    return None


class RuntimePriorReasoner:
    """Calls only the configured JSON model runtime; returns no executable action."""

    def __init__(self, runtime: StructuredModelPort, *, model_id: str | None = None, timeout_seconds: float = 120) -> None:
        if runtime is None:
            raise PriorProposalError("A configured model runtime is required; no heuristic LLM substitute")
        self.runtime = runtime
        self.model_id = model_id
        self.timeout_seconds = timeout_seconds
        self.last_audit: dict[str, Any] = {}

    @staticmethod
    def _schema_errors(exc: ValidationError) -> list[dict[str, Any]]:
        return [{"path": list(error["loc"]), "type": error["type"], "message": error["msg"]}
                for error in exc.errors(include_url=False)]

    @staticmethod
    def _repairable(errors: list[dict[str, Any]]) -> bool:
        structural = {"literal_error", "enum", "missing", "model_type", "list_type", "dict_type",
                      "string_type", "float_type", "int_type", "bool_type", "json_invalid"}
        return bool(errors) and all(error["type"] in structural for error in errors)

    @staticmethod
    def _check_repair_drift(first: Any, repaired: Any, errors: list[dict[str, Any]]) -> None:
        """A format retry cannot rewrite facts, ranges, permissions, or valid fields."""
        if not isinstance(first, dict) or not isinstance(repaired, dict):
            raise PriorProposalError("Schema repair cannot preserve proposal envelope")
        before, after = first.get("proposals"), repaired.get("proposals")
        if not isinstance(before, list) or not isinstance(after, list) or len(before) != len(after):
            raise PriorProposalError("Schema repair cannot preserve proposal identity")
        mutable = {(path[1], path[2]) for error in errors
                   if (path := error["path"]) and len(path) >= 3 and path[0] == "proposals"
                   and isinstance(path[1], int)}
        protected = {"variable", "route", "current_value", "unit", "feasible_range",
                     "recommended_range", "high_potential_range", "evidence_status", "evidence",
                     "supporting_relations", "requested_application_mode", "initial_points",
                     "profile_version", "prior_contract_version"}
        implicit_defaults = {"supporting_relations": {}, "requested_application_mode": "NONE",
                             "initial_points": [], "prior_contract_version": 2,
                             "evidence": [], "evidence_status": "INSUFFICIENT",
                             "high_potential_range": None}
        for index, (old, new) in enumerate(zip(before, after)):
            if not isinstance(old, dict) or not isinstance(new, dict):
                raise PriorProposalError("Schema repair cannot preserve proposal fields")
            for key, value in old.items():
                if key in new and new[key] != value and (key in protected or (index, key) not in mutable):
                    raise PriorProposalError(f"Schema repair changed frozen proposal field: proposals[{index}].{key}")
            for key in protected - old.keys():
                if key in new and (key in implicit_defaults or (index, key) not in mutable) and (
                    new[key] != implicit_defaults.get(key, object())
                ):
                    raise PriorProposalError(f"Schema repair changed frozen proposal field: proposals[{index}].{key}")

    async def propose(self, request: PriorReasoningRequest) -> list[PriorProposal]:
        self.last_audit = {"repair_attempted": False, "repair_count": 0}
        if any((request.knowledge_prior, request.historical_prior, request.surrogate_prior)):
            raise PriorProposalError("V1 external prior providers are not enabled")
        current_values = {item.variable: _current_value(request, item.variable)
                          for item in request.candidate_variables}
        prompt = json.dumps({
            "stage": "pre_simulation_prior_reasoner",
            "request": request.model_dump(mode="json"),
            "authoritative_current_values": current_values,
            "authoritative_evidence_facts": [ref.model_dump(mode="json") for ref in evidence_catalog(
                request.model_profile, request.feasible_ranges, request.capability_registry, request.physics_features,
            )],
            "allowed_evidence_refs": [
                {"source_type": source_type, "source_id": source_id}
                for source_type, source_id in sorted(_allowed_evidence_refs(request))
            ],
            "rules": [
                "Copy feasible_range exactly; never derive or expand it.",
                "Recommend ranges or named initial_points using supplied applicable relations. Request NONE, WARM_START or RESTRICTED_RANGE; program decides permission.",
                "If key evidence is missing: INSUFFICIENT, recommended=feasible, high_potential=null.",
                "Explain assumptions and missing information; do not fabricate physical measurements.",
                "Copy evidence facts, verification and versions exactly; put inference only in reasoning_summary.",
                "PARTIAL may support WARM_START. Its narrower recommended range never excludes other feasible points.",
                "Cite supporting_relations ID/version and all condition facts exactly. Explain endpoint/width basis in estimate_basis, assumptions, uncertainty and failure_conditions.",
                "supporting_relations values must be exact supplied version strings only (for example 2, encoded as a JSON string). Never put applicability/type/explanation into a version. Put explanations in reasoning_summary.",
                "No relevant applicable relation means NONE; never infer an inlet_angle optimum from a velocity cooling trend.",
                "Confidence is uncalibrated self-report and grants no permission. High-potential needs additional registered evidence.",
                "Only cite provided evidence. Do not invent facts; unknown remains unknown.",
                "Put unverified assumptions only in assumptions. PriorProposal knowledge_kind must be PHYSICS_ESTIMATE, including when requesting NONE.",
                "requested_application_mode is advisory; final permission is decided by server-side policy.",
                "NONE is valid. Do not narrow a range merely to appear useful.",
                "Attempt feasible, recommended and high-potential ranges using the supplied objective and physics. A single-angle benchmark cannot establish an optimum or interval.",
                "When semantic_context.approval_scope is SEMANTIC_PRIOR_ONLY, reason about the intended definition variable only. Copy request missing_information into proposal missing_information; declare intended-variable applicability and separate blocked execution in assumptions. Unknown native footprints do not prevent reasoning and never grant execution permission.",
                "Legal example: knowledge_kind=PHYSICS_ESTIMATE, assumptions=[\"unverified condition\"], requested_application_mode=NONE.",
            ],
        }, ensure_ascii=False, allow_nan=False)
        schema = PriorProposalEnvelope.model_json_schema()
        self.last_audit.update({
            "input_context_digest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "schema_digest": hashlib.sha256(json.dumps(schema, sort_keys=True).encode("utf-8")).hexdigest(),
            "profile_version": request.model_profile.profile_version,
            "model_id": self.model_id,
        })
        raw = await asyncio.wait_for(self.runtime.generate_json(
            prompt,
            schema=schema,
            system_prompt=(
                "You are a physics reasoning node, not a Fluent controller. "
                "Return a json object containing PriorProposal objects only. Never emit Python, PyFluent code, "
                "MCP commands, solver settings or boundary mutations. Cite supplied evidence."
                " Evidence source_type and source_id must exactly match allowed_evidence_refs."
            ),
            model_id=self.model_id,
            reasoning=ReasoningConfig(effort="medium", context="current_turn", mode="standard"),
        ), timeout=self.timeout_seconds)
        self.last_audit["first_response_raw"] = deepcopy(raw)
        try:
            envelope = PriorProposalEnvelope.model_validate(raw)
        except ValidationError as exc:
            errors = self._schema_errors(exc)
            self.last_audit["first_validation_errors"] = errors
            if not self._repairable(errors) or not isinstance(raw, dict) or not isinstance(raw.get("proposals"), list) or (
                len(raw["proposals"]) != len(request.candidate_variables)
                or any(not isinstance(item, dict) for item in raw["proposals"])
            ):
                raise
            repair_prompt = json.dumps({
                "stage": "pre_simulation_prior_schema_repair",
                "frozen_original_prompt": prompt,
                "frozen_input_context_digest": self.last_audit["input_context_digest"],
                "first_response_raw": raw,
                "validation_errors": errors,
                "prior_proposal_schema": schema,
                "legal_knowledge_kind": ["PHYSICS_ESTIMATE"],
                "assumptions_field": "Put unverified assumptions in assumptions, never in knowledge_kind.",
                "rules": [
                    "Return the complete proposals envelope, not a patch.",
                    "Correct only structural/schema errors. Do not reinterpret physics or add evidence.",
                    "Do not change feasible ranges, relation applicability, permissions, or requested mode.",
                    "Unknown remains unknown. NONE is valid. Do not narrow ranges merely to appear useful.",
                ],
            }, ensure_ascii=False, allow_nan=False)
            self.last_audit.update({"repair_attempted": True, "repair_count": 1,
                                    "repair_prompt": repair_prompt})
            repaired = await asyncio.wait_for(self.runtime.generate_json(
                repair_prompt, schema=schema,
                system_prompt="Repair only the structured PriorProposal contract. Return the full JSON envelope.",
                model_id=self.model_id,
                reasoning=ReasoningConfig(effort="medium", context="current_turn", mode="standard"),
            ), timeout=self.timeout_seconds)
            self.last_audit["repair_response_raw"] = deepcopy(repaired)
            self._check_repair_drift(raw, repaired, errors)
            try:
                envelope = PriorProposalEnvelope.model_validate(repaired)
            except ValidationError as repair_exc:
                self.last_audit["repair_validation_errors"] = self._schema_errors(repair_exc)
                raise
            self.last_audit["repair_valid"] = True
        else:
            self.last_audit["first_valid"] = True
        expected = {item.variable for item in request.candidate_variables}
        actual = [item.variable for item in envelope.proposals]
        if len(set(actual)) != len(actual) or set(actual) != expected:
            raise PriorProposalError("LLM proposals must match candidate variables one-to-one")
        routes = {item.variable: item.route for item in request.variable_routes}
        feasible = {item.variable: item.feasible_range for item in request.feasible_ranges}
        for item in envelope.proposals:
            if item.profile_version != request.model_profile.profile_version:
                raise PriorProposalError("LLM proposal uses stale ModelProfile version")
            if item.route != routes[item.variable] or item.feasible_range != feasible[item.variable]:
                raise PriorProposalError("LLM proposal altered route or deterministic feasible range")
            value = current_values[item.variable]
            if (value is None) != (item.current_value is None) or (
                value is not None and not math.isclose(value, item.current_value, abs_tol=1e-9)
            ):
                raise PriorProposalError("LLM proposal altered authoritative current value")
            text_fields = [item.reasoning_summary, item.predicted_trend, item.physical_hypothesis,
                           *item.assumptions, *item.missing_information,
                           *item.estimate_basis, *item.uncertainty, *item.failure_conditions,
                           *(ref.fact for ref in item.evidence)]
            if any(_EXECUTABLE_TEXT.search(text) for text in text_fields):
                raise PriorProposalError("LLM proposal contains executable instructions")
        self.last_audit["final_parsed_proposal"] = [item.model_dump(mode="json") for item in envelope.proposals]
        return envelope.proposals


class PriorFusion:
    """Preserve advisory estimates; delegate execution permissions to policy."""

    def __init__(self, registry=None):
        self.registry = registry or PhysicsRelationRegistry()

    def fuse(self, request: PriorReasoningRequest, proposals: list[PriorProposal], *, point_budget=3) -> OptimizationPrior:
        expected = {item.variable for item in request.candidate_variables}
        actual = [item.variable for item in proposals]
        if len(set(actual)) != len(actual) or set(actual) != expected:
            raise PriorProposalError("Fusion requires one proposal per candidate")
        if any((request.knowledge_prior, request.historical_prior, request.surrogate_prior)):
            raise PriorProposalError("V1 cannot fuse external providers")
        authoritative = {item.variable: item.feasible_range for item in request.feasible_ranges}
        allowed_refs = _allowed_evidence_refs(request)
        physics_refs = {
            (ref.source_type, ref.source_id)
            for feature in request.physics_features.features.values()
            if feature.value is not None
            for ref in feature.evidence
        }
        routes = {item.variable: item.route for item in request.variable_routes}
        extractor = PhysicsFeatureExtractor()
        if request.feature_registry_version is not None:
            from .feature_registry import GenericFeatureRegistry
            extractor = GenericFeatureRegistry()
        if request.physics_features != extractor.extract(request.model_profile):
            raise PriorProposalError("PhysicsFeatures differ from deterministic extraction")
        try:
            validate_fact_citations(proposals, evidence_catalog(
                request.model_profile, request.feasible_ranges, request.capability_registry, request.physics_features,
            ))
        except ValueError as exc:
            raise PriorProposalError(str(exc)) from exc
        for item in proposals:
            if item.profile_version != request.model_profile.profile_version:
                raise PriorProposalError("Stale proposal profile version")
            if item.feasible_range != authoritative[item.variable] or item.route != routes[item.variable]:
                raise PriorProposalError("Proposal changed authoritative range or route")
            unknown_refs = [(ref.source_type, ref.source_id) for ref in item.evidence
                            if (ref.source_type, ref.source_id) not in allowed_refs]
            if unknown_refs:
                raise PriorProposalError(f"Proposal cites unknown evidence: {unknown_refs}")
            has_physics = any((ref.source_type, ref.source_id) in physics_refs or
                              (ref.source_id in request.model_profile.readbacks and ref.verification.value == "VERIFIED")
                              for ref in item.evidence)
            narrowed = item.recommended_range != item.feasible_range
            if narrowed and not has_physics:
                raise PriorProposalError("Range narrowing requires traceable physical evidence")
            if item.high_potential_range is not None and (
                item.evidence_status != EvidenceStatus.SUPPORTED or not has_physics
            ):
                raise PriorProposalError("High-potential range requires SUPPORTED physical evidence")
            if item.evidence_status == EvidenceStatus.SUPPORTED and not has_physics:
                raise PriorProposalError("SUPPORTED status requires traceable physical evidence")
            if item.evidence_status == EvidenceStatus.PARTIAL and narrowed and not item.supporting_relations:
                feasible_width = item.feasible_range.upper - item.feasible_range.lower
                recommended_width = item.recommended_range.upper - item.recommended_range.lower
                if recommended_width < 0.5 * feasible_width:
                    raise PriorProposalError("PARTIAL evidence cannot narrow beyond V1 conservative policy")
        try:
            applications, points = validate_range_inference(
                proposals, profile=request.model_profile, features=request.physics_features,
                intent=request.user_intent, registry=self.registry, point_budget=point_budget,
            )
        except ValueError as exc:
            raise PriorProposalError(str(exc)) from exc
        return OptimizationPrior(
            prior_id="prior-" + uuid4().hex,
            profile_version=request.model_profile.profile_version,
            feasible_ranges=request.feasible_ranges,
            proposals=proposals,
            fusion_policy_version=FUSION_POLICY_VERSION,
            user_intent=request.user_intent,
            relation_registry_digest=self.registry.digest,
            profile_content_digest=hashlib.sha256(request.model_profile.model_dump_json().encode()).hexdigest(),
            relation_evaluations=[candidate for item in request.feasible_ranges for candidate in self.registry.candidates(
                request.model_profile, request.physics_features, item.variable, request.user_intent, item.feasible_range)],
            applications=applications, initial_points=points, initial_point_budget=point_budget,
        ).model_copy(deep=True)
