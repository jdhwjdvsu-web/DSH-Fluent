"""Read-only export and convergence evidence for a sealed material campaign."""

from csv import DictWriter
from hashlib import sha256
from html import escape
from io import StringIO
from math import log10
from pathlib import Path
from statistics import fmean

from dsh_fluent.codegen import RESULT_MARKER, extract_result_payload, normalize_computed_reports, parse_last_residuals
from dsh_fluent.solver_diagnostics import diagnose_stdout

from .material_postprocessing import _frozen_run, _source, receipt
from .resources import safe_path, sha

CAPABILITY = "material_study_convergence_evidence"
TEMPERATURES = ("heater_max_temperature", "heater_avg_temperature", "housing-base-temperature")
COLORS = ("#1466a5", "#bd4d25", "#247d5c", "#773287", "#8e6b21", "#636773", "#933d55")


def _window_stats(series):
    return {"count": len(series), "first": series[0], "last": series[-1],
            "mean": fmean(series), "range": max(series) - min(series),
            "minimum": min(series), "maximum": max(series)}


def traces(log, guard):
    """Use recorded residuals and native sampled windows, preserving gaps."""
    residual = diagnose_stdout(log)
    if residual["truncated"]:
        raise ValueError("MATERIAL_CONVERGENCE_LOG_TRUNCATED")
    raw = []
    chunk = []
    last_observed = None
    names = set(TEMPERATURES) | {guard[key] for key in ("heat_net_report", "mass_in_report", "mass_out_report")}
    for line in log.splitlines():
        chunk.append(line)
        if not line.startswith(RESULT_MARKER):
            continue
        segment = "\n".join(chunk)
        chunk.clear()
        measurements = extract_result_payload(segment)["thermal_history_raw"]
        tail = parse_last_residuals(segment)
        if tail is None or len(measurements) != guard["window"]:
            raise ValueError("MATERIAL_CONVERGENCE_WINDOW_MISSING")
        last = tail["iteration"]
        first = last - len(measurements) + 1
        if last_observed is not None and first <= last_observed:
            raise ValueError("MATERIAL_CONVERGENCE_WINDOW_OVERLAP")
        last_observed = last
        raw.append([(i, {key: value["value"] for key, value in normalize_computed_reports(item, names).items()})
                    for i, item in enumerate(measurements, first)])
    if not raw or not residual["residual_rows"]:
        raise ValueError("MATERIAL_CONVERGENCE_HISTORY_MISSING")
    return residual, raw


def _series(controller, task, session):
    run, plan, binding = _frozen_run(controller, task, session)
    native = plan["payload"]["native_spec"]
    guard = native["solver"]["thermal_guard"]
    saved = (receipt(controller, task, run) or {}).get("groups", {})
    for job in run["jobs"]:
        group = job["trial_id"]
        if group not in ("A", "B", "C", "D", "E") or job["worker_state"] != "SUCCEEDED":
            continue
        result = job["result"]
        snapshot = _source(job, binding)
        folder = Path(job["result_evidence"]).parent
        logs = list((folder / "solver_stdout").glob("*.log"))
        if len(logs) != 1:
            raise ValueError("MATERIAL_CONVERGENCE_LOG_AMBIGUOUS")
        log_path = safe_path(folder, logs[0], exists=True)
        content = log_path.read_bytes()
        residual, windows = traces(content.decode("utf-8"), guard)
        last = result["last_iteration_number"]
        baseline = last - result["iterations_actual"]
        expected = list(range(baseline + 1,last + 1))
        trace = [item for item in residual["residual_rows"] if baseline < item["iteration"] <= last]
        if sorted(set(item["iteration"] for item in trace)) != expected:
            raise ValueError("MATERIAL_CONVERGENCE_RESIDUAL_COUNT_MISMATCH")
        checks = result["iteration_checks"]
        if len(checks) != len(windows):
            raise ValueError("MATERIAL_CONVERGENCE_SEGMENT_COUNT_MISMATCH")
        segments = []
        for checked, window in zip(checks, windows):
            _, values = zip(*window)
            a, b = guard["mass_in_report"], guard["mass_out_report"]
            start, end = window[0][0], window[-1][0]
            residual_window = [item["values"] for item in trace if start <= item["iteration"] <= end]
            segments.append({"added_iterations": checked["iterations_actual"],
                 "sample_interval": [window[0][0], window[-1][0]],
                 "temperatures_K": {key: _window_stats([row[key] for row in values]) for key in TEMPERATURES},
                 "mass_error_max": max(abs(row[a]+row[b])/max(abs(row[a]),abs(row[b]),1e-15) for row in values),
                 "heat_error_max": max(abs(row[guard["heat_net_report"]])/guard["heat_source_W"] for row in values),
                 "residual_ranges": {key: _window_stats([row[key] for row in residual_window if key in row])
                                     for key in residual_window[-1]},
                 "residual_window_pass": checked["thermal_guard"]["residual_window_pass"],
                 "classification": checked["classification"], "stop_reason": checked["stop_reason"]})
        info = {"job_id": job["job_id"], "Gate": job["gate"]["status"], "residual_rows": len(trace),
                "observed_temperature_rows": sum(map(len,windows)), "covered_residual_iterations": len(expected),
                "solver_log_path": str(log_path), "solver_log_sha256": sha256(content).hexdigest(),
                "iteration_script_sha256": {path.name: sha(safe_path(folder,path,exists=True))
                                             for path in sorted((folder / "generated_code").glob("*.py"))},
                "saved_fields": snapshot,
                "saved_field_readback": {key:saved[group][key] for key in ("temperature_reference_K","gradient","slice_z_m")}
                                        if group in saved else None,
                "residual_last": trace[-1]["values"],
                "residual_normalization": residual["residual_normalization"], "warnings": residual["warnings"],
                "segments": segments}
        yield group, info, trace, windows


