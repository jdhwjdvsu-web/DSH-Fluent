# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Frozen numerical-sensitivity protocol and offline analysis; no solver/optimizer.

This experiment utility does not change planning, execution, Mapping or Gate.
Repeatability is an empirical same-policy scale, not a discretization error bound.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from statistics import mean, stdev

from .execution_approval import digest


def numerical_resolution_policy(solver_policy, gate_reference, case_data_reference):
    req = solver_policy['solver_requirements']
    floor = req['verification_absolute_tolerance']
    if not math.isfinite(floor) or floor <= 0:
        raise ValueError('Approved absolute repeatability tolerance is required')
    fields = dict(
        policy_version='100w-sensitivity-1', objective_metric='solid_heater max temperature', unit='K',
        solver_policy_reference={'digest': digest(solver_policy), 'policy': solver_policy},
        gate_policy_reference=gate_reference, case_data_reference=case_data_reference,
        repeatability_method='Independent protected Case/Data reload, fixed policy, same parameter; sample standard deviation',
        replicate_count=3, angle_probe_points=[-30.0, -15.0, 0.0, 15.0, 30.0],
        minimum_meaningful_improvement_K=None, engineering_meaningful_threshold_K=None,
        engineering_threshold_basis='No engineering threshold supplied; numerical floor is not engineering benefit',
        numerical_resolution_threshold={
            'floor_K': floor, 'repeatability_bound_formula': 'max(floor_K, baseline_range_K, 3 * baseline_sample_sd_K)',
            'comparison_bound_formula': '2 * absolute_repeatability_bound_K',
            'scope': 'Empirical same-solver-policy repeatability only; not mesh or truncation-error certification'},
        comparison_policy={
            'reference': 'mean of three Gate-PASS 0-degree independent replicates',
            'resolved': 'abs(delta) > comparison_bound AND abs(delta) > stationarity_screen_K',
            'stationarity_screen': 'max(observed Tmax thermal-window spans for baseline and probe); diagnostic ambiguity screen, not error bound',
            'not_resolved': 'abs(delta) < comparison_bound', 'ambiguous': 'equality or repeatability-resolved but not above stationarity screen',
            'strong_signal': 'complete Gate-PASS coverage, at least one resolved response, span > 10 * comparison_bound and span > 2 * maximum observed Tmax window span',
            'selection': 'No adaptive probe selection; report lowest observed probe only'},
        stopping_policy={'baseline_repeatability_abnormal_range_K': floor,
            'baseline_gate_failure': 'stop immediately', 'systemic_gate_failure_count': 2,
            'orphaned_or_continuity_or_identity_break': 'stop immediately; no automatic retry'},
        resource_policy={'scheduled_solves': 7, 'max_attempts_per_point': 1,
            'optional_additional_probes': False, 'optional_selected_probe_repeats': False},
        optuna_executed=False, llm_called=False)
    return {**fields, 'policy_digest': digest(fields)}


def probe_plan(policy):
    verify_policy(policy)
    points = [dict(trial_id=f'trial-{i:04d}', angle_deg=0.0, role='baseline_replicate', replicate=i+1)
              for i in range(policy['replicate_count'])]
    for angle in policy['angle_probe_points']:
        if angle != 0:
            points.append(dict(trial_id=f'trial-{len(points):04d}', angle_deg=angle, role='angle_probe', replicate=1))
    fields = dict(policy_digest=policy['policy_digest'], angle_probe_points=policy['angle_probe_points'],
                  points=points, ordering='all baseline replicates first, then ascending nonzero probes',
                  baseline_probe_value='mean of baseline replicates', selection_is_adaptive=False)
    return {**fields, 'plan_digest': digest(fields)}


def verify_policy(policy):
    if policy['policy_digest'] != digest({k:v for k,v in policy.items() if k != 'policy_digest'}):
        raise ValueError('NumericalResolutionPolicy digest mismatch')


def freeze_protocol(directory, policy):
    root = Path(directory)
    root.mkdir(parents=True, exist_ok=True)
    plan = probe_plan(policy)
    for name, value in [('numerical_resolution_policy.json', policy), ('probe_plan.json', plan)]:
        with (root/name).open('x', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, indent=2, allow_nan=False)
    return plan


def verify_protocol(directory, expected_digest):
    root = Path(directory)
    policy = json.loads((root/'numerical_resolution_policy.json').read_text(encoding='utf-8'))
    verify_policy(policy)
    if policy['policy_digest'] != expected_digest:
        raise ValueError('Frozen numerical policy changed')
    plan = json.loads((root/'probe_plan.json').read_text(encoding='utf-8'))
    if plan != probe_plan(policy):
        raise ValueError('Frozen probe plan changed')
    return policy, plan


