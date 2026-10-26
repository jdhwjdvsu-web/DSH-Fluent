import {useEffect,useState} from 'react';
import {api,post} from '../api';

export function SourceChanges({task}:{task:string}){
 const [candidate,setCandidate]=useState<any>(null),[error,setError]=useState(''),[sending,setSending]=useState(false);
 const path='/api/ui/tasks/'+task+'/source-changes';
 useEffect(()=>{let alive=true;const update=()=>void api(path).then(r=>{if(alive)setCandidate(r.candidate)}).catch(e=>{if(alive)setError(e.message)});update();const timer=setInterval(update,2000);return()=>{alive=false;clearInterval(timer)}},[path]);
 async function decide(decision:string){setSending(true);setError('');try{await post(path+'/'+candidate.id+'/decision',{fingerprint:candidate.fingerprint,decision});setCandidate((await api(path)).candidate)}catch(e){setError((e as Error).message)}finally{setSending(false)}}
 async function open(){setError('');try{const r=await post(path+'/'+candidate.id+'/open');window.location.assign(r.url)}catch(e){setError((e as Error).message)}}
 return <details className="tracebox" data-testid="source-changes"><summary className="trace-summary">隔离源码修改 · {candidate?.status||'尚未提交'}</summary><div className="sectcontent">
 <p>DSH 使用原生工具修改并测试后，调用 development_submit 提交。你可点击批准，或在聊天中输入“批准应用当前修改”。不会替换当前服务，也不授予 Fluent 权限。</p>
 {error&&<p role="alert" className="error-banner">{error}</p>}
 {candidate&&<><strong>{candidate.summary}</strong><p>{candidate.id} · {candidate.status}</p><p>指纹：{candidate.fingerprint}</p>
 <details><summary>查看源码 diff（{Object.keys(candidate.changes).length} 个文件）</summary><pre style={{maxHeight:320,overflow:'auto',whiteSpace:'pre-wrap'}}>{candidate.diff}</pre></details>
 <details><summary>测试与独立资格检查 · {candidate.tests?.status||'未完成'}</summary><pre style={{maxHeight:260,overflow:'auto',whiteSpace:'pre-wrap'}}>{JSON.stringify(candidate.tests?.counts)}{'\n'}{candidate.tests?.console||candidate.error}</pre><p>此处只证明离线测试，不是 Fluent 验证。</p></details>
 {candidate.status==='AWAITING_APPROVAL'&&<div className="quickchips"><button type="button" className="chip" disabled={sending} onClick={()=>void decide('accept')}>批准应用当前修改</button><button type="button" className="chip" disabled={sending} onClick={()=>void decide('revise')}>拒绝当前源码候选</button></div>}
 {['APPROVED','BUILDING'].includes(candidate.status)&&<p>服务端正在构建及验证独立实例；原服务保持运行。</p>}
 {candidate.status==='APPLIED'&&<><p>新实例接口与身份已验证，研发指针已切换。原研究为只读参考，新 Task / Session 不继承执行批准。</p><button type="button" className="chip" onClick={()=>void open()}>进入已验证的新研发实例</button><pre>{JSON.stringify(candidate.verification,null,2)}</pre></>}
 {['ROLLED_BACK','RECOVERY_REQUIRED','TESTS_FAILED'].includes(candidate.status)&&<p role="alert">{candidate.error||'测试未通过，请让 DSH 阅读结果并修改后重新提交。'}；当前服务保留。{candidate.status==='RECOVERY_REQUIRED'?'服务重启时应用状态不确定，必须核对原子指针和自有子进程，不能自动重放。':''}</p>}</>}
 </div></details>
}
