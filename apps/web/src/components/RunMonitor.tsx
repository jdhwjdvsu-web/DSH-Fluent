import {versionQuery,assertVersion} from '../executionVersions';
import {executionStatus} from '../executionStatus';
import type {ExecutionVersion} from '../api';
import {useEffect,useMemo,useState} from 'react';
import {api} from '../api';
import {actualIterations,mergePoints,type MonitorData,type MonitorPoint} from '../monitor';
import {ConvergenceChart} from './ConvergenceChart';
import {ExperimentReport} from './ExperimentReport';
export function RunMonitor({task,executionVersion,version,runs=[]}:{task?:string;executionVersion?:string;version?:ExecutionVersion;runs?:any[]}){
 const [points,setPoints]=useState<MonitorPoint[]>([]),[snapshot,setSnapshot]=useState<MonitorData|null>(null),[selected,setSelected]=useState(''),[error,setError]=useState(''),[loading,setLoading]=useState(!!task);
 useEffect(()=>{if(!task)return;let closed=false,cursor=0,timer:ReturnType<typeof setTimeout>,recover=true;const controller=new AbortController();
  async function poll(){try{let batch:MonitorPoint[]=[],page:MonitorData;const reset=recover;if(reset)cursor=0;
    do{page=await api<MonitorData>(`/api/ui/tasks/${encodeURIComponent(task!)}/monitor?after=${cursor}&limit=2000&${versionQuery(executionVersion)}`,{signal:controller.signal});if(closed)return;if(page.task_id!==task)throw Error('监控数据任务身份不匹配');
     assertVersion(page,executionVersion);batch=mergePoints(batch,page.points);if(page.has_more&&page.next_cursor<=cursor)throw Error('历史游标未推进，已暂停补齐');cursor=page.next_cursor;
    }while(page.has_more&&!closed);
    if(closed)return;setPoints(old=>reset?batch:batch.length?mergePoints(old,batch):old);setSnapshot(page!);setLoading(false);setError('');recover=false;
   }catch(e){if(!closed){recover=true;setLoading(false);setError((e as Error).message)}}finally{if(!closed)timer=setTimeout(poll,2500)}}
  void poll();return()=>{closed=true;controller.abort();clearTimeout(timer)};
 },[task,executionVersion]);
 const jobs=useMemo(()=>[...new Set([...(snapshot?.jobs||[]).map(j=>j.job_id||j.id).filter(Boolean),...points.map(p=>p.job_id)])],[snapshot,points]);
 const job=jobs.includes(selected)?selected:jobs.at(-1)||'';
 const actual=useMemo(()=>points.filter(p=>p.job_id===job),[points,job]);
 const meta=snapshot?.jobs.find(j=>(j.job_id||j.id)===job),last=actual.at(-1);
 const status=executionStatus(version,snapshot?.runs?.length?snapshot.runs:runs,snapshot?.jobs||runs.flatMap(run=>run.jobs||[]),meta);
 return <><div className="monitor-kpis"><div><span>求解状态</span><strong>{!task?'未选择任务':loading&&!version&&!runs.length?'恢复中':status.label}</strong>{executionVersion&&<small>{status.detail}</small>}</div><div><span>实际迭代</span><strong>{actualIterations(meta,last)??'—'}</strong></div><div><span>质量 Gate</span><strong>{last?.gate?.status||meta?.gate?.status||'待核验'}</strong></div><div><span>数据同步</span><strong>{error?'正在恢复':loading?'读取历史':snapshot?'已同步':'等待数据'}</strong><small>{snapshot?.server_time?new Date(snapshot.server_time).toLocaleTimeString():''}</small></div></div>
 {status.error&&<div className="sync-banner" role="alert">执行失败：{status.error} · {status.detail}</div>}
 <div className="monitor-selector"><label>当前作业<select aria-label="选择监控作业" value={job} onChange={e=>setSelected(e.target.value)} disabled={!jobs.length}>{!jobs.length&&<option value="">尚无真实 Job</option>}{jobs.map(id=><option value={id} key={id}>{id}</option>)}</select></label><span>{loading?'正在恢复完整历史…':'每 2.5 秒读取服务端记录'} · {actual.length} 个采样点</span></div>
 {error&&<div className="sync-banner" role="status">监控连接正在恢复，保留最后一次真实数据。{error}</div>}
 <ConvergenceChart key={job} points={actual}/><ExperimentReport key={(task||'empty')+(executionVersion||'')} task={task} executionVersion={executionVersion}/></>;
}
