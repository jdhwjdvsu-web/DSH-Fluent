# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Solver proposal, pre-execution validation and immutable approval records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from ..history import atomic_json
from .prior import profile_evidence_ids
from .schema import (
    CapabilityRegistrySnapshot,
    EvidenceRef,
    EvidenceStatus,
    IterationPolicy,
    ModelProfile,
    OptimizationPrior,
    PriorValidation,
    SolverPreset,
    SolverPresetScope,
    VariableRoute,
    VariableRouteBinding,
    VerificationStatus,
)
from .variables import MAPPING_REGISTRY_VERSION, MappingRegistry, _catalog
from .execution_inputs import FrozenExperimentInputs
from .evidence import evidence_catalog, validate_fact_citations, validate_range_inference
from .physics import PhysicsFeatureExtractor
from .relations import PhysicsRelationRegistry


VALIDATOR_VERSION = "3"
_CRITICAL_FIELDS = frozenset({"solver_type", "physical_models", "boundary_zones", "parameters"})


@dataclass(frozen=True)
class SolverBudgetPolicy:
    policy_id: str
    min_iterations: int
    initial_budget: int
    hard_limit: int
    check_interval: int
    residual_thresholds: dict[str, float]
    monitor_ids: tuple[str, ...] = ()
    convergence_window: int | None = None
    chunked_runner_verified: bool = False
    # Existing callers remain unclassified; never infer advisory/required scope.
    scope: SolverPresetScope | None = None


class SolverPresetPlanner:
    def plan_iteration_extension(self, profile, *, iterations, guard, residuals,
                                 extension_iterations, maximum_iterations, policy_id):
        """One model-wide base preset plus validated bounded continuation policy."""
        from ..iteration_extension import IterationExtensionPolicy
        preset = self.plan(profile, SolverBudgetPolicy(policy_id=policy_id,
            min_iterations=iterations, initial_budget=iterations, hard_limit=iterations,
            check_interval=iterations, residual_thresholds=residuals,
            monitor_ids=tuple(guard['temperature_reports']), scope=SolverPresetScope.EXECUTION_REQUIRED))
        raw = dict(base_iterations=preset.iteration_policy.initial_budget,
            extension_iterations=extension_iterations, maximum_iterations=maximum_iterations,
            thermal_window_size=guard['window'],
            temperature_stability_thresholds={n:guard['temperature_span_K'] for n in guard['temperature_reports']},
            residual_thresholds=residuals, mass_balance_threshold=guard['mass_relative_tolerance'],
            energy_balance_threshold=guard['heat_relative_tolerance'], policy_version=1,
            preset_basis=[b.model_dump(mode='json') for b in preset.preset_basis], confidence=preset.confidence,
            assumptions=['Base budget comes from the approved model-wide SolverPresetPlanner policy',
                'No stop before base; extension only for finite thermal/residual non-convergence',
                'Conservation failure has no approved recovery rule; formal Gate remains authoritative'])
        raw['digest'] = IterationExtensionPolicy.fingerprint(raw)
        return IterationExtensionPolicy.model_validate(raw)

    def plan(self, profile: ModelProfile, policy: SolverBudgetPolicy) -> SolverPreset:
        if not policy.policy_id.strip():
            raise ValueError("Solver budget requires an identified policy basis")
        if policy.policy_id == "P0-read-only-validation-budget" and policy.scope != SolverPresetScope.VALIDATION_ONLY:
            raise ValueError("Validation policy requires explicit VALIDATION_ONLY scope")
        has_checks = bool(policy.residual_thresholds or policy.monitor_ids)
        early_stop = policy.chunked_runner_verified and has_checks and policy.convergence_window is not None
        iterations = IterationPolicy(
            min_iterations=policy.min_iterations,
            initial_budget=policy.initial_budget,
            hard_limit=policy.hard_limit,
            check_interval=policy.check_interval,
            early_stop_enabled=early_stop,
            convergence_window=policy.convergence_window if early_stop else None,
        )
        basis = EvidenceRef(
            source_type="policy", source_id=policy.policy_id,
            fact="Configured deterministic iteration and convergence limits, not a predicted optimum",
            profile_version=None, verification=VerificationStatus.VERIFIED,
        )
        return SolverPreset(
            preset_id="preset-" + uuid4().hex,
            profile_version=profile.profile_version,
            iteration_policy=iterations,
            convergence_policy={
                "monitor_ids": list(policy.monitor_ids),
                "residual_thresholds": policy.residual_thresholds,
            },
            confidence=0.5 if early_stop else 0.25,
            preset_basis=[basis],
            assumptions=[
                "Budget is a configured safety policy, not an optimal iteration count",
                "Early stopping disabled unless chunked execution and monitors are verified",
            ],
            evidence_status=EvidenceStatus.PARTIAL if early_stop else EvidenceStatus.INSUFFICIENT,
            verification=VerificationStatus.VERIFIED,
            solver_preset_scope=policy.scope,
        )


