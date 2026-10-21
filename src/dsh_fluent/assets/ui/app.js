const $ = (selector) => document.querySelector(selector);
const $$ = (selector) => [...document.querySelectorAll(selector)];

const elements = {
  form: $("#run-form"),
  runButton: $("#run-button"),
  runButtonLabel: $("#run-button-label"),
  formError: $("#form-error"),
  formNote: $("#form-note"),
  objectiveMetric: $("#objective-metric"),
  objectiveDirection: $("#objective-direction"),
  objectiveDescription: $("#objective-description"),
  massBalanceCheck: $("#mass-balance-check"),
  approvalBadge: $("#approval-badge"),
  agentMode: $("#agent-mode"),
  resultObjectiveLabel: $("#result-objective-label"),
  resultObjectiveUnit: $("#result-objective-unit"),
  verificationTitle: $("#verification-title"),
  verificationDetail: $("#verification-detail"),
  caseFile: $("#case-file"),
  targetTrials: $("#target-trials"),
  iterations: $("#iterations"),
  parameterRows: [],
  endpoint: $("#endpoint"),
  budgetTrials: $("#budget-trials"),
  mcpDot: $("#mcp-dot"),
  mcpLabel: $("#mcp-label"),
  controlMode: $("#control-mode"),
  jobBadge: $("#job-badge"),
  runningPulse: $("#running-pulse"),
  completed: $("#completed-value"),
  target: $("#target-value"),
  progress: $("#progress-bar"),
  progressCaption: $("#progress-caption"),
  bestTemperature: $("#best-temperature"),
  bestVelocity: $("#best-velocity"),
  bestTrial: $("#best-trial"),
  objectiveTrend: $("#objective-trend"),
  trialCount: $("#trial-count"),
  objectiveChart: $("#objective-chart"),
  parameterChart: $("#parameter-chart"),
  table: $("#trial-table"),
  modelName: $("#model-name"),
  modelPath: $("#model-path"),
  resultCount: $("#result-count"),
  resultBestTemp: $("#result-best-temp"),
  resultBestVelocity: $("#result-best-velocity"),
  resultParameterLabel: $("#result-parameter-label"),
  resultParameterUnit: $("#result-parameter-unit"),
  resultInsight: $("#result-insight"),
  directForm: $("#direct-run-form"),
  directParameterRows: [],
  directButton: $("#direct-run-button"),
  directButtonLabel: $("#direct-run-button-label"),
  directError: $("#direct-run-error"),
  directResult: $("#direct-run-result"),
  directTemperature: $("#direct-temperature"),
  directMassError: $("#direct-mass-error"),
  directGate: $("#direct-gate"),
  directContour: $("#direct-contour"),
  directCaption: $("#direct-caption"),
  agentResult: $("#agent-result-message"),
  agentThread: $("#agent-thread"),
  agentForm: $("#agent-form"),
  agentQuestion: $("#agent-question"),
  clearConversation: $("#clear-conversation"),
  newTaskButton: $("#new-task-button"),
  currentTaskLabel: $("#current-task-label"),
  projectParameterLabel: $("#project-parameter-label"),
  monitorTitle: $("#monitor-title"),
  monitorObjectiveSummary: $("#monitor-objective-summary"),
  objectiveChartSubtitle: $("#objective-chart-subtitle"),
  bestObjectiveUnit: $("#best-objective-unit"),
  bestParameterUnit: $("#best-parameter-unit"),
  parameterChartSubtitle: $("#parameter-chart-subtitle"),
  trialParameterHeader: $("#trial-parameter-header"),
  footerTrial: $("#footer-trial"),
  footerFluentDot: $("#footer-fluent-dot"),
  footerFluent: $("#footer-fluent"),
  footerRunner: $("#footer-runner"),
  footerGate: $("#footer-gate"),
  updatedAt: $("#updated-at"),
  agentV3Status: $("#agent-v3-status"),
  agentV3Message: $("#agent-v3-message"),
  agentV3Questions: $("#agent-v3-questions"),
  agentV3Errors: $("#agent-v3-errors"),
  agentV3Task: $("#agent-v3-task"),
  agentV3Bindings: $("#agent-v3-bindings"),
  agentV3Mappings: $("#agent-v3-mappings"),
  agentV3Resolved: $("#agent-v3-resolved"),
  geometryRecommendation: $("#geometry-recommendation"),
  taskOverview: $("#task-overview"),
  mappingOverview: $("#mapping-overview"),
  geometryOverview: $("#geometry-overview"),
  agentProgressLabel: $("#agent-progress-label"),
  agentAttemptCancel: $("#agent-attempt-cancel"),
  agentAttemptRetry: $("#agent-attempt-retry"),
  planModeNote: $("#plan-mode-note"),
  legacyPlanEditor: $("#legacy-plan-editor"),
  advancedSettings: $("#advanced-settings"),
  v3PlanSnapshot: $("#v3-plan-snapshot"),
  v3PlanValues: $("#v3-plan-values"),
  v3EditPlan: $("#v3-edit-plan"),
  v3RevisionPanel: $("#v3-revision-panel"),
  v3RevisionVariables: $("#v3-revision-variables"),
  v3RevisionTrials: $("#v3-revision-trials"),
  v3RevisionIterations: $("#v3-revision-iterations"),
  v3RevisionNotes: $("#v3-revision-notes"),
  v3RevisionError: $("#v3-revision-error"),
  v3RevisionSubmit: $("#v3-revision-submit"),
  v3RevisionCancel: $("#v3-revision-cancel"),
  goalError: $("#goal-error"),
  generatePlan: $("#generate-plan"),
  agentPanel: $("#agent-panel"),
  conversationStatus: $("#conversation-status"),
  conversationError: $("#conversation-error"),
  conditionsContent: $("#conditions-content"),
  conditionsError: $("#conditions-error"),
  confirmConditions: $("#confirm-conditions"),
  conditionsNote: $("#conditions-confirmation-note"),
  priorStatus: $("#prior-status"),
  priorSummary: $("#prior-summary"),
  priorContent: $("#prior-content"),
  priorError: $("#prior-error"),
  generatePrior: $("#generate-prior"),
  priorRefresh: $("#prior-refresh"),
  priorEvidence: $("#prior-evidence"),
};

let initialized = false;
let submitting = false;
let directSubmitting = false;
let lastState = null;
let parameterCatalog = [];
let metricCatalog = [];
let selectedParameterKeys = [];
let lastConversationRevision = null;
let renderedModelId = null;


let maxParameters = 5;
let scanSubmitting = false;
let libraryEntries = [];
let renderedPlanSignature = null;
let renderedResolvedSignature = null;
let v3RevisionOpen = false;
let activeAttemptId = null;
let lastSuccessfulRefreshAt = null;
let v3RevisionPending = false;
let conversationSubmitting = false;
let conditionsSubmitting = false;
let priorSubmitting = false;
let manualDirty = false;
let modelSelectionDirty = false;
let connectionAvailable = false;
let conversationSignature = null;
let conditionsSignature = null;
let priorSignature = null;
let localMessages = [];
let refreshInFlight = null;
let recentTaskRecords = [];
let runtimeIdentity = null;
let currentRuntime = null;
let runtimeCheckedAt = 0;

function renderRuntime(value) {
  currentRuntime = value;
  if (runtimeIdentity && runtimeIdentity !== value.runtime_instance_id) {
    $("#runtime-error").textContent = "RUNTIME_RESTARTED：后端已重启，执行前需要重新核对模型与审批。";
  }
  runtimeIdentity = value.runtime_instance_id || null;
  const planning = value.planning_backend?.configured;
  $("#runtime-indicators").textContent = `Backend ${value.health === "HEALTHY" ? "●" : "○"} · Planning ${planning ? "●" : "○"} · Fluent ${value.fluent_connected === true ? "●" : "○"}`;
  const rows = [["版本", value.application_version], ["运行实例", value.runtime_instance_id],
    ["规划引擎", value.planning_backend?.backend === "dsh" ? "DSH" : "结构化模型接口"],
    ["规划模型", value.planning_backend?.model_id],
    ["模型状态", value.planning_backend?.configured ? (value.planning_backend?.status === "running" ? "正在推理" : value.planning_backend?.last_call?.status === "completed" ? "最近调用通过" : "已配置，连接需验证") : "未配置"],
    ["模型配置说明", value.planning_backend?.reason],
    ["工作空间", value.workspace_path], ["后端地址", value.backend_url],
    ["Fluent MCP", value.fluent_mcp?.reachable ? "可达" : "不可达"],
    ["Fluent", value.fluent_connected === true ? "已连接" : value.fluent_connected === false ? "未连接" : "未知"],
    ["Job 服务", value.job_service?.reachable ? "可达" : "不可达"]];
  $("#runtime-information").replaceChildren(...rows.map(([key, value]) => {
    const row = document.createElement("div"); row.append(makeText("dt", key), makeText("dd", value || "—")); return row;
  }));
  const checkRow = document.createElement("div");
  const checkCell = document.createElement("dd");
  const checkButton = document.createElement("button");
  checkButton.type = "button"; checkButton.className = "secondary-button";
  checkButton.textContent = "验证模型连接"; checkButton.disabled = !planning || !canMutate();
  checkButton.addEventListener("click", async () => {
    if (!planning || !canMutate()) return;
    checkButton.disabled = true; checkButton.textContent = "正在验证…";
    try {
      const response = await fetch("/api/planning/check", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      const result = await response.json();
      if (!response.ok) throw new Error(typeof result.detail === "string" ? result.detail : "模型连接验证失败");
      checkButton.textContent = "模型连接通过";
    } catch (error) { checkButton.textContent = "验证失败，点击重试"; $("#runtime-error").textContent = error.message; }
    finally { checkButton.disabled = !planning || !canMutate(); }
  });
  checkCell.append(checkButton); checkRow.append(makeText("dt", "模型连接"), checkCell);
  $("#runtime-information").append(checkRow);
  elements.footerFluent.textContent = value.fluent_connected === true ? "Fluent 已连接" : value.fluent_connected === false ? "Fluent 未连接" : "Fluent 状态未知";
  if (!value.fluent_mcp?.reachable) $("#runtime-error").textContent = "FLUENT_RUNTIME_UNAVAILABLE：Fluent 服务不可达，历史结果仍可查看。";
}

function renderTaskHistory(value) {
  recentTaskRecords = value.tasks || [];
  const active = value.active_campaign;
  $("#active-campaign-warning").hidden = !active;
  $("#active-campaign-warning").textContent = active ? "当前已有运行中的仿真任务。状态未知时请先诊断 Job。" : "";
  $("#recent-task-list").replaceChildren(...recentTaskRecords.map((task) => {
    const row = document.createElement("button"); row.type = "button"; row.className = "history-task";
    row.dataset.taskId = task.task_id;
    row.setAttribute("aria-label", `查看任务 ${task.display_name || task.task_id}`);
    row.append(makeText("strong", task.display_name || task.task_id),
      makeText("span", `${task.best_status || task.stage} · ${(task.updated_at || task.created_at || "").slice(0, 10)}${task.archived ? " · 已归档" : ""}`));
    row.addEventListener("click", () => openHistoricalTask(task.task_id));
    return row;
  }));
  const history = lastState?.history;
  $("#history-mode").textContent = history ? "历史任务 · 只读查看。继续任务将重新检查 Case/Data、运行环境与审批。" : "后端保存任务与原始结果。";
  const canManage = connectionAvailable && (history?.can_manage || lastState?.server?.can_control);
  $("#recent-new-task").disabled = !canManage;
  elements.newTaskButton.disabled = !canManage;
  $("#continue-task").hidden = !history;
  $("#archive-task").hidden = !history;
  $("#continue-task").disabled = !canManage || Boolean(active) || lastState?.lifecycle?.stage === "INCOMPLETE_HISTORY";
  $("#archive-task").disabled = !canManage || active?.task_id === lastState?.task?.id;
  $("#history-error").textContent = lastState?.lifecycle?.last_error?.message || "";
}

function resetTaskView() {
  initialized = false; renderedModelId = null; renderedPlanSignature = null; renderedResolvedSignature = null;
  conversationSignature = conditionsSignature = priorSignature = null;
  manualDirty = modelSelectionDirty = v3RevisionOpen = v3RevisionPending = false;
  $("#model-case-path").value = ""; $("#model-data-path").value = "";
  clearConversationView();
}

async function openHistoricalTask(taskId) {
  try {
    await postJson(`/api/history/${encodeURIComponent(taskId)}/open`, {}, "打开任务失败");
    resetTaskView(); await refresh(true); switchView("model");
  } catch (error) { $("#history-error").textContent = error.message; }
}

async function refreshWorkspace() {
  try {
    const response = await fetch("/api/history", { cache: "no-store" });
    if (response.ok) renderTaskHistory(await response.json());
  } catch (_) { /* State polling reports backend availability. */ }
  if (Date.now() - runtimeCheckedAt > 15000) {
    runtimeCheckedAt = Date.now();
    try {
      const response = await fetch("/api/runtime", { cache: "no-store" });
      if (response.ok) renderRuntime(await response.json());
    } catch (_) { $("#runtime-indicators").textContent = "Backend ○ · Planning ○ · Fluent ○"; }
  }
}

const planningIsActive = (state) => ["queued", "running", "cancelling"].includes(state?.agent?.attempt?.status);
const computingIsActive = (state) => state?.job?.status === "running" || state?.direct_run?.status === "running";
const priorIsActive = (state) => state?.prior?.status === "generating" || priorSubmitting;
const canMutate = (state = lastState) => connectionAvailable && Boolean(state?.server?.can_control)
  && !planningIsActive(state) && !computingIsActive(state) && !priorIsActive(state) && !scanSubmitting;

function markConditionsEdited() {
  if (lastState?.task?.planning_mode === "agent_v3") return;
  manualDirty = true;
  if (lastState) renderConditionsAndPrior(lastState);
}

function rebuildRows(parameters, directParameters) {
  $("#parameter-list").replaceChildren();
  $("#direct-parameter-list").replaceChildren();
  elements.parameterRows = [];
  elements.directParameterRows = [];
  selectedParameterKeys = [];
  parameters.forEach((item) => addParameterRow(false, item));
  directParameters.forEach((item) => addParameterRow(true, item));
  updateAddButtons();
}

function updateAddButtons() {
  $("#add-parameter").disabled = elements.parameterRows.length >= Math.min(maxParameters, parameterCatalog.length);
  $("#add-direct-parameter").disabled = elements.directParameterRows.length >= Math.min(maxParameters, parameterCatalog.length);
}

function rowValues(direct) {
  return (direct ? elements.directParameterRows : elements.parameterRows).map((row) => direct
    ? { parameter_key: row.select.value, value: row.value.value }
    : { parameter_key: row.select.value, range_min: row.rangeMin.value, range_max: row.rangeMax.value });
}

function addParameterRow(direct, selected = null) {
  const rows = direct ? elements.directParameterRows : elements.parameterRows;
  if (rows.length >= maxParameters) return;
  const used = new Set(rows.map((row) => row.select.value));
  const parameter = selected ? parameterByKey(selected.parameter_key) : parameterCatalog.find((item) => !used.has(item.key));
  if (!parameter) return;
  const card = document.createElement("div");
  card.className = direct ? "direct-parameter-row" : "parameter-row parameter-picker";
  card.innerHTML = direct
    ? '<b class="variable-chip"></b><label><span>修改参数</span><select required></select></label><label><span>参数值</span><div><input type="number" required /><b class="unit"></b></div></label><small class="hint"></small><button type="button" class="remove-parameter">× 删除</button>'
    : '<span class="variable-chip"></span><label class="parameter-select-wrap"><span>修改参数</span><select required></select><small class="description"></small></label><label><span>MIN · <b class="min-unit"></b></span><input class="range-min" type="number" required /></label><span class="range-arrow">→</span><label><span>MAX · <b class="max-unit"></b></span><input class="range-max" type="number" required /></label><p class="parameter-safety-hint"></p><button type="button" class="remove-parameter">× 删除</button>';
  card.querySelector(".variable-chip").textContent = `变量 ${rows.length + 1}`;
  const select = card.querySelector("select");
  select.setAttribute("aria-label", `${direct ? "审计" : "优化"}变量 ${rows.length + 1}`);
  const row = direct
    ? { card, select, value: card.querySelector("input"), unit: card.querySelector(".unit"), rangeHint: card.querySelector(".hint") }
    : { card, select, rangeMin: card.querySelector(".range-min"), rangeMax: card.querySelector(".range-max"),
        rangeUnitMin: card.querySelector(".min-unit"), rangeUnitMax: card.querySelector(".max-unit"),
        description: card.querySelector(".description"), safetyHint: card.querySelector(".parameter-safety-hint") };
  rows.push(row);
  $(direct ? "#direct-parameter-list" : "#parameter-list").append(card);
  populateParameterSelect(select, parameter.key);
  const index = rows.length - 1;
  if (direct) {
    applyDirectParameter(index, parameter.key);
    if (selected) row.value.value = selected.value ?? "";
  } else {
    applyParameterInputs(index, parameter.key);
    if (selected) {
      row.rangeMin.value = selected.range_min ?? "";
      row.rangeMax.value = selected.range_max ?? "";
    }
  }
  select.addEventListener("change", () => {
    if (direct) applyDirectParameter(rows.indexOf(row), select.value);
    else applyParameterInputs(rows.indexOf(row), select.value);
    if (!direct) markConditionsEdited();
  });
  card.querySelector(".remove-parameter").addEventListener("click", () => {
    if (rows.length <= 1) return;
    const plan = rowValues(false), single = rowValues(true);
    (direct ? single : plan).splice(rows.indexOf(row), 1);
    rebuildRows(plan, single);
    if (!direct) markConditionsEdited();
  });
  updateAddButtons();
}

$("#add-parameter").addEventListener("click", () => { addParameterRow(false); markConditionsEdited(); });
$("#add-direct-parameter").addEventListener("click", () => addParameterRow(true));

function renderModelState(state) {
  const model = state.model || {};
  maxParameters = model.max_parameters || 5;
  const profile = model.profile;
  const scanning = model.status === "scanning" || scanSubmitting;
  $("#model-scan-status").textContent = scanning ? "正在分析 Fluent 模型：边界 / 材料 / 物理场 / 报告……"
    : modelSelectionDirty ? "模型选择已有更改，请分析后再确认条件"
    : profile ? `已关联 · ${(state.parameters || []).length} 个候选参数 · Fluent ${profile.fluent_version || "版本待确认"} · ${profile.signature?.warnings?.length || 0} 条扫描提示`
    : "尚未解析，请选择 Case 并分析";
  $("#contract-status").textContent = state.plan
    ? "目标已绑定到当前模型的可执行指标；修改后需要重新批准。"
    : "当前模型没有完整的参数与目标指标，请检查模型扫描结果。";
  $("#model-check").textContent = profile ? "✓" : "○";
  $(".project-card strong").textContent = profile?.name || "Fluent 模型";
  $(".project-icon").textContent = "CFD";
  $("#analyze-model").disabled = scanning || !canMutate(state) || conversationSubmitting;
  $("#force-analyze").disabled = $("#analyze-model").disabled;
  $("#save-ranges").disabled = !profile || !canMutate(state);
  if (!$("#model-case-path").value && elements.caseFile.value) $("#model-case-path").value = elements.caseFile.value;
}

async function loadModelLibrary() {
  const response = await fetch("/api/models");
  if (!response.ok) return;
  libraryEntries = (await response.json()).models;
  const select = $("#model-library");
  select.replaceChildren(new Option("请选择历史模型", ""));
  libraryEntries.forEach((item, index) => select.add(new Option(`${item.name} · Fluent ${item.fluent_version}`, String(index))));
}
$("#model-library").addEventListener("change", () => {
  if ($("#model-library").value === "") return;
  const item = libraryEntries[Number($("#model-library").value)];
  $("#model-case-path").value = item.case_file;
  $("#model-version").value = item.product_version || "";
  $("#model-dimension").value = item.dimension;
  modelSelectionDirty = true;
  if (lastState) renderConditionsAndPrior(lastState);
});

async function analyzeModel(force) {
  if (scanSubmitting || !canMutate()) return false;
  scanSubmitting = true;
  const casePath = $("#model-case-path").value.trim() || elements.caseFile.value.trim();
  try {
    const response = await fetch(taskActionUrl("select-model", "/api/models/analyze"), { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ case_file: casePath, endpoint: elements.endpoint.value.trim(),
        dimension: Number($("#model-dimension").value), product_version: $("#model-version").value.trim(),
        question: $("#goal-input").value, force, data_file: $("#model-data-path")?.value?.trim() || null,
        semantic_only: $("#model-semantic-only")?.checked === true }) });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "模型分析失败"));
    initialized = false;
    modelSelectionDirty = false;
    await refresh(true);
    addAgentMessage(`${result.cached ? "复用模型 Profile" : "模型扫描完成"}。参数和指标目录已生成；Simulation Agent 可在目录内提出方案，最终仍需你确认。`);
    manualDirty = false;
    await loadModelLibrary();
    return true;
  } catch (error) {
    $("#model-scan-status").textContent = error.message;
    $("#model-settings").open = true;
    addAgentMessage(error.message);
    return false;
  } finally {
    scanSubmitting = false;
  }
}
$("#analyze-model").addEventListener("click", () => analyzeModel(false));
$("#force-analyze").addEventListener("click", () => analyzeModel(true));
$("#select-archived-model")?.addEventListener("click", async () => {
  if (!canMutate(lastState)) return;
  try {
    await postJson("/api/models/archived", {selection_file: $("#archived-selection-path").value});
    initialized = false; modelSelectionDirty = false; manualDirty = false;
    $("#archived-selection-status").textContent = "ARCHIVED_SNAPSHOT · 执行映射尚未验证";
    await refresh(true); switchView("plan");
  } catch (error) { $("#archived-selection-status").textContent = error.message; }
});
elements.caseFile.addEventListener("input", () => { $("#model-case-path").value = elements.caseFile.value; });
$("#model-case-path").addEventListener("input", () => { elements.caseFile.value = $("#model-case-path").value; });
[$("#model-case-path"), $("#model-version"), $("#model-dimension")].forEach((input) => {
  input.addEventListener("input", () => {
    modelSelectionDirty = true;
    if (lastState) { renderModelState(lastState); renderConditionsAndPrior(lastState); }
  });
});
$("#save-ranges").addEventListener("click", async () => {
  if (!canMutate()) return;
  if (!elements.form.reportValidity()) return;
  try {
    const parameters = rowValues(false).map((item) => ({...item, range_min: Number(item.range_min), range_max: Number(item.range_max)}));
    const response = await fetch("/api/models/ranges", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({parameters})});
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "保存失败"));
    addAgentMessage("当前选择和人工确认范围已保存到模型 Profile。");
  } catch (error) { addAgentMessage(error.message); }
});
loadModelLibrary().catch(() => {});

