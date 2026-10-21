# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Phase 2 deterministic screening. Does not alter Phase 1, Runner or Gate.

Repeatability and stationarity are separate diagnostics, neither a solution-error
bound nor an engineering-benefit threshold. Failed points never enter statistics.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path

from .execution_approval import digest
from .iteration_extension import IterationExtensionPolicy
from .scientific_validation import usable

ANGLES = (-15.0, 15.0, 30.0)
SYSTEM_FAILURES = frozenset({"CONTINUITY_BREAK", "FLUENT_CRASH", "IDENTITY_INVALID",
    "JOB_SERVICE_FAILURE", "LICENSE_FAILURE", "INTEGRITY_FAILURE", "RUNTIME_EXIT"})


def screening_policy(extension_policy, baseline_reference, edge_reference):
    policy = IterationExtensionPolicy.model_validate(extension_policy)
    if (policy.base_iterations, policy.extension_iterations, policy.maximum_iterations) != (1000, 250, 2500):
        raise ValueError("Screening requires the approved uniform 1000/250/2500 policy")
    fields = dict(version="100w-angle-screening-2", angles=list(ANGLES), baseline_angle=0.0,
        baseline_reference=copy.deepcopy(baseline_reference), edge_reference=copy.deepcopy(edge_reference),
        iteration_extension_policy=policy.model_dump(mode="json"),
        comparison=dict(resolved="absolute_delta > numerical_comparison_bound AND absolute_delta > stationarity_screen",
            stationarity_screen="max(baseline Tmax window span, probe Tmax window span)",
            stationarity_scope="Diagnostic ambiguity screen; not an error bound",
            strong_minimum_span_K=1.0, moderate_minimum_span_K=0.1,
            strong_minimum_resolved_nonzero_points=2,
            signal="<2 valid angles: INSUFFICIENT_VALID_POINTS; no resolved: NOT_RESOLVED; >=2 resolved and span>=1K: STRONG; span>=0.1K: MODERATE; otherwise WEAK",
            worth_optimizing="YES if at least one resolved response; NO if all three probes valid and none resolved; otherwise UNDECIDED",
            demonstration="YES if at least two valid nonzero angles and one resolved; NO if all three valid and none resolved; otherwise UNDECIDED",
            engineering_threshold_K=None, accuracy_certified=False),
        stopping=dict(system_failures=sorted(SYSTEM_FAILURES), point_gate_failure_stops=False,
            consecutive_identical_anomaly_limit=2,
            anomaly_scope="Includes consecutive thermal stability failures; a single bounded thermal failure continues",
            attempts_per_point=1, automatic_retry=False),
        resource=dict(new_solves=3, max_wall_time_seconds=10800, trial_timeout_seconds=3600),
        optuna_executed=False, llm_called=False, prior_called=False)
    return {**fields, "policy_digest": digest(fields)}


def verify_policy(policy):
    if policy.get("policy_digest") != digest({k:v for k,v in policy.items() if k != "policy_digest"}):
        raise ValueError("Frozen screening policy changed")
    IterationExtensionPolicy.model_validate(policy["iteration_extension_policy"])


def probe_plan(policy):
    verify_policy(policy)
    fields = dict(policy_digest=policy["policy_digest"], baseline_reused=True,
        baseline_angle_deg=0.0, points=[dict(name=f"phase2-{i:02d}-" + label, angle_deg=angle)
            for i,(angle,label) in enumerate(zip(policy["angles"], ["minus15", "plus15", "plus30"]))],
        selection_is_adaptive=False, minus30_retried=False)
    return {**fields, "plan_digest": digest(fields)}


def freeze_protocol(directory, policy):
    root=Path(directory); root.mkdir(parents=True, exist_ok=True)
    plan=probe_plan(policy)
    for name,value in [("screening_policy.json",policy),("probe_plan.json",plan)]:
        with (root/name).open("x",encoding="utf-8") as f:
            json.dump(value,f,indent=2,allow_nan=False)
    return plan


def verify_protocol(directory, expected_digest):
    root=Path(directory)
    policy=json.loads((root/"screening_policy.json").read_text(encoding="utf-8"))
    verify_policy(policy)
    if policy["policy_digest"] != expected_digest:
        raise ValueError("Screening policy differs from approved digest")
    plan=json.loads((root/"probe_plan.json").read_text(encoding="utf-8"))
    if plan != probe_plan(policy): raise ValueError("Frozen screening plan changed")
    return policy,plan


def reuse_baseline(records, repeatability):
    baseline=[copy.deepcopy(r) for r in records if r.get("role")=="baseline_replicate"]
    if (len(baseline)!=3 or not all(usable(r) and r["angle_deg"]==0 and r["baseline_reloaded"] is True
            and r["iterations_actual"]==1000 for r in baseline)
            or len({r["job_id"] for r in baseline})!=3
            or repeatability.get("baseline_repeatability_verified") is not True):
        raise ValueError("Three independent verified baseline results required")
    values=[r["Tmax_K"] for r in baseline]
    if sum(values)/3 != repeatability["mean_Tmax_K"]:
        raise ValueError("Baseline mean does not match verified reference")
    for field in ["absolute_repeatability_bound_K","numerical_comparison_bound_K"]:
        if not math.isfinite(repeatability[field]) or repeatability[field]<=0:
            raise ValueError("Invalid baseline comparison bound")
    return dict(angle_deg=0.0,Tmax_K=repeatability["mean_Tmax_K"],gate_status="PASS",integrity_pass=True,
        thermal_window_Tmax_span_K=max(r["thermal_window_Tmax_span_K"] for r in baseline),
        role="reused_baseline_mean",source_job_ids=[r["job_id"] for r in baseline],new_solver_execution=False)


