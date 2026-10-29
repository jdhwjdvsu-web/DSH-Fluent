import type {History,Projection} from '../api';
import {Tag} from './shared';
import {RunMonitor} from './RunMonitor';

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
  summary:summary&&{best_status:summary.best_status,best_params:summary.best_params,best_value:summary.best_value,verification:summary.verification},
  jobs:run.jobs?.map((j:any)=>({job_id:j.job_id,trial_id:j.trial_id,state:j.state,parameters:j.parameters,iterations:j.iterations,
   objective_value:j.objective_value,gate:j.gate,residuals:j.result?.residuals,execution_context:j.result?.execution_context,
   result_evidence:j.result_evidence,result_sha256:j.result_sha256,error:j.error,termination_status:j.termination_status})),output:run.output};
}

export function HistoryPage({state,history,results}:{state?:Projection|null;history:History|null;results:boolean}){
 const runs=state?.capability?.execution_runs||[];
 return <div className="main-inner"><div className="page-heading"><div><div className="eyebrow">{results?'RESULTS & EVIDENCE':'LIVE SIMULATION'}</div><h1 className="page-title">{results?'结果与真实证据':'运行监控'}</h1><p className="page-subtitle">{state?`${state.binding.model.name} · 当前任务的真实计算记录`:'请先在模型页面建立研究任务。'}</p></div><Tag>{state?'Task '+state.task.id.slice(-8):'未选择任务'}</Tag></div>
 {!results&&<RunMonitor key={state?.task.id||'empty'} task={state?.task.id}/>}
 {!runs.length&&<div className="note">当前任务尚未提交计算。三次科研审批完成后自动开始；历史结果不会作为本任务的新结果。</div>}
 {runs.map((run:any)=>{const summary=run.result?.summary,proof=summary?.verification;return <section className="card below" key={run.plan}>
  <div className="cardhead"><strong>计划 {run.plan}</strong><Tag>{run.status}</Tag></div><div className="cardbody">
  {run.error&&<p role="alert">{run.error}</p>}{run.jobs?.some((j:any)=>j.termination_status==='CONFIRMED_STOPPED')&&<p>已确认专属Worker终止；上方保留原异常记录，本次未重放或补写求解结果。</p>}<p>Job 数量：{run.jobs?.length||0} · 结论：{summary?.best_status||'尚未形成最终最优点或独立复算结论'}</p>
  {summary?.best_value!=null&&<p><strong>最佳合格观测温度：{summary.best_value} K</strong> · 参数：{JSON.stringify(summary.best_params)}</p>}
  <p>独立复算：{summary?.best_status==='BEST_VERIFIED'?'已通过（BEST_VERIFIED）':proof?.status?`${proof.status}，以整体验证结论为准`:'未运行或尚无可信回执'}{proof?.absolute_difference!=null?` · 温差 ${proof.absolute_difference} K`:''}</p>
  <div className="tablewrap"><table className="tbl"><thead><tr><th>试验 / Job</th><th>入口角度</th><th>状态</th><th>实际迭代</th><th>目标温度 K</th><th>Gate</th></tr></thead><tbody>{run.jobs?.map((j:any)=><tr key={j.job_id||j.trial_id}>
   <td><strong>{j.trial_id}</strong><br/><code title={j.job_id}>{j.job_id}</code></td><td>{angles(j.parameters||j.result?.parameters)}</td><td>{j.state}</td><td>{j.iterations??'—'}</td><td>{j.objective_value??'—'}</td><td>{j.gate?.status||'待核验'}</td>
  </tr>)}</tbody></table></div>
  <details><summary>参数、末次残差、Gate、复算与原始证据位置</summary><pre className="evidence-json">{JSON.stringify(evidence(run),null,2)}</pre></details>
  </div></section>})}
 <details className="below"><summary>保留的历史证据（与当前任务分开）</summary><p>历史索引：{history?.jobs.length||0} 条。当前页面以本 Task 实际账本为准。</p></details></div>;
}