function switchView(name, openAdvanced = false) {
  $$(".view").forEach((view) => view.classList.toggle("active", view.id === `view-${name}`));
  $$(".nav-item").forEach((item) => {
    item.classList.toggle("active", item.dataset.view === name);
    if (item.dataset.view === name) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  });
  if (openAdvanced) $("#advanced-settings").open = true;
  $(".workbench").scrollTo({ top: 0, behavior: "smooth" });
}

$$('[data-view]').forEach((button) => {
  button.addEventListener("click", () => switchView(button.dataset.view, button.dataset.openAdvanced === "true"));
});

function parameterByKey(key) {
  const native = parameterCatalog.find((item) => item.key === key);
  const semantic = lastState?.agent?.state?.resolved_task?.task?.variables?.find((item) => item.id === key);
  const priorVariable = lastState?.prior?.ranges?.find((item) => item.variable === key);
  return native || (semantic ? {key: semantic.id, label: semantic.name, unit: semantic.unit, native_to_display: 1}
    : priorVariable ? {key, label: priorVariable.label || key, unit: priorVariable.unit, native_to_display: 1} : null);
}

function activeObjective(state) {
  return state?.agent?.state?.resolved_task?.task?.objective || state?.plan?.objective;
}

function populateParameterSelect(select, selectedKey) {
  select.replaceChildren();
  const categories = [...new Set(parameterCatalog.map((item) => item.category))];
  categories.forEach((category) => {
    const group = document.createElement("optgroup");
    group.label = category;
    parameterCatalog.filter((item) => item.category === category).forEach((item) => {
      const option = document.createElement("option");
      option.value = item.key;
      option.textContent = item.label;
      option.selected = item.key === selectedKey;
      group.append(option);
    });
    select.append(group);
  });
}

function applyParameterInputs(rowIndex, key, useRecommended = true) {
  const parameter = parameterByKey(key);
  if (!parameter) return;
  const row = elements.parameterRows[rowIndex];
  selectedParameterKeys[rowIndex] = parameter.key;
  row.select.value = parameter.key;
  row.rangeMin.min = parameter.hard_min;
  row.rangeMin.max = parameter.hard_max;
  row.rangeMin.step = parameter.step || "any";
  row.rangeMax.min = parameter.hard_min;
  row.rangeMax.max = parameter.hard_max;
  row.rangeMax.step = parameter.step || "any";
  if (useRecommended) {
    row.rangeMin.value = parameter.recommended_min ?? "";
    row.rangeMax.value = parameter.recommended_max ?? "";
  }
  row.rangeUnitMin.textContent = parameter.unit;
  row.rangeUnitMax.textContent = parameter.unit;
  row.description.textContent = parameter.description;
  row.safetyHint.textContent = parameter.requires_range_confirmation ? "⚠ 无可靠推荐范围，请人工填写 MIN / MAX 并确认。" : `允许 ${parameter.hard_min}–${parameter.hard_max} ${parameter.unit}；建议 ${parameter.recommended_min}–${parameter.recommended_max} ${parameter.unit}。`;
  const labels = selectedParameterKeys.map((selectedKey) => parameterByKey(selectedKey)?.label).filter(Boolean);
  elements.projectParameterLabel.textContent = labels.join(" × ");
  elements.monitorTitle.textContent = `${labels.join(" + ")}优化`;
}

function applyDirectParameter(rowIndex, key, useDefault = true) {
  const parameter = parameterByKey(key);
  if (!parameter) return;
  const row = elements.directParameterRows[rowIndex];
  row.select.value = parameter.key;
  row.value.min = parameter.hard_min;
  row.value.max = parameter.hard_max;
  row.value.step = parameter.step || "any";
  if (useDefault) row.value.value = parameter.default_value;
  row.unit.textContent = parameter.unit;
  row.rangeHint.textContent = `允许 ${parameter.hard_min}–${parameter.hard_max} ${parameter.unit}；建议范围 ${parameter.recommended_min}–${parameter.recommended_max} ${parameter.unit}。`;
}

function setInputValues(defaults, parameters) {
  if (initialized) return;
  parameterCatalog = parameters || [];
  const defaultParameters = defaults.parameters || [];
  rebuildRows(defaultParameters, defaults.direct_parameters || []);
  elements.caseFile.value = defaults.case_file || "";
  elements.targetTrials.value = defaults.target_trials;
  elements.iterations.value = defaults.iterations;
  elements.endpoint.value = defaults.endpoint;
  $("#model-dimension").value = String(defaults.dimension || 3);
  elements.budgetTrials.textContent = defaults.target_trials;
  const path = defaults.case_file || "尚未配置 case 路径";
  elements.modelPath.textContent = path;
  elements.modelPath.title = path;
  elements.modelName.textContent = path.split(/[\\/]/).pop() || "Fluent case";
  initialized = true;
}

function renderPlanState(state) {
  metricCatalog = state.metrics || [];
  const plan = state.plan;
  const signature = JSON.stringify({ model: state.model?.profile?.model_id, plan });
  const planChanged = signature !== renderedPlanSignature;
  if (plan && planChanged) {
    const direct = rowValues(true);
    rebuildRows(plan.parameters || [], direct.length ? direct : (state.defaults.direct_parameters || []));
    elements.targetTrials.value = plan.budget.target_trials;
    elements.iterations.value = plan.budget.iterations;
    elements.budgetTrials.textContent = plan.budget.target_trials;
    elements.massBalanceCheck.checked = Boolean(plan.checks?.mass_balance);
    renderedPlanSignature = signature;
    manualDirty = false;
  }
  const objective = activeObjective(state);
  const selectedMetric = objective?.metric_key || "";
  if (planChanged || !elements.objectiveMetric.options.length) {
    elements.objectiveMetric.replaceChildren();
    metricCatalog.filter((item) => (item.roles || []).includes("objective")).forEach((item) => {
    const option = document.createElement("option");
    option.value = item.key;
    option.textContent = `${item.label} · ${item.unit}`;
    option.selected = item.key === selectedMetric;
    elements.objectiveMetric.append(option);
    });
    if (objective) elements.objectiveDirection.value = objective.direction;
  }
  const metric = metricCatalog.find((item) => item.key === elements.objectiveMetric.value);
  elements.objectiveDescription.textContent = metric
    ? `${metric.label} · ${(metric.locations || []).join(", ") || "模型报告"}`
    : "当前模型没有可执行目标指标";
  elements.monitorObjectiveSummary.textContent = metric && objective
    ? `${objective.direction === "maximize" ? "最大化" : "最小化"}${metric.label}；所有结果必须通过有限值与已启用的质量检查。`
    : "请先分析模型并确认目标与质量检查。";
  elements.objectiveChartSubtitle.textContent = metric ? `${metric.label} / trial` : "Objective / trial";
  const approval = state.approval?.status || "required";
  elements.approvalBadge.textContent = approval === "approved" ? "已批准" : approval === "stale" ? "方案已变更" : "等待批准";
  elements.approvalBadge.classList.toggle("approved", approval === "approved");
  elements.agentMode.textContent = state.agent?.configured
    ? `${state.agent.model_id} · 受控方案模式`
    : `未连接大模型 · ${state.agent?.reason || "需要配置模型"}`;
}

function formatNumber(value, digits = 3) {
  if (value == null || value === "") return "—";
  const numeric = Number(value);
  return Number.isFinite(numeric) ? numeric.toFixed(digits) : "—";
}

function apiErrorMessage(result, fallback) {
  if (result?.error?.message) return `${result.error.message} ${result.error.suggested_action || ""}`;
  if (typeof result?.detail === "string") return result.detail;
  if (Array.isArray(result?.detail)) {
    return result.detail.map((item) => item?.msg || String(item)).join("；");
  }
  return fallback;
}

function validTrials(trials) {
  return trials.filter((trial) => {
    const objective = Number(trial.objective_value);
    return ["COMPLETE", "PASS"].includes(trial.state) && Number.isFinite(objective)
      && trial.objective_value !== null && typeof trial.objective_value !== "boolean"
      && trial.gates?.status === "PASS" && trial.gates?.passed === true
      && trial.solve_confirmed === true && trial.gate_executed === true && trial.baseline_reloaded === true;
  });
}

function parameterKeysForResult(values = {}) {
  return Object.keys(values);
}

function hasCatalogParameter(key) {
  return parameterCatalog.some((item) => item.key === key);
}

function formatParameterCombination(values = {}, keys = parameterKeysForResult(values)) {
  return keys.map((key) => {
    const parameter = parameterByKey(key);
    const nativeValue = Number(values?.[key]);
    const displayValue = nativeValue * Number(parameter?.native_to_display || 1);
    return `${parameter?.label || key} ${formatNumber(displayValue, 4)} ${parameter?.unit || ""}`;
  }).join(" · ") || "—";
}

function renderStatus(state) {
  const online = state.mcp.status === "online";
  elements.mcpDot.className = `status-dot ${online ? "" : "offline"}`;
  elements.footerFluentDot.className = `status-dot ${online ? "" : "offline"}`;
  elements.mcpLabel.textContent = state.history ? "历史查看 · 无需 Fluent" : online ? "MCP · 服务可达" : "MCP · 服务未连接";
  elements.mcpLabel.title = state.mcp.detail;
  elements.controlMode.textContent = state.server.control_mode;
  const connected = currentRuntime?.fluent_connected ?? state.mcp.fluent_connected;
  elements.footerFluent.textContent = connected === true ? "Fluent 已连接" : connected === false ? "Fluent 未连接" : "Fluent 状态未知";

  const labels = { idle: "待命", running: "运行中", completed: "已完成", failed: "异常" };
  const directStatus = state.direct_run?.status || "idle";
  const busy = state.job.status === "running" || directStatus === "running";
  const failed = state.job.status === "failed" || directStatus === "failed";
  const visibleStatus = directStatus === "running" ? directStatus : state.job.status;
  const jobIndicator = document.createElement("i");
  elements.jobBadge.replaceChildren(jobIndicator, document.createTextNode(labels[visibleStatus] || visibleStatus));
  elements.jobBadge.className = `job-badge ${visibleStatus}`;
  elements.runningPulse.classList.toggle("running", busy);
  elements.footerRunner.textContent = busy ? "Running" : failed ? "Failed" : "Idle";

  const planningMode = state.task?.planning_mode;
  const graphState = state.agent?.state;
  const planningActive = ["queued", "running", "cancelling"].includes(state.agent?.attempt?.status);
  const legacyModeLocked = !planningMode && Boolean(graphState?.task_object || graphState?.resolved_task);
  const hasApprovableV3 = graphState?.status === "awaiting_approval"
    && Boolean(graphState?.resolved_task?.executable)
    && !(graphState?.validation_errors || []).length;
  const hasApprovablePlan = (planningMode === "manual" || (!planningMode && !legacyModeLocked)) && Boolean(state.plan);
  const canRun = state.server.can_control && connectionAvailable && !busy && !planningActive && !priorIsActive(state)
    && (planningMode === "agent_v3" ? hasApprovableV3 : hasApprovablePlan)
    && state.model?.status !== "scanning";
  elements.runButton.disabled = !canRun || submitting;
  elements.runButtonLabel.textContent = busy ? "Fluent 正在运行" : "批准并开始实验";
  elements.directButton.disabled = !canMutate(state) || !state.model?.execution_ready || directSubmitting;
  elements.newTaskButton.disabled = !canMutate(state) || conversationSubmitting;
  elements.clearConversation.disabled = !canMutate(state) || conversationSubmitting;
  $("#agent-submit").disabled = !canMutate(state) || conversationSubmitting;
  elements.generatePlan.disabled = !canMutate(state) || conversationSubmitting;
  elements.directButtonLabel.textContent = directStatus === "running" ? "Fluent 计算中" : "计算并生成云图";
  if (!state.server.can_control) {
    elements.formNote.textContent = state.history ? "历史任务只读展示原始结果；继续执行需要重新检查模型与审批。" : "当前是远程只读视图。请在运行服务的电脑上打开本机地址批准实验。";
  } else if (busy) {
    elements.formNote.textContent = "Fluent 正在串行求解。关闭页面不会中止当前实验。";
  }
  if (state.job.error) elements.formError.textContent = state.job.error;
}