def evidence(controller, task, session):
    run, plan, _ = _frozen_run(controller, task, session)
    solver = plan["payload"]["native_spec"]["solver"]
    return {"plan_id": run["plan"], "campaign_status": run["status"], "approved_seconds": plan["seconds"],
            "original_deadline_epoch": run.get("deadline_utc"), "campaign_finished_epoch": run.get("finished_utc"),
            "maximum_added_iterations_per_group": solver["iteration_extension_policy"]["maximum_iterations"],
            "unused_verification_slots": plan["verification_limit"],
            "verification": controller.execution.verification(task,run["plan"]),
            "solver": solver, "groups": {group: info for group,info,_,_ in _series(controller,task,session)},
            "evidence_scope": "Persisted residuals and observed temperature windows only. No samples fill the gaps."}


def _plot(title, ylabel, lines, *, logarithm=False):
    all_x = [x for _,parts in lines for part in parts for x,_ in part]
    all_y = [log10(y) if logarithm else y for _,parts in lines for part in parts for _,y in part
             if not logarithm or y > 0]
    xmin, xmax, ymin, ymax = min(all_x), max(all_x), min(all_y), max(all_y)
    dx,dy = max(xmax-xmin,1),max(ymax-ymin,1e-12)
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 920 465">',
           '<rect width="920" height="465" fill="white"/>',
           f'<text x="32" y="30" font-family="sans-serif" font-size="20">{title}</text>',
           f'<text x="83" y="56" font-family="sans-serif" font-size="14">{ylabel}</text>']
    for i in range(6):
        y=376-i*61
        val=ymin+dy*i/5
        label=f"10^{val:.1f}" if logarithm else f"{val:.3f}"
        out.extend([f'<path d="M83 {y}H810" stroke="#cad5df"/>',
                    f'<text x="11" y="{y+4}" font-family="sans-serif" font-size="12">{label}</text>'])
        x=83+i*145.4
        out.append(f'<text x="{x-12:.1f}" y="396" font-family="sans-serif" font-size="12">{xmin+dx*i/5:.0f}</text>')
    out.append('<text x="398" y="419" font-family="sans-serif" font-size="13">Fluent iteration</text>')
    for i,(label,parts) in enumerate(lines):
        color=COLORS[i % len(COLORS)]
        for part in parts:
            coords=" ".join(f"{83+(x-xmin)*727/dx:.2f},{376-((log10(y) if logarithm else y)-ymin)*305/dy:.2f}"
                            for x,y in part if not logarithm or y>0)
            out.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="1.15"/>')
        out.append(f'<text x="{28+126*i}" y="448" font-family="sans-serif" font-size="13" fill="{color}">{escape(label)}</text>')
    return "\n".join([*out, "</svg>"])


def figure(controller, task, session, group, kind):
    if group == "all" and kind == "maximum":
        run, _, _ = _frozen_run(controller, task, session)
        rows = run["result"]["summary"]["material_comparison"]["rows"]
        out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 345">',
               '<rect width="800" height="345" fill="white"/>',
               '<text x="25" y="32" font-family="sans-serif" font-size="20">Housing maximum temperature (K)</text>',
               '<text x="25" y="54" font-family="sans-serif" font-size="13">Temperature rise above inlet (298.15 K)</text>']
        for i,row in enumerate(rows):
            val=row["temperature_max_K"]
            y=75+i*44
            width=max(val-298.15,0)*3.4
            color="#246b8c" if row["gate_passed"] else "#b89753"
            label="PASS" if row["gate_passed"] else "diagnostic"
            out.extend([f'<text x="25" y="{y+15}" font-family="sans-serif">{row["group"]}</text>',
                        f'<rect x="60" y="{y}" width="{width:.2f}" height="22" fill="{color}"/>',
                        f'<text x="{74+width:.2f}" y="{y+16}" font-family="sans-serif" font-size="14">{val:.3f} K · {label}</text>'])
        return "\n".join([*out,"</svg>"])
    for key, _, residual, windows in _series(controller, task, session):
        if key != group:
            continue
        if kind == "residual":
            names = list(residual[-1]["values"])
            lines = [(name, [[(item["iteration"],item["values"][name]) for item in residual if name in item["values"]]])
                     for name in names]
            return _plot(f"{group} | Fluent residuals", "Stored residual (log scale)", lines, logarithm=True)
        if kind == "temperature":
            labels = ("Heater maximum", "Heater mean", "Housing base")
            lines = [(label, [[(idx, row[name]) for idx,row in part] for part in windows])
                     for label,name in zip(labels,TEMPERATURES)]
            return _plot(f"{group} | Measured temperature windows", "Temperature (K)", lines)
    raise ValueError("MATERIAL_CONVERGENCE_FIGURE_UNKNOWN")


