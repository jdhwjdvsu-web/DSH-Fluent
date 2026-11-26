import {useState} from 'react';
import {currentVersion,versionRuns} from '../executionVersions';
import type {History,Projection} from '../api';
import {Tag} from './shared';
import {RunMonitor} from './RunMonitor';
import {GridResponse} from './GridResponse';
import {MaterialComparison} from './MaterialComparison';

function angles(parameters:Record<string,number>={}){
 const groups:Record<string,Record<string,number>>={};
 for(const [key,value] of Object.entries(parameters)){
  const match=key.match(/^(.*)_flow_direction_([xy])(?:_[a-f0-9]+)?$/);
  if(match&&Number.isFinite(value))(groups[match[1]]??={})[match[2]]=value;
 }
 return Object.entries(groups).filter(([,v])=>Number.isFinite(v.x)&&Number.isFinite(v.y)&&Math.hypot(v.x,v.y)>1e-12)
  .map(([name,v])=>`${name.replace('ambient_inlet_','')} ${Number((Math.atan2(v.y,v.x)*180/Math.PI).toFixed(6))}°`).join(' / ')||'—';
}

function evidence(run:any){
 const summary=run.result?.summary;
 return {plan:run.plan,status:run.status,error:run.error,
  summary:summary&&{experiment_mode:summary.experiment_mode,diagnostic_status:summary.diagnostic_status,native_initial:summary.native_initial,approved_target:summary.approved_target,native_readback:summary.native_readback,best_status:summary.best_status,best_params:summary.best_params,best_value:summary.best_value,verification:summary.verification},
  jobs:run.jobs?.map((j:any)=>({job_id:j.job_id,trial_id:j.trial_id,state:j.state,parameters:j.parameters,iterations:j.iterations,
   objective_value:j.objective_value,gate:j.gate,residuals:j.result?.residuals,execution_context:j.result?.execution_context,
   result_evidence:j.result_evidence,result_sha256:j.result_sha256,error:j.error,termination_status:j.termination_status})),output:run.output};
}