function renderDirectRun(state) {
  const direct = state.direct_run || {};
  const result = direct.result;
  elements.directError.textContent = direct.error || "";
  if (!result) {
    elements.directResult.hidden = true;
    return;
  }
  const relativeError = Number(result.mass_balance_relative_error);
  const parameterDetails = result.parameter_details || (result.parameter ? [result.parameter] : []);
  elements.directResult.hidden = false;
  elements.directTemperature.textContent = formatNumber(result.objective_value, 3);
  elements.directMassError.textContent = Number.isFinite(relativeError)
    ? `${(relativeError * 100).toExponential(3)}%`
    : "—";
  elements.directGate.textContent = result.mass_balance_gate_passed ? "PASS" : "REVIEW";
  elements.directGate.style.color = result.mass_balance_gate_passed ? "var(--green)" : "var(--red)";
  const cacheKey = encodeURIComponent(result.run_id || Date.now());
  elements.directContour.hidden = !result.image_url;
  if (result.image_url) elements.directContour.src = `${result.image_url}?v=${cacheKey}`;
  else elements.directContour.removeAttribute("src");
  const classification = result.classification === "out_of_baseline_range" ? "扩展异常工况" : "基准范围工况";
  const combination = parameterDetails.map((parameter) => `${parameter.label || parameter.key || "参数"} ${formatNumber(parameter.display_value, 4)} ${parameter.unit || ""}`).join(" · ");
  elements.directCaption.textContent = `${result.image_url ? "Fluent 原生计算云图" : "该结果没有返回云图"} · ${combination || formatParameterCombination(result.parameters)} · ${classification}`;
  const metric = metricCatalog.find((item) => item.key === activeObjective(state)?.metric_key);
  if ($("#direct-objective-label")) $("#direct-objective-label").textContent = metric?.label || "目标指标";
  if ($("#direct-objective-unit")) $("#direct-objective-unit").textContent = metric?.unit || "";
}

function renderMetrics(state) {
  const summary = state.summary || {};
  const objectiveMetric = metricCatalog.find((item) => item.key === activeObjective(state)?.metric_key);
  const objectiveUnit = objectiveMetric?.unit || "";
  const direction = activeObjective(state)?.direction || "minimize";
  const trials = validTrials(state.trials || []);
  const completed = Math.max(state.trials?.length || 0, state.job.completed_trials || 0);
  const plannedTarget = state.agent?.state?.resolved_task?.task?.termination?.max_trials;
  const target = state.job.target_trials || plannedTarget || state.defaults.target_trials || 0;
  const percent = target ? Math.min(100, (completed / target) * 100) : 0;
  elements.completed.textContent = completed;
  elements.target.textContent = ` / ${target} trials`;
  elements.progress.style.width = `${percent}%`;
  elements.progressCaption.textContent = state.runtime_reconciliation?.status === "BLOCKED"
    ? "运行证据冲突或状态未知，已阻止续跑；请人工诊断"
    : state.job.status === "running"
    ? `Trial ${Math.min(completed + 1, target)} 正在由 Fluent 求解`
    : state.job.status === "completed" ? `实验已结束：${completed} 个 Trial 已记录，${summary.feasible_trials || 0} 个可行；未通过 Gate 的结果不参与最优排名。`
    : completed >= target && target ? "目标试验已完成，可查看结果与审计产物" : "等待批准或继续实验";
  elements.footerTrial.textContent = `${completed} / ${target}`;
  elements.resultCount.textContent = completed;

  const bestValue = summary.best_value;
  const bestCombination = summary.best_params
    ? formatParameterCombination(summary.best_params)
    : "—";
  elements.bestTemperature.textContent = formatNumber(bestValue, 3);
  elements.bestObjectiveUnit.textContent = objectiveUnit ? ` ${objectiveUnit}` : "";
  elements.bestVelocity.textContent = bestCombination;
  elements.bestParameterUnit.textContent = "";
  elements.bestTrial.textContent = summary.best_trial_number == null ? "尚无结果" : `Trial #${summary.best_trial_number}`;
  elements.resultBestTemp.textContent = formatNumber(bestValue, 3);
  elements.resultObjectiveLabel.textContent = objectiveMetric ? `本轮样本最佳 · ${objectiveMetric.label}` : "本轮样本最佳值";
  elements.resultObjectiveUnit.textContent = objectiveUnit ? ` ${objectiveUnit}` : "";
  elements.resultBestVelocity.textContent = bestCombination;
  elements.resultParameterLabel.textContent = "参数组合";
  elements.resultParameterUnit.textContent = "";

  if (trials.length > 1) {
    const first = Number(trials[0].objective_value);
    const best = (direction === "maximize" ? Math.max : Math.min)(...trials.map((item) => Number(item.objective_value)));
    const sampleDifference = direction === "maximize" ? best - first : first - best;
    elements.objectiveTrend.textContent = `${direction === "maximize" ? "↑" : "↓"} ${sampleDifference.toFixed(3)} ${objectiveUnit}`;
    elements.objectiveTrend.title = "相对首个有效样本的目标值变化，不代表基线改进已验证";
  } else {
    elements.objectiveTrend.textContent = "—";
  }
  elements.trialCount.textContent = `${trials.length} points`;

  const allPassed = (state.trials || []).length > 0 && (state.trials || []).every((trial) =>
    trial.gates?.status === "PASS" && trial.gates?.passed === true);
  elements.footerGate.textContent = allPassed ? "All passed" : trials.length ? "Review" : "—";
  if (summary.best_params) {
    const proxyResult = (state.agent?.state?.resolved_task?.variables || []).some((item) => item.binding?.classification === "MAPPED_PROXY");
    elements.resultInsight.textContent = `本轮已采样点中的最佳组合为 ${bestCombination}。${proxyResult ? "这是固定几何代理结果，尚未完成真实几何重建与网格验证。" : "如需判断全局最优或数值不确定度，应增加采样和独立性研究。"}`;
  }
  const verification = summary.verification;
  elements.verificationTitle.textContent = summary.best_status === "BEST_VERIFIED" ? "样本最佳点已独立复算"
    : verification?.status === "orphaned" ? "复算状态未知，已阻止自动重试"
    : verification ? "复算未获验证，需人工核对" : summary.best_params ? "样本最佳点待复算" : "等待有效结果";
  elements.verificationDetail.textContent = verification
    ? `${verification.status} · 复算 ${formatNumber(verification.verification_objective, 4)} ${verification.objective_unit || objectiveUnit} · 允许差 ${formatNumber(verification.allowed_difference, 4)}`
    : "最佳候选需从受保护基线独立复算后才标记为已复核";

  const updated = summary.updated_at ? new Date(summary.updated_at) : new Date();
  elements.updatedAt.textContent = `Last update ${updated.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
}

function svgElement(name, attrs = {}, text = "") {
  const node = document.createElementNS("http://www.w3.org/2000/svg", name);
  Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, String(value)));
  if (text) node.textContent = text;
  return node;
}

function chartScale(points, xValue, yValue) {
  const xs = points.map(xValue);
  const ys = points.map(yValue);
  const xSpan = Math.max(Math.max(...xs) - Math.min(...xs), 0.1);
  const ySpan = Math.max(Math.max(...ys) - Math.min(...ys), 0.2);
  return {
    xMin: Math.min(...xs) - xSpan * 0.08,
    xMax: Math.max(...xs) + xSpan * 0.08,
    yMin: Math.min(...ys) - ySpan * 0.12,
    yMax: Math.max(...ys) + ySpan * 0.12,
  };
}

function renderChart(container, points, options) {
  container.replaceChildren();
  if (!points.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = options.empty;
    container.append(empty);
    return;
  }
  const width = 520;
  const height = 210;
  const margin = { top: 14, right: 12, bottom: 31, left: 45 };
  const plotWidth = width - margin.left - margin.right;
  const plotHeight = height - margin.top - margin.bottom;
  const scale = chartScale(points, options.x, options.y);
  const sx = (value) => margin.left + ((value - scale.xMin) / (scale.xMax - scale.xMin)) * plotWidth;
  const sy = (value) => margin.top + (1 - (value - scale.yMin) / (scale.yMax - scale.yMin)) * plotHeight;
  const svg = svgElement("svg", { viewBox: `0 0 ${width} ${height}`, "aria-hidden": "true" });

  if (options.area) {
    const defs = svgElement("defs");
    const gradient = svgElement("linearGradient", { id: "objectiveFill", x1: 0, y1: 0, x2: 0, y2: 1 });
    gradient.append(svgElement("stop", { offset: "0%", "stop-color": "#2864dc", "stop-opacity": ".18" }));
    gradient.append(svgElement("stop", { offset: "100%", "stop-color": "#2864dc", "stop-opacity": "0" }));
    defs.append(gradient);
    svg.append(defs);
  }

  for (let index = 0; index <= 3; index += 1) {
    const y = margin.top + (plotHeight / 3) * index;
    const value = scale.yMax - ((scale.yMax - scale.yMin) / 3) * index;
    svg.append(svgElement("line", { x1: margin.left, y1: y, x2: width - margin.right, y2: y, class: "grid-line" }));
    svg.append(svgElement("text", { x: margin.left - 8, y: y + 3, "text-anchor": "end", class: "tick-label" }, value.toFixed(2)));
  }
  for (let index = 0; index <= 3; index += 1) {
    const x = margin.left + (plotWidth / 3) * index;
    const value = scale.xMin + ((scale.xMax - scale.xMin) / 3) * index;
    svg.append(svgElement("text", { x, y: height - 16, "text-anchor": "middle", class: "tick-label" }, options.xFormat(value)));
  }
  svg.append(svgElement("text", { x: margin.left + plotWidth / 2, y: height - 2, "text-anchor": "middle", class: "axis-label" }, options.xLabel));

  const ordered = [...points].sort((a, b) => options.x(a) - options.x(b));
  if (options.line) {
    const line = ordered.map((point, index) => `${index ? "L" : "M"}${sx(options.x(point))},${sy(options.y(point))}`).join(" ");
    if (options.area) {
      const area = `${line} L${sx(options.x(ordered.at(-1)))},${margin.top + plotHeight} L${sx(options.x(ordered[0]))},${margin.top + plotHeight} Z`;
      svg.append(svgElement("path", { d: area, class: "plot-area" }));
    }
    svg.append(svgElement("path", { d: line, class: "plot-line" }));
  }
  const best = (options.direction === "maximize" ? Math.max : Math.min)(...points.map(options.y));
  ordered.forEach((point) => {
    const y = options.y(point);
    const circle = svgElement("circle", { cx: sx(options.x(point)), cy: sy(y), r: y === best ? 5.5 : 4.5, class: `plot-point ${y === best ? "best" : ""}` });
    circle.append(svgElement("title", {}, options.tooltip(point)));
    svg.append(circle);
  });
  container.append(svg);
}

function renderCharts(trials) {
  const points = validTrials(trials);
  const objectiveMetric = metricCatalog.find((item) => item.key === activeObjective(lastState)?.metric_key);
  const objectiveUnit = objectiveMetric?.unit || "";
  const primaryKey = Object.keys(points[0]?.parameters || {})[0]
    || lastState?.prior?.ranges?.[0]?.variable || lastState?.agent?.state?.resolved_task?.task?.variables?.[0]?.id || selectedParameterKeys[0];
  const parameter = parameterByKey(primaryKey);
  const displayValue = (trial) => Number(trial.parameters?.[primaryKey]) * Number(parameter?.native_to_display || 1);
  const parameterPoints = points.filter((trial) => Number.isFinite(displayValue(trial)));
  renderChart(elements.objectiveChart, points, {
    x: (trial) => Number(trial.trial_number), y: (trial) => Number(trial.objective_value),
    xFormat: (value) => `#${Math.max(0, Math.round(value))}`, xLabel: "Trial", line: true, area: true, direction: activeObjective(lastState)?.direction,
    empty: "完成试验后显示目标函数历史",
    tooltip: (trial) => `Trial #${trial.trial_number} · ${formatNumber(trial.objective_value, 3)} ${objectiveUnit}`,
  });
  renderChart(elements.parameterChart, parameterPoints, {
    x: displayValue, y: (trial) => Number(trial.objective_value),
    xFormat: (value) => value.toFixed(2), xLabel: `${parameter?.label || "Parameter"} (${parameter?.unit || "—"})`, line: false, area: false, direction: activeObjective(lastState)?.direction,
    empty: "等待有效参数点",
    tooltip: (trial) => `${formatParameterCombination(trial.parameters)} · ${formatNumber(trial.objective_value, 3)} ${objectiveUnit}`,
  });
  elements.parameterChartSubtitle.textContent = `${parameter?.label || "主变量"} / ${objectiveMetric?.label || "目标值"}（完整组合见 Trial）`;
}

function renderTable(trials) {
  const objectiveMetric = metricCatalog.find((item) => item.key === activeObjective(lastState)?.metric_key);
  const objectiveUnit = objectiveMetric?.unit || "";
  elements.table.replaceChildren();
  elements.trialParameterHeader.textContent = "参数组合";
  const jobs = (lastState?.execution_jobs || []).filter((job) => job.job_id
    && (!lastState?.lifecycle?.campaign_id || job.campaign_id === lastState.lifecycle.campaign_id));
  const recorded = new Set(trials.map((trial) => trial.trial_id || `trial-${String(trial.trial_number).padStart(4, "0")}`));
  const pending = jobs.filter((job) => !recorded.has(job.trial_id)).map((job) => ({
    trial_id: job.trial_id, state: job.state, parameters: job.parameters, gates: job.gate,
  }));
  const rows = [...trials, ...pending];
  if (!rows.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 11;
    cell.className = "table-empty";
    cell.textContent = "暂无试验记录";
    row.append(cell);
    elements.table.append(row);
    return;
  }
  [...rows].reverse().slice(0, 12).forEach((trial) => {
    const row = document.createElement("tr");
    const trialId = trial.trial_id || `trial-${String(trial.trial_number).padStart(4, "0")}`;
    const job = jobs.find((item) => item.trial_id === trialId);
    const result = job?.result || {};
    const relativeError = trial.gates?.metrics?.mass_balance_relative_error;
    const status = trial.gates?.status || "—";
    const statusClass = status === "PASS" ? "pass" : status === "CONSTRAINT" ? "warn" : "fail";
    const values = [
      trial.trial_number == null ? trialId : `#${trial.trial_number}`,
      trial.state === "PASS" ? "COMPLETE" : trial.state || "—",
      trial.sampling_phase === "startup_random" ? "Random" : trial.sampling_phase ? "TPE" : "—",
      formatParameterCombination(trial.parameters),
      `${formatNumber(trial.objective_value, 3)} ${objectiveUnit}`,
      status === "CONSTRAINT" ? "工程约束超限" : trial.gates?.constraint_vector?.length ? JSON.stringify(trial.gates.constraint_vector) : "—",
      trial.iterations_actual ?? result.iterations_actual ?? "—",
      trial.extensions_used ?? result.extensions_used ?? "—",
      job ? `${job.job_id} · ${job.state}` : "—",
      trial.duration_seconds == null ? "—" : `${formatNumber(trial.duration_seconds, 1)} s`,
    ];
    row.title = trial.state === "ORPHANED" ? "状态不确定，不能自动重算"
      : status === "CONSTRAINT" ? "数值有效，工程约束超限"
      : Number.isFinite(relativeError) ? `质量相对误差 ${(relativeError * 100).toExponential(2)}%` : "";
    values.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index === 2) cell.className = "sampling";
      row.append(cell);
    });
    const statusCell = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = `gate-status ${statusClass}`;
    badge.textContent = status;
    statusCell.append(badge);
    row.append(statusCell);
    elements.table.append(row);
  });
}

function renderAgentState(state) {
  const trials = validTrials(state.trials || []);
  const best = state.summary?.best_value;
  const objectiveMetric = metricCatalog.find((item) => item.key === activeObjective(state)?.metric_key);
  const objectiveLabel = objectiveMetric?.label || "目标值";
  const objectiveUnit = objectiveMetric?.unit || "";
  const direct = state.direct_run || {};
  const paragraph = elements.agentResult.querySelector("p");
  const time = elements.agentResult.querySelector("time");
  if (direct.status === "running") {
    const parameter = parameterByKey(elements.directParameterRows[0]?.select.value);
    paragraph.textContent = `单点工况已提交。正在修改${parameter?.label || "所选参数"}并运行 Fluent，计算产物将在完成后显示。`;
    time.textContent = "Fluent 单点计算中";
  } else if (direct.status === "completed" && direct.result) {
    paragraph.textContent = `单点计算完成：${objectiveLabel} ${formatNumber(direct.result.objective_value, 3)} ${objectiveUnit}，原生 Fluent 产物已记录。`;
    time.textContent = "单点结果";
  } else if (state.job.status === "running") {
    paragraph.textContent = `Trial ${(state.trials?.length || 0) + 1} 正在运行。若发生传输不确定性，控制器会停止，不会盲目重试。`;
    time.textContent = "实验运行中";
  } else if (state.job.status === "completed" && !Number.isFinite(best)) {
    paragraph.textContent = `实验已结束，${state.trials?.length || 0} 个 Trial 已记录；没有通过验收的最优候选。终止原因：${state.summary?.termination_reason || "请查看审计记录"}。`;
    time.textContent = "无可行候选，未生成最优建议";
  } else if (trials.length) {
    paragraph.textContent = `${trials.length} 个 Trial 已记录，当前最佳${objectiveLabel}为 ${formatNumber(best, 3)} ${objectiveUnit}。最佳候选仍以独立复算状态为准。`;
    time.textContent = "结果摘要";
  } else {
    paragraph.textContent = "实验尚未开始。请先审查参数范围、目标和 Gate，再批准执行。";
    time.textContent = "等待批准";
  }
}

