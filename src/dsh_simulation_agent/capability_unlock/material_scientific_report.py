"""Native Workbench report for one approved, recorded material campaign."""

import hashlib
import json
import os
from uuid import uuid4

from .material_postprocessing import _frozen_run, receipt
from .resources import safe_path, sha

CAPABILITY = "material_study_scientific_report"


def _fmt(value, places=5):
    return f"{value:.{places}f}" if type(value) in {int, float} else "—"


def _table(headers, rows):
    def cell(value):
        return str(value).replace("|", "&#124;").replace("\n", " ")
    return "\n".join(["| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
        *("| " + " | ".join(map(cell, row)) + " |" for row in rows)])


def _source_rows(controller, task, prior):
    with controller.app.state.store.db() as db:
        for event_id in prior["evidence_event_ids"]:
            event = db.execute("SELECT payload FROM events WHERE id=? AND task_id=? AND kind='tool.result'",
                               (event_id, task)).fetchone()
            if not event:
                continue
            value = json.loads(event[0])
            if (value.get("source") or {}).get("kind") != "MATERIAL_SOURCE":
                continue
            doc = value["data"]
            yield (event_id, doc["grade"], f"[{doc['publisher']}]({doc['source_url']})",
                   doc["acquired_utc"], f"`{doc['sha256']}`")


