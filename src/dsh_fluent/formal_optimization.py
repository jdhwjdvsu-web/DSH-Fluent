# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Immutable formal demonstration admission and offline analysis.

Search, mapping, solving, final Gates and independent verification stay on the
existing optimizer/orchestrator path. No historical objective is imported.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .execution_approval import digest
from .iteration_extension import IterationExtensionPolicy


class FormalCampaignSystemError(RuntimeError):
    """Confirmed systemic failure stops allocation; uncertain work uses the existing orphan error."""


class FormalOptimizationContract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    contract_version: Literal[1] = 1
    case_data_identity: dict
    objective: dict
    objective_direction: Literal["minimize"] = "minimize"
    physical_feasible_range: tuple[float, float]
    validated_optimization_domain: tuple[float, float]
    domain_basis: str
    mapping: dict
    iteration_extension_policy: dict
    gate_policy: dict
    sampler: dict
    sampler_seed: int
    n_startup_trials: int = Field(ge=1)
    total_trial_budget: int = Field(ge=1, le=50)
    failure_policy: dict
    independent_best_verification_policy: dict
    resource_policy: dict
    prior_mode: Literal["NONE"] = "NONE"
    screening_results_used_as_optuna_training: Literal[False] = False
    historical_warm_start: Literal[False] = False
    contract_digest: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def approved_rules(self):
        raw=self.model_dump(mode="json")
        if self.contract_digest != digest({k:v for k,v in raw.items() if k!="contract_digest"}):
            raise ValueError("Formal optimization contract digest mismatch")
        low,high=self.validated_optimization_domain; p_low,p_high=self.physical_feasible_range
        if not all(math.isfinite(v) for v in [low,high,p_low,p_high]) or not p_low<=low<high<=p_high:
            raise ValueError("Validated domain must lie within physical feasible range")
        if self.total_trial_budget < self.n_startup_trials+8:
            raise ValueError("Formal TPE demonstration requires at least startup + 8 candidates")
        if self.sampler.get("class")!="optuna.samplers.TPESampler":
            raise ValueError("Unsupported audited sampler")
        kwargs=self.sampler.get("kwargs",{})
        if kwargs.get("seed")!=self.sampler_seed or kwargs.get("n_startup_trials")!=self.n_startup_trials:
            raise ValueError("Sampler configuration differs from contract")
        IterationExtensionPolicy.model_validate(self.iteration_extension_policy)
        if (self.failure_policy.get("design_point_gate_failure")!="FAIL_AND_CONTINUE"
                or self.failure_policy.get("automatic_retry") is not False
                or self.resource_policy.get("independent_verification_solves")!=1):
            raise ValueError("Unsafe failure/verification policy")
        return self

    def require_binding(self,spec):
        FormalOptimizationContract.model_validate(self.model_dump(mode="json"))
        if len(spec.parameters)!=1 or spec.parameters[0].name!="inlet_angle":
            raise ValueError("Formal demonstration requires inlet_angle only")
        parameter=spec.parameters[0]
        if (parameter.minimum,parameter.maximum)!=self.validated_optimization_domain:
            raise ValueError("Sampler bounds differ from frozen validated domain")
        if spec.objective.direction!=self.objective_direction or spec.objective.report!=self.objective["report"]:
            raise ValueError("Objective differs from formal contract")
        if spec.solver.iteration_extension_policy!=self.iteration_extension_policy:
            raise ValueError("Trial iteration policy differs from formal contract")
        optimization=spec.optimization
        if (optimization is None or optimization.sampler_seed!=self.sampler_seed
                or optimization.n_startup_trials!=self.n_startup_trials
                or optimization.target_trials!=self.total_trial_budget
                or optimization.max_attempts_per_trial!=1
                or optimization.maximum_failed_trials!=self.total_trial_budget
                or optimization.no_improvement_trials is not None or optimization.target_objective is not None):
            raise ValueError("Optimization budget/sampler differs from contract")
        execution=spec.execution_contract or {}
        if execution.get("pre_simulation") or execution.get("task",{}).get("termination",{}).get("max_trials")!=self.total_trial_budget:
            raise ValueError("Prior injection or total candidate budget mismatch")
        identity=self.case_data_identity
        if (spec.connection.baseline_sha256!=identity["case_sha256"]
                or spec.connection.connect_kwargs.get("case_file_name")!=identity["case_path"]
                or spec.solver.thermal_guard["data_file"]!=identity["data_path"]
                or spec.solver.thermal_guard["data_sha256"]!=identity["data_sha256"]):
            raise ValueError("Case/Data identity differs from contract")
        if (spec.solver.thermal_guard!=self.gate_policy['thermal_guard']
                or spec.solver.residual_thresholds!=self.gate_policy['residual_thresholds']
                or optimization.mass_balance_relative_tolerance!=self.gate_policy['mass_balance_relative_tolerance']
                or execution.get('mappings')!=self.mapping['resolved_mappings']):
            raise ValueError("Gate or mapping differs from frozen contract")


def seal_contract(fields):
    raw={**fields,"contract_version":1}
    raw["contract_digest"]=digest(raw)
    return FormalOptimizationContract.model_validate(raw)


def freeze_contract(directory,contract):
    root=Path(directory);root.mkdir(parents=True,exist_ok=True)
    with (root/"formal_optimization_contract.json").open("x",encoding="utf-8") as f:
        json.dump(contract.model_dump(mode="json"),f,indent=2,allow_nan=False)


def require_frozen_contract(directory,expected_digest):
    raw=json.loads((Path(directory)/"formal_optimization_contract.json").read_text(encoding="utf-8"))
    contract=FormalOptimizationContract.model_validate(raw)
    if contract.contract_digest!=expected_digest:raise ValueError("Frozen formal contract changed")
    return contract


def require_posterior_admission(campaign_completed,best_verification_finished):
    if not campaign_completed or not best_verification_finished:
        raise PermissionError("Screening objective comparison is allowed only after campaign and independent verification")


def optimization_analysis(trials,startup_trials,adaptive_trial_numbers):
    best=None;first=None;curve=[];startup=[];adaptive=[]
    for t in trials:
        if t["optuna_state"]=="COMPLETE" and t["gate"]=="PASS":
            value=t["Tmax_K"]
            if not math.isfinite(value):raise ValueError("Nonfinite COMPLETE objective")
            if best is None or value<best:best=value;first=t["trial_number"]
            (adaptive if t["trial_number"] in adaptive_trial_numbers else startup).append(value)
        curve.append(dict(trial_number=t["trial_number"],best_objective_K=best,gate=t["gate"],optuna_state=t["optuna_state"]))
    startup_best=min(startup,default=None);adaptive_best=min(adaptive,default=None)
    return dict(best_objective_vs_trial=curve,startup_random_best_K=startup_best,adaptive_best_K=adaptive_best,
        adaptive_improved_best=startup_best is not None and adaptive_best is not None and adaptive_best<startup_best,
        adaptive_trial_count=len(set(adaptive_trial_numbers)),n_startup_trials=startup_trials,best_first_trial_number=first,
        complete_trials=sum(t["optuna_state"]=="COMPLETE" for t in trials),failed_trials=sum(t["optuna_state"]=="FAIL" for t in trials),
        non_converged_trials=sum(t.get("stop_reason")=="NOT_CONVERGED_AT_MAX_ITERATIONS" for t in trials),
        total_solve_seconds=sum(t.get("solve_duration_seconds",0) for t in trials),
        extensions_distribution={str(k):sum(t["extensions_used"]==k for t in trials) for k in sorted({t["extensions_used"] for t in trials})})
