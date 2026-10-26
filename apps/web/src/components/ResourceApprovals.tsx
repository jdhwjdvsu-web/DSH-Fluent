import {useState} from 'react';
import {post} from '../api';

export function ResourceApprovals({task,grants}:{task:string;grants:any[]}){
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  async function approve(g:any){setBusy(true);setError('');try{
    await post(`/api/ui/tasks/${task}/capability/grants/${g.id}/approve`,{fingerprint:g.fingerprint});
  }catch(e){setError(String(e))}finally{setBusy(false)}}
  return <section><h3>真实资源审批 · R/D/E</h3>{grants.filter(g=>['D','RD','E'].includes(g.payload.level)).map(g=><details key={g.id} open={g.status==='AWAITING_APPROVAL'}>
    <summary>{g.payload.level} · {g.status}</summary><p><code>{g.id}</code></p>
    <p>范围：{g.payload.operations.join('、')}<br/>额度：{g.payload.budget.operations} 次操作，{g.payload.budget.seconds} 秒，{g.payload.budget.iterations} 次迭代。</p>
    <p>审批指纹：<code>{g.fingerprint}</code></p><details><summary>完整资源、参数及代码范围</summary><pre style={{whiteSpace:'pre-wrap'}}>{JSON.stringify(g.payload,null,2)}</pre></details>
    {g.status==='AWAITING_APPROVAL'&&<button className="btn gold block" disabled={busy} onClick={()=>void approve(g)}>批准上述 {g.payload.level==='E'?'执行计划':g.payload.level+' 资源范围'}</button>}
    {g.status==='APPROVED'&&g.payload.level==='E'&&<button className="btn block" disabled={busy} onClick={()=>{setBusy(true);setError('');void post(`/api/ui/tasks/${task}/capability/execution/${g.id}/start`).catch(e=>setError(String(e))).finally(()=>setBusy(false))}}>按已批准计划开始计算</button>}
  </details>)}<p className="note">聊天中可输入“批准当前 D 方案”“批准当前持久研发授权”或“批准当前执行计划”。多个待审对象时请用“批准 grant-完整ID”。接受草案不等于允许求解。</p>{error&&<p role="alert">{error}</p>}</section>
}