function prettyStructured(value, fallback) {
  return value == null ? fallback : JSON.stringify(value, null, 2);
}

function replaceSummary(container, lines, emptyText) {
  container.replaceChildren();
  if (!lines.length) {
    const empty = document.createElement("p");
    empty.textContent = emptyText;
    container.append(empty);
    return;
  }
  lines.forEach(({ label, value }) => {
    const row = document.createElement("p");
    const strong = document.createElement("strong");
    strong.textContent = label;
    row.append(strong, document.createTextNode(value ? ` ${value}` : ""));
    container.append(row);
  });
}

function addV3SnapshotItem(label, value, wide = false) {
  const item = document.createElement("div");
  item.className = `v3-snapshot-item${wide ? " wide" : ""}`;
  const caption = document.createElement("span");
  caption.textContent = label;
  const content = document.createElement("strong");
  content.textContent = value || "—";
  item.append(caption, content);
  elements.v3PlanValues.append(item);
}

function renderV3PlanSnapshot(task) {
  elements.v3PlanValues.replaceChildren();
  (task.variables || []).forEach((variable) => {
    addV3SnapshotItem(
      `变量 · ${variable.name || variable.id}`,
      `${variable.minimum} ≤ ${variable.id} ≤ ${variable.maximum} ${variable.unit || ""} · 初始值 ${variable.initial_value}`,
      true,
    );
  });
  const objective = task.objective || {};
  addV3SnapshotItem(
    "目标",
    `${objective.direction === "maximize" ? "最大化" : "最小化"} ${objective.semantic_metric || objective.metric_key || "—"}`,
  );
  addV3SnapshotItem(
    "计算预算",
    `${task.termination?.max_trials || "—"} trials · ${task.solver_requirements?.iterations || "—"} iterations/trial`,
  );
  const residuals = task.solver_requirements?.residual_thresholds || {};
  const residualText = Object.entries(residuals).map(([key, value]) => `${key}≤${value}`).join("；");
  addV3SnapshotItem(
    "质量与收敛门禁",
    `质量相对误差≤${task.solver_requirements?.mass_balance_relative_tolerance ?? "—"}${residualText ? `；${residualText}` : ""}`,
    true,
  );
}

function populateV3RevisionEditor(task) {
  elements.v3RevisionVariables.replaceChildren();
  (task.variables || []).forEach((variable) => {
    const card = document.createElement("section");
    card.className = "v3-revision-variable";
    card.dataset.variableId = variable.id;
    card.dataset.variableName = variable.name || variable.id;
    card.dataset.unit = variable.unit || "";
    card.dataset.originalMinimum = String(variable.minimum);
    card.dataset.originalMaximum = String(variable.maximum);
    card.dataset.originalInitial = String(variable.initial_value);
    const meta = document.createElement("span");
    meta.className = "variable-meta";
    meta.textContent = `语义变量 · ${variable.id}`;
    const title = document.createElement("h3");
    title.textContent = variable.name || variable.id;
    const fields = document.createElement("div");
    fields.className = "v3-revision-fields";
    [
      ["最小值", "minimum", variable.minimum],
      ["最大值", "maximum", variable.maximum],
      ["初始值", "initial", variable.initial_value],
    ].forEach(([labelText, role, value]) => {
      const label = document.createElement("label");
      label.className = "field";
      const span = document.createElement("span");
      span.textContent = `${labelText}${variable.unit ? ` / ${variable.unit}` : ""}`;
      const input = document.createElement("input");
      input.type = "number";
      input.step = "any";
      input.value = value;
      input.dataset.role = role;
      label.append(span, input);
      fields.append(label);
    });
    card.append(meta, title, fields);
    elements.v3RevisionVariables.append(card);
  });
  elements.v3RevisionTrials.value = task.termination?.max_trials ?? "";
  elements.v3RevisionIterations.value = task.solver_requirements?.iterations ?? "";
  elements.v3RevisionTrials.dataset.originalValue = elements.v3RevisionTrials.value;
  elements.v3RevisionIterations.dataset.originalValue = elements.v3RevisionIterations.value;
  elements.v3RevisionNotes.value = "";
  elements.v3RevisionError.textContent = "";
}

function v3RevisionRequest(task) {
  const numberInputs = [...elements.v3RevisionVariables.querySelectorAll("input"), elements.v3RevisionTrials, elements.v3RevisionIterations];
  if (numberInputs.some((input) => input.value.trim() === "")) throw new Error("请补全要确认的数值；空白不能作为 0 提交。");
  const variables = [...elements.v3RevisionVariables.querySelectorAll(".v3-revision-variable")].map((card) => ({
    id: card.dataset.variableId,
    name: card.dataset.variableName,
    unit: card.dataset.unit,
    minimum: Number(card.querySelector('[data-role="minimum"]').value),
    maximum: Number(card.querySelector('[data-role="maximum"]').value),
    initial_value: Number(card.querySelector('[data-role="initial"]').value),
    originals: {
      minimum: Number(card.dataset.originalMinimum),
      maximum: Number(card.dataset.originalMaximum),
      initial_value: Number(card.dataset.originalInitial),
    },
  }));
  for (const variable of variables) {
    if (![variable.minimum, variable.maximum, variable.initial_value].every(Number.isFinite)) {
      throw new Error(`${variable.name} 的最小值、最大值和初始值必须是有限数字。`);
    }
    if (variable.minimum >= variable.maximum) {
      throw new Error(`${variable.name} 的最大值必须大于最小值。`);
    }
    if (variable.initial_value < variable.minimum || variable.initial_value > variable.maximum) {
      throw new Error(`${variable.name} 的初始值必须位于修改后的范围内。`);
    }
  }
  const maxTrials = Number(elements.v3RevisionTrials.value);
  const iterations = Number(elements.v3RevisionIterations.value);
  if (!Number.isInteger(maxTrials) || maxTrials < 1 || maxTrials > 100) {
    throw new Error("最大试验数必须是 1–100 之间的整数。");
  }
  if (!Number.isInteger(iterations) || iterations < 1 || iterations > 1000000) {
    throw new Error("每次求解迭代必须是 1–1,000,000 之间的整数。");
  }
  const notes = elements.v3RevisionNotes.value.trim();
  const changed = variables.some((variable) =>
    variable.minimum !== variable.originals.minimum ||
    variable.maximum !== variable.originals.maximum ||
    variable.initial_value !== variable.originals.initial_value
  ) || maxTrials !== Number(elements.v3RevisionTrials.dataset.originalValue)
    || iterations !== Number(elements.v3RevisionIterations.dataset.originalValue)
    || Boolean(notes);
  if (!changed) throw new Error("尚未修改任何参数。请调整数值或填写其他修改要求。");
  const payload = {
    action: "revise_agent_v3_plan",
    preserve_unspecified_settings: true,
    variables: variables.map(({ originals, ...variable }) => variable),
    termination: { max_trials: maxTrials },
    solver_requirements: { iterations },
    user_notes: notes || null,
  };
  return {
    summary: `修改 V3 方案：${variables.map((variable) => `${variable.id}=${variable.minimum}…${variable.maximum} ${variable.unit}`).join("；")}；${maxTrials} trials；${iterations} iterations`,
    message: [
      "请修改当前已冻结的 Fluent Agent V3 实验方案。",
      "根据下面的结构化修订请求生成新的 ResolvedTaskObject，重新执行变量分类、MappingSpec 校验与 Reviewer；未提及的设置保持不变。",
      "不要执行实验，完成后停在等待人工审批状态；旧审批不得复用。",
      JSON.stringify(payload, null, 2),
    ].join("\n"),
  };
}

function setV3RevisionOpen(open, task = null) {
  v3RevisionOpen = open;
  elements.v3RevisionPanel.hidden = !open;
  if (open && task) {
    populateV3RevisionEditor(task);
    elements.v3RevisionVariables.querySelector("input")?.focus();
  }
  elements.runButton.disabled = elements.runButton.disabled || open || v3RevisionPending;
  elements.v3EditPlan.setAttribute("aria-expanded", String(open));
}

function renderAgentV3(state) {
  const graph = state.agent?.state || null;
  const attempt = state.agent?.attempt || null;
  const attemptActive = ["queued", "running", "cancelling"].includes(attempt?.status);
  if (attemptActive) activeAttemptId = attempt.attempt_id;
  const status = attemptActive ? (attempt.graph_status || attempt.status) : (graph?.status || attempt?.status || "not_started");
  const statusLabels = {
    not_started: "等待任务", idle: "等待任务", parsing: "理解目标",
    needs_information: "需要补充", classifying: "识别变量", designing_mapping: "设计映射",
    reviewing_mapping: "修订映射",
    human_review_required: "需要人工检查", awaiting_approval: "等待批准",
    ready_to_run: "已批准", geometry_unsupported: "几何能力不足",
    running: "执行中", completed: "已完成", failed: "规划失败", timed_out: "规划超时",
    cancelled: "已取消", interrupted: "已中断", stale_response_discarded: "任务已变化",
  };
  const nodeLabels = {
    task_parser_agent: "解析任务", task_schema_validator: "校验任务", variable_classifier_agent: "匹配能力",
    classification_validator: "校验分类", mapping_designer_agent: "设计映射", mapping_spec_validator: "验证映射",
    mapping_reviewer_agent: "自动修复", resolved_task_compiler: "冻结方案", human_approval_gate: "等待审批",
  };
  elements.agentV3Status.textContent = statusLabels[status] || status;
  elements.agentV3Status.classList.toggle("approved", ["ready_to_run", "completed"].includes(status));
  elements.agentV3Status.classList.toggle("failed", ["geometry_unsupported", "human_review_required", "failed", "timed_out", "cancelled", "interrupted"].includes(status));
  const elapsed = attempt?.started_at ? Math.max(0, Math.round((Date.now() - Date.parse(attempt.started_at)) / 1000)) : 0;
  const repairedCount = (graph?.issue_history || []).filter((issue) => issue.status === "resolved").length;
  elements.agentProgressLabel.textContent = attemptActive
    ? `${nodeLabels[attempt.current_node] || statusLabels[status] || "规划中"} · ${elapsed}s`
    : graph ? `当前阶段 · ${statusLabels[status] || status}${repairedCount ? ` · 已修复 ${repairedCount} 项` : ""}` : "尚未开始";
  elements.agentV3Message.textContent = attemptActive
    ? "规划正在后台执行。离开页面不会中止；可以在此取消。"
    : graph?.agent_message || attempt?.error || "在“任务对话”中提交研究目标后，这里会显示结构化任务、变量分类和映射审查结果。";
  elements.agentAttemptCancel.hidden = !attemptActive;
  elements.agentAttemptRetry.hidden = !["failed", "timed_out", "cancelled", "interrupted"].includes(attempt?.status);

  const questions = graph?.clarification_questions || [];
  elements.agentV3Questions.hidden = !questions.length;
  elements.agentV3Questions.textContent = questions.length ? `需要补充：${questions.join("；")}` : "";
  const validationErrors = graph?.validation_errors || [];
  const reviewIssues = graph?.mapping_review_issues || [];
  const structuredIssues = (graph?.active_issues || []).map((issue) => issue.expected || issue.code).filter(Boolean);
  const errors = structuredIssues.length ? structuredIssues : validationErrors.length ? validationErrors : reviewIssues;
  elements.agentV3Errors.hidden = !errors.length;
  elements.agentV3Errors.textContent = errors.length ? `Mapping Reviewer 修订问题：${errors.join("；")}` : "";
  elements.agentV3Task.textContent = prettyStructured(graph?.task_object, "等待自然语言任务");
  elements.agentV3Mappings.textContent = prettyStructured(graph?.mapping_specs, "尚无代理映射");
  elements.agentV3Resolved.textContent = prettyStructured(graph?.resolved_task, "审批前将在此显示最终冻结对象");

  const task = graph?.task_object;
  const objective = task?.objective;
  if (task?.variables?.length) {
    const semanticLabels = task.variables.map((variable) => variable.name || variable.id);
    elements.projectParameterLabel.textContent = semanticLabels.join(" × ");
    elements.monitorTitle.textContent = `${semanticLabels.join(" + ")}优化`;
  }
  replaceSummary(elements.taskOverview, task ? [
    { label: "问题", value: task.research_question },
    { label: "目标", value: `${objective?.direction === "maximize" ? "最大化" : "最小化"} ${objective?.semantic_metric || "—"} · ${objective?.location || "—"}` },
    { label: "固定条件", value: (task.fixed_conditions || []).length
      ? task.fixed_conditions.map((item) => `${item.name} ${formatNumber(item.value, 4)} ${item.unit}`).join("；")
      : (task.preserved_conditions || []).join("；") || "未声明" },
    { label: "预算", value: `${task.termination?.max_trials || "—"} trials · ${task.solver_requirements?.iterations || "—"} iterations` },
  ] : [], "等待 Agent 解析研究目标。");

  elements.agentV3Bindings.replaceChildren();
  const bindings = graph?.variable_bindings || [];
  if (!bindings.length) {
    const empty = document.createElement("p");
    empty.textContent = "尚无分类结果";
    elements.agentV3Bindings.append(empty);
  }
  bindings.forEach((binding) => {
    const item = document.createElement("div");
    item.className = "agent-v3-binding";
    const title = document.createElement("strong");
    title.textContent = binding.variable_id;
    const badge = document.createElement("span");
    badge.className = `classification-badge ${binding.classification === "GEOMETRY_UNSUPPORTED" ? "geometry" : ""}`;
    badge.textContent = binding.classification;
    title.append(badge);
    const detail = document.createElement("small");
    const parameters = (binding.candidate_parameter_ids || []).join(", ") || "无原生参数";
    detail.textContent = `Capability: ${binding.selected_capability_id || "无"} · Fluent IDs: ${parameters} · confidence: ${binding.confidence}`;
    const reason = document.createElement("small");
    reason.textContent = binding.classification_reason;
    item.append(title, detail, reason);
    elements.agentV3Bindings.append(item);
  });

  const mappings = graph?.mapping_specs || [];
  const hasMappedProxy = bindings.some((binding) => binding.classification === "MAPPED_PROXY");
  replaceSummary(elements.mappingOverview, mappings.map((mapping) => ({
    label: mapping.source_variables?.join(" + ") || mapping.mapping_id,
    value: `→ ${(mapping.selected_fluent_parameter_ids || []).join(", ")} · 置信度 ${Math.round(Number(mapping.confidence || 0) * 100)}%`,
  })), bindings.length && !mappings.length
    ? (hasMappedProxy ? "代理变量的映射尚未通过校验。" : "变量可直接落到 Fluent，无需代理映射。")
    : "尚无映射验证。");

  const recommendation = graph?.geometry_recommendations?.[0] || null;
  const geometryCard = elements.geometryOverview.closest(".geometry-recommendation-card");
  if (geometryCard) geometryCard.hidden = !recommendation;
  elements.geometryRecommendation.textContent = prettyStructured(
    recommendation,
    "存在通过独立复算的代理最优解后，将显示 GeometryRecommendation。",
  );
  replaceSummary(elements.geometryOverview, recommendation ? [
    { label: recommendation.recommended_geometry_parameter, value: `${formatNumber(recommendation.recommended_geometry_value, 4)} ${recommendation.unit || ""}` },
    { label: "置信度", value: `${Math.round(Number(recommendation.confidence || 0) * 100)}% · 需要几何复核` },
  ] : [], graph?.geometry_unsupported?.length ? `当前 Case 不支持：${graph.geometry_unsupported.join("、")}` : "等待几何类变量或优化结果。");

  const frozenTask = graph?.resolved_task?.task || null;
  if (frozenTask?.termination?.max_trials) {
    elements.targetTrials.value = frozenTask.termination.max_trials;
    elements.budgetTrials.textContent = frozenTask.termination.max_trials;
  }
  if (frozenTask?.solver_requirements?.iterations) elements.iterations.value = frozenTask.solver_requirements.iterations;
  const v3Mode = state.task?.planning_mode === "agent_v3";
  const legacyModeLocked = !state.task?.planning_mode && Boolean(graph?.task_object || graph?.resolved_task);
  const hasFrozenTask = Boolean(frozenTask);
  const resolvedSignature = graph?.resolved_task ? JSON.stringify(graph.resolved_task) : null;
  if (hasFrozenTask && resolvedSignature !== renderedResolvedSignature) {
    renderedResolvedSignature = resolvedSignature;
    renderV3PlanSnapshot(frozenTask);
  }
  elements.legacyPlanEditor.hidden = v3Mode || legacyModeLocked;
  elements.legacyPlanEditor.querySelectorAll("input, select, button").forEach((control) => { control.disabled = v3Mode || legacyModeLocked; });
  elements.v3PlanSnapshot.hidden = !hasFrozenTask;
  elements.advancedSettings.classList.toggle("is-frozen", hasFrozenTask);
  [elements.caseFile, elements.endpoint, elements.targetTrials, elements.iterations].forEach((control) => {
    control.readOnly = control === elements.caseFile || v3Mode || legacyModeLocked;
    control.setAttribute("aria-readonly", String(control.readOnly));
  });
  const directStatus = state.direct_run?.status || "idle";
  const busy = state.job.status === "running" || directStatus === "running";
  elements.v3EditPlan.disabled = !v3Mode || !hasFrozenTask || !canMutate(state) || v3RevisionPending;
  elements.v3RevisionSubmit.disabled = !canMutate(state) || v3RevisionPending;
  elements.v3RevisionCancel.disabled = v3RevisionPending;
  elements.runButton.disabled = elements.runButton.disabled || v3RevisionOpen || v3RevisionPending;
  if (v3RevisionPending) {
    elements.approvalBadge.textContent = "正在重新规划";
    elements.approvalBadge.classList.remove("approved");
    elements.runButtonLabel.textContent = "等待新方案";
  } else if (hasFrozenTask && !busy) {
    elements.runButtonLabel.textContent = "批准冻结方案并开始实验";
  }
  if (v3Mode && state.server.can_control && !busy) {
    elements.formNote.textContent = v3RevisionOpen
      ? "正在编辑修订请求。提交后会重新规划；取消后才能批准当前冻结方案。"
      : hasFrozenTask
        ? "运行采用当前确认的执行方案和实际搜索范围。修改条件后，需要重新生成先验并批准运行。"
        : "Agent V3 正在形成结构化方案；补充信息并等待校验完成后才能审批。";
  }
  if (!v3Mode) {
    renderedResolvedSignature = null;
    v3RevisionOpen = false;
    v3RevisionPending = false;
    elements.v3RevisionPanel.hidden = true;
  }
  elements.planModeNote.textContent = legacyModeLocked
    ? "这是升级前创建的只读历史任务。为避免猜测审批模式，请新建任务后再规划或执行。"
    : v3Mode
    ? (hasFrozenTask
      ? "系统已从目标和模型整理出以下条件。请核对，有误时修改数值或通过对话纠正。"
      : "系统正在从任务与模型整理条件；需补充的问题会显示在任务对话中。")
    : "以下参数来自模型目录。可直接核对，也可以返回任务对话说明想改变什么、想达到什么目标。";
}