class PriorValidator:
    def validate_semantic(self, prepared, prior):
        from .generic import validate_semantic_prior
        return validate_semantic_prior(prepared, prior)

    def __init__(self, mappings: MappingRegistry | None = None, relations=None) -> None:
        self.mappings = mappings or MappingRegistry()
        self.relations = relations or PhysicsRelationRegistry()

    def validate(
        self, prior: OptimizationPrior, preset: SolverPreset, profile: ModelProfile,
        registry: CapabilityRegistrySnapshot, routes: list[VariableRouteBinding],
        *, current_case_fingerprint: str, runner_supports_early_stop: bool = False,
    ) -> PriorValidation:
        errors: list[str] = []
        warnings: list[str] = []
        for check in (
            lambda: validate_fact_citations(prior.proposals, evidence_catalog(
                profile, prior.feasible_ranges, registry, PhysicsFeatureExtractor().extract(profile),
            )),
            lambda: self._validate_application(prior, profile),
        ):
            try:
                check()
            except ValueError as exc:
                errors.append(str(exc))
        if current_case_fingerprint != profile.case_fingerprint:
            errors.append("Current Case fingerprint differs from ModelProfile")
        if prior.profile_version != profile.profile_version or preset.profile_version != profile.profile_version:
            errors.append("Prior or SolverPreset references a stale ModelProfile")
        if registry.profile_version != profile.profile_version:
            errors.append("Capability Registry references a stale ModelProfile")
        if _CRITICAL_FIELDS.intersection(profile.unknown_fields):
            errors.append("Critical ModelProfile fields remain UNKNOWN")
        if not preset.preset_basis or preset.verification != VerificationStatus.VERIFIED:
            errors.append("SolverPreset basis or verification is insufficient")
        if preset.iteration_policy.early_stop_enabled and not runner_supports_early_stop:
            errors.append("Runner does not verify early-stop convergence checks")
        catalog = _catalog(profile)
        known_evidence = {(r.source_type, r.source_id) for r in evidence_catalog(
            profile, prior.feasible_ranges, registry, PhysicsFeatureExtractor().extract(profile))} | {
            (ref.source_type, ref.source_id)
            for entry in prior.feasible_ranges for ref in entry.constraint_sources
        } | {
            (ref.source_type, ref.source_id)
            for capability in registry.capabilities for ref in capability.evidence
        }
        known_profile_fields = profile_evidence_ids(profile)
        route_map = {item.variable: item for item in routes}
        if len(route_map) != len(routes):
            errors.append("Duplicate variable routes")
        for proposal in prior.proposals:
            route = route_map.get(proposal.variable)
            feasible = next(item for item in prior.feasible_ranges if item.variable == proposal.variable)
            if feasible.verification != VerificationStatus.VERIFIED:
                errors.append(f"{proposal.variable}: feasible range is not verified")
            if route is None or route.capability_status != VerificationStatus.VERIFIED:
                errors.append(f"{proposal.variable}: executable route is not verified")
                continue
            if proposal.route != route.route:
                errors.append(f"{proposal.variable}: route differs from proposal")
            if prior.user_intent is not None:
                from .schema import CandidateVariable
                from .variables import FeasibleRangeResolver
                try:
                    resolved = FeasibleRangeResolver(self.mappings).resolve(
                        prior.user_intent, CandidateVariable(variable=proposal.variable, unit=proposal.unit,
                            user_rationale="Recheck frozen deterministic range", route_candidate=route.route),
                        route, profile, registry,
                    )
                    if resolved != feasible:
                        errors.append(f"{proposal.variable}: frozen feasible range differs from deterministic resolver")
                except (ValueError, KeyError) as exc:
                    errors.append(f"{proposal.variable}: cannot revalidate feasible range: {exc}")
            if route.route == VariableRoute.GEOMETRY:
                errors.append(f"{proposal.variable}: GEOMETRY_REQUIRED cannot execute in V1")
                continue
            if not route.parameter_ids or any(key not in catalog for key in route.parameter_ids):
                errors.append(f"{proposal.variable}: parameter is absent or not exposed")
                continue
            if route.route == VariableRoute.DIRECT:
                if len(route.parameter_ids) != 1 or catalog[route.parameter_ids[0]].unit != proposal.unit:
                    errors.append(f"{proposal.variable}: DIRECT parameter unit/binding invalid")
            elif route.route == VariableRoute.MAPPED:
                mapping = self.mappings.get(route.mapping_id or "")
                if mapping is None:
                    errors.append(f"{proposal.variable}: mapping is not registered")
                elif (proposal.variable not in mapping.input_variables or proposal.unit != mapping.input_unit
                      or {catalog[key].rule_id for key in route.parameter_ids} != set(mapping.output_rule_ids)):
                    errors.append(f"{proposal.variable}: mapping is incompatible")
            if proposal.evidence_status == EvidenceStatus.INSUFFICIENT:
                warnings.append(f"{proposal.variable}: physical prior insufficient; full feasible range retained")
            if proposal.evidence_status == EvidenceStatus.SUPPORTED and not proposal.evidence:
                errors.append(f"{proposal.variable}: SUPPORTED proposal has no evidence")
            for ref in proposal.evidence:
                if ref.verification != VerificationStatus.VERIFIED:
                    errors.append(f"{proposal.variable}: evidence is not verified")
                elif (ref.source_type, ref.source_id) not in known_evidence and not (
                    ref.source_type in {"model_readback", "model_profile"}
                    and ref.source_id in known_profile_fields
                ):
                    errors.append(
                        f"{proposal.variable}: evidence source is not traceable: "
                        f"{ref.source_type}:{ref.source_id}"
                    )
            if proposal.evidence_status == EvidenceStatus.SUPPORTED and not any(
                ref.source_type in {"model_readback", "model_profile"} for ref in proposal.evidence
            ):
                errors.append(f"{proposal.variable}: SUPPORTED evidence lacks physical readback")
            if not any(item.route == route.route and item.executable and
                       set(route.parameter_ids).issubset(set(item.parameter_ids))
                       for item in registry.capabilities):
                errors.append(f"{proposal.variable}: Capability Registry does not support route")
        return PriorValidation(
            valid=not errors, errors=errors, warnings=warnings,
            profile_version=profile.profile_version, validator_version=VALIDATOR_VERSION,
        )

    def _validate_application(self, prior, profile):
        # Revalidate mutated nested Pydantic objects, not just their original construction.
        OptimizationPrior.model_validate(prior.model_dump(mode="json"))
        if prior.relation_registry_digest not in (None, self.relations.digest):
            raise ValueError("Relation registry changed; replan and reapprove required")
        if (prior.profile_content_digest is not None and
                prior.profile_content_digest != hashlib.sha256(profile.model_dump_json().encode()).hexdigest()):
            raise ValueError("ModelProfile contents changed without a new version")
        if prior.user_intent is not None:
            evaluations = [candidate for item in prior.feasible_ranges for candidate in self.relations.candidates(
                profile, PhysicsFeatureExtractor().extract(profile), item.variable, prior.user_intent, item.feasible_range)]
            if prior.relation_evaluations != evaluations:
                raise ValueError("Frozen relation definitions/applicability results changed")
        applications, points = validate_range_inference(
            prior.proposals, profile=profile, features=PhysicsFeatureExtractor().extract(profile),
            intent=prior.user_intent, registry=self.relations, point_budget=prior.initial_point_budget,
        )
        if prior.applications:
            if prior.applications != applications or prior.initial_points != points:
                raise ValueError("Prior application/search bounds/initial points differ from deterministic policy")
        elif points or any(p.recommended_range != p.feasible_range for p in prior.proposals):
            raise ValueError("Legacy prior must be replanned for advisory/restricted use")
        from .prior import _EXECUTABLE_TEXT
        if any(_EXECUTABLE_TEXT.search(text) for p in prior.proposals for text in (
            p.reasoning_summary, *p.estimate_basis, *p.assumptions, *p.uncertainty, *p.failure_conditions,
            *p.missing_information, *(r.fact for r in p.evidence))):
            raise ValueError("Prior contains executable instructions")


