import {useEffect,useState} from 'react';
import {api} from '../api';
export function ArchiveHistory({tasks,resume,close}:{tasks:any[];resume:(id:string)=>void;close:()=>void}){
 const [archive,setArchive]=useState<any>(null),[error,setError]=useState('');
 useEffect(()=>{let active=true;void api('/api/ui/archive').then(v=>{if(active)setArchive(v)}).catch(e=>{if(active)setError(String(e))});return()=>{active=false}},[]);
 return <section className="card main-inner" aria-label="历史记录"><div className="cardhead"><strong>历史记录 · 主动查看</strong><button className="btn sm" onClick={close}>关闭历史</button></div><div className="cardbody">
 <h3>本实例任务</h3>{tasks.length?tasks.map(t=><button className="btn" key={t.task_id} onClick={()=>resume(t.task_id)}>{t.goal} · {t.task_id}</button>):<p>本实例尚无任务。</p>}
 {error&&<p role="alert">{error}</p>}<h3>保留的生产历史（只读快照）</h3><p>不会绑定为本窗口当前任务，不提供审批或求解操作。快照时间：{archive?.captured_at||'无历史快照'}</p>
 {archive?.records.map((r:any)=><details key={r.task_id}><summary>{r.model_name} · {r.goal} · {r.task_id}</summary><p>原生 Session：{r.session_id}</p><h4>历史对话</h4>{r.messages.map((m:any)=><div key={m.id}><p>{m.text}</p><pre style={{whiteSpace:'pre-wrap'}}>{m.result||m.status}</pre></div>)}<h4>DSH 历史可见回复</h4>{(r.assistant_messages||[]).map((m:any)=><div key={m.event_id}><small>原事件 #{m.event_id} · {m.created_at}</small><pre style={{whiteSpace:'pre-wrap'}}>{m.text}</pre></div>)}<h4>原三阶段审批与草案</h4><pre className="evidence-json">{JSON.stringify({reviews:r.reviews,drafts:r.drafts},null,2)}</pre></details>)}
 <h3>真实历史 Job：{archive?.jobs.length??0} 个</h3>{archive?.jobs.map((j:any)=><details key={j.job_id}><summary>{j.job_id} · {j.state} · {j.trial_id}</summary><pre className="evidence-json">{JSON.stringify(j,null,2)}</pre></details>)}
 <h3>已保存报告</h3>{archive?.reports.map((r:any)=><p key={r.id}><a href={'/api/ui/archive/report/'+r.id} target="_blank" rel="noreferrer">下载历史报告 · {r.task_id}</a><small> SHA256 {r.sha256}</small></p>)}{archive&&!archive.reports.length&&<p>没有已保存的历史 PDF；不补造报告。</p>}
 </div></section>
}