function displayValue(value) {
  if (value == null || value === "") return "未提供";
  if (typeof value === "boolean") return value ? "是" : "否";
  if (Array.isArray(value)) return value.map(displayValue).join("；") || "未提供";
  if (typeof value === "object") return Object.entries(value).map(([key, item]) => `${key}：${displayValue(item)}`).join("；");
  return String(value);
}

function makeText(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
}

function renderConversation(state) {
  const graph = state.agent?.state || {};
  const serverMessages = (graph.messages || []).filter((item) => ["user", "assistant"].includes(item.role));
  const serverText = new Set(serverMessages.map((item) => `${item.role}:${item.content}`));
  localMessages = localMessages.filter((item) => !serverText.has(`${item.role}:${item.content}`));
  const messages = [...serverMessages, ...localMessages];
  const signature = JSON.stringify(messages);
  if (signature !== conversationSignature) {
    elements.agentThread.querySelectorAll("[data-conversation-message]").forEach((node) => node.remove());
    messages.forEach((item) => appendConversationMessage(item.content, item.role === "user", item.at));
    conversationSignature = signature;
  }
  const hasConversation = messages.some((item) => item.role === "user") || Boolean(graph.task_object) || conversationSubmitting;
  if ($("#goal-composer")) $("#goal-composer").hidden = hasConversation;
  elements.agentForm.hidden = !hasConversation;
  elements.agentResult.hidden = !computingIsActive(state) && !(state.trials || []).length && !state.direct_run?.result;
  const status = elements.agentProgressLabel.textContent;
  if (elements.conversationStatus) elements.conversationStatus.textContent = !state.server.can_control
    ? "当前为只读视图，可查看任务与模型条件"
    : planningIsActive(state) ? status
    : priorIsActive(state) ? "正在推理先验范围，请稍候"
    : graph.status === "needs_information" ? `需要补充：${(graph.clarification_questions || []).join("；")}`
    : graph.resolved_task ? "任务已整理，接下来核对模型条件"
    : "说出想改变什么，以及希望达到的目标";
}

function appendConversationMessage(text, user = false, at = null) {
  const article = document.createElement("article");
  article.className = `agent-message ${user ? "user" : ""}`;
  article.dataset.conversationMessage = "true";
  const body = document.createElement("div");
  const stamp = at && Number.isFinite(Date.parse(at))
    ? new Date(at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })
    : user ? "你的描述" : "任务助手";
  body.append(makeText("p", String(text || "")), makeText("time", stamp));
  article.append(makeText("span", user ? "你" : "V"), body);
  elements.agentThread.append(article);
  elements.agentThread.scrollTop = elements.agentThread.scrollHeight;
}

function appendConditionGroup(container, title, rows) {
  if (!rows?.length) return;
  const group = document.createElement("section");
  group.className = "condition-group";
  group.append(makeText("h3", title));
  rows.forEach((item) => {
    const row = document.createElement("div");
    row.className = "condition-fact";
    row.append(makeText("span", item.label), makeText("strong", item.value));
    if (item.source) row.append(makeText("small", item.source));
    group.append(row);
  });
  container.append(group);
}

function rangeBounds(range) {
  if (!range || range.lower == null || range.upper == null) return null;
  if ([range.lower, range.upper].some((value) => typeof value === "boolean" || (typeof value === "string" && !value.trim()))) return null;
  const lower = Number(range.lower), upper = Number(range.upper);
  return Number.isFinite(lower) && Number.isFinite(upper) && lower <= upper ? { lower, upper } : null;
}

function rangeLabel(range, unit) {
  const bounds = rangeBounds(range);
  return bounds ? `${bounds.lower} ～ ${bounds.upper}${unit ? ` ${unit}` : ""}` : "未提供";
}

function renderPriorRange(item) {
  const card = document.createElement("article");
  card.className = "prior-range-card";
  const heading = document.createElement("div");
  heading.className = "prior-range-heading";
  heading.append(makeText("h3", item.label || item.variable || "参数"));
  const feasible = rangeBounds(item.feasible_range);
  const recommended = rangeBounds(item.recommended_range);
  const highPotential = rangeBounds(item.high_potential_range);
  const search = rangeBounds(item.search_range);
  const narrower = feasible && recommended && (recommended.lower > feasible.lower || recommended.upper < feasible.upper);
  heading.append(makeText("span", !feasible ? "范围待补充" : narrower ? "有建议探索范围" : "保留完整可行范围", "range-status"));
  card.append(heading);
  if (item.current_value != null) card.append(makeText("p", `当前值 ${displayValue(item.current_value)} ${item.unit || ""}`, "range-current-value"));
  const visual = document.createElement("div");
  visual.className = "range-visual";
  const categories = [["可行范围", feasible, "feasible"], ["建议探索范围", recommended, "recommended"], ["高潜力范围", highPotential, "high-potential"], ["实际搜索范围", search, "search"]];
  categories.forEach(([label, range, style]) => {
    const row = document.createElement("div");
    row.className = "range-values";
    row.append(makeText("span", label));
    const track = document.createElement("div");
    track.className = "range-track";
    track.setAttribute("aria-hidden", "true");
    if (feasible && range) {
      const total = feasible.upper - feasible.lower;
      const left = total ? Math.max(0, Math.min(100, (range.lower - feasible.lower) / total * 100)) : 0;
      const width = total ? Math.max(0, Math.min(100 - left, (range.upper - range.lower) / total * 100)) : 100;
      const band = document.createElement("div");
      band.className = `range-band ${style}`;
      band.style.left = `${left}%`;
      band.style.width = `${width}%`;
      track.append(band);
      const current = item.current_value == null ? NaN : Number(item.current_value);
      if (total > 0 && Number.isFinite(current) && current >= feasible.lower && current <= feasible.upper) {
        const marker = document.createElement("i");
        marker.className = "range-current";
        marker.style.left = `${(current - feasible.lower) / total * 100}%`;
        track.append(marker);
      }
    }
    row.append(track, makeText("strong", style === "high-potential" && !range ? "未给出（不代表已排除任何参数值）" : rangeLabel(range, item.unit)));
    visual.append(row);
  });
  card.append(visual);
  const mode = item.application_mode || item.final_application_mode;
  if (mode) card.append(makeText("p", `Prior Mode: ${mode}`, "prior-mode"));
  if (item.evidence_status) card.append(makeText("p", `Evidence Status: ${item.evidence_status}`, "prior-evidence-status"));
  if (item.confidence != null) card.append(makeText("p", `Confidence: ${displayValue(item.confidence)}（不授予执行权限）`, "prior-confidence"));
  if (mode === "NONE") card.append(makeText("p", "现有证据不足以安全偏置搜索，保留完整可行范围。", "prior-none-notice"));
  if (item.created_before_current_task_solver_results === true) card.append(makeText("p", "本先验生成于任何当前角度仿真之前", "prior-presolve-notice"));
  card.append(makeText("p", displayValue(item.reasoning || (narrower ? "请核对下方依据和适用条件。" : "当前证据不支持进一步缩小范围。")), "prior-reason"));
  [["物理假设", item.physics_hypothesis], ["证伪判据", item.falsification_criteria], ["推理依据", item.evidence], ["适用假设", item.assumptions], ["仍缺少的信息", item.missing_information]].forEach(([label, items]) => {
    if (!items || (Array.isArray(items) && !items.length)) return;
    const detail = document.createElement("details");
    detail.className = "quiet-details prior-evidence-list";
    detail.append(makeText("summary", label));
    (Array.isArray(items) ? items : [items]).forEach((value) => detail.append(makeText("p", displayValue(value))));
    card.append(detail);
  });
  return card;
}

let genericEditorVersion = null;
let genericEditorControls = [];
function renderGenericSemanticEditor(state) {
  const section = $("#generic-semantic-review"), editor = $("#generic-semantic-editor");
  if (!section || !editor) return;
  const catalog = state.generic_prior || {};
  section.hidden = !catalog.available || Boolean(state.history?.mode === "VIEW");
  if (section.hidden) return;
  const mutable = canMutate(state) && !conditionsSubmitting && !conversationSubmitting;
  if (genericEditorVersion !== `${state.task?.id}:${catalog.model_profile_version}`) {
    genericEditorVersion = `${state.task?.id}:${catalog.model_profile_version}`;
    editor.replaceChildren(); genericEditorControls = [];
    editor.append(makeText("p", `${catalog.model_identity_status || "模型定义"} · 实际执行需要独立验证`));
    const field = (parent, label, value = "", type = "text", options = null) => {
      const wrapper = document.createElement("label"); wrapper.className = "field"; wrapper.textContent = label;
      const input = document.createElement(options ? "select" : "input");
      if (options) options.forEach(([key, text]) => { const option = document.createElement("option"); option.value = key; option.textContent = text; input.append(option); });
      else input.type = type;
      input.value = value; wrapper.append(input); parent.append(wrapper); genericEditorControls.push(input); return input;
    };
    const question = field(editor, "研究目标", state.conditions?.research_question || "");
    const variablesBox = document.createElement("div"); variablesBox.className = "overview-grid"; editor.append(variablesBox);
    const categories = ["velocity", "temperature", "pressure", "mass_flow", "heat_flux", "material_property", "geometric_parameter", "boundary_direction", "custom_parameter"];
    const rows = [];
    const addVariable = (saved = null) => {
      const card = document.createElement("article"); variablesBox.append(card);
      const select = field(card, "模型参数", "custom", "text", [["custom", "自定义参数"], ...(catalog.variables || []).map(v => [v.variable_id, `${v.label} · ${v.unit} · ${v.mutation_capability}`])]);
      const id = field(card, "变量标识", "");
      const category = field(card, "物理类型", "custom_parameter", "text", categories.map(c => [c, c]));
      const unit = field(card, "单位", "");
      const meaning = field(card, "变量含义与作用位置", "");
      const semanticKeys = field(card, "知识库语义别名（可选，逗号分隔）", "");
      const low = field(card, "已批准工程下限", "", "number"), high = field(card, "已批准工程上限", "", "number");
      if (saved) {
        select.value = (catalog.variables || []).some(v => v.variable_id === saved.variable_id) ? saved.variable_id : "custom";
        id.value = saved.variable_id; category.value = saved.category; unit.value = saved.unit; meaning.value = saved.semantic_meaning;
        semanticKeys.value = (saved.semantic_keys || []).join(",");
        low.value = saved.allowed_range?.lower ?? ""; high.value = saved.allowed_range?.upper ?? "";
      }
      select.addEventListener("change", () => { const d = (catalog.variables || []).find(v => v.variable_id === select.value); if (d) { id.value = d.variable_id; category.value = d.category; unit.value = d.unit; meaning.value = d.semantic_meaning; } });
      rows.push({select, id, category, unit, meaning, semanticKeys, low, high});
    };
    const savedConditions = state.conditions?.planning_mode === "generic_semantic" ? state.conditions : null;
    if (savedConditions?.variables?.length) savedConditions.variables.forEach(addVariable); else addVariable();
    const add = document.createElement("button"); add.type = "button"; add.textContent = "添加设计变量"; add.addEventListener("click", () => addVariable()); editor.append(add); genericEditorControls.push(add);
    const objectiveSelect = field(editor, "已发现的目标报告", "custom", "text", [["custom", "自定义目标"], ...(catalog.objectives || []).map(o => [o.objective_id, o.objective_id])]);
    const objectiveId = field(editor, "目标标识", ""), objectiveMeaning = field(editor, "目标统计、区域与物理含义", "");
    const objectiveCategory = field(editor, "目标物理类型", "temperature"), objectiveUnit = field(editor, "目标单位", "K");
    const direction = field(editor, "优化方向", "minimize", "text", [["minimize", "最小化"], ["maximize", "最大化"]]);
    objectiveSelect.addEventListener("change", () => { const o = (catalog.objectives || []).find(o => o.objective_id === objectiveSelect.value); if (o) { objectiveId.value = o.objective_id; objectiveMeaning.value = o.semantic_meaning; objectiveCategory.value = o.category; objectiveUnit.value = o.unit; } });
    const fixed = field(editor, "保持不变的条件（逗号分隔）", "");
    if (savedConditions?.objective) {
      const saved = savedConditions.objective;
      objectiveSelect.value = (catalog.objectives || []).some(o => o.objective_id === saved.objective_id) ? saved.objective_id : "custom";
      objectiveId.value = saved.objective_id; objectiveMeaning.value = saved.semantic_meaning;
      objectiveCategory.value = saved.category; objectiveUnit.value = saved.unit; direction.value = saved.direction;
      fixed.value = (savedConditions.preserved_conditions || []).join(",");
    }
    const confirm = document.createElement("button"); confirm.type = "button"; confirm.textContent = "确认变量、目标与范围"; genericEditorControls.push(confirm); editor.append(confirm);
    confirm.addEventListener("click", async () => {
      if (!canMutate(lastState) || conditionsSubmitting) return;
      try {
        if (rows.some(r => !r.low.value.trim() || !r.high.value.trim())) throw new Error("请填写每个变量的工程上下限。");
        conditionsSubmitting = true;
        await postJson("/api/conditions/semantic-confirm", {model_profile_version: catalog.model_profile_version,
          research_question: question.value, explicit_confirmation: true,
          variables: rows.map(r => ({variable_id:r.id.value, label:r.id.value, category:r.category.value,
            unit:r.unit.value, semantic_meaning:r.meaning.value,
            semantic_keys:r.semanticKeys.value.split(/[,，]/).map(s => s.trim()).filter(Boolean),
            allowed_range:{lower:Number(r.low.value), upper:Number(r.high.value), unit:r.unit.value}})),
          objective:{objective_id:objectiveId.value, semantic_meaning:objectiveMeaning.value, category:objectiveCategory.value, unit:objectiveUnit.value, direction:direction.value},
          fixed_conditions:fixed.value.split(/[,，]/).map(s => s.trim()).filter(Boolean), constraints:[]}, "语义条件确认失败");
        $("#generic-semantic-error").textContent = ""; switchView("prior");
      } catch (error) { $("#generic-semantic-error").textContent = error.message; }
      finally { conditionsSubmitting = false; await refresh(true); }
    });
  }
  genericEditorControls.forEach(control => { control.disabled = !mutable; });
}