@dataclass(frozen=True)
class FrozenPrior:
    """Frozen canonical JSON, not mutable model references."""

    prior_version: str
    case_fingerprint: str
    profile_version: str
    capability_registry_version: str
    mapping_registry_version: str
    approval_id: str
    approved_by: str
    approval_status: str
    created_at: str
    payload_json: str
    payload_sha256: str

    def payload(self) -> dict:
        if hashlib.sha256(self.payload_json.encode("utf-8")).hexdigest() != self.payload_sha256:
            raise ValueError("Frozen prior payload digest mismatch")
        return json.loads(self.payload_json)


class PriorFreezeStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def freeze(
        self, prior: OptimizationPrior, preset: SolverPreset,
        profile: ModelProfile, registry: CapabilityRegistrySnapshot,
        routes: list[VariableRouteBinding],
        *, approved_by: str, approval_id: str, current_case_fingerprint: str,
        validator: PriorValidator | None = None, runner_supports_early_stop: bool = False,
        execution_inputs: FrozenExperimentInputs | None = None,
        provenance: dict | None = None,
    ) -> FrozenPrior:
        if execution_inputs is not None and preset.solver_preset_scope == SolverPresetScope.VALIDATION_ONLY:
            raise PermissionError("VALIDATION_ONLY solver config cannot be execution-approved")
        if not approved_by.strip() or not approval_id.strip():
            raise PermissionError("Explicit approval identity is required")
        if current_case_fingerprint != profile.case_fingerprint:
            raise PermissionError("Case fingerprint changed before approval")
        validation = (validator or PriorValidator()).validate(
            prior, preset, profile, registry, routes,
            current_case_fingerprint=current_case_fingerprint,
            runner_supports_early_stop=runner_supports_early_stop,
        )
        if not validation.valid or validation.profile_version != profile.profile_version:
            raise PermissionError("PriorValidator must pass for the current ModelProfile")
        if prior.profile_version != profile.profile_version or preset.profile_version != profile.profile_version:
            raise PermissionError("Prior or preset is stale")
        if registry.profile_version != profile.profile_version:
            raise PermissionError("Capability Registry is stale")
        payload = {
            "approval_scope": "FULL_EXPERIMENT" if execution_inputs is not None else "PRIOR_ONLY",
            "prior": prior.model_dump(mode="json"),
            "solver_preset": preset.model_dump(mode="json"),
            "validation": validation.model_dump(mode="json"),
            "routes": [item.model_dump(mode="json") for item in routes],
            "capability_registry": registry.model_dump(mode="json"),
        }
        if provenance is not None:
            if provenance.get("profile_version") != profile.profile_version or (
                provenance.get("profile_content_digest") != prior.profile_content_digest
            ) or provenance.get("relation_registry_digest") != prior.relation_registry_digest:
                raise PermissionError("Frozen provenance differs from validated Prior/Profile")
            proposal_json = json.dumps([item.model_dump(mode="json") for item in prior.proposals],
                                       sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            if provenance.get("prior_proposal_digest") != hashlib.sha256(proposal_json.encode("utf-8")).hexdigest():
                raise PermissionError("Frozen provenance proposal digest mismatch")
            payload["provenance"] = json.loads(json.dumps(provenance, sort_keys=True, ensure_ascii=False,
                                                          allow_nan=False))
        if execution_inputs is not None:
            execution_inputs = FrozenExperimentInputs.model_validate(execution_inputs)
            if execution_inputs.case_fingerprint != current_case_fingerprint:
                raise PermissionError("Full experiment inputs refer to a different Case")
            payload["execution_inputs"] = execution_inputs.model_dump(mode="json")
        canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        frozen = FrozenPrior(
            prior_version="frozen-" + uuid4().hex,
            case_fingerprint=profile.case_fingerprint,
            profile_version=profile.profile_version,
            capability_registry_version=registry.registry_version,
            mapping_registry_version=MAPPING_REGISTRY_VERSION,
            approval_id=approval_id, approved_by=approved_by, approval_status="APPROVED",
            created_at=datetime.now(timezone.utc).isoformat(),
            payload_json=canonical,
            payload_sha256=hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
        )
        target = self.root / (frozen.prior_version + ".json")
        if target.exists():
            raise FileExistsError("Frozen prior version already exists")
        atomic_json(target, frozen.__dict__)
        return frozen

    def load(self, prior_version: str) -> FrozenPrior:
        if (not prior_version.startswith("frozen-") or len(prior_version[7:]) != 32
                or any(char not in "0123456789abcdef" for char in prior_version[7:])):
            raise ValueError("Invalid frozen prior version")
        record = json.loads((self.root / (prior_version + ".json")).read_text(encoding="utf-8"))
        frozen = FrozenPrior(**record)
        frozen.payload()
        return frozen
