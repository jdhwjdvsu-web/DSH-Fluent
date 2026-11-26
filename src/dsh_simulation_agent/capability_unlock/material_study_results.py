"""Product projection of qualified material results from persistent Worker rows."""

from math import isfinite, ulp
from statistics import fmean

from dsh_fluent.material_study import NAMES


REPORTS = {
    "temperature_max_K": "housing-temperature-max",
    "temperature_mean_K": "housing-temperature-mean",
    "temperature_base_K": "housing-base-temperature",
    "temperature_surface_max_K": "housing-surface-temperature-max",
    "temperature_surface_mean_K": "housing-surface-temperature-mean",
    "temperature_min_K": "housing-temperature-min",
    "outlet_temperature_K": "outlet-temperature-mass-average",
    "interface_heat_W": "housing-fluid-interface-heat",
    "fluid_port_heat_W": "fluid-port-heat",
    "heater_fluid_heat_W": "heater-fluid-interface-heat",
    "heater_housing_heat_W": "housing-heater-contact-heat",
}


def _number(value):
    if type(value) in {float, int} and isfinite(value):
        return value
    return None


def _value(value):
    return _number(value.get("value") if isinstance(value, dict) else value)


def project(points, binding, verification=None):
    contract = binding["contract"]
    source = {row["name"]: row for row in points}
    result = []
    for group, name in zip("ABCDE", NAMES):
        current = source.get(group)
        props = contract["materials"][group]
        row = {
            "group": group, "material": name, "properties": props,
            "housing_mass_kg": props["density"] * contract["housing_volume_m3"],
            "gate_status": "NOT_RUN",
        }
        if current:
            gate = current["gate"]
            row.update(gate_status=gate["status"], gate_passed=gate["passed"], gate=gate,
                       iterations=current.get("iterations_actual"))
            measurements = current.get("material_study") or {}
            identity = current.get("material_job_binding") or {}
            gradient = measurements.get("gradient") or {}
            artifacts = measurements.get("artifacts") or {}
            row.update(job_id=identity.get("job_id"), campaign_id=identity.get("campaign_id"),
                       material_sha256=(identity.get("material") or {}).get("sha256"),
                       average_temperature_gradient_K_m=_number(gradient.get("volume_weighted_mean")),
                       maximum_temperature_gradient_K_m=_number(gradient.get("max")),
                       gradient_status=gradient.get("status", "NOT_AVAILABLE"),
                       gradient_reason=gradient.get("reason"),
                       artifact_status=artifacts.get("status", "EVIDENCE_INCOMPLETE"),
                       artifacts={name: {"bytes": value["bytes"], "sha256": value["sha256"]}
                                  for name, value in (artifacts.get("files") or {}).items()})
            reports = current.get("reports") or {}
            row.update({key: _value(reports.get(report)) for key, report in REPORTS.items()})
            t_base = row["temperature_base_K"]
            if t_base is not None:
                resistance = (t_base - contract["inlet_reference_K"]) / contract["heat_source_W"]
                row["thermal_resistance_K_W"] = resistance
                if gate["passed"] and resistance > 0:
                    row["conductance_per_mass_W_K_kg"] = 1 / (resistance * row["housing_mass_kg"])
            if row["temperature_min_K"] is not None and row["temperature_max_K"] is not None:
                row["housing_temperature_range_K"] = row["temperature_max_K"] - row["temperature_min_K"]
        result.append(row)
    reference = result[0]
    reference_resistance = reference.get("thermal_resistance_K_W")
    for row in result:
        row["mass_change_pct"] = 100 * (row["housing_mass_kg"] / reference["housing_mass_kg"] - 1)
        if (reference.get("gate_passed") and row.get("gate_passed")
                and reference_resistance and row.get("thermal_resistance_K_W") is not None):
            row["resistance_improvement_pct"] = (
                100 * (reference_resistance - row["thermal_resistance_K_W"]) / reference_resistance
            )
    have_all = all(row.get("gate_passed") is True for row in result)
    have_evidence = all(row.get("job_id") and all(row.get(k) is not None for k in REPORTS)
                        and row.get("gradient_status") == "NATIVE_READBACK"
                        and row.get("artifact_status") == "NATIVE_ARTIFACTS_COMPLETE"
                        for row in result)
    certified = bool(verification and verification.get("status") == "verified"
                     and verification.get("verified") is True)
    return {
        "research_status": "QUALIFIED" if have_all and have_evidence and certified else "EVIDENCE_INCOMPLETE",
        "housing_volume_m3": contract["housing_volume_m3"],
        "material_contract_sha256": contract["sha256"], "rows": result, "all_groups_gate_passed": have_all,
        "independent_verification": verification or {"status": "NOT_RUN", "verified": False},
        "baseline_comparison": "QUALIFIED_CURRENT_A" if reference.get("gate_passed") else "NO_QUALIFIED_CURRENT_A",
        "thermal_resistance_definition": "(housing-side base area-weighted static temperature - 298.15 K) / 100 W",
        "comparison_6063": _compare_ab(source, result, contract),
    }


def _compare_ab(source, rows, contract):
    # The Gate window measures fluctuation. Neither a small observed window nor a
    # single independent best result bounds discretization and paired A/B repeatability.
    a, b = rows[:2]
    if not (a.get("gate_passed") and b.get("gate_passed")
            and a.get("temperature_base_K") is not None and b.get("temperature_base_K") is not None):
        return {"status": "EVIDENCE_INSUFFICIENT", "reason": "UNQUALIFIED_A_OR_B"}
    delta = b["temperature_base_K"] - a["temperature_base_K"]
    result = {"delta_T_base_K": delta, "delta_R_th_K_W": delta / contract["heat_source_W"]}
    windows = []
    for row in (a, b):
        current = source[row["group"]]
        values = (current.get("material_study") or {}).get("temperature_window") or []
        end = current.get("last_iteration_number")
        tail = values[-201:]
        expected = list(range(end - 200, end + 1)) if type(end) is int else []
        if not expected or any(not isinstance(sample, dict) for sample in tail):
            return {**result, "status": "EVIDENCE_INSUFFICIENT", "reason": "PAIRED_END_WINDOWS_UNAVAILABLE"}
        actual = [sample.get("iteration") for sample in tail]
        values = [_value((sample.get("reports") or {}).get(REPORTS["temperature_base_K"])) for sample in tail]
        if actual != expected or any(value is None for value in values):
            return {**result, "status": "EVIDENCE_INSUFFICIENT", "reason": "PAIRED_END_WINDOWS_UNAVAILABLE"}
        span = max(values) - min(values)
        windows.append({"group": row["group"], "mean_K": fmean(values), "span_K": span,
                        "end_deviation_K": max(abs(value - row["temperature_base_K"]) for value in values),
                        "half_window_drift_K": fmean(values[-100:]) - fmean(values[:100])})
    resolution = sum(ulp(row["temperature_base_K"]) for row in (a, b))
    bound = sum(max(window["span_K"], window["end_deviation_K"]) for window in windows) + resolution
    difference = windows[1]["mean_K"] - windows[0]["mean_K"]
    overlaps = min(abs(delta), abs(difference)) <= bound
    return {**result, "window_count": 201, "window_screen_K": bound, "windows": windows,
            "window_mean_delta_K": difference, "window_screen_K_W": bound / contract["heat_source_W"],
            "status": "NOT_RESOLVED" if overlaps else "EVIDENCE_INSUFFICIENT",
            "reason": "WINDOW_OVERLAP" if overlaps else "PAIRED_REPEATABILITY_NOT_ESTABLISHED"}