function renderConditionsAndPrior(state) {
  renderGenericSemanticEditor(state);
  renderEffusionAdmission(state);
  if (!elements.conditionsContent || !elements.priorContent) return;
  const conditions = state.conditions || {};
  const prior = state.prior || {};
  const mutable = canMutate(state) && !conversationSubmitting && !conditionsSubmitting;
  const edited = manualDirty || modelSelectionDirty || v3RevisionOpen || v3RevisionPending;
  const confirmed = conditions.status === "confirmed" && !edited;
  const ready = prior.status === "ready" && confirmed && Boolean(prior.version) && prior.conditions_fingerprint === conditions.fingerprint;
  const signature = JSON.stringify(conditions);
  if (signature !== conditionsSignature) {
    conditionsSignature = signature;
    elements.conditionsContent.replaceChildren();
    appendConditionGroup(elements.conditionsContent, "模型自动带出的事实", (conditions.facts || []).map((fact) => ({
      label: fact.label || "模型条件", value: `${displayValue(fact.value)}${fact.unit ? ` ${fact.unit}` : ""}`,
      source: fact.source_label || ({ case_scan: "来自模型扫描", task: "来自任务描述" })[fact.source] || fact.source || "模型记录",
    })));
    appendConditionGroup(elements.conditionsContent, "已识别的固定条件", (conditions.fixed_conditions || []).map((fact) => ({
      label: fact.name || fact.id || "固定条件", value: `${displayValue(fact.value)}${fact.unit ? ` ${fact.unit}` : ""}`,
      source: "当前任务记录；有误时可通过对话纠正",
    })));
    appendConditionGroup(elements.conditionsContent, "约束", (conditions.constraints || []).map((item) => ({ label: item.name || item.id || "约束", value: displayValue(item) })));
    appendConditionGroup(elements.conditionsContent, "设计变量与映射", (conditions.variables || []).map((item) => ({
      label: item.name || item.label || item.id || "设计变量",
      value: displayValue({scope: item.scope, mapping: item.mapping_id || item.mapping,
        mapping_verification: item.mapping_verification, feasible_range: item.feasible_range || item.allowed_range || {lower: item.minimum, upper: item.maximum}, unit: item.unit}),
      source: "映射识别不等于执行批准；以服务器门禁为准",
    })));
    if (conditions.objective) appendConditionGroup(elements.conditionsContent, "目标", [{label: "Objective", value: displayValue(conditions.objective)}]);
    appendConditionGroup(elements.conditionsContent, "保持不变", (conditions.preserved_conditions || []).map((item) => ({ label: "保留条件", value: displayValue(item), source: "来自任务描述；有误时可通过对话纠正" })));
    appendConditionGroup(elements.conditionsContent, "待确认的假设", (conditions.assumptions || []).map((item) => ({ label: "假设", value: displayValue(item) })));
    appendConditionGroup(elements.conditionsContent, "仍需补充", (conditions.missing_information || []).map((item) => ({ label: "缺失信息", value: displayValue(item) })));
    if (!elements.conditionsContent.children.length) elements.conditionsContent.append(makeText("p", "关联模型并描述目标后，系统会自动整理条件。", "empty-state"));
  }
  const manualCandidate = state.task?.planning_mode !== "agent_v3" && Boolean(state.model?.profile) && manualDirty;
  elements.confirmConditions.disabled = !mutable || modelSelectionDirty || (!manualCandidate && (conditions.can_confirm === false || conditions.status === "blocked")) || !conditions.fingerprint || v3RevisionOpen || v3RevisionPending;
  elements.confirmConditions.textContent = confirmed ? "条件已确认 · 查看先验范围 →" : conditionsSubmitting ? "正在确认…" : "确认这些条件 →";
  elements.conditionsNote.textContent = modelSelectionDirty ? "模型选择已有更改，请回到任务对话分析所选模型。"
    : edited ? "条件或计算设置尚未保存，旧先验已标记为待更新。"
    : confirmed ? "已确认当前条件；之后的修改将使先验和执行批准失效。"
    : conditions.status === "stale" ? "任务条件已改变，请重新确认后更新先验。"
    : conditions.status === "blocked" ? "请先完成任务描述、模型解析和方案校验。"
    : "核对模型事实与任务理解，有误可返回对话纠正，无需重新填写全部条件。";
  const labels = { not_generated: "待生成", generating: "推理中", ready: "可审阅", stale: "待更新", failed: "生成失败" };
  elements.priorStatus.textContent = edited ? "待更新" : labels[prior.status] || "待生成";
  elements.priorStatus.classList.toggle("failed", prior.status === "failed");
  elements.priorStatus.classList.toggle("approved", ready);
  elements.priorSummary.textContent = edited ? "当前条件已有修改，先保存并确认条件，再重新生成先验范围。"
    : prior.status === "generating" ? "正在根据已确认事实与经验推理。此步骤不启动 Fluent 计算，可离开页面后返回。"
    : prior.status === "stale" || (prior.status === "ready" && !ready) ? "这些范围对应较早的条件，仅供查看；请确认当前条件后重新生成。"
    : prior.summary ? displayValue(prior.summary)
    : "先确认模型条件，再查看事实和经验能够支持多大的参数范围。依据不足时保留完整可行范围。";
  elements.generatePrior.disabled = !mutable || !confirmed;
  elements.generatePrior.hidden = prior.status === "ready" || prior.status === "stale";
  elements.generatePrior.textContent = prior.status === "failed" ? "重新生成先验范围" : priorIsActive(state) ? "正在推理…" : "生成先验范围";
  elements.priorRefresh.hidden = !["ready", "stale"].includes(prior.status);
  elements.priorRefresh.disabled = !mutable || !confirmed;
  if (prior.error) elements.priorError.textContent = displayValue(prior.error);
  const currentPriorSignature = JSON.stringify({prior, approval: state.approval});
  if (priorSignature !== currentPriorSignature) {
    priorSignature = currentPriorSignature;
    if (prior.status === "ready" && !prior.error) elements.priorError.textContent = "";
    elements.priorContent.replaceChildren();
    (prior.ranges || []).forEach((item) => elements.priorContent.append(renderPriorRange(item)));
    if (prior.physics_features) appendConditionGroup(elements.priorContent, "关键物理特征", Object.entries(prior.physics_features.features || {}).map(([name, f]) => ({label:name, value:f.value === null ? "UNKNOWN" : `${displayValue(f.value)} ${f.unit || ""}`, source: `${f.verification} · ${(f.missing_information || []).join("；")}`})));
    if (prior.relation_applicability) appendConditionGroup(elements.priorContent, "物理证据与适用性", prior.relation_applicability.map(e => ({label:e.evidence_id || e.relation?.relation_id || "关系", value:displayValue(e.applicability), source:displayValue(e.source || e.relation?.source_reference)})));
    if (prior.execution_gate) appendConditionGroup(elements.priorContent, "执行能力", [{label:"执行准备", value:prior.execution_ready ? "READY" : "未通过独立执行验证", source:displayValue(prior.execution_gate.capabilities)}]);
    (prior.ranges || []).forEach(item => { if (item.predicted_trend) appendConditionGroup(elements.priorContent, item.label || item.variable, [{label:"预测趋势", value:item.predicted_trend}, {label:"物理假设", value:item.physical_hypothesis}, {label:"执行能力", value:item.mutation_capability}]); });
    if (!(prior.ranges || []).length) elements.priorContent.append(makeText("p", prior.status === "generating" ? "先验推理进行中…" : "尚无先验范围。", "empty-state"));
    if (prior.initial_points?.length) {
      const points = document.createElement("section");
      points.className = "prior-initial-points";
      points.append(makeText("h3", "建议初始组合"), makeText("p", prior.initial_points_applied ? "已应用到本次采样配置。" : "这些组合仅供审阅；当前采样配置尚未采用。"));
      prior.initial_points.forEach((point) => points.append(makeText("p", displayValue(point))));
      elements.priorContent.append(points);
    }
    elements.priorEvidence.replaceChildren();
    elements.priorEvidence.append(makeText("p", prior.ranges?.length
      ? "先验描述参数搜索范围，不代表已计算出的性能结果。实际搜索范围以上方记录为准，实验结果将在求解后呈现。"
      : "推理依据将在生成后列出，缺失依据不会被自动补成确定结论。"));
    if (prior.origin) elements.priorEvidence.append(makeText("small", `来源：${({ conservative_bound_summary: "已确认的任务边界（保守保留）", runtime_prior_from_confirmed_scan: "模型事实与先验推理" })[prior.origin] || displayValue(prior.origin)}`));
    const receipt = state.approval?.record;
    if (ready && state.approval?.status === "approved" && receipt?.approval_scope === "SEMANTIC_PRIOR_ONLY") {
      elements.priorEvidence.append(makeText("h3", "语义先验已冻结"));
      elements.priorEvidence.append(makeText("p", `Frozen Prior: ${receipt.frozen_prior_id}`));
      elements.priorEvidence.append(makeText("p", `Digest: ${receipt.fingerprint}`));
      elements.priorEvidence.append(makeText("p", "批准范围：仅语义先验；实际执行需要独立验证。"));
    }
  }
  elements.runButton.disabled = elements.runButton.disabled || !ready || edited || conditionsSubmitting || priorSubmitting;
  if (!computingIsActive(state) && !submitting && !ready) elements.runButtonLabel.textContent = priorIsActive(state) ? "等待先验推理完成" : !confirmed ? "先确认条件" : "先生成并审阅先验范围";
}

function taskActionUrl(action, legacy) {
  return lastState?.lifecycle ? `/api/tasks/${encodeURIComponent(lastState.lifecycle.task_id)}/${action}` : legacy;
}

function renderLifecycle(state) {
  const lifecycle = state.lifecycle;
  if (!lifecycle) return;
  const actions = { ...(lifecycle.available_actions || {}) };
  const semanticOnly = state.prior?.approval_scope === "SEMANTIC_PRIOR_ONLY" || state.effusion_admission?.semantic_prior?.approval_scope === "SEMANTIC_PRIOR_ONLY";
  if (semanticOnly) { actions.start_campaign = false; actions.prepare_execution = false; }
  const modelReady = Boolean(state.model?.profile);
  const localPending = submitting || scanSubmitting || conditionsSubmitting || priorSubmitting || modelSelectionDirty || manualDirty || v3RevisionOpen || v3RevisionPending;
  const rules = { "analyze-model":"select_model", "force-analyze":"select_model", "save-ranges":"save_ranges", "generate-plan":"submit_intent",
    "confirm-conditions":"confirm_conditions", "generate-prior":"generate_prior", "prior-refresh":"generate_prior",
    "approve-prior":"approve_prior", "prepare-execution":"prepare_execution", "run-button":"start_campaign" };
  Object.entries(rules).forEach(([id, action]) => {
    const node = $(`#${id}`);
    if (node) node.disabled = !connectionAvailable || !actions[action] || (localPending && !["analyze-model","force-analyze"].includes(id));
  });
  $("#save-ranges").title = modelReady ? "保存后需重新确认条件与先验" : "请先选择并解析 Fluent 模型";
  const empty = $("#conditions-empty");
  if (empty) empty.hidden = modelReady;
  if (!modelReady) {
    $("#legacy-plan-editor").hidden = true;
    $("#agent-v3-card").hidden = true;
    $("#task-overview").textContent = "尚未生成条件";
    elements.conditionsContent.replaceChildren(makeText("p", "尚未生成条件", "empty-state"));
  } else $("#agent-v3-card").hidden = false;
  $("#approve-prior").hidden = !actions.approve_prior;
  $("#approve-prior").textContent = state.prior?.approval_scope === "SEMANTIC_PRIOR_ONLY" ? "确认并冻结语义先验" : "审批先验与执行配置";
  $("#prepare-execution").hidden = !actions.prepare_execution;
  if (actions.start_campaign) elements.runButtonLabel.textContent = "开始实验";
  else if (actions.approve_prior) elements.runButtonLabel.textContent = "先审批先验与执行配置";
  $("#lifecycle-status").textContent = lifecycle.stage;
  $("#result-status").textContent = lifecycle.result_state;
  $("#result-lineage").textContent = JSON.stringify({ task_id:lifecycle.task_id, case_sha256:lifecycle.case_sha256,
    data_sha256:lifecycle.data_sha256, model_profile_id:lifecycle.model_profile_id, prior_id:lifecycle.prior_id,
    frozen_prior_id:lifecycle.frozen_prior_id, execution_binding_id:lifecycle.execution_binding_id,
    optimization_task_id:lifecycle.optimization_task_id, campaign_id:lifecycle.campaign_id,
    user_intent_id:lifecycle.user_intent_id, conditions_digest:lifecycle.conditions_digest,
    prior_version:lifecycle.prior_version, prior_mode:lifecycle.prior_mode, approval_id:lifecycle.approval_id,
    approval_status:lifecycle.approval_status, task_version:lifecycle.task_version,
    best_trial:lifecycle.best_trial, verification_state:lifecycle.verification_state,
    lineage_scope:lifecycle.lineage_scope, execution_authority_available:lifecycle.execution_authority_available }, null, 2);
  $("#monitor-details").textContent = JSON.stringify({ stage:lifecycle.stage, trial_summary:lifecycle.trial_summary,
    jobs:state.execution_jobs || [], last_error:lifecycle.last_error }, null, 2);
  $("#contour-notice").textContent = "当前运行未生成云图";
  if (state.history) {
    $("#prior-status").textContent = `${lifecycle.prior_mode || "未生成"} · 历史记录`;
    if (lifecycle.prior_mode) $("#prior-summary").textContent = `历史先验 ${lifecycle.prior_mode} · 原审批与冻结记录仅供查看`;
    if (lifecycle.last_error) $("#history-error").textContent = `${lifecycle.last_error.code}：${lifecycle.last_error.message}`;
  }
  if (lifecycle.stage === "STALE") {
    elements.conditionsNote.textContent = `条件已修改，需要重新生成先验。${lifecycle.stale_reason || "请先重新确认条件。"}`;
  }
  if (lifecycle.stage === "BEST_VERIFYING") {
    elements.progressCaption.textContent = "候选已完成，正在从受保护基线独立复算";
    elements.verificationTitle.textContent = "样本最佳点正在独立复算";
    elements.verificationDetail.textContent = "独立复算尚未完成，当前状态为 BEST_OBSERVED。";
  }
  if (state.prior?.origin === "formal_pre_simulation_workflow" && state.summary?.best_params) {
    elements.resultInsight.textContent = `本轮已采样点中的最佳组合为 ${formatParameterCombination(state.summary.best_params)}。这是入口方向参数的结果；只代表本轮已评估的可行样本。`;
  }
  const req = state.model_preset?.solver_requirements;
  $("#model-preset").textContent = req ? `模型共用 Solver Preset：基础 ${req.iterations} 次，扩展 ${req.iteration_extension_policy?.extension_iterations || 0} 次，上限 ${req.iteration_extension_policy?.maximum_iterations || req.iterations} 次。\n${JSON.stringify(req, null, 2)}` : "";
  if (state.summary?.verification) {
    const v = state.summary.verification;
    const unit = v.objective_unit || state.trials?.[0]?.objective_unit || "";
    elements.resultObjectiveUnit.textContent = unit ? ` ${unit}` : "";
    elements.verificationDetail.textContent = `原目标 ${v.reference_objective} ${unit} · 复算 ${v.verification_objective} ${unit} · 差值 ${v.absolute_difference} ${unit} · 允许差 ${v.allowed_difference} ${unit} · Gate ${v.gate?.status || "UNKNOWN"}`;
  }
  const counts = lifecycle.trial_summary || {};
  const best = state.trials?.find((trial) => trial.trial_number === lifecycle.best_trial?.number);
  const candidateJob = state.execution_jobs?.find((job) => job.job_id && job.campaign_id === lifecycle.campaign_id && job.trial_id === best?.trial_id);
  const verifyJob = state.execution_jobs?.find((job) => job.job_id && job.campaign_id === lifecycle.campaign_id && job.trial_id === "independent-best-verification");
  $("#result-evaluation-details").textContent = `Campaign ${lifecycle.campaign_state} · COMPLETE ${counts.COMPLETE || 0} · FAIL ${counts.FAIL || 0} · CONSTRAINT ${counts.CONSTRAINT || 0} · ORPHANED ${counts.ORPHANED || 0}\n候选迭代 ${best?.iterations_actual ?? "—"} · 扩展 ${candidateJob?.result?.extensions_used ?? "—"}；独立复算迭代 ${verifyJob?.result?.iterations_actual ?? "—"} · 扩展 ${verifyJob?.result?.extensions_used ?? "—"}${lifecycle.lineage_scope === "HISTORICAL_RESULT" ? "\n已完成任务的历史结果；新的执行需重新读取模型，不复用旧进程授权。" : ""}`;
}

