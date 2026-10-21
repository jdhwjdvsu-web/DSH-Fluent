# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Descriptive diagnostics of persisted native evidence; no solve or Gate authority.

Explicit windows, signed native metric components and raw residual display values
are retained. Missing history/seed evidence stays unknown. A numerical policy
qualification is an accepted value, never an optimization domain or recommendation.
"""
from __future__ import annotations

import hashlib
import json
import math
import statistics
from pathlib import Path

from .native_flux import boundary_flux_report, net_flux_report
from .native_numerical_qualification import digest
from .solver_diagnostics import diagnose_stdout

VERSION = "1.0"
MAX_BYTES = 16 * 1024 * 1024


def window_config(raw):
    expected = {"residual_window", "rolling_windows", "metric_samples", "phase"}
    if not isinstance(raw, dict) or set(raw) != expected:
        raise ValueError("Explicit residual/rolling/metric windows and phase required")
    limits = {"residual_window": (4, 10000), "rolling_windows": (1, 10), "metric_samples": (3, 1000)}
    for key, (lo, hi) in limits.items():
        if type(raw[key]) is not int or not lo <= raw[key] <= hi:
            raise ValueError(f"Diagnostic window out of range: {key}")
    if raw["phase"] not in {"cold", "reacting", "UNKNOWN"}:
        raise ValueError("Unsupported diagnostic phase")
    return dict(raw)


def descriptive(values, indices):
    if len(values) < 3 or len(values) != len(indices):
        raise ValueError("At least three paired samples required, not a terminal point")
    if any(type(v) not in (float, int) or not math.isfinite(v) for v in values):
        raise ValueError("Nonfinite or nonnumeric native history")
    mean = statistics.fmean(values)
    half = len(values) // 2
    drift = statistics.fmean(values[-half:]) - statistics.fmean(values[:half])
    scale = max(abs(mean), max(abs(v) for v in values), 1e-30)
    xmean = statistics.fmean(indices)
    xx = sum((x - xmean) ** 2 for x in indices)
    slope = sum((x - xmean) * (v - mean) for x, v in zip(indices, values)) / xx if xx else None
    changes = [b - a for a, b in zip(values, values[1:]) if b != a]
    turns = sum(a * b < 0 for a, b in zip(changes, changes[1:]))
    return {"count": len(values), "first_index": indices[0], "last_index": indices[-1],
            "minimum": min(values), "maximum": max(values), "mean": mean,
            "population_stddev": statistics.pstdev(values), "signed_half_window_drift": drift,
            "relative_half_window_drift": drift / scale, "span": max(values) - min(values),
            "relative_span": (max(values) - min(values)) / scale,
            "signed_linear_slope_per_index": slope, "direction_reversals": turns,
            "log10_first_to_last_reduction": math.log10(values[0] / values[-1])
            if values[0] > 0 and values[-1] > 0 else None,
            "assessment": "DESCRIPTIVE_ONLY_NO_STABILITY_OR_GATE_THRESHOLD"}


def residual_windows(parsed, config, thresholds):
    config = window_config(config)
    rows, duplicates, resets, conflicting = [], 0, 0, False
    for row in parsed.get("residual_rows", []):
        if rows and row["iteration"] < rows[-1]["iteration"]:
            rows = []  # never mix histories from different iteration epochs
            resets += 1
        if rows and row["iteration"] == rows[-1]["iteration"]:
            duplicates += 1
            conflicting |= row["values"] != rows[-1]["values"]
            rows[-1] = row
        else:
            rows.append(row)
    rows = [r for r in rows if r["phase"] == config["phase"]]
    window = config["residual_window"]
    needed = window * config["rolling_windows"]
    selected = rows[-needed:]
    complete = (len(selected) == needed and not parsed.get("truncated") and not conflicting
                and not parsed.get("warnings") and all(b["iteration"] == a["iteration"] + 1
                for a, b in zip(selected, selected[1:])))
    result = {"history_status": "COMPLETE_WINDOW" if complete else "UNKNOWN_INCOMPLETE_OR_CONFLICTING_HISTORY",
              "duplicate_indices_removed": duplicates, "iteration_resets": resets,
              "conflicting_duplicate": conflicting, "equations": {}, "window_config": config}
    if not complete:
        return result
    names = set().union(*(r["values"] for r in selected))
    for name in sorted(names):
        if any(name not in row["values"] for row in selected):
            result["equations"][name] = {"history_status": "UNKNOWN_MISSING_EQUATION_VALUES"}
            continue
        windows = []
        for start in range(0, needed, window):
            chunk = selected[start:start + window]
            values = [r["values"][name] for r in chunk]
            summary = descriptive(values, [r["iteration"] for r in chunk])
            threshold = thresholds.get(name)
            if threshold is not None:
                summary["unchanged_approved_threshold"] = threshold
                summary["samples_at_or_below_approved_threshold"] = sum(v <= threshold for v in values)
            windows.append(summary)
        result["equations"][name] = {"windows": windows, "raw_display_values":
            [{"iteration": r["iteration"], "value": r["values"][name]} for r in selected]}
    return result


def metric_windows(result, spec, config):
    """Use native stage samples only. Never parse report prose or synthesize flux."""
    config = window_config(config)
    reports = {r["name"]: r for r in spec["reports"]}
    objective = spec["objective"]["report"]
    optimization = spec.get("optimization") or {}
    mass = optimization.get("native_mass_balance_report")
    names = [objective, mass, optimization.get("mass_flow_in_report"), optimization.get("mass_flow_out_report")]
    if any(name not in reports for name in names):
        return {"history_status": "UNKNOWN_NATIVE_METRIC_OR_COMPLETE_MASS_DEFINITION_UNAVAILABLE"}
    samples, iteration = [], 0
    for stage in result.get("combustion_stage_history", []):
        kind = stage.get("stage")
        if kind in {"cold_completed", "reacting_sample"}:
            count = stage.get("iterations_requested")
            if type(count) is not int or count <= 0:
                return {"history_status": "UNKNOWN_NATIVE_SAMPLE_ITERATION_BOUNDARY"}
            iteration += count
            phase = "cold" if kind == "cold_completed" else "reacting"
            if phase != config["phase"]:
                continue
            raw = stage.get("reports")
            values = {}
            for name in names:
                definition = reports[name]
                if definition["kind"] != "flux":
                    return {"history_status": "UNKNOWN_UNSUPPORTED_NATIVE_METRIC_HISTORY"}
                value = (boundary_flux_report(raw, name) if definition.get("flux_component", "net") == "boundary"
                         else net_flux_report(raw, name))
                if value["unit"] != definition.get("unit"):
                    raise ValueError("Native sample unit differs from approved definition")
                values[name] = value
            scale = max(abs(values[names[2]]["value"]), abs(values[names[3]]["value"]),
                        optimization.get("mass_balance_epsilon", 1e-12))
            samples.append({"iteration": iteration, "objective": values[objective], "mass_net": values[mass],
                            "reference_scale_kg_s": scale,
                            "mass_relative_error": abs(values[mass]["value"]) / scale})
    selected = samples[-config["metric_samples"]:]
    if len(selected) != config["metric_samples"]:
        return {"history_status": "UNKNOWN_INSUFFICIENT_NATIVE_SAMPLES", "available_samples": len(samples)}
    if iteration != result.get("iterations_actual"):
        return {"history_status": "UNKNOWN_STAGE_COUNTS_DISAGREE_WITH_SOLVER_HISTORY"}
    indices = [r["iteration"] for r in selected]
    return {"history_status": "COMPLETE_WINDOW", "samples": selected,
            "objective_definition": reports[objective], "mass_definition": reports[mass],
            "objective_summary": descriptive([r["objective"]["value"] for r in selected], indices),
            "mass_net_summary": descriptive([r["mass_net"]["value"] for r in selected], indices),
            "mass_relative_error_summary": descriptive([r["mass_relative_error"] for r in selected], indices),
            "stationarity_acceptance": "NOT_ASSESSED_NO_APPROVED_STATIONARITY_THRESHOLD",
            "sampling_limit": "Native stage samples, not continuous field history or independent replicates"}


def verify_metric_binding(spec, profile):
    """Bind complete mass selection to the native catalog, not a label guess."""
    if not profile.get("signature"):
        return "UNKNOWN_NO_NATIVE_CATALOG_BINDING"
    from .metric_catalog import resolve_metrics
    catalog = {m.report_name: m for m in resolve_metrics(profile["signature"])}
    names = [spec["objective"]["report"], (spec.get("optimization") or {}).get("native_mass_balance_report")]
    definitions = {r["name"]: r for r in spec["reports"]}
    if not names[1]:
        return "UNKNOWN_NO_COMPLETE_NATIVE_MASS_SELECTION"
    for name in names:
        candidate, definition = catalog.get(name), definitions.get(name)
        if candidate is None or definition is None:
            raise ValueError("Native metric not bound to selected model catalog")
        if (sorted(definition.get("locations", [])) != sorted(candidate.locations)
                or definition.get("flux_component", "net") != candidate.flux_component
                or definition.get("unit") != candidate.unit):
            raise ValueError("Native metric component/unit/selection differs from model catalog")
    if catalog[names[1]].source != "complete_native_external_boundary_inventory":
        raise ValueError("Mass history requires complete native external-boundary inventory")
    return "NATIVE_CATALOG_COMPONENTS_AND_COMPLETE_EXTERNAL_BOUNDARIES_VERIFIED"


def stochastic_readback(candidate, policy_evidence):
    protected = candidate["protected_configuration"]
    dpm = protected["setup_except_one_numeric_leaf"].get("models", {}).get("discrete_phase", {})
    tracking = dpm.get("tracking", {})
    seeds = []

    def find_seed(node, path):
        if isinstance(node, dict):
            for key, value in node.items():
                if "seed" in key.lower() and not isinstance(value, (dict, list)):
                    seeds.append({"native_path": path + "." + key, "value": value})
                find_seed(value, path + "." + key)
        elif isinstance(node, list):
            for i, value in enumerate(node):
                find_seed(value, f"{path}[{i}]")

    find_seed(dpm, "setup.models.discrete_phase")
    injections = []
    for name, injection in dpm.get("injections", {}).items():
        initial = injection.get("initial_values", {})
        injections.append({"name": name, "particle_type": injection.get("particle_type"),
            "native_stream_configuration": initial.get("location"),
            "native_mass_flow_configuration": initial.get("mass_flow_rate"),
            "native_turbulent_dispersion": injection.get("physical_models", {}).get("turbulent_dispersion")})
    return {"source": "case_bound_protected_native_configuration_readback_not_tracking_count_inference",
            "general_settings": dpm.get("general_settings"), "tracking": tracking,
            "source_coupling": dpm.get("numerics", {}).get("source_term_settings"),
            "executed_numerical_policy_readback": policy_evidence,
            "seed_readbacks": seeds, "seed_behavior_status": "READBACK_ONLY_NOT_REPEATABILITY_PROOF" if seeds else "UNKNOWN_NOT_EXPOSED_IN_CAPTURED_SETTINGS",
            "injections": injections, "single_realization_repeatability": "NOT_PROVEN",
            "replicate_solves": 0, "physical_applicability": "UNKNOWN_REQUIRES_V3_PHYSICS_REVIEW",
            "instruction": "Do not change seeds/randomization/streams/flow/coupling; tracking counts are not mass rates."}


def _bounded_read(path, root):
    original = Path(path).absolute()
    # Reject symlinks/junction escapes before consuming scientific evidence.
    resolved = original.resolve(strict=True)
    if not resolved.is_relative_to(Path(root).resolve()) or original.is_symlink():
        raise ValueError("Diagnostic source must be a regular in-root evidence file")
    if not resolved.is_file() or resolved.stat().st_size > MAX_BYTES:
        raise ValueError("Diagnostic source exceeds bounded regular-file input")
    raw = resolved.read_bytes()
    return raw, {"path": str(resolved), "sha256": hashlib.sha256(raw).hexdigest(), "bytes": len(raw)}


def diagnose_job(job_directory, *, profile, config, allowed_root):
    """Server-side re-computation from one terminal native Job and admitted evidence.

    No MCP/Fluent calls, modifications or approval. Returns a derived artifact;
    caller saves it to a NEW task-local path and exposes only the compact summary.
    """
    config = window_config(config)
    base = Path(job_directory)
    sources = []

    def read(path, json_document=True):
        raw, evidence = _bounded_read(path, allowed_root)
        sources.append(evidence)
        return json.loads(raw) if json_document else raw.decode("utf-8")

    job, result = read(base / "job.json"), read(base / "result.json")
    if job.get("state") != "SUCCEEDED" or not job.get("finished_at"):
        raise ValueError("Only a definite successful Job execution can supply complete history")
    spec = job["job_spec"]["experiment_spec"]
    case_sha = spec["connection"]["baseline_sha256"]
    if case_sha != profile["case_sha256"]:
        raise ValueError("Diagnostic Job and selected Case identities differ")
    native_policy = (result.get("numerical_policy_evidence") or {}).get("policy")
    qualification = next((q for q in profile.get("numerical_qualifications", [])
                          if q.get("policy") == native_policy), None)
    candidate, pe, monitor, provenance = None, result.get("numerical_policy_evidence"), {}, {}
    if qualification:
        if pe.get("protected_state_unchanged") is not True:
            raise ValueError("Protected numerical readback missing")
        from .numerical_policy import admit_qualification
        admitted = admit_qualification(qualification["evidence_directory"], allowed_root=Path(allowed_root), profile=profile)
        if admitted != qualification:
            raise ValueError("Admitted native qualification changed")
        document = read(Path(qualification["evidence_directory"]) / "candidate_snapshot.json")
        if document["controlled_load_attestation"]["target_case_sha256"] != case_sha:
            raise ValueError("Native configuration is not bound to selected Case")
        candidate = document["candidate"]
        if digest(candidate["protected_configuration"]) != qualification["protected_configuration_sha256"]:
            raise ValueError("Protected native configuration digest mismatch")
        if pe.get("native_readback") != native_policy["value"] or spec["solver"].get("numerical_policy") != native_policy:
            raise ValueError("Executed policy does not match approved policy/readback")
        monitor = candidate["protected_configuration"]["residual_monitor"].get("options", {})
        provenance = {"protected_sha256": qualification["protected_configuration_sha256"],
            "scope": "case-bound native baseline snapshot; protected unchanged attested by completed Runner, not a live session readback"}
    # One Job is one native transaction; ambiguous/multiple stdout files are not concatenated.
    stdout_files = list((base / "solver_stdout").glob("*.log"))
    if len(stdout_files) != 1:
        raise ValueError("Exactly one persisted native transaction stdout required")
    stdout = read(stdout_files[0], False)
    cold = (spec["solver"].get("combustion_preset") or {}).get("cold_iterations")
    parsed = diagnose_stdout(stdout, cold_iterations=cold)
    residuals = residual_windows(parsed, config, spec["solver"].get("residual_thresholds") or {})
    metrics = metric_windows(result, spec, config)
    metrics['native_metric_binding'] = verify_metric_binding(spec, profile)
    output = {"version": VERSION, "derived_read_only": True, "changes_gate": False, "cfd_authorized": False,
              "source_job_id": job["job_id"], "source_case_sha256": case_sha, "sources": sources,
              "window_config": config, "residuals": residuals, "metrics": metrics,
              "native_residual_monitor_configuration": monitor or {"status": "UNKNOWN_NO_BOUND_NATIVE_CONFIGURATION"},
              "native_configuration_provenance": provenance or {"status": "UNKNOWN_NO_BOUND_NATIVE_CONFIGURATION"},
              "dpm": stochastic_readback(candidate, pe) if candidate else {"status": "UNKNOWN_NO_BOUND_NATIVE_CONFIGURATION", "single_realization_repeatability": "NOT_PROVEN"},
              "stabilization_review": {"prequalified_policy_catalog": [q["policy"] for q in profile.get("numerical_qualifications", [])],
                  "already_executed_policy": native_policy,
                  "new_untried_qualified_policies": [q["policy"] for q in profile.get("numerical_qualifications", []) if q["policy"] != native_policy],
                  "automatic_recommendation": "NONE_DIAGNOSTICS_DO_NOT_PROVE_EFFECT_OF_OTHER_POLICIES",
                  "requires": "V3 evidence-based proposal, native qualification and new human CFD approval; no domain inferred from accepted single value"},
              "trusted_optimization_result": False, "independent_repeatability": "NOT_PROVEN"}
    output["diagnostic_sha256"] = digest(output)
    return output


def planning_summary(diagnostic):
    """Bounded descriptive findings, no paths or raw histories in LLM context."""
    residuals = diagnostic["residuals"]
    metrics = diagnostic["metrics"]
    return {"diagnostic_version": VERSION, "diagnostic_sha256": diagnostic["diagnostic_sha256"],
            "source_job_id": diagnostic["source_job_id"], "source_case_sha256": diagnostic["source_case_sha256"],
            "window_config": diagnostic["window_config"], "residual_history_status": residuals["history_status"],
            "residual_windows": {name: row.get("windows", row) for name, row in residuals["equations"].items()},
            "native_residual_monitor_configuration": diagnostic["native_residual_monitor_configuration"],
            "metric_history_status": metrics["history_status"],
            "native_metric_binding": metrics.get("native_metric_binding"),
            "objective_summary": metrics.get("objective_summary"), "mass_net_summary": metrics.get("mass_net_summary"),
            "mass_relative_error_summary": metrics.get("mass_relative_error_summary"),
            "stationarity_acceptance": metrics.get("stationarity_acceptance", "UNKNOWN"),
            "dpm": diagnostic["dpm"], "stabilization_review": diagnostic["stabilization_review"],
            "read_only": True, "changes_gate": False, "cfd_authorized": False,
            "independent_repeatability": "NOT_PROVEN", "physical_validity": "NOT_PROVEN_BY_DIAGNOSTICS"}
