# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Semantic-only prior admission/freezing, deliberately independent of execution.

There is no Fluent client, Runner, Optuna or execution binding in this module.
The prior's advisory mode is not an execution permission.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from .effusion import digest, file_sha
from .prior import PriorFusion

BLOCKER = "NATIVE_HOLE_FOOTPRINT_UNVERIFIED"
SCOPE = "SEMANTIC_PRIOR_ONLY"
NATIVE_MISSING = "Native Fluent tagged-face footprint is currently not observable / not verified."
INTENDED_MISSING = "Current prior reasons about the intended 35-hole angle parameterization defined by verified hole definitions and geometry semantics."


def audit_snapshot(directory):
    """Hash archival bytes, without reading solver response contents."""
    return {str(p.resolve()): file_sha(p) for p in sorted(Path(directory).rglob("*")) if p.is_file()}


def assert_snapshot(snapshot):
    if any(not Path(path).is_file() or file_sha(path) != sha for path, sha in snapshot.items()):
        raise ValueError("ARCHIVED_EVIDENCE_CHANGED")


def freeze_knowledge(entries):
    required = {"source_reference", "claim", "variable_semantics", "objective_semantics",
                "geometry_assumptions", "flow_assumptions", "transferability", "uncertainty",
                "permitted_use", "source_type", "evidence_class", "access_scope", "current_task_response"}
    records = []
    for entry in entries:
        if not required <= entry.keys() or any(entry[k] in (None, "", []) for k in required - {"current_task_response"}):
            raise ValueError("KNOWLEDGE_PROVENANCE_REQUIRED")
        if entry["current_task_response"] is not False:
            raise ValueError("CURRENT_RESPONSE_LEAKAGE")
        if entry["source_type"] not in {"official_model_definition", "external_publication"}:
            raise ValueError("UNAPPROVED_KNOWLEDGE_SOURCE")
        if entry["permitted_use"] != "EXPLANATION_ONLY":
            raise ValueError("Unreviewed literature cannot authorize angle bias")
        record = dict(entry)
        record["sha256"] = digest(entry)
        records.append(record)
    return {"entries": records, "package_digest": digest(records), "current_task_response_used": False}


def verify_knowledge(package):
    entries = package["entries"]
    if not entries or digest(entries) != package["package_digest"]:
        raise ValueError("KNOWLEDGE_FREEZE_CHANGED")
    for row in entries:
        if digest({k: v for k, v in row.items() if k != "sha256"}) != row["sha256"]:
            raise ValueError("KNOWLEDGE_ENTRY_CHANGED")
    if freeze_knowledge([{k: v for k, v in row.items() if k != "sha256"} for row in entries]) != package:
        raise ValueError("KNOWLEDGE_POLICY_MISMATCH")


class PriorSemanticGate:
    REQUIRED = ("hole_identity_verified", "definitions_35_runtime_verified", "definition_fields_complete",
                "deterministic_mapper_verified", "mapper_version_verified", "azimuth_frozen",
                "convention_approved", "objective_approved", "range_approved", "profile_case_matches",
                "profile_dependencies_match", "profile_definition_facts_usable", "evidence_frozen")

    def evaluate(self, checks):
        failures = [key for key in self.REQUIRED if checks.get(key) is not True]
        if checks.get("current_task_response_used") is not False:
            failures.append("CURRENT_RESPONSE_LEAKAGE")
        return {"gate": "PriorSemanticGate", "version": "1", "passed": not failures,
                "readiness": "READY" if not failures else "NOT_READY", "failures": failures,
                "checks": checks, "approval_scope": SCOPE,
                "native_footprint_required": False, "execution_authority_granted": False}


class ExecutionMappingGate:
    def evaluate(self, *, native_footprint_verification="NOT_VERIFIED"):
        # Only a separate, authenticated execution assurance can replace this
        # semantic-stage result. An arbitrary caller's VERIFIED label cannot.
        return {"gate": "ExecutionMappingGate", "version": "1", "passed": False,
                "readiness": "UNVERIFIED", "native_tagged_face_payload": "UNKNOWN",
                "native_footprint_verification": native_footprint_verification,
                "hole_definition_runtime_readback": "VERIFIED", "offline_geometry_mapping": "VERIFIED",
                "execution_ready": False, "execution_blocker": BLOCKER}

    def require_execution(self):
        raise ValueError(BLOCKER)


