# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Independent offline evaluation contracts. Never generates or runs a Campaign."""
from __future__ import annotations

from enum import StrEnum
from statistics import mean
from typing import Literal

from pydantic import Field

from .schema import StrictContract


class ImprovementStatus(StrEnum):
    IMPROVEMENT_VERIFIED = "IMPROVEMENT_VERIFIED"
    IMPROVEMENT_NOT_RESOLVED = "IMPROVEMENT_NOT_RESOLVED"
    NO_MEANINGFUL_IMPROVEMENT = "NO_MEANINGFUL_IMPROVEMENT"
    NO_IMPROVEMENT = "NO_IMPROVEMENT"


class NumericalResolutionPolicy(StrictContract):
    objective_metric: str = Field(min_length=1)
    unit: str = Field(min_length=1)
    absolute_repeatability_tolerance: float = Field(ge=0)
    minimum_meaningful_improvement: float = Field(gt=0)
    solver_convergence_policy: dict = Field(min_length=1)
    verification_repeats: int = Field(ge=2)
    policy_basis: str = Field(min_length=1)


class ResolutionEvidence(StrictContract):
    objective_metric: str
    unit: str
    case_data_version: str
    baseline_parameters_digest: str
    candidate_parameters_digest: str
    solver_policy_digest: str
    baseline_repeats: list[float]
    candidate_repeats: list[float]
    # Conservative absolute uncertainty per estimate, from independent evidence.
    absolute_error_bound: float | None = Field(default=None, ge=0)
    error_basis: str | None = None
    gate_pass: bool


class ResolutionReport(StrictContract):
    status: ImprovementStatus
    improvement_verified: bool
    measured_improvement: float | None
    resolution_bound: float | None
    reasons: list[str]


def evaluate_improvement(policy, evidence, *, direction="minimize", expected_case_data_version,
                         expected_solver_policy_digest):
    """Conservative interval comparison, independent of the existing Gate PASS."""
    if direction not in {"minimize", "maximize"}:
        raise ValueError("Unknown objective direction")
    reasons = []
    if evidence is None:
        reasons.append("No independent numerical evidence")
    else:
        if (evidence.objective_metric != policy.objective_metric or evidence.unit != policy.unit
                or evidence.case_data_version != expected_case_data_version
                or evidence.solver_policy_digest != expected_solver_policy_digest):
            reasons.append("Metric, units, Case/Data or solver policy mismatch")
        if not evidence.gate_pass:
            reasons.append("Result usability Gate did not pass")
        if (len(evidence.baseline_repeats) < policy.verification_repeats
                or len(evidence.candidate_repeats) < policy.verification_repeats):
            reasons.append("Insufficient independent repeats")
        if evidence.absolute_error_bound is None or not evidence.error_basis:
            reasons.append("Missing numerical error/repeatability evidence; Gate PASS is insufficient")
        for values in (evidence.baseline_repeats, evidence.candidate_repeats):
            if values and max(values) - min(values) > policy.absolute_repeatability_tolerance:
                reasons.append("Observed spread exceeds repeatability policy")
    if reasons:
        return ResolutionReport(status="IMPROVEMENT_NOT_RESOLVED", improvement_verified=False,
                                measured_improvement=None, resolution_bound=None, reasons=reasons)
    improvement = mean(evidence.baseline_repeats) - mean(evidence.candidate_repeats)
    if direction == "maximize":
        improvement = -improvement
    bound = sum(max(evidence.absolute_error_bound, (max(values) - min(values)) / 2)
                for values in (evidence.baseline_repeats, evidence.candidate_repeats))
    lower, upper = improvement - bound, improvement + bound
    if upper <= 0:
        status = ImprovementStatus.NO_IMPROVEMENT
    elif lower <= 0:
        status = ImprovementStatus.IMPROVEMENT_NOT_RESOLVED
    elif lower >= policy.minimum_meaningful_improvement:
        status = ImprovementStatus.IMPROVEMENT_VERIFIED
    elif upper < policy.minimum_meaningful_improvement:
        status = ImprovementStatus.NO_MEANINGFUL_IMPROVEMENT
    else:
        status = ImprovementStatus.IMPROVEMENT_NOT_RESOLVED
    return ResolutionReport(status=status, improvement_verified=status == ImprovementStatus.IMPROVEMENT_VERIFIED,
        measured_improvement=improvement, resolution_bound=bound,
        reasons=["Independent error intervals compared to predeclared engineering threshold"])


class EffectivenessArm(StrictContract):
    arm: Literal["A_FULL_FEASIBLE", "B_DETERMINISTIC_PRIOR", "C_REASONER_PRIOR"]
    case_fingerprint: str
    data_fingerprint: str
    profile_version: str
    evidence_registry_digest: str
    trial_budget: int = Field(ge=1)
    wall_time_budget_seconds: float = Field(gt=0)
    sampling_seed: int
    initial_points: list[dict[str, float]]
    solver_policy: dict
    gate_policy: dict
    evaluation_metrics: list[str] = Field(min_length=1)
    data_isolation: str = Field(min_length=1)
    prior_cost_seconds: float = Field(ge=0)
    failed_trial_cost_seconds: float = Field(ge=0)
    verification_cost_seconds: float = Field(ge=0)


class ValidationTrackReport(StrictContract):
    schema_version: Literal[1] = 1
    numerical_resolution: ResolutionReport | None = None
    effectiveness_arms: list[EffectivenessArm] = Field(default_factory=list)
    # P0 defines the protocol only; it cannot certify effectiveness/generalization.
    effectiveness_status: Literal["NOT_EXECUTED", "NOT_DEMONSTRATED"] = "NOT_EXECUTED"
    generalization_status: Literal["NOT_EVALUATED"] = "NOT_EVALUATED"
    held_out_case_fingerprints: list[str] = Field(default_factory=list)
    family_split_definition: str | None = None
    prior_generation_blocked_by_missing_validation: Literal[False] = False