let effusionAdmissionSignature = "";
function renderEffusionAdmission(state) {
  const panel = $("#effusion-admission");
  if (!panel) return;
  const data = state.effusion_admission;
  panel.hidden = !data;
  if (!data) return;
  const signature = JSON.stringify([data.context.context_digest, data.approvals, data.native_mapping_smoke.status,
    data.native_mapping_smoke.blocking_reason, state.server?.can_control, data.integrity_verified, data.semantic_prior]);
  if (signature === effusionAdmissionSignature) return;
  effusionAdmissionSignature = signature;
  panel.replaceChildren();
  panel.append(makeText("h2", "Effusion Hole Angle · 35 holes · 正式准入"));
  panel.append(makeText("p", "NO SOLVE / NO INITIALIZE / NO ITERATE / NO OPTUNA。批准只保存准入选择，不启动求解或生成 Prior。"));
  panel.append(makeText("p", `V2 reference: ${data.references.pass_count}/5 PASS；Native mapping: ${data.native_mapping_smoke.verification_level}；Prior: ${data.semantic_prior?.status || "NOT_EVALUATED"}`));
  if (data.semantic_prior?.status === "FROZEN") {
    const prior = data.semantic_prior;
    const range = value => value ? `[${value.lower}, ${value.upper}] ${value.unit}` : "NULL";
    panel.append(makeText("h3", "Pre-Simulation Prior · 已冻结 · Prior Ready ≠ Run Enabled"));
    panel.append(makeText("p", `Feasible ${range(prior.feasible_range)}；Recommended ${range(prior.recommended_range)}；High potential ${range(prior.high_potential_range)}；Mode ${prior.application_mode}；Evidence ${prior.evidence_status}；Confidence ${prior.confidence}`));
    const warning = makeText("p", "孔角原生Tagged Face映射尚未完成验证，当前先验仅用于仿真前物理假设，暂不可启动优化。", "semantic-execution-warning");
    warning.style.backgroundColor = "#fff3cd"; warning.style.color = "#664d03";
    panel.append(warning);
    ["run-button", "direct-run-button", "prepare-execution"].forEach(id => { const node = $("#" + id); if (node) node.disabled = true; });
  }
  panel.append(makeText("p", `Native smoke status: ${data.native_mapping_smoke.status || "NOT_EXECUTED"}${data.native_mapping_smoke.blocking_reason ? "；" + data.native_mapping_smoke.blocking_reason : ""}`));
  const editable = state.server?.can_control === true && data.integrity_verified;
  const approvalError = makeText("p", "", "inline-error");
  const makeField = (container, title, control) => {
    const label = document.createElement("label"); label.className = "field";
    label.append(makeText("span", title), control); container.append(label); return control;
  };
  const input = (type, id, placeholder = "") => {
    const element = document.createElement("input"); element.type = type; element.id = id; element.placeholder = placeholder;
    element.disabled = !editable; return element;
  };
  const selector = (id, choices) => {
    const select = document.createElement("select"); select.id = id; select.disabled = !editable;
    const blank = document.createElement("option"); blank.value = ""; blank.textContent = "请选择（不自动批准）"; select.append(blank);
    choices.forEach(([value, label]) => { const option = document.createElement("option"); option.value = value; option.textContent = label; select.append(option); });
    select.value = ""; return select;
  };
  const checkbox = (container, id, title) => {
    const check = input("checkbox", id); check.checked = false;
    const label = document.createElement("label"); label.className = "effusion-choice";
    label.append(check, makeText("span", title)); container.append(label); return check;
  };
  const submit = async (kind, payload) => {
    if (!editable) return;
    approvalError.textContent = "";
    try {
      const response = await fetch(`/api/effusion/approve/${kind}`, {method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({context_digest: data.context.context_digest, ...payload})});
      const result = await response.json();
      if (!response.ok) throw new Error(displayValue(result.detail));
      effusionAdmissionSignature = "";
      lastState.effusion_admission = result.state;
      renderEffusionAdmission(lastState);
    } catch (error) { approvalError.textContent = error.message || String(error); }
  };
  const section = (title, status) => { const el = document.createElement("section"); el.className = "plan-section";
    el.append(makeText("h3", title), makeText("p", `状态：${status}`)); panel.append(el); return el; };
  const button = (container, title, handler) => { const el = document.createElement("button"); el.type = "button";
    el.className = "secondary-button"; el.textContent = title; el.disabled = !editable; el.addEventListener("click", handler); container.append(el); };
  const objective = section("1 · Objective Confirmation", data.approvals.objective.status);
  const approvedObjective = data.approvals.objective.payload;
  if (data.approvals.objective.status === "APPROVED" && approvedObjective) objective.append(makeText("p",
    `已批准：${approvedObjective.metric} · ${approvedObjective.direction} · ${approvedObjective.zone_or_surface.join(", ")} · ${approvedObjective.unit}`));
  data.objective_candidates.candidates.forEach(candidate => {
    objective.append(makeText("p", `${candidate.display_name} | ${candidate.physical_meaning} | ${candidate.zone_or_surface.join(", ")} | ${candidate.unit} | ${candidate.availability}`));
    objective.append(makeText("p", `Metric ID: ${candidate.metric_id}；候选方向：${candidate.direction || "未定义"}（须用户确认）；Readback: ${candidate.readback_source?.source_file || "未提供"}；当前正式检查：${candidate.readback_source?.formal_current_inspection === true ? "YES" : "NO"}；限制：${(candidate.limitations || []).join("；")}`));
  });
  objective.append(makeText("p", "Film-cooling effectiveness：当前没有合法定义，不可选择。当前温度候选是指标定义，不是已求得的性能。"));
  const metric = makeField(objective, "Metric", selector("effusion-objective-metric", data.objective_candidates.candidates.map(c => [c.metric_id, c.display_name])));
  const direction = makeField(objective, "Direction（明确确认）", selector("effusion-objective-direction", [["minimize", "minimize"], ["maximize", "maximize"]]));
  const location = makeField(objective, "Zone/surface（明确确认）", selector("effusion-objective-surface", [["wall-liner", "wall-liner"]]));
  const objectiveUnit = makeField(objective, "Unit（明确确认）", selector("effusion-objective-unit", [["K", "K"]]));
  const confirmObjective = checkbox(objective, "effusion-objective-confirm", "我明确批准以上 metric、direction、zone/surface、unit");
  button(objective, "保存并批准 Objective", () => submit("objective", {metric_id: metric.value, direction: direction.value,
    zone_or_surface: location.value ? [location.value] : [], unit: objectiveUnit.value, explicit_confirmation: confirmObjective.checked}));
  const ranges = section("2 · Hard Feasible Range", data.approvals.range.status);
  const approvedRange = data.approvals.range.payload;
  if (data.approvals.range.status === "APPROVED" && approvedRange) ranges.append(makeText("p",
    `已批准硬域：[${approvedRange.feasible_range.lower}, ${approvedRange.feasible_range.upper}] ${approvedRange.feasible_range.unit}；来源：${approvedRange.range_source}`));
  ranges.append(makeText("p", "Mapping algebraic domain：(0°,90°)，不是硬可行域；Geometry valid range：UNKNOWN；旧15°～45°参考不构成批准。"));
  const lower = makeField(ranges, "Lower (deg)", input("number", "effusion-range-lower")); lower.step = "any";
  const upper = makeField(ranges, "Upper (deg)", input("number", "effusion-range-upper")); upper.step = "any";
  const sourceKind = makeField(ranges, "Range source kind", selector("effusion-range-kind", [["USER_PROJECT_DESIGN_REQUIREMENT", "用户/项目设计要求"], ["REVIEWED_ENGINEERING_LIMIT", "审核过的工程限制"]]));
  const source = makeField(ranges, "Range source（填写批准依据）", input("text", "effusion-range-source", "不是reference文件；请输入项目设计要求或工程依据"));
  const confirmRange = checkbox(ranges, "effusion-range-confirm", "我批准该硬范围；理解几何/native资格仍需验证");
  button(ranges, "保存并批准 Hard Range", () => {
    if (lower.value.trim() === "" || upper.value.trim() === "") { approvalError.textContent = "下限与上限必须明确填写，不能把空白当作0。"; return; }
    return submit("range", {lower: Number(lower.value), upper: Number(upper.value), unit: "deg", range_source: source.value,
      source_kind: sourceKind.value, explicit_confirmation: confirmRange.checked});
  });
  const convention = section("3 · Convention + Native Smoke Authorization", data.approvals.convention.status);
  const approvedConvention = data.approvals.convention.payload;
  if (data.approvals.convention.status === "APPROVED" && approvedConvention) convention.append(makeText("p",
    `已批准：${approvedConvention.definition}；mapping-only test angle: ${approvedConvention.mapping_test_angle ?? "未授权"} deg；NO-SOLVE authorization: ${approvedConvention.authorize_no_solve_smoke === true ? "YES" : "NO"}`));
  convention.append(makeText("p", "项目定义：相对 Point1 处圆柱局部切平面，0°切向/90°法向；冻结每孔 baseline tangential azimuth；保持 Point1、diameter、Cd。不是 Fluent uniform alpha-s 参数。"));
  const approveConvention = checkbox(convention, "effusion-convention-confirm", "我明确批准以上角度 convention");
  const angle = makeField(convention, "Mapping-only test angle (deg)", input("number", "effusion-smoke-angle", "19.3（仅因接近baseline，不代表性能更好）")); angle.step = "any";
  const smoke = checkbox(convention, "effusion-smoke-authorize", "授权工作副本上一次 NO-SOLVE mapping qualification；不 initialize/iterate/solve");
  button(convention, "保存 Convention / Smoke 批准", () => submit("convention", {convention_digest: data.mapper.convention_digest,
    explicit_confirmation: approveConvention.checked, mapping_test_angle: angle.value.trim() ? Number(angle.value) : null, authorize_no_solve_smoke: smoke.checked}));
  panel.append(approvalError, makeText("p", `Next gate: ${data.next_step}。批准记录将保存到本任务审计目录，不自动修改既有 Agent。`));
}

$("#approve-prior")?.addEventListener("click", async () => {
  if (!lastState?.lifecycle?.available_actions?.approve_prior) return;
  try {
    const graph = lastState.agent?.state || {};
    await postJson(taskActionUrl("approve-prior", "/api/plans/approve"), { approved_by:"local-user",
      plan_revision:graph.plan_revision, planning_attempt_id:graph.planning_attempt_id,
      conditions_fingerprint:lastState.conditions.fingerprint, prior_version:lastState.prior.version }, "审批失败");
  } catch (error) { elements.formError.textContent = error.message; }
  await refresh(true);
});
$("#prepare-execution")?.addEventListener("click", async () => {
  if (!lastState?.lifecycle?.available_actions?.prepare_execution) return;
  try { await postJson(taskActionUrl("prepare-execution"), {}, "执行绑定验证失败"); }
  catch (error) { elements.formError.textContent = error.message; }
  await refresh(true);
});

function clearConversationView() {
  localMessages = [];
  conversationSignature = null;
  conditionsSignature = null;
  priorSignature = null;
  manualDirty = false;
  modelSelectionDirty = false;
  elements.agentThread.querySelectorAll("[data-conversation-message]").forEach((node) => node.remove());
  elements.agentQuestion.value = "";
  $("#goal-input").value = "";
  if (elements.conversationError) elements.conversationError.textContent = "";
}

async function refresh(force = false) {
  if (refreshInFlight) {
    if (!force) return refreshInFlight;
    await refreshInFlight;
    return refresh();
  }
  refreshInFlight = refreshState();
  try { return await refreshInFlight; } finally { refreshInFlight = null; }
}

async function refreshState() {
  try {
    const response = await fetch("/api/state", { cache: "no-store" });
    if (!response.ok) throw new Error(`状态接口返回 ${response.status}`);
    const state = await response.json();
    if (lastState?.task?.id && lastState.task.id !== state.task?.id) resetTaskView();
    connectionAvailable = true;
    lastSuccessfulRefreshAt = new Date();
    lastState = state;
    const modelId = state.model?.profile?.model_id || null;
    if (initialized && modelId !== renderedModelId) initialized = false;
    setInputValues(state.defaults, state.parameters);
    renderPlanState(state);
    renderedModelId = modelId;
    elements.currentTaskLabel.textContent = `${state.model?.profile?.name || "未选择模型"} · ${state.task?.label || "参数研究"}`;
    renderModelState(state);
    const revision = state.task?.conversation_revision ?? 0;
    if (lastConversationRevision != null && revision !== lastConversationRevision) {
      clearConversationView();
    }
    lastConversationRevision = revision;
    renderStatus(state);
    renderMetrics(state);
    renderCharts(state.trials || []);
    renderTable(state.trials || []);
    renderDirectRun(state);
    renderAgentState(state);
    renderAgentV3(state);
    renderConversation(state);
    renderConditionsAndPrior(state);
    renderLifecycle(state);
    if (state.effusion_admission) {
      [elements.runButton, elements.directButton, elements.generatePlan, elements.confirmConditions, elements.generatePrior,
        elements.priorRefresh, elements.newTaskButton, elements.clearConversation, elements.v3EditPlan,
        elements.v3RevisionSubmit, $("#agent-submit"), $("#analyze-model"), $("#force-analyze"), $("#save-ranges")]
        .filter(Boolean).forEach(button => { button.disabled = true; });
    }
    await refreshWorkspace();
    return true;
  } catch (error) {
    connectionAvailable = false;
    $("#runtime-indicators").textContent = "Backend ○ · Planning ○ · Fluent ○";
    $("#runtime-error").textContent = "控制服务未连接，历史内容显示上次记录。";
    [$("#recent-new-task"), $("#continue-task"), $("#archive-task")].forEach(node => { node.disabled = true; });
    elements.mcpDot.className = "status-dot offline";
    elements.mcpLabel.textContent = "控制服务未连接";
    elements.footerFluentDot.className = "status-dot offline";
    elements.footerFluent.textContent = "Offline";
    elements.updatedAt.textContent = `数据未更新${lastSuccessfulRefreshAt ? ` · 上次成功 ${lastSuccessfulRefreshAt.toLocaleTimeString("zh-CN")}` : ""}`;
    [elements.runButton, elements.directButton, elements.generatePlan, elements.confirmConditions, elements.generatePrior,
      elements.priorRefresh, elements.newTaskButton, elements.clearConversation, elements.v3EditPlan,
      elements.v3RevisionSubmit, $("#agent-submit"), $("#analyze-model"), $("#force-analyze"), $("#save-ranges")]
      .filter(Boolean).forEach((button) => { button.disabled = true; });
    elements.formError.textContent = error.message;
    if (elements.conversationStatus) elements.conversationStatus.textContent = "控制服务未连接，当前显示上次记录";
    if (elements.conversationError) elements.conversationError.textContent = error.message;
    return false;
  }
}

elements.targetTrials.addEventListener("input", () => { elements.budgetTrials.textContent = elements.targetTrials.value || "—"; });
elements.objectiveMetric.addEventListener("change", () => {
  const metric = metricCatalog.find((item) => item.key === elements.objectiveMetric.value);
  if (metric) {
    elements.objectiveDescription.textContent = `${metric.kind} · ${metric.report_type || "mass-flow"} · ${metric.locations.join(", ")}`;
    elements.objectiveDirection.value = metric.recommended_direction;
  }
});

elements.form.addEventListener("input", (event) => {
  if (event.target.closest("#legacy-plan-editor, #advanced-settings")) markConditionsEdited();
});
elements.form.addEventListener("change", (event) => {
  if (event.target.closest("#legacy-plan-editor, #advanced-settings")) markConditionsEdited();
});

function validateRunInputs() {
  const invalid = [...elements.form.querySelectorAll("input, select, textarea")].find((input) => !input.disabled && !input.checkValidity());
  if (!invalid) return true;
  const view = invalid.closest(".view");
  if (view) switchView(view.id.replace("view-", ""));
  const details = invalid.closest("details");
  if (details) details.open = true;
  invalid.reportValidity();
  return false;
}

function manualPlanPayload() {
  const parameters = elements.parameterRows.map((row) => ({
    parameter_key: row.select.value,
    range_min: row.rangeMin.value.trim() === "" ? NaN : Number(row.rangeMin.value),
    range_max: row.rangeMax.value.trim() === "" ? NaN : Number(row.rangeMax.value),
  }));
  if (!parameters.length) throw new Error("请先解析模型并选择要改变的变量。");
  if (new Set(parameters.map((item) => item.parameter_key)).size !== parameters.length) throw new Error("优化变量不能重复。");
  parameters.forEach((item, index) => {
    if (!Number.isFinite(item.range_min) || !Number.isFinite(item.range_max) || item.range_min >= item.range_max)
      throw new Error(`变量 ${index + 1} 必须有有效的最小值和最大值，且最大值大于最小值。`);
  });
  return {
    research_question: $("#goal-input").value.trim() || lastState?.plan?.research_question || "",
    parameters,
    objective: { metric_key: elements.objectiveMetric.value, direction: elements.objectiveDirection.value },
    constraints: lastState?.plan?.constraints || [],
    checks: { ...lastState?.plan?.checks, finite_outputs: true, mass_balance: elements.massBalanceCheck.checked,
      mass_balance_relative_tolerance: lastState?.plan?.checks?.mass_balance_relative_tolerance ?? 0.001,
      residual_thresholds: lastState?.plan?.checks?.residual_thresholds || {} },
    budget: { target_trials: Number(elements.targetTrials.value), iterations: Number(elements.iterations.value) },
  };
}

async function postJson(url, payload, fallback) {
  const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
  const result = await response.json();
  if (!response.ok) throw new Error(apiErrorMessage(result, fallback));
  return result;
}