def usable(record):
    return (record.get('gate_status') == 'PASS' and record.get('integrity_pass') is True
            and isinstance(record.get('Tmax_K'), (float, int)) and math.isfinite(record['Tmax_K']))


def repeatability_analysis(policy, records):
    selected = [r for r in records if r['role'] == 'baseline_replicate' and usable(r)]
    values = [r['Tmax_K'] for r in selected]
    spread = max(values)-min(values) if values else None
    sd = stdev(values) if len(values) >= 2 else None
    floor = policy['numerical_resolution_threshold']['floor_K']
    bound = max(floor, spread, 3*sd) if sd is not None else None
    abnormal = spread is not None and spread > policy['stopping_policy']['baseline_repeatability_abnormal_range_K']
    return dict(count=len(values), mean_Tmax_K=mean(values) if values else None,
        standard_deviation_K=sd, max_min_range_K=spread, absolute_repeatability_bound_K=bound,
        numerical_comparison_bound_K=2*bound if bound is not None else None,
        baseline_repeatability_verified=len(values) == policy['replicate_count'] and not abnormal,
        abnormal=abnormal, engineering_meaningful_threshold_K=policy['engineering_meaningful_threshold_K'],
        basis='Observed repeatability plus predeclared absolute floor; no claim of total solution uncertainty')


def angle_response_analysis(policy, records):
    repeat = repeatability_analysis(policy, records)
    if not repeat['baseline_repeatability_verified']:
        return dict(status='NOT_EVALUATED', angles=[], reason='Baseline repeatability not verified')
    baseline = [r for r in records if r['role'] == 'baseline_replicate' and usable(r)]
    baseline_span = max(r['thermal_window_Tmax_span_K'] for r in baseline)
    comparison = repeat['numerical_comparison_bound_K']
    rows = []
    for angle in policy['angle_probe_points']:
        candidates = [r for r in records if r['angle_deg'] == angle and usable(r)]
        if not candidates:
            rows.append(dict(angle_deg=angle, Tmax_K=None, delta_T_vs_0deg_K=None,
                gate_status='FAILED_OR_NOT_RUN', response_status='AMBIGUOUS', included=False))
            continue
        value = mean(r['Tmax_K'] for r in candidates)
        delta = value-repeat['mean_Tmax_K']
        screen = max(baseline_span, max(r['thermal_window_Tmax_span_K'] for r in candidates))
        response = ('NOT_RESOLVED' if abs(delta) < comparison else
                    'RESOLVED_RESPONSE' if abs(delta) > comparison and abs(delta) > screen else 'AMBIGUOUS')
        rows.append(dict(angle_deg=angle, Tmax_K=value, delta_T_vs_0deg_K=delta, gate_status='PASS',
            response_status=response, included=True, repeatability_comparison_bound_K=comparison,
            stationarity_screen_K=screen,
            repeatability_only_resolved=abs(delta)>comparison, engineering_meaningful_improvement='NOT_EVALUATED'))
    valid = [r for r in rows if r['included']]
    span = max(r['Tmax_K'] for r in valid)-min(r['Tmax_K'] for r in valid)
    complete = len(valid) == len(rows)
    resolved = any(r['response_status'] == 'RESOLVED_RESPONSE' for r in valid)
    largest_screen = max(r['stationarity_screen_K'] for r in valid)
    if complete and resolved and span > 10*comparison and span > 2*largest_screen:
        signal = 'STRONG_ENOUGH'
    elif complete and span < comparison:
        signal = 'NOT_RESOLVED'
    else:
        signal = 'MARGINAL'
    lowest = min(valid, key=lambda r: r['Tmax_K'])
    return dict(status=signal, angles=rows, complete_coverage=complete, angle_response_resolved=resolved,
        numerical_comparison_bound_K=comparison, temperature_response_span_K=span,
        max_abs_delta_vs_0deg_K=max(abs(r['delta_T_vs_0deg_K']) for r in valid),
        evaluated_angle_span_deg=[min(r['angle_deg'] for r in valid),max(r['angle_deg'] for r in valid)],
        lowest_observed_probe_angle_deg=lowest['angle_deg'], lowest_observed_probe_Tmax_K=lowest['Tmax_K'],
        engineering_significance='UNDECIDED: no engineering threshold supplied',
        full_solution_accuracy='NOT_CERTIFIED: no mesh-refinement or solver-budget study in this phase')


def assert_same_execution_policy(expected, actual):
    if expected != actual:
        raise ValueError('Solver policy differs across probes')