export function HistoryPage({state,history,results}:{state?:Projection|null;history:History|null;results:boolean}){
 const [selected,setSelected]=useState('');
 const versions=state?.execution_versions||[];const current=currentVersion(state);const versionId=versions.some(v=>v.version_id===selected)?selected:current;const version=versions.find(v=>v.version_id===versionId);
 const runs=versionRuns(state?.capability?.execution_runs||[],version);
 return <div className="main-inner"><div className="page-heading"><div><div className="eyebrow">{results?'RESULTS & EVIDENCE':'LIVE SIMULATION'}</div><h1 className="page-title">{results?'结果与真实证据':'运行监控'}</h1><p className="page-subtitle">{state?`${state.binding.model.name} · 当前任务的真实计算记录`:'请先在模型页面建立研究任务。'}</p></div><Tag>{state?'Task '+state.task.id.slice(-8):'未选择任务'}</Tag></div>
 {!!versions.length&&<div className="monitor-selector"><label>执行版本<select aria-label="查看执行版本" value={versionId} onChange={e=>setSelected(e.target.value)}>{versions.map(v=><option key={v.version_id} value={v.version_id}>版本 {v.number} · {v.status}{v.version_id===current?' · 当前':' · 历史只读'}</option>)}</select></label><span>曲线与报告仅对应所选版本；审批始终针对右侧最新草案。</span></div>}
 {!results&&<RunMonitor key={(state?.task.id||'empty')+versionId} task={state?.task.id} executionVersion={versionId} version={version} runs={runs}/>}

 {!runs.length&&<div className="note">所选执行版本尚未提交计算。第三阶段审批完成后才会开始；旧版本结果不会作为新版本结果。</div>}
 {runs.map((run:any)=>{const summary=run.result?.summary,proof=summary?.verification,closeout=run.closeout;return <section className="card below" key={run.plan}>
  <div className="cardhead"><strong>计划 {run.plan}</strong><Tag>{run.status}</Tag></div><div className="cardbody">
  {run.error&&<p role="alert">{run.error}</p>}{run.jobs?.some((j:any)=>j.termination_status==='CONFIRMED_STOPPED')&&<p>已确认专属Worker终止；上方保留原异常记录，本次未重放或补写求解结果。</p>}<p>Job 数量：{run.jobs?.length||0} · 结论：{summary?.experiment_mode==='SINGLE_POINT_DIAGNOSTIC'?`单点诊断 · ${summary.diagnostic_status}`:summary?.best_status||'尚未形成最终最优点或独立复算结论'}</p>
  {state&&summary?.material_comparison&&<MaterialComparison value={summary.material_comparison} task={state.task.id}/>}
  {summary?.best_value!=null&&<p><strong>最佳合格观测温度：{summary.best_value} K</strong> · 参数：{JSON.stringify(summary.best_params)}</p>}
  {closeout&&<>
   <p>Campaign <code>{closeout.campaign_id||'未知'}</code> · {version?.version_id.startsWith('legacy:')?'初次执行（原审阅草案）':'执行版本账本'}</p>
   <p>科研证据 {closeout.status} · Case/Data 关联 {closeout.association_status==='CONTROLLED_PAIRED_LOAD_ATTESTED'?'已核验受控成对加载回执':'待核验'} · 模型整体物理有效性未独立验证</p>
   <p>新执行就绪性未重新核验。当前 Fluent 连接以任务状态为准。</p>
   <p>相对基线改善验证 {closeout.improvement_status||'未知'} · 降幅按基线绝对温度 K 计算 · 排名限本次{closeout.point_count??5}个固定点</p>
   {closeout.improvement&&<div className="note">
    <p>同求解策略数值改善 {closeout.improvement.numerical_status} · 工程改善 {closeout.improvement.engineering_status}</p>
    <p>基线 Tmax {closeout.improvement.baseline_temperatures_K.map((v:number)=>v.toFixed(6)).join(' / ')} K · 基线均值减最佳点均值 {closeout.improvement.delta_K?.toFixed(6)??'—'} K</p>
    <p>重复性对比界 {closeout.improvement.same_policy_comparison_bound_K??'—'} K · 温度窗口筛查量 {closeout.improvement.stationarity_screen_K?.toFixed(6)??'—'} K</p>
    <p>上一轮拟合最低点 {closeout.improvement.previous_fit?.fitted_minimum?.angles_deg.map((a:number)=>a.toFixed(2)).join('° / ')??'—'}° · 拟合预测</p>
   </div>}
  </>}
  {summary?.experiment_mode==='FIXED_GRID_OPTIMIZATION'&&<div className="tablewrap"><table className="tbl">
   <thead><tr><th>Courant 0.5 固定点</th><th>入口角度</th><th>科学资格</th><th>Tmax (K)</th>{closeout?.response_surface&&<><th>Tavg (K)</th><th>新增步</th><th>耗时 (s)</th></>}<th>排名</th><th>较基线 ΔK</th><th>观测降幅</th></tr></thead>
   <tbody>{summary.points.map((p:any)=>{const rank=closeout?.ranking.find((r:any)=>r.name===p.name);return <tr key={p.name}><td>{p.historical_provenance?<a href={'?task='+encodeURIComponent(p.historical_provenance.task_id)} title={p.historical_provenance.job_id}>复用 · {p.name}</a>:p.name}</td><td>{[p.parameters.inlet_plus_angle_deg,p.parameters.inlet_minus_angle_deg].join('° / ')}°</td><td>{p.qualification}</td><td>{p.objective_value?.toFixed(6)??'—'}</td>{closeout?.response_surface&&<><td>{p.tavg_K?.toFixed(6)??'—'}</td><td>{p.iterations_actual??'—'}</td><td>{p.elapsed_seconds?.toFixed(1)??'—'}</td></>}<td>{rank?.rank??'—'}</td><td>{rank?.delta_tmax_K.toFixed(6)??'—'}</td><td>{rank?rank.reduction_pct_of_baseline_K.toFixed(5)+'%':'—'}</td></tr>})}</tbody>
  </table></div>}
  {closeout?.response_surface&&<GridResponse samples={closeout.response_samples??closeout.ranking} surface={closeout.response_surface}/>}
  <p>独立复算：{summary?.experiment_mode==='SINGLE_POINT_DIAGNOSTIC'?'不适用：单点诊断不生成最优结果验证':summary?.best_status==='BEST_VERIFIED'?'已通过（BEST_VERIFIED）':proof?.status?`${proof.status}，以整体验证结论为准`:'未运行或尚无可信回执'}{proof?.absolute_difference!=null?` · 温差 ${proof.absolute_difference} K`:''}</p>
  {proof?.historical_provenance&&<p>复用已核验独立复算 <code>{proof.historical_provenance.job_id}</code></p>}
  <div className="tablewrap"><table className="tbl"><thead><tr><th>试验 / Job</th><th>{summary?.material_comparison?'材料组序号':'入口角度'}</th><th>状态</th><th>实际迭代</th><th>目标温度 K</th><th>Gate</th></tr></thead><tbody>{run.jobs?.map((j:any)=><tr key={j.job_id||j.trial_id}>
   <td><strong>{j.trial_id}</strong><br/><code title={j.job_id}>{j.job_id}</code></td><td>{summary?.material_comparison ? ((j.parameters||j.result?.parameters||{}).material_index ?? '—') : angles(j.parameters||j.result?.parameters)}</td><td>{j.state}</td><td>{j.iterations??'—'}</td><td>{j.objective_value??'—'}</td><td>{j.gate?.status||'待核验'}</td>
  </tr>)}</tbody></table></div>
  {closeout?.jobs&&<details><summary>证据范围与辅助诊断</summary>
   <p>温度比较按批准合同核验。残差归一化与残差跨点可比性以原始记录为准。粒子质量核算未纳入本次热学证据。</p>
   <pre className="evidence-json">{JSON.stringify(closeout.jobs,null,2)}</pre>
  </details>}
  <details><summary>参数、末次残差、Gate、复算与原始证据位置</summary><pre className="evidence-json">{JSON.stringify(evidence(run),null,2)}</pre></details>
  </div></section>})}
 <details className="below"><summary>保留的历史证据（与当前任务分开）</summary><p>历史索引：{history?.jobs.length||0} 条。当前页面以本 Task 实际账本为准。</p></details></div>;
}