elements.confirmConditions?.addEventListener("click", async () => {
  if (!canMutate() || conditionsSubmitting || modelSelectionDirty || v3RevisionOpen || v3RevisionPending) return;
  elements.conditionsError.textContent = "";
  if (lastState?.conditions?.status === "confirmed" && !manualDirty) { switchView("prior"); return; }
  conditionsSubmitting = true;
  elements.confirmConditions.disabled = true;
  try {
    if (lastState?.task?.planning_mode !== "agent_v3" && manualDirty) {
      if (!validateRunInputs()) return;
      await postJson("/api/plans", manualPlanPayload(), "保存条件失败");
      manualDirty = false;
      if (!await refresh(true)) throw new Error("条件已保存，但无法读取最新状态。恢复连接后再确认。");
    }
    const fingerprint = lastState?.conditions?.fingerprint;
    if (!fingerprint) throw new Error("尚无可确认的条件，请先完成模型解析与任务规划。");
    await postJson(taskActionUrl("confirm-conditions", "/api/conditions/confirm"), { fingerprint }, "确认条件失败");
    await refresh(true);
    switchView("prior");
  } catch (error) { elements.conditionsError.textContent = error.message; }
  finally { conditionsSubmitting = false; if (lastState) renderConditionsAndPrior(lastState); }
});

async function generatePrior() {
  if (!canMutate() || priorSubmitting || manualDirty || modelSelectionDirty || v3RevisionOpen || v3RevisionPending) return;
  if (lastState?.conditions?.status !== "confirmed") { switchView("plan"); return; }
  priorSubmitting = true;
  elements.priorError.textContent = "";
  renderConditionsAndPrior(lastState);
  try {
    await postJson(taskActionUrl("generate-prior", "/api/prior/generate"), { conditions_fingerprint: lastState.conditions.fingerprint }, "生成先验失败");
    await refresh(true);
  } catch (error) { elements.priorError.textContent = error.message; }
  finally { priorSubmitting = false; await refresh(); }
}
elements.generatePrior?.addEventListener("click", generatePrior);
elements.priorRefresh?.addEventListener("click", generatePrior);

elements.form.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.formError.textContent = "";
  if (!canMutate() || submitting) return;
  if (manualDirty || modelSelectionDirty || lastState?.conditions?.status !== "confirmed" || lastState?.prior?.status !== "ready" || !lastState?.prior?.version
      || lastState.prior.conditions_fingerprint !== lastState.conditions.fingerprint) {
    elements.formError.textContent = "请先确认最新条件，并生成、审阅对应的先验范围。";
    switchView(manualDirty || lastState?.conditions?.status !== "confirmed" ? "plan" : "prior");
    return;
  }
  if (!validateRunInputs()) return;
  const v3Mode = lastState?.task?.planning_mode === "agent_v3";
  if (v3Mode && (v3RevisionOpen || v3RevisionPending)) {
    elements.formError.textContent = v3RevisionPending
      ? "正在重新生成方案，请等待 Mapping Reviewer 完成。"
      : "请先提交或取消当前方案修改，再批准执行。";
    elements.v3RevisionPanel.scrollIntoView({ behavior: "smooth", block: "center" });
    return;
  }
  const parameters = elements.parameterRows.map((row) => ({
    parameter_key: row.select.value,
    range_min: Number(row.rangeMin.value),
    range_max: Number(row.rangeMax.value),
  }));
  if (!v3Mode && new Set(parameters.map((item) => item.parameter_key)).size !== parameters.length) {
    elements.formError.textContent = "优化变量不能相同";
    elements.parameterRows[1].select.focus();
    return;
  }
  for (const [index, parameter] of (v3Mode ? [] : parameters).entries()) {
    if (parameter.range_min >= parameter.range_max) {
      elements.formError.textContent = `变量 ${index + 1} 的上限必须大于下限`;
      elements.parameterRows[index].rangeMax.focus();
      return;
    }
  }
  const payload = {
    case_file: elements.caseFile.value.trim(), target_trials: Number(elements.targetTrials.value),
    iterations: Number(elements.iterations.value),
    ...(v3Mode ? {} : { parameters }),
    endpoint: elements.endpoint.value.trim(),
  };
  submitting = true;
  elements.runButton.disabled = true;
  elements.runButtonLabel.textContent = "正在提交";
  try {
    const graphState = lastState?.agent?.state || {};
    const approvalRequest = v3Mode
      ? { approved_by: "local-user", plan_revision: graphState.plan_revision, planning_attempt_id: graphState.planning_attempt_id }
      : { approved_by: "local-user" };
    approvalRequest.conditions_fingerprint = lastState.conditions.fingerprint;
    approvalRequest.prior_version = lastState.prior.version;
    let approvedResult;
    if (lastState?.lifecycle) {
      approvedResult = { fingerprint: lastState.approval?.record?.fingerprint };
      if (!lastState.lifecycle.available_actions?.start_campaign || !approvedResult.fingerprint) throw new Error("请先审批先验并准备执行。");
    } else {
      const approved = await fetch("/api/plans/approve", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(approvalRequest) });
      approvedResult = await approved.json();
      if (!approved.ok) throw new Error(apiErrorMessage(approvedResult, "方案审批失败"));
    }
    if (v3Mode) payload.start_request_id = approvedResult.fingerprint;
    const response = await fetch(taskActionUrl("start-campaign", "/api/runs"), { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload) });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "启动失败"));
    switchView("monitor");
    await refresh();
  } catch (error) {
    elements.formError.textContent = error.message;
  } finally {
    submitting = false;
    await refresh();
  }
});

async function submitDirectRun(fromAgent = false) {
  if (!canMutate() || directSubmitting) return false;
  if (elements.directParameterRows.some((row) => row.value.value.trim() === "")) {
    elements.directError.textContent = "请填写要计算的参数值，空白不能作为 0 提交。";
    return false;
  }
  const parameters = elements.directParameterRows.map((row) => ({
    parameter: parameterByKey(row.select.value),
    value: Number(row.value.value),
  }));
  if (new Set(parameters.map((item) => item.parameter?.key)).size !== parameters.length) {
    const message = "审计参数不能相同。";
    elements.directError.textContent = message;
    if (fromAgent) addAgentMessage(message);
    return false;
  }
  for (const item of parameters) {
    const min = Number(item.parameter?.hard_min);
    const max = Number(item.parameter?.hard_max);
    if (!Number.isFinite(item.value) || item.value < min || item.value > max) {
      const message = `${item.parameter?.label || "参数"}必须在 ${min}–${max} ${item.parameter?.unit || ""} 之间。`;
      elements.directError.textContent = message;
      if (fromAgent) addAgentMessage(message);
      return false;
    }
  }
  const payload = {
    case_file: elements.caseFile.value.trim(),
    parameters: parameters.map((item) => ({ parameter_key: item.parameter.key, value: item.value })),
    iterations: Number(elements.iterations.value),
    endpoint: elements.endpoint.value.trim(),
  };
  directSubmitting = true;
  elements.directButton.disabled = true;
  elements.directButtonLabel.textContent = "正在提交";
  elements.directError.textContent = "";
  try {
    const response = await fetch("/api/direct-runs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "单点计算启动失败"));
    if (fromAgent) addAgentMessage(`已提交参数组合：${parameters.map((item) => `${item.parameter.label} = ${item.value} ${item.parameter.unit}`).join("，")}。Fluent 将计算并返回结果产物。`);
    switchView("results");
    await refresh();
    return true;
  } catch (error) {
    elements.directError.textContent = error.message;
    if (fromAgent) addAgentMessage(`提交失败：${error.message}`);
    return false;
  } finally {
    directSubmitting = false;
    await refresh();
  }
}

elements.directForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!elements.directForm.reportValidity()) return;
  await submitDirectRun();
});

function addAgentMessage(text, user = false) {
  localMessages.push({ role: user ? "user" : "assistant", content: text, at: new Date().toISOString() });
  conversationSignature = null;
  if (lastState) renderConversation(lastState);
  else appendConversationMessage(text, user);
}

const wait = (milliseconds) => new Promise((resolve) => window.setTimeout(resolve, milliseconds));

async function pollPlanningAttempt(attemptId) {
  while (true) {
    await wait(700);
    const response = await fetch(`/api/agent/attempts/${encodeURIComponent(attemptId)}`);
    const attempt = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(attempt, "无法读取规划进度"));
    activeAttemptId = ["queued", "running", "cancelling"].includes(attempt.status) ? attemptId : null;
    await refresh();
    if (activeAttemptId) continue;
    const graph = lastState?.agent?.state || {};
    const followups = (graph.clarification_questions || []).length
      ? `\n待确认：${graph.clarification_questions.join("；")}` : "";
    const alreadyShown = (graph.messages || []).some((item) => item.role === "assistant" && item.content === graph.agent_message);
    if (!alreadyShown && (graph.agent_message || attempt.error)) addAgentMessage(`${graph.agent_message || attempt.error}${followups}`);
    else if (followups) addAgentMessage(followups.trim());
    if (graph.task_object || graph.resolved_task) {
      renderedPlanSignature = null;
    }
    if (["failed", "timed_out", "interrupted"].includes(attempt.status)) {
      throw new Error(attempt.error || `规划结束于 ${attempt.status}`);
    }
    return attempt.status !== "cancelled";
  }
}

async function requestAgent(question, showUserMessage = true, inputCategory = "user_message") {
  if (!question) return false;
  if (showUserMessage) addAgentMessage(question, true);
  try {
    const response = await fetch(taskActionUrl("intent", "/api/agent/messages"), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: question, input_category: inputCategory }),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "助手请求失败"));
    activeAttemptId = result.attempt_id;
    if (elements.conversationStatus) elements.conversationStatus.textContent = "正在理解目标并匹配模型条件…";
    await refresh();
    return await pollPlanningAttempt(result.attempt_id);
  } catch (error) {
    addAgentMessage(error.message);
    throw error;
  }
}

elements.agentAttemptCancel.addEventListener("click", async () => {
  if (!connectionAvailable || !lastState?.server?.can_control) return;
  const attemptId = activeAttemptId || lastState?.agent?.attempt?.attempt_id;
  if (!attemptId) return;
  elements.agentAttemptCancel.disabled = true;
  try {
    const response = await fetch(`/api/agent/attempts/${encodeURIComponent(attemptId)}/cancel`, { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "取消失败"));
    activeAttemptId = null;
    addAgentMessage("本次规划已取消，迟到响应不会写入当前任务。");
    await refresh();
  } catch (error) {
    addAgentMessage(error.message);
  } finally {
    elements.agentAttemptCancel.disabled = false;
  }
});

elements.agentAttemptRetry.addEventListener("click", async () => {
  const attemptId = lastState?.agent?.attempt?.attempt_id;
  if (!attemptId || !canMutate()) return;
  elements.agentAttemptRetry.disabled = true;
  try {
    const response = await fetch(`/api/agent/attempts/${encodeURIComponent(attemptId)}/retry`, { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(apiErrorMessage(result, "重试失败"));
    activeAttemptId = result.attempt_id;
    addAgentMessage("正在重新规划，已有失败记录会保留。");
    await pollPlanningAttempt(result.attempt_id);
  } catch (error) {
    addAgentMessage(error.message);
  } finally {
    elements.agentAttemptRetry.disabled = false;
  }
});

elements.v3EditPlan.addEventListener("click", () => {
  const task = lastState?.agent?.state?.resolved_task?.task;
  if (!task || v3RevisionPending || !canMutate()) return;
  setV3RevisionOpen(true, task);
  elements.formError.textContent = "";
  elements.v3RevisionPanel.scrollIntoView({ behavior: "smooth", block: "start" });
  renderConditionsAndPrior(lastState);
});

elements.v3RevisionCancel.addEventListener("click", () => {
  if (v3RevisionPending) return;
  setV3RevisionOpen(false);
  elements.v3RevisionError.textContent = "";
  refresh();
});

elements.v3RevisionSubmit.addEventListener("click", async () => {
  const task = lastState?.agent?.state?.resolved_task?.task;
  if (!task || v3RevisionPending || !canMutate()) return;
  elements.v3RevisionError.textContent = "";
  let revision;
  try {
    revision = v3RevisionRequest(task);
  } catch (error) {
    elements.v3RevisionError.textContent = error.message;
    return;
  }
  v3RevisionPending = true;
  elements.v3RevisionSubmit.disabled = true;
  elements.v3RevisionCancel.disabled = true;
  elements.v3RevisionSubmit.textContent = "正在重新规划…";
  elements.runButton.disabled = true;
  elements.runButtonLabel.textContent = "等待新方案";
  elements.approvalBadge.textContent = "正在重新规划";
  elements.approvalBadge.classList.remove("approved");
  addAgentMessage(revision.summary, true);
  try {
    await requestAgent(revision.message, false, "plan_revision");
    v3RevisionOpen = false;
    elements.v3RevisionPanel.hidden = true;
    renderedResolvedSignature = null;
  } catch (error) {
    elements.v3RevisionError.textContent = error.message;
  } finally {
    v3RevisionPending = false;
    elements.v3RevisionSubmit.disabled = false;
    elements.v3RevisionCancel.disabled = false;
    elements.v3RevisionSubmit.textContent = "重新生成并校验方案";
    await refresh();
  }
});

elements.agentForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = elements.agentQuestion.value.trim();
  if (!question || !canMutate() || conversationSubmitting) return;
  conversationSubmitting = true;
  if (elements.conversationError) elements.conversationError.textContent = "";
  elements.agentQuestion.value = "";
  $("#agent-submit").disabled = true;
  try {
    const category = lastState?.agent?.state?.status === "needs_information"
      ? "physical_clarification" : "user_message";
    await requestAgent(question, true, category);
  } catch (error) {
    elements.agentQuestion.value = question;
    if (elements.conversationError) elements.conversationError.textContent = error.message;
  } finally {
    conversationSubmitting = false;
    await refresh();
  }
});
elements.agentQuestion.addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) { event.preventDefault(); elements.agentForm.requestSubmit(); }
});

elements.clearConversation.addEventListener("click", async () => {
  if (!canMutate() || conversationSubmitting) return;
  try {
    const response = await fetch("/api/agent/reset", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "清空对话失败");
    clearConversationView();
    lastConversationRevision = result.conversation_revision;
    await refresh();
  } catch (error) {
    if (elements.conversationError) elements.conversationError.textContent = error.message;
  }
});

async function createTask() {
  if ((!canMutate() && !lastState?.history?.can_manage) || conversationSubmitting || !connectionAvailable) return;
  elements.formError.textContent = "";
  try {
    const response = await fetch(lastState?.lifecycle ? "/api/tasks" : "/api/tasks/new", { method: "POST" });
    const result = await response.json();
    if (!response.ok) throw new Error(result.detail || "新建任务失败");
    initialized = false;
    parameterCatalog = [];
    selectedParameterKeys = [];
    lastState = null;
    resetTaskView();
    switchView("model");
    await refresh();
  } catch (error) {
    elements.formError.textContent = error.message;
  }
}
elements.newTaskButton.addEventListener("click", createTask);
$("#recent-new-task").addEventListener("click", createTask);
$("#continue-task").addEventListener("click", async () => {
  try {
    await postJson(`/api/history/${encodeURIComponent(lastState.task.id)}/continue`, {}, "继续任务失败");
    resetTaskView(); await refresh(true); switchView("model");
  } catch (error) { $("#history-error").textContent = error.message; }
});
$("#archive-task").addEventListener("click", async () => {
  try { await postJson(`/api/history/${encodeURIComponent(lastState.task.id)}/archive`, {}, "归档任务失败"); await refresh(true); }
  catch (error) { $("#history-error").textContent = error.message; }
});

$("#accept-suggestion").addEventListener("click", () => switchView("plan"));

async function generatePlan() {
  if (!canMutate() || conversationSubmitting) return;
  const goal = $("#goal-input").value.trim();
  elements.goalError.textContent = "";
  if (!goal) {
    elements.goalError.textContent = "请先说说想改变什么、想达到什么目标。";
    $("#goal-input").focus();
    return;
  }
  elements.generatePlan.disabled = true;
  elements.generatePlan.textContent = "正在理解任务…";
  conversationSubmitting = true;
  try {
    if (!lastState?.model?.profile || modelSelectionDirty) {
      const analyzed = await analyzeModel(false);
      if (!analyzed) throw new Error("模型分析未完成，暂时无法生成实验方案。");
    }
    await requestAgent(goal, true, "initial_request");
  } catch (error) {
    elements.goalError.textContent = error.message;
    if (elements.conversationError) elements.conversationError.textContent = error.message;
  } finally {
    conversationSubmitting = false;
    elements.generatePlan.textContent = "整理任务与模型条件 →";
    await refresh();
  }
}

elements.generatePlan.addEventListener("click", generatePlan);
$$('[data-prompt]').forEach((button) => {
  button.addEventListener("click", () => {
    $("#goal-input").value = button.dataset.prompt;
    $("#goal-input").focus();
  });
});

function setAgentOpen(open) {
  elements.agentPanel.classList.add("open");
  document.body.classList.remove("agent-collapsed");
  if (open) {
    switchView("model");
    (elements.agentForm.hidden ? $("#goal-input") : elements.agentQuestion).focus();
  }
}
$("#agent-toggle").addEventListener("click", () => setAgentOpen(true));
$("#agent-close").addEventListener("click", () => switchView("plan"));
$("#goal-input").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) { event.preventDefault(); generatePlan(); }
});
setAgentOpen(false);
if (new URLSearchParams(window.location.search).get("stage") === "effusion") switchView("plan");

if (new URLSearchParams(window.location.search).get("preview") === "1") {
  $("#preview-notice").hidden = false;
  elements.controlMode.textContent = "样例预览";
}

refresh();
window.setInterval(refresh, 2000);
