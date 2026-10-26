import {useEffect,useState} from 'react';
import {ResearchSessionReview} from './TrustedGrantReview';
import {api,post,type Model} from '../api';
import {Tag} from './shared';

export function DevelopmentPanel({task,model,onModel,reviewGrant,closeReview,prepareSession}:{task?:string;model?:Model;onModel:(model:Model)=>void;reviewGrant:any;closeReview:()=>void;prepareSession:()=>void}){
  const [state,setState]=useState<any>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false);
  const load=async()=>{const value=await api(task?`/api/ui/tasks/${task}/capability`:'/api/ui/development'+(model?'?model_id='+model.model_id:''));setState(value);if(value.model)onModel(value.model)};
  useEffect(()=>{let active=true;setState(null);setError('');const refresh=async()=>{try{const value=await api(task?`/api/ui/tasks/${task}/capability`:'/api/ui/development'+(model?'?model_id='+model.model_id:''));if(active){setState(value);if(value.model)onModel(value.model)}}catch(e){if(active)setError(String(e))}};void refresh();const t=setInterval(()=>void refresh(),5000);return()=>{active=false;clearInterval(t)}},[task,model?.model_id]);
  const act=async(fn:()=>Promise<void>)=>{setBusy(true);setError('');try{await fn();await load()}catch(e){setError(String(e))}finally{setBusy(false)}};
  const native=model?.native;
  return <><section className="card below development-panel" data-testid="development-resources" data-model-id={model?.model_id||''} style={{maxHeight:300,overflow:'auto'}}>
    <div className="cardhead"><strong>研发资源与权限</strong><div className="hrow">{task&&<button className="btn gold sm" disabled={busy} onClick={prepareSession}>启动完整研发会话</button>}{task&&<button className="btn sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/research-session/stop`)})}>停止并撤销研发授权</button>}</div></div>
    <div className="cardbody">
      <div style={{display:'flex',gap:16,flexWrap:'wrap',alignItems:'center'}}>
        <span>Fluent：{native?.connection||'NOT_CONNECTED'}</span>
        <span>原生扫描：{native?.native_scan||'NOT_RUN'}</span>
        <span>普通工具：长期可用 · 开发：{state?.development||'任务创建后可用'}</span>
        {!task?<span>{model?'已选择模型；创建任务后可准备 R 授权。':'请先在上方导入并选择 Case。'}</span>:
          <button className="btn sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/grants`,{level:'R',operations:['connect','research','inspect','disconnect'],budget:{operations:100,seconds:600,iterations:0}})})}>准备连接与读取授权</button>}
      </div>
      {model&&<p className="form-help">绑定模型：{model.name}<br/>资源版本：<code>{model.model_id}</code><br/>Case SHA256：<code>{model.case_sha256}</code><br/>Data：{model.resources?.data?.name||'未关联'} · input.txt：{model.resources?.input?.name||'未关联'}</p>}
      {native?.case_sha256&&<small>当前副本 SHA256：{native.case_sha256} · {native.identity_assurance}</small>}
      {state?.grants?.map((g:any)=><details key={g.id} style={{marginTop:10}} open={g.status==='AWAITING_APPROVAL'}>
        <summary>{g.payload.level}{g.payload.trust?' · 跨任务持久授权':''} · {g.status} · 已使用 {g.operations_used.length}/{g.payload.budget.operations} 次</summary>
        <p>范围：{g.payload.operations.join('、')}；{g.payload.budget.seconds}秒；最多{g.payload.budget.iterations}次求解迭代。<br/>指纹：<code>{g.fingerprint}</code></p>
        <details><summary>查看完整副本、代码与参数域</summary><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(g.payload,null,2)}</pre></details>
        {g.status==='AWAITING_APPROVAL'&&g.payload.level!=='RD'&&<button className="btn sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/grants/${g.id}/approve`,{fingerprint:g.fingerprint})})}>批准上述具体范围</button>}
        {g.status==='APPROVED'&&['R','RD'].includes(g.payload.level)&&native?.connection!=='CONNECTED'&&<button className="btn gold sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/connect/${g.id}`)})}>连接专用 Fluent 会话</button>}
        {g.status==='APPROVED'&&g.payload.level==='E'&&<button className="btn gold sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/execution/${g.id}/start`)})}>按已批准计划开始计算</button>}
        {g.status==='APPROVED'&&<button className="btn sm" disabled={busy} onClick={()=>void act(async()=>{await post(`/api/ui/tasks/${task}/capability/grants/${g.id}/revoke`)})}>撤销授权</button>}
      </details>)}
      {state?.execution_plans?.map((p:any)=><details key={p.id}><summary>执行计划：{p.status} · {p.trial_limit} Trial + {p.verification_limit} 独立复算</summary><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(p,null,2)}</pre></details>)}
      {state?.execution_runs?.map((r:any)=><details key={r.grant}><summary>当前任务计算：{r.status}</summary><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(r,null,2)}</pre></details>)}
      <small>工具查询与隔离修复无需 R/D 授权。真实资源授权可跨任务复用；聊天与按钮审批同步。E 求解仍需合格计划与独立批准。</small>
      {error&&<p role="alert">{error}</p>}
    </div>
  </section>{reviewGrant&&task&&<ResearchSessionReview grant={reviewGrant} model={model} busy={busy} close={closeReview} approve={()=>void act(async()=>{
    await post(`/api/ui/tasks/${task}/capability/grants/${reviewGrant.id}/approve`,{fingerprint:reviewGrant.fingerprint});
    closeReview();
  })}/>}</>
}