def csv_export(controller, task, session):
    run, _, binding = _frozen_run(controller, task, session)
    rows = run["result"]["summary"]["material_comparison"]["rows"]
    jobs = {job["trial_id"]: job for job in run["jobs"]}
    result=[]
    for row in rows:
        job = jobs[row["group"]]
        guard = job["result"]["thermal_guard"]
        identity = job["result"]["material_job_binding"]
        scalar = {k:v for k,v in row.items() if not isinstance(v,(dict,list))}
        props = row["properties"]
        terminal = [item["reports"]["housing-base-temperature"]["value"]
                    for item in job["result"]["material_study"]["temperature_window"]]
        terminal_stats = _window_stats(terminal)
        result.append({**scalar, "density_kg_m3":props["density"],
            "specific_heat_J_kg_K":props["specific_heat"], "thermal_conductivity_W_m_K":props["thermal_conductivity"], "task_id": task, "session_id": session,
            "plan_id":run["plan"], "campaign_id":job["campaign_id"], "result_sha256":job["result_sha256"],
            "case_sha256":binding["contract"]["case_sha256"], "data_sha256":binding["contract"]["data_sha256"],
            "material_object":identity["material"]["object"],
            "mass_error_max":guard["mass_error_max"], "heat_error_max":guard["heat_error_max"],
            "base_window_samples":terminal_stats["count"], "base_window_mean_K":terminal_stats["mean"],
            "base_window_range_K":terminal_stats["range"],
            "heater_max_window_range_K":guard["temperature_spans_K"]["heater_max_temperature"],
            "heater_mean_window_range_K":guard["temperature_spans_K"]["heater_avg_temperature"],
            "residual_window_pass":guard["residual_window_pass"], "stop_reason":job["result"]["stop_reason"],
            "result_scope": "GATE_QUALIFIED" if row["gate_passed"] else "UNCONVERGED_DIAGNOSTIC",
            "independent_solve_status":run["result"]["summary"]["material_comparison"]["independent_verification"]["status"]})
    from .material_followup import results
    linked=results(controller,task,session)
    if linked:
        original_rows={row['group']:row for row in result}
        for version in linked['runs']:
            kind=version['followup']['kind']
            for job in version['jobs']:
                group=job['trial_id']
                source=original_rows[group]
                metrics=job.get('metrics') or {}
                guard=(job.get('segments') or [{}])[-1].get('thermal_guard',{})
                result.append({
                    **{k:source[k] for k in ('group','material','housing_mass_kg','density_kg_m3',
                        'specific_heat_J_kg_K','thermal_conductivity_W_m_K','material_object')},
                    'task_id':task,'session_id':session,'plan_id':version['plan'],'campaign_id':job['campaign_id'],
                    'job_id':job['job_id'],'result_sha256':job['result_sha256'],'material_sha256':job.get('material_sha256'),
                    'review_id':version['review_id'],'code_sha256':version['code_sha256'],
                    'case_sha256':job.get('input_case_sha256'),'data_sha256':job.get('input_data_sha256'),
                    'gate_status':(job.get('gate') or {}).get('status'),'gate_passed':job.get('gate_passed'),
                    'iterations':job.get('iterations'),'stop_reason':job.get('stop_reason'),
                    'temperature_base_K':metrics.get('T_base_K'),'temperature_max_K':metrics.get('T_housing_max_K'),
                    'temperature_mean_K':metrics.get('T_housing_mean_K'),'thermal_resistance_K_W':metrics.get('R_th_K_W'),
                    'base_window_mean_K':metrics.get('T_base_mean_201_K'),'base_window_range_K':metrics.get('T_base_span_201_K'),
                    'base_window_samples':201 if metrics else None,'mass_error_max':guard.get('mass_error_max'),
                    'heat_error_max':guard.get('heat_error_max'),'residual_window_pass':guard.get('residual_window_pass'),
                    'result_scope':kind,'worker_state':job['worker_state'],'worker_error':job['error'],
                    'independent_solve_status':linked['paired_repeat']['status'] if kind=='independent_reload' else None,
                })
    columns = list(dict.fromkeys(key for row in result for key in row))
    output=StringIO(newline="")
    writer=DictWriter(output, fieldnames=columns)
    writer.writeheader()
    writer.writerows(result)
    return output.getvalue()