class ScreeningProgress:
    """Frozen ordering and uniform policy; exceptions never trigger automatic retries."""
    def __init__(self, policy):
        verify_policy(policy); self.policy=copy.deepcopy(policy); self.records=[]; self.stopped=None
        self.previous_anomaly=None; self.anomaly_count=0

    def before_point(self, angle, extension_digest):
        if self.stopped: raise RuntimeError("Screening stopped: "+self.stopped)
        if len(self.records)>=len(self.policy["angles"]) or angle != self.policy["angles"][len(self.records)]:
            raise ValueError("Point differs from frozen order")
        if extension_digest != self.policy["iteration_extension_policy"]["digest"]:
            raise ValueError("Iteration policy differs across probes")

    def system_failure(self, reason):
        if reason not in SYSTEM_FAILURES: raise ValueError("Unknown systemic failure")
        self.stopped=reason

    def finish_point(self, record, *, anomaly=None):
        self.before_point(record["angle_deg"],record["policy_digest"])
        if record.get("integrity_pass") is not True:
            self.system_failure("INTEGRITY_FAILURE")
        output=copy.deepcopy(record)
        output["scientific_status"]="VALID_RESPONSE" if usable(record) else "EXCLUDED_BY_GATE"
        self.records.append(output)
        if anomaly is not None:
            self.anomaly_count=self.anomaly_count+1 if anomaly==self.previous_anomaly else 1
            self.previous_anomaly=anomaly
            if self.anomaly_count>=self.policy["stopping"]["consecutive_identical_anomaly_limit"]:
                self.stopped="CONSECUTIVE_IDENTICAL_ANOMALY:"+anomaly
        else:
            self.previous_anomaly=None; self.anomaly_count=0
        return output


def analyze(policy, baseline, repeatability, records):
    verify_policy(policy)
    if not usable(baseline): raise ValueError("Invalid reused baseline")
    if len(records)>len(policy["angles"]) or [r["angle_deg"] for r in records] != policy["angles"][:len(records)]:
        raise ValueError("Results differ from frozen plan")
    valid=[copy.deepcopy(baseline)]; excluded=[]
    comparison=repeatability["numerical_comparison_bound_K"]
    bound=repeatability["absolute_repeatability_bound_K"]
    for record in records:
        if not usable(record):
            excluded.append(copy.deepcopy(record)); continue
        if record.get("policy_digest")!=policy["iteration_extension_policy"]["digest"]:
            raise ValueError("Scientific point used a different execution policy")
        row=copy.deepcopy(record);delta=row["Tmax_K"]-baseline["Tmax_K"]
        screen=max(baseline["thermal_window_Tmax_span_K"],row["thermal_window_Tmax_span_K"])
        row.update(delta_T_vs_0_K=delta,absolute_delta_K=abs(delta),relative_to_repeatability_bound=abs(delta)/bound,
            repeatability_only_resolved=abs(delta)>comparison,stationarity_screen_K=screen,
            response_status="RESOLVED_RESPONSE" if abs(delta)>comparison and abs(delta)>screen else "NOT_RESOLVED")
        valid.append(row)
    span=max(r["Tmax_K"] for r in valid)-min(r["Tmax_K"] for r in valid)
    resolved=[r for r in valid[1:] if r["response_status"]=="RESOLVED_RESPONSE"]
    criteria=policy["comparison"]
    signal=("INSUFFICIENT_VALID_POINTS" if len(valid)<2 else "NOT_RESOLVED" if not resolved else
        "STRONG" if len(resolved)>=criteria["strong_minimum_resolved_nonzero_points"] and span>=criteria["strong_minimum_span_K"] else
        "MODERATE" if span>=criteria["moderate_minimum_span_K"] else "WEAK")
    complete=len(valid)==len(policy["angles"])+1
    worth="YES" if resolved else "NO" if complete else "UNDECIDED"
    demo="YES" if resolved and len(valid)>=3 else "NO" if complete and not resolved else "UNDECIDED"
    return dict(valid_scientific_points=valid,excluded_probe_results=excluded,valid_count=len(valid),excluded_count=len(excluded),
        valid_Tmax_span_K=span,largest_resolved_delta_K=max((r["absolute_delta_K"] for r in resolved),default=None),
        signal=signal,angle_worth_optimizing=worth,case_worth_formal_optimization=demo,
        at_least_two_angles_resolved=bool(resolved),engineering_significance="UNDECIDED: no engineering threshold supplied",
        full_solution_accuracy="NOT_CERTIFIED",complete_valid_coverage=complete)
