/* Original five-page shell, with only DSH/Plan/Job/Gate projections in P2. */
(() => {
  const $ = s => document.querySelector(s);
  const token = $('meta[name="p2-human-control"]').content;
  let task = null, cursor = 0, plans = [], busy = false, renderedPlansKey = null;
  async function api(path, body, human = false) {
    const response = await fetch(path, {method: body === undefined ? 'GET' : 'POST',
      headers: {'Content-Type': 'application/json', ...(human ? {'x-p2-human-control': token} : {})},
      ...(body === undefined ? {} : {body: JSON.stringify(body)})});
    const value = await response.json();
    if (!response.ok) throw Error(value.code || value.detail || `HTTP ${response.status}`);
    return value;
  }
  const showError = e => { $('#conversation-error').textContent = e.message; };
  const pre = (parent, value) => { const node = document.createElement('pre');
    node.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere;max-height:65vh;overflow:auto';
    node.textContent = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    parent.append(node); return node; };
  function card(view, title) {
    const section = $(`#view-${view}`); section.replaceChildren();
    const header = document.createElement('header'); header.className = 'view-header';
    const heading = document.createElement('h1'); heading.textContent = title; header.append(heading);
    const panel = document.createElement('section'); panel.className = 'surface'; panel.style.padding = '24px';
    section.append(header, panel); return panel;
  }
  const planPanel = card('plan', '方案版本与执行审批');
  const priorPanel = card('prior', '本阶段的参数与依据');
  pre(priorPanel, 'P2 仅验证 100W 固定基线单点和独立复算。两侧入口方向均为 (1,0,0)，不进行范围优化。物理先验扩展留待后续阶段。');
  const monitorPanel = card('monitor', '实际 Job 与工具活动');
  const resultsPanel = card('results', '质量门禁与复算证据');
  $('#model-settings').hidden = true;
  $('#clear-conversation').textContent = '停止后续工具';
  $('#clear-conversation').onclick = async () => { try { if (task) {
    await api(`/api/agent-v1/tasks/${task.id}/stop`, {});
    $('#conversation-status').textContent = 'STOP_REQUESTED：已阻止后续工具；不代表模型或 Fluent 已停止。';
  } } catch (e) { showError(e); } };
  $('#history-mode').textContent = '独立 P2 工作区 · DSH 主控';
  $('#control-mode').textContent = 'P2 · 审批执行';
  $('#agent-mode').textContent = 'DSH 完整 Agent Loop';
  $('#goal-input').placeholder = '请检查 100W 案例的执行条件，并生成待审批的单点方案。';
  $('#generate-plan').textContent = '发送给 DSH →';
  $('#agent-thread').replaceChildren();
  $('#agent-form').hidden = true;
  $('#footer-runner').textContent = '既有 Fluent Worker';
  $('#footer-trial').previousElementSibling.textContent = 'Job';
  document.querySelectorAll('.prompt-examples button').forEach(n => n.hidden = true);
  function view(name) { document.querySelectorAll('.view').forEach(n => n.classList.toggle('active', n.id === 'view-' + name));
    document.querySelectorAll('.nav-item').forEach(n => { n.classList.toggle('active', n.dataset.view === name);
      n.setAttribute('aria-current', n.dataset.view === name ? 'page' : 'false'); }); }
  document.querySelectorAll('[data-view]').forEach(n => n.onclick = () => view(n.dataset.view));
  $('#agent-toggle').onclick = () => view('model'); $('#agent-close').onclick = () => view('plan');
  const eventPanel = document.createElement('div'); monitorPanel.append(eventPanel);
  const jobPanel = document.createElement('div'); monitorPanel.prepend(jobPanel);
  function log(value, assistant = false) { const article = document.createElement('article'); article.className = 'agent-message';
    pre(article, value); $('#agent-thread').append(article); }
  async function select(value) { task = value; cursor = 0; plans = []; $('#agent-thread').replaceChildren(); eventPanel.replaceChildren();
    jobPanel.replaceChildren(); resultsPanel.replaceChildren(); $('#conversation-error').textContent = '';
    localStorage.setItem('dsh-p2-task', task.id); $('#current-task-label').textContent = task.id;
    $('#project-parameter-label').textContent = '100W 固定基线'; await refresh(); }
  async function newTask() { await select(await api('/api/agent-v1/tasks', {})); await history(); }
  async function history() {
    const list = $('#recent-task-list'); list.replaceChildren();
    for (const value of (await api('/api/p2/tasks')).tasks) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'text-button'; b.textContent = value.id;
      b.onclick = () => select(value).catch(showError); list.append(b);
    }
  }
  $('#new-task-button').onclick = $('#recent-new-task').onclick = () => newTask().catch(showError);
  $('#new-task-button').setAttribute('aria-label', '新建独立 DSH 任务');
  $('#generate-plan').onclick = async () => {
    if (busy) return; busy = true;
    try { if (!task) await newTask(); const text = $('#goal-input').value.trim(); if (!text) return;
      await api(`/api/agent-v1/tasks/${task.id}/messages`, {text}); $('#goal-input').value = ''; }
    catch (e) { showError(e); } finally { busy = false; }
  };
  const button = (parent, text, action) => { const b = document.createElement('button'); b.type = 'button'; b.className = 'secondary-button';
    b.textContent = text; b.onclick = () => { b.disabled = true; Promise.resolve().then(action).catch(showError).finally(() => b.disabled = false); };
    parent.append(b); };
  const paragraph = (parent, text) => { const p = document.createElement('p'); p.textContent = text; parent.append(p); };
  async function refresh() {
    if (!task) return;
    const id = task.id;
    const events = await api(`/api/agent-v1/tasks/${id}/events?after=${cursor}`);
    if (task.id !== id) return;
    for (const event of events.events) {
      cursor = event.id;
      if (event.kind === 'user.message') log(event.payload?.text || event);
      const payload = event.payload || event.data;
      if (event.kind === 'session.event' && payload?.type === 'assistant/message') {
        const text = payload.data?.message?.content?.filter(b => b.type === 'text').map(b => b.text).join('\n');
        if (text) log(text, true);
      }
      if (['tool.call', 'tool.result', 'plan.approved', 'message.failed'].includes(event.kind)) {
        const shown = event.kind === 'tool.result' ? {...event, payload: {tool:payload.tool, ok:payload.ok,
          error:payload.error, call_id:payload.call_id, job_id:payload.data?.job_id,
          state:payload.data?.state, primary_gate:payload.data?.primary_gate?.status,
          verification:payload.data?.verification_assessment?.status}} : event;
        pre(eventPanel, shown);
      }
    }
    const observedPlans = await api(`/api/p2/tasks/${id}/plans`);
    if (task.id !== id) return;
    plans = observedPlans.plans;
    const runtime = await api('/api/p2/runtime');
    if (task.id !== id) return;
    const mcp = runtime.health.mcp, worker = runtime.health.worker;
    $('#footer-fluent').textContent = !mcp.reachable ? 'Fluent 状态未知' : mcp.value.connected ? 'Fluent 已连接' : 'Fluent 未连接';
    $('#mcp-label').textContent = !worker.reachable ? 'Worker 无法连接' : worker.value.active_job_id ? 'Job 运行中' : 'Worker 空闲';
    const plansKey = JSON.stringify(plans);
    if (plansKey !== renderedPlansKey) {
    renderedPlansKey = plansKey;
    planPanel.replaceChildren();
    if (!plans.length) { pre(planPanel, '等待 DSH 生成不可变方案。审批不会自动提交 Job。');
      jobPanel.replaceChildren(); resultsPanel.replaceChildren();
      paragraph(jobPanel, '本任务尚未提交 Job。'); paragraph(resultsPanel, '尚无求解、Gate 或独立复算结果。'); return; }
    for (const plan of plans) {
      const block = document.createElement('article'); planPanel.append(block);
      const heading = document.createElement('h2'); heading.textContent = `方案 v${plan.version} · ${!plan.current ? '内容已变化，需要新方案' : plan.approval ? '已批准' : '待人工批准'}`; block.append(heading);
      const p = plan.payload, budget = p.budget;
      paragraph(block, `100W 发热体 · 目标：最低化发热体最高温度（${p.objective.unit}）。本次只复现固定基线，不进行优化。`);
      paragraph(block, `Case：${p.spec.connection.connect_kwargs.case_file_name}`);
      paragraph(block, `两侧入口方向均为 (1, 0, 0)，无量纲；几何、热负载和原生绑定按冻结方案执行。`);
      paragraph(block, `预算：1 次单点 + 1 次独立复算；每次最多 ${budget.max_iterations_per_job} 迭代、${budget.timeout_per_job_seconds / 60} 分钟；合计最多 ${budget.max_total_iterations} 迭代、${budget.total_wall_time_seconds / 3600} 小时。`);
      paragraph(block, '质量门禁沿用原标准：质量误差 ≤0.1%，热平衡误差 ≤1%，201 点温度窗口变化 ≤0.1 K。温度复算允许差值 0.000001 K；未通过将如实记为需复核。');
      const details = document.createElement('details'), summary = document.createElement('summary');
      summary.textContent = '查看 Case 哈希、参数绑定、门禁和完整不可变指纹'; details.append(summary);
      pre(details, {plan_id: plan.id, version: plan.version, fingerprint: plan.fingerprint,
        current: plan.current, approval: plan.approval, ...p}); block.append(details);
      if (!plan.approval && plan.current) button(block, `批准 v${plan.version}：单点 + 独立复算`, async () => {
        await api(`/api/p2/plans/${plan.id}/approve`, {fingerprint: plan.fingerprint, approved_by: 'local-human-workbench'}, true);
        await refresh();
      });
    }
    }
    if (!plans.length) return;
    const plan = plans[0];
    const status = await api(`/api/p2/plans/${plan.id}/status`);
    const finished = Object.values(status.jobs).filter(job => job.state === 'SUCCEEDED').length;
    $('#result-count').textContent = String(finished);
    $('#footer-trial').textContent = `${finished}/${Object.keys(status.jobs).length}`;
    jobPanel.replaceChildren(); pre(jobPanel, {plan_id: status.plan_id, jobs: Object.fromEntries(
      Object.entries(status.jobs).map(([phase, job]) => [phase, {job_id:job.job_id,state:job.state,
        error:job.error,started_at:job.started_at,finished_at:job.finished_at}]))});
    button(jobPanel, '更新实时模型预检（只加载副本，不求解）', async () => {
      $('#conversation-status').textContent = '正在加载模型副本进行只读预检…';
      const value = await api('/api/p2/preflight', {}, true); $('#conversation-status').textContent = JSON.stringify(value);
    });
    const result = await api(`/api/p2/plans/${plan.id}/results`);
    if (task.id !== id) return;
    resultsPanel.replaceChildren();
    const outcome = result.verification_assessment;
    paragraph(resultsPanel, `主计算 Gate：${result.primary_gate?.status || 'NOT_RUN'}；独立复算 Gate：${result.verification_gate?.status || 'NOT_RUN'}。`);
    if (result.primary_result) paragraph(resultsPanel, `主计算最高温度：${result.primary_result.objective_value} ${result.primary_result.objective_unit}；迭代：${result.primary_result.iterations_actual}。`);
    if (result.verification_result) paragraph(resultsPanel, `独立复算最高温度：${result.verification_result.objective_value} ${result.verification_result.objective_unit}；迭代：${result.verification_result.iterations_actual}。`);
    if (outcome) paragraph(resultsPanel, `复算判定：${outcome.status}；温度差 ${outcome.absolute_difference} K，允许 ${outcome.allowed_difference} K。物理有效性未验证，改善未评估。`);
    const detail = document.createElement('details'), summary = document.createElement('summary');
    summary.textContent = '完整 Job、原生加载回执及验证证据'; detail.append(summary); pre(detail, result); resultsPanel.append(detail);
    $('#footer-gate').textContent = result.primary_gate ? result.primary_gate.status : '等待实际结果';
    const evidence = await api('/api/p2/evidence');
    const evidenceDetails = document.createElement('details'), evidenceSummary = document.createElement('summary');
    evidenceSummary.textContent = '证据与配置位置'; evidenceDetails.append(evidenceSummary);
    pre(evidenceDetails, {preflight: evidence.preflight, spec: evidence.spec, database: evidence.database}); resultsPanel.append(evidenceDetails);
    $('#updated-at').textContent = new Date().toLocaleTimeString();
  }
  (async () => {
    const runtime = await api('/api/agent-v1/runtime');
    $('#runtime-indicators').textContent = `DSH ${runtime.route.model} · ${runtime.credential_available ? '密钥已配置' : '待本机输入密钥'}`;
    $('#mcp-label').textContent = 'Fluent 状态见运行监控';
    const saved = localStorage.getItem('dsh-p2-task'); await history();
    if (saved) { try { await select(await api('/api/agent-v1/tasks/' + saved)); } catch { await newTask(); } }
    else await newTask();
  })().catch(showError);
  let refreshing = false;
  setInterval(async () => { if (refreshing) return; refreshing = true; try { await refresh(); } catch (e) { showError(e); } finally { refreshing = false; } }, 4000);
})();