def report(controller, task, session, origin="http://127.0.0.1:18838"):
    run, plan, binding = _frozen_run(controller, task, session)
    stages = controller.app.state.reviews.current(task)["stages"]
    prior = stages["prior"]["draft"]["payload"]
    summary = (run.get("result") or {}).get("summary") or {}
    comparison = summary.get("material_comparison")
    if not comparison:
        from .material_study_results import project
        points = [{"name": job["trial_id"], **job["result"], "gate": job["gate"]}
                  for job in run["jobs"]
                  if job["trial_id"] in "ABCDE" and job.get("result") and job.get("gate")]
        comparison = project(points, binding)
    rows = comparison["rows"]
    prior_data = prior["content"]["plan_object"]["material_study"]["materials"]
    source_url = origin + "/api/ui/tasks/" + task
    links = (f"[原生证据与监控]({source_url}/report) · [工作台]({origin}/?task={task})"
             f" · [完整结果 CSV]({source_url}/material-results.csv)")
    evidence = receipt(controller, task, run)
    rows_by_group = {row["group"]: row for row in rows}
    qualities = [row for row in rows if row.get("gate_passed") and type(row.get("thermal_resistance_K_W")) in {float,int}]
    data = ["# DSH-Fluent 100W 散热器五种材料对照仿真研究报告", links,
        f"科研证据 **{comparison['research_status']}**。Task `{task}`，Session `{session}`。",
        "## 目标与控制",
        "对比同一散热器壳体的温度、热阻、热流与质量。五组从相同 Case/Data 建立独立副本，A 组重新求解。"
        "原生 aluminum 保留给 solid_heater ID 2，只有 solid_housing ID 3 按组变更。保持网格、边界、耦合、"
        "热源、初始化策略与原科学 Gate。壳体体积 0.01686830868942 m³，发热块输入 100 W。",
        "基底静温使用壳体侧面区 ID 60 的面积加权平均。热阻为 (T_base − 298.15 K) / 100 W，"
        "表示按系统总热源归一化的基底温升。发热块至空气有直接传热支路。",
        "## 常物性与来源",
        _table(["组", "材料", "密度 kg/m³", "比热 J/(kg·K)", "导热率 W/(m·K)", "壳体质量 kg"],
               [(row["group"], row["material"], row["properties"]["density"], row["properties"]["specific_heat"],
                row["properties"]["thermal_conductivity"], _fmt(row["housing_mass_kg"], 3)) for row in rows]),
        "A 组物性同时由原 Case 和 Fluent 内置库读回。B–E 使用经逐项审批的近室温常物性。",
        _table(["组", "状态", "参考温度", "适用温区", "资料差异"],
               [(g, d["temper"], d["reference_temperature"], d["temperature_range"], d["differences"])
                for g,d in prior_data.items() if g != "A"]),
        _table(["事件", "牌号", "来源", "获取时间 UTC", "原始资料 SHA-256"], list(_source_rows(controller,task,prior))),
        "## 三次批准与复现",
        _table(["阶段", "身份", "审批时间 UTC", "草案 SHA-256"],
               [(key, item["review"]["authority"]["kind"], item["review"]["created_at"], f"`{item['review']['draft_sha']}`")
                for key,item in stages.items()]),
        f"映射读回 SHA-256 `{binding['mapping_proof_sha256']}`。计划 `{plan['id']}`，计划 SHA-256 `{plan['sha256']}`。",
        f"原始 Case SHA-256 `{binding['contract']['case_sha256']}`。原始 Data SHA-256 `{binding['contract']['data_sha256']}`。",
        f"执行代码 SHA-256 `{binding['code_sha256']}`。在相同 Fluent 版本、原始哈希对和审批计划下，"
        "照 A→E 的次序，由原生 Broker 与单一 Worker 串行运行；比较采用下表所列的各组材料指纹。",
        _table(["组", "材料对象", "三项物性指纹"],
               [(g,r["point"]["object"],f"`{r['point']['sha256']}`")
                for g,r in stages["mapping"]["draft"]["payload"]["content"]["native_verification"]["groups"].items()]),
        "## 真实 Job 与收敛",
        _table(["Trial", "Campaign", "Job", "Worker", "新增迭代", "Gate", "质量最大相对误差", "能量最大相对误差"],
               [(job["trial_id"],job["campaign_id"],f"`{job['job_id']}`",job.get("worker_state"),
                 job.get("iterations") or "—",(job.get("gate") or {}).get("status","—"),
                 _fmt(((job.get("result") or {}).get("thermal_guard") or {}).get("mass_error_max"),8),
                 _fmt(((job.get("result") or {}).get("thermal_guard") or {}).get("heat_error_max"),8))
                for job in run["jobs"]]),
        "## 温度与散热性能",
        _table(["组", "门禁", "导热率 W/(m·K)", "壳体质量 kg", "壳体最大 K", "壳体体积均值 K", "表面最高 K", "表面均值 K", "基底 K",
                "平均梯度 K/m", "R K/W", "相对 A 改善 %", "单位质量热导 W/(K·kg)"],
               [(r["group"], r["gate_status"], r["properties"]["thermal_conductivity"],
                 _fmt(r["housing_mass_kg"], 3), *(_fmt(r.get(k)) for k in ("temperature_max_K", "temperature_mean_K",
                 "temperature_surface_max_K", "temperature_surface_mean_K", "temperature_base_K",
                 "average_temperature_gradient_K_m", "thermal_resistance_K_W","resistance_improvement_pct",
                 "conductance_per_mass_W_K_kg"))) for r in rows]),
        _table(["组", "质量变化 %", "壳体流体界面 W", "发热块至流体 W", "壳体发热块接触 W",
                "流体边界净热流 W", "出口质量加权温度 K"],
               [(r["group"], *(_fmt(r.get(k)) for k in ("mass_change_pct","interface_heat_W","heater_fluid_heat_W",
                   "heater_housing_heat_W","fluid_port_heat_W","outlet_temperature_K"))) for r in rows]),
        "热流为 Fluent 带符号积分值。两种图使用同一批次统一色阶。温度梯度由已保存的原生温度场与四面体网格重建。",
        "E 的温度、热阻和梯度均为末步诊断值。正式排名限通过原 Gate 的组。",
        "在工作台“结果与真实证据”查看热阻和质量对照图。",
        f"[壳体最高温度对照]({source_url}/material-convergence/all/maximum.svg)",
        "## 求解收敛曲线",
        "残差曲线保留所有持久化求解步，温度曲线使用实际记录的窗口。窗口之间保留采样间隔。",
        _table(["组", "残差", "发热块最高温、体积均温和壳体基底温"],
               [(g, f"[残差]({source_url}/material-convergence/{g}/residual.svg)",
                    f"[温度]({source_url}/material-convergence/{g}/temperature.svg)") for g in "ABCDE"])]
    for row in rows:
        job_id = row.get("job_id")
        artifacts = row.get("artifacts") or {}
        if job_id and artifacts:
            files = [f"[{label}]({source_url}/material-artifacts/{job_id}/{key}) `{artifacts[key]['sha256']}`"
                     for key,label in (("temperature_image","温度云图"),("velocity_image","速度场"),
                                       ("case","求解 Case"),("data","求解 Data")) if key in artifacts]
            data.append(f"{row['group']} 组 · " + " · ".join(files))
    from .material_study_results import _compare_ab
    check = _compare_ab({job["trial_id"]: job["result"] for job in run["jobs"] if job.get("result")},
                        rows, binding["contract"])
    baseline = rows_by_group["A"]
    data.extend(["## H1–H5 及不确定性",
        f"H1。6063-T5 相对 A 的基底差 {_fmt(check.get('delta_T_base_K'))} K，"
        f"201 点均值差 {_fmt(check.get('window_mean_delta_K'))} K，保守窗口筛查量 {_fmt(check.get('window_screen_K'))} K。"
        f"可分辨性状态 `{check['status']}`。窗口筛查以外还需要 A/B 各自重复性及网格误差依据。",
        f"H2。C 组仿真基底 {_fmt(rows_by_group['C'].get('temperature_base_K'))} K，"
        f"壳体体积均值 {_fmt(rows_by_group['C'].get('temperature_mean_K'))} K。均温能力还需对照上表温差和梯度。",
        f"H3。C26000、304 的等效热阻分别为 {_fmt(rows_by_group['D'].get('thermal_resistance_K_W'))} 和 "
        f"{_fmt(rows_by_group['E'].get('thermal_resistance_K_W'))} K/W，A 为 {_fmt(baseline.get('thermal_resistance_K_W'))} K/W。",
        "H4。材料变化下的热阻降幅可用于判断导热收益量级。只改变一种固体材料的对照，"
        "无法独立识别流体侧对流热阻或将其与接触、扩散贡献解耦。",
        "H5。比较带符号的发热块至空气、发热块至壳体及壳体至空气热流。用原能量 Gate 核对收支，"
        "界面面积加权温度独立用面区 60。",
        "近室温数据随材料状态和温度而变。本批采用同类常物性近似；过高温区的材料排序与真实制件差异需额外验证。"])
    if qualities:
        best=min(qualities,key=lambda row:row["thermal_resistance_K_W"])
        efficient=max((r for r in qualities if r.get("conductance_per_mass_W_K_kg") is not None),
                      key=lambda r:r["conductance_per_mass_W_K_kg"],default=None)
        copper=rows_by_group["C"]
        data.append(f"最低合格观测热阻为 {best['group']} 组 {_fmt(best['thermal_resistance_K_W'])} K/W。")
        data.append(f"紫铜热阻相对 A 改善 {_fmt(copper.get('resistance_improvement_pct'),3)}%，"
                    f"壳体增重 {_fmt(copper['housing_mass_kg']-baseline['housing_mass_kg'],2)} kg。是否值得取决于设备质量约束与温度目标。")
        if efficient:
            data.append(f"本指标的单位质量热导最高为 {efficient['group']} 组 "
                        f"{_fmt(efficient['conductance_per_mass_W_K_kg'],6)} W/(K·kg)。")
    from .material_convergence import evidence as convergence_evidence
    closeout = convergence_evidence(controller, task, session)
    e = closeout["groups"].get("E")
    if e:
        data.extend(["## 304 收敛诊断",
            f"残差覆盖全部 {e['covered_residual_iterations']} 个新增步，温度共保存 {e['observed_temperature_rows']} 次观测。",
            _table(["新增步", "最高温极差 K", "平均温极差 K", "基底温末值 K", "质量误差上界", "能量误差上界", "窗口残差"],
                   [(s["added_iterations"], _fmt(s["temperatures_K"]["heater_max_temperature"]["range"]),
                     _fmt(s["temperatures_K"]["heater_avg_temperature"]["range"]),
                     _fmt(s["temperatures_K"]["housing-base-temperature"]["last"]),
                     _fmt(s["mass_error_max"],8), _fmt(s["heat_error_max"],8),
                     "PASS" if s["residual_window_pass"] else "FAIL") for s in e["segments"]]),
            "末段温度窗口波动在多次续算后仍然反复上升。稳态迭代记录支持持续数值振荡的诊断，物理瞬态需要其他证据。"
            "质量和能量守恒检查仍在原限值内，温度与残差检查决定本组未收敛。",
            f"E 原生日志 SHA-256 `{e['solver_log_sha256']}`。"])
    verification=comparison["independent_verification"]
    data.extend(["## 独立复算与证据索引",
        f"独立复算状态 `{verification.get('status')}`。基底温度绝对差 {_fmt(verification.get('absolute_difference'),8)} K，"
        f"容限 {_fmt(verification.get('allowed_difference'),8)} K。",
        "原计划最多允许一次独立复算，前提是五组均通过 Gate。E 已用完单组 2,500 步上限，原批次已关闭。"
        "原批次未派发续算或 A/B 重载 Job。固定网格重复性与网格无关性需要分别核验。",
        _table(["Trial", "Worker 结果 SHA-256"],
               [(j["trial_id"],f"`{j.get('result_sha256') or '—'}`") for j in run["jobs"]]),
        f"保存场二次提取证据 SHA-256 `{evidence['sha256'] if evidence else '—'}`。"])
    from .material_followup import results
    linked = results(controller,task,session)
    if linked:
        data.extend(_linked_section(linked))
    return "\n\n".join(data) + "\n"


