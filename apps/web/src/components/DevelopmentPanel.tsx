import {useEffect,useState} from 'react';
import {api,post,type Model} from '../api';
export function DevelopmentPanel({task,model,onModel}:{task?:string;model?:Model;onModel:(model:Model)=>void}){
 const [state,setState]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
 const path=task?`/api/ui/tasks/${task}/capability`:'/api/ui/development'+(model?'?model_id='+model.model_id:'');
 async function load(){const value=await api(path);setState(value);if(value.model)onModel(value.model)}
 useEffect(()=>{let active=true;const update=()=>void api(path).then(value=>{if(active){setState(value);if(value.model)onModel(value.model)}}).catch(e=>{if(active)setError(String(e))});update();const timer=setInterval(update,5000);return()=>{active=false;clearInterval(timer)}},[path]);
 async function act(operation:string){setBusy(true);setError('');try{await post(`/api/ui/tasks/${task}/capability/${operation}`);await load()}catch(e){setError(String(e))}finally{setBusy(false)}}
 return <section className="card below development-panel" data-testid="development-resources" data-model-id={model?.model_id||''}>
 <div className="cardhead"><strong>Fluent 实验副本</strong>{task&&<div className="hrow"><button className="btn gold sm" disabled={busy||state?.current_runtime===false} onClick={()=>void act('connect')}>连接与读取</button><button className="btn sm" disabled={busy} onClick={()=>void act('disconnect')}>断开连接</button></div>}</div>
 <div className="cardbody"><p>连接：{state?.native?.connection||'NOT_CONNECTED'} · 原生扫描：{state?.native?.native_scan||'NOT_RUN'}</p>
 {model&&<p>{model.name}<br/>Case SHA256：<code>{model.case_sha256}</code></p>}
 <p>保留独立副本、参数校验、计算预算、Gate 与真实结果验证。</p>
 {state?.execution_plans?.map((p:any)=><details key={p.id}><summary>计算计划：{p.status} · {p.execution_kind}</summary><p>计划 ID：{p.id}<br/>预算：{p.trial_limit} 次计算 + {p.verification_limit} 次独立复算 · 最多 {p.iterations} 步</p><pre>{JSON.stringify(p,null,2)}</pre><button className="btn sm" disabled={busy||state?.execution_runs?.some((r:any)=>r.plan===p.id)} onClick={()=>void act(`execution/${p.id}/start`)}>运行计划</button></details>)}
 {state?.execution_runs?.map((r:any)=><details key={r.plan}><summary>计算状态：{r.status} · {r.plan}</summary><pre>{JSON.stringify({jobs:r.jobs,result:r.result,error:r.error},null,2)}</pre></details>)}
 {error&&<p role="alert">{error}</p>}</div></section>
}
