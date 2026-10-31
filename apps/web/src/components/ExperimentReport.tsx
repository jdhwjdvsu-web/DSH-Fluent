import {useEffect,useRef,useState} from 'react';
import {api,responseError} from '../api';
import {versionQuery,assertVersion} from '../executionVersions';
export function ExperimentReport({task,executionVersion}:{task?:string;executionVersion?:string}){
 const [status,setStatus]=useState(''),[error,setError]=useState(''),[download,setDownload]=useState('');
 const active=useRef<AbortController|null>(null),url=useRef('');
 useEffect(()=>()=>{active.current?.abort();if(url.current)URL.revokeObjectURL(url.current)},[]);
 async function generate(){if(!task||active.current)return;const controller=new AbortController();active.current=controller;setError('');setStatus('正在读取当前任务证据');setDownload('');
  try{const report=await api(`/api/ui/tasks/${encodeURIComponent(task)}/report?${versionQuery(executionVersion)}`,{signal:controller.signal});if(report.task_id!==task)throw Error('报告任务身份不匹配，已阻止下载。');
   assertVersion(report,executionVersion);setStatus('正在生成实验报告 PDF');const response=await fetch(`/api/ui/tasks/${encodeURIComponent(task)}/report.pdf?${versionQuery(executionVersion)}`,{credentials:'same-origin',signal:controller.signal});
   if(!response.ok){const body=await response.json().catch(()=>({}));throw responseError(response.status,body.detail||body.code||String(response.status))}
   if(!response.headers.get('content-type')?.includes('application/pdf'))throw Error('服务端未返回 PDF 文件，请检查报告服务。');
   const blob=await response.blob();if(controller.signal.aborted)return;if(url.current)URL.revokeObjectURL(url.current);url.current=URL.createObjectURL(blob);setDownload(url.current);setStatus('报告已生成 · 当前任务数据快照');
  }catch(e){if(!controller.signal.aborted){setError((e as Error).message);setStatus('生成未完成')}}finally{active.current=null}
 }
 const busy=!!active.current;
 return <section className="report-card"><div><strong>实验报告</strong><p>汇总当前任务的模型、科学配置、真实曲线、Gate 与复算证据。</p><small>未完成或缺失的结果将在报告中如实标注。</small></div><div className="report-actions"><button className="btn dark" disabled={!task||busy} onClick={()=>void generate()}>{busy?'正在生成…':'↓ 生成实验报告'}</button>{download&&<a className="btn" href={download} download={`DSH-Fluent-${task}${executionVersion?'-'+executionVersion:''}.pdf`}>下载 PDF</a>}{status&&<span role="status">{status}</span>}{error&&<p role="alert">{error}<br/>可重试读取报告，不会重复求解。</p>}</div></section>;
}