def _linked_section(linked):
    check=linked['paired_repeat']
    data=["## 关联诊断与独立重载",
          "下列版本沿用原先验和映射审批，并在提交前冻结新的作业范围、设置和预算。排名表保留同起点原批次。",
          f"304 纠错判定 `{linked['304_diagnosis']}`。连续两窗使用同一原 Gate。"
          "归档 E 末态续算从不同初始场出发，用于数值诊断。",
          f"A/B 主窗复现判定 `{check['status']}`。历史与复算 B−A 基底窗均值差分别为 "
          f"{_fmt(check.get('original_delta_K'))} 和 {_fmt(check.get('repeat_delta_K'))} K，"
          f"复算末值热阻差 {_fmt(check.get('repeat_delta_R_K_W'),8)} K/W。"
          "预定主窗为绝对步 3300–3500。固定网格重复性结论不外推为网格无关性。"]
    measurements=[]
    for run in linked["runs"]:
        data.append(f"版本 `{run['execution_version_id']}`，计划 `{run['plan']}`，"
                    f"审批 `{run['review_id']}`，代码 `{run['code_sha256']}`。"
                    f"预算 {run['followup']['seconds']} s，Courant {run['followup']['pseudo_courant']}，"
                    f"状态 `{run['status']}`。{run.get('error') or ''}")
        for job in run['jobs']:
            m=job.get('metrics') or {}
            measurements.append((job['trial_id'],job['job_id'],job['campaign_id'],job['worker_state'],
                (job.get('gate') or {}).get('status','—'),_fmt(m.get('T_base_K')),_fmt(m.get('T_base_mean_201_K')),
                _fmt(m.get('T_base_span_201_K')),_fmt(m.get('T_housing_max_K')),_fmt(m.get('T_housing_mean_K')),
                _fmt(m.get('R_th_K_W'),8),job.get('iterations','—')))
            data.append(f"Job `{job['job_id']}` · 结果 `{job['result_sha256']}` · "
                        f"材料 `{job.get('material_sha256','—')}` · 输入 Case `{job.get('input_case_sha256','—')}` · "
                        f"输入 Data `{job.get('input_data_sha256','—')}`。{job.get('error') or ''}")
            if job.get('segments'):
                data.append(_table(["绝对步","窗口 Gate","加热体最高温极差 K","加热体平均温极差 K",
                    "能量残差末值","质量误差上界","热量误差上界"],
                    [(m['native_last_iteration'],"PASS" if m['gate_window_passed'] else "FAIL",
                      _fmt(m['thermal_guard']['temperature_spans_K'].get('heater_max_temperature')),
                      _fmt(m['thermal_guard']['temperature_spans_K'].get('heater_avg_temperature')),
                      f"{(m.get('residuals') or {}).get('energy',0):.6g}" if 'energy' in (m.get('residuals') or {}) else "—",
                      _fmt(m['thermal_guard'].get('mass_error_max'),8),_fmt(m['thermal_guard'].get('heat_error_max'),8))
                     for m in job['segments']]))
    data.append(_table(["组","Job","Campaign","Worker","Gate","基底 K","基底窗均值 K","基底窗极差 K",
                        "壳体最高 K","壳体均温 K","热阻 K/W","新增步"],measurements))
    return data


def archive(controller, task, session):
    text = report(controller, task, session)
    body = text.encode("utf-8")
    identity = hashlib.sha256(body).hexdigest()
    directory = controller.task_output(task, CAPABILITY)
    path = safe_path(directory, directory / (identity + ".md"))
    if not path.exists():
        temporary = safe_path(directory, directory / (uuid4().hex + ".tmp"))
        try:
            with temporary.open("xb") as stream:
                stream.write(body)
            try:
                os.link(temporary, path)
            except FileExistsError:
                pass
        finally:
            temporary.unlink(missing_ok=True)
    if sha(path) != identity:
        raise ValueError("MATERIAL_SCIENTIFIC_REPORT_IDENTITY_CHANGED")
    controller.app.state.store.event(task, "ui.material_study_report",
        {"sha256": identity, "session": session, "path": str(path)}, key=CAPABILITY + ":" + identity)
    return {"sha256": identity, "report": text, "path": str(path),
            "report_url": f"/api/ui/tasks/{task}/material-report.md"}