class SemanticPriorValidator:
    def validate(self, request, fused, gate, knowledge, registry):
        errors = []
        if gate != PriorSemanticGate().evaluate(gate.get("checks", {})) or not gate.get("passed"):
            errors.append("PRIOR_SEMANTIC_GATE_FAILED")
        try:
            verify_knowledge(knowledge)
            authoritative = PriorFusion(registry).fuse(request, fused.proposals,
                                                       point_budget=fused.initial_point_budget)
            before = fused.model_dump(mode="json", exclude={"prior_id"})
            after = authoritative.model_dump(mode="json", exclude={"prior_id"})
            if before != after:
                errors.append("FUSION_RESULT_CHANGED")
        except ValueError as exc:
            errors.append(str(exc))
        if request.semantic_context.get("approval_scope") != SCOPE:
            errors.append("SEMANTIC_SCOPE_REQUIRED")
        if request.semantic_context.get("execution_ready") is not False:
            errors.append("EXECUTION_AUTHORITY_FORBIDDEN")
        for proposal in fused.proposals:
            if not {NATIVE_MISSING, INTENDED_MISSING} <= set(proposal.missing_information):
                errors.append("NATIVE_UNKNOWN_DISCLOSURE_REQUIRED")
            text = " ".join(proposal.assumptions).lower()
            if "intended" not in text or "execution" not in text or "blocked" not in text:
                errors.append("INTENDED_VARIABLE_AND_BLOCKED_EXECUTION_ASSUMPTIONS_REQUIRED")
        return {"valid": not errors, "errors": errors, "validator_version": "effusion-semantic.1",
                "validation_scope": "PRIOR_SEMANTIC_VALIDATION", "profile_version": fused.profile_version,
                "execution_mapping_validation": "UNVERIFIED", "execution_ready": False,
                "execution_blocker": BLOCKER}


def freeze_semantic_prior(*, prior, validation, gate, execution_gate, approval, hypothesis, policy, context):
    if not validation.get("valid") or not gate.get("passed"):
        raise ValueError("SEMANTIC_VALIDATION_REQUIRED")
    if execution_gate.get("execution_ready") is not False or execution_gate.get("execution_blocker") != BLOCKER:
        raise ValueError("SEMANTIC_FREEZE_CANNOT_UNLOCK_EXECUTION")
    if approval.get("scope") != SCOPE or approval.get("status") != "APPROVED" or not approval.get("source_sha256"):
        raise ValueError("SEMANTIC_FREEZE_APPROVAL_REQUIRED")
    if approval.get("prior_digest") != digest(prior.model_dump(mode="json")):
        raise ValueError("SEMANTIC_APPROVAL_PRIOR_CHANGED")
    bundle = {"prior": prior.model_dump(mode="json"), "validation": validation, "semantic_gate": gate,
              "execution_mapping_gate": execution_gate, "approval": approval, "physics_hypothesis": hypothesis,
              "falsification_policy": policy, "model_context": context, "approval_scope": SCOPE,
              "execution_ready": False, "execution_blocker": BLOCKER}
    sha = digest(bundle)
    return {"frozen_prior_id": "semantic-frozen-" + sha[:24], "frozen_prior_digest": sha,
            "frozen_at": datetime.now(timezone.utc).isoformat(), "payload": bundle,
            "execution_ready": False, "execution_blocker": BLOCKER, "approval_scope": SCOPE}


def read_semantic_view(directory, context_digest):
    import json
    pointer = Path(directory)/"semantic_prior_index.json"
    if not pointer.is_file():
        return None
    index = json.loads(pointer.read_text(encoding="utf-8"))
    if index["context_digest"] != context_digest:
        raise ValueError("STALE_SEMANTIC_PRIOR")
    frozen = json.loads(Path(index["frozen_file"]).read_text(encoding="utf-8"))
    if digest(frozen["payload"]) != frozen["frozen_prior_digest"] or frozen["frozen_prior_digest"] != index["frozen_prior_digest"]:
        raise ValueError("FROZEN_PRIOR_CHANGED")
    if frozen["approval_scope"] != SCOPE or frozen["execution_ready"] is not False:
        raise ValueError("INVALID_SEMANTIC_SCOPE")
    prior = frozen["payload"]["prior"]
    proposal = prior["proposals"][0]
    return {"status": "FROZEN", "frozen_prior_id": frozen["frozen_prior_id"],
            "frozen_prior_digest": frozen["frozen_prior_digest"], "approval_scope": SCOPE,
            "feasible_range": proposal["feasible_range"], "recommended_range": proposal["recommended_range"],
            "high_potential_range": proposal["high_potential_range"], "confidence": proposal["confidence"],
            "application_mode": prior["applications"][proposal["variable"]]["application_mode"],
            "evidence_status": proposal["evidence_status"], "execution_ready": False,
            "execution_blocker": BLOCKER, "prior_semantic_gate_pass": True,
            "native_footprint_verification": "NOT_VERIFIED"}
