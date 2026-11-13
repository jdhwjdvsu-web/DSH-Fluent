import {versionQuery,assertVersion} from '../executionVersions';
import {executionStatus} from '../executionStatus';
import type {ExecutionVersion} from '../api';
import {useEffect,useMemo,useState} from 'react';
import {api} from '../api';
import {actualIterations,counter,segmentIterations,mergeMonitorCounters,mergePoints,type MonitorData,type MonitorPoint} from '../monitor';
import {ConvergenceChart} from './ConvergenceChart';
import {ExperimentReport} from './ExperimentReport';
export function RunMonitor({task,executionVersion,version,runs=[]}:{task?:string;executionVersion?:string;version?:ExecutionVersion;runs?:any[]}){
 const [points,setPoints]=useState<MonitorPoint[]>([]),[snapshot,setSnapshot]=useState<MonitorData|null>(null),[selected,setSelected]=useState(''),[error,setError]=useState(''),[loading,setLoading]=useState(!!task);
 useEffect(()=>{if(!task)return;let closed=false,cursor=0,timer:ReturnType<typeof setTimeout>,recover=true;const controller=new AbortController();
  async function poll(){try{let batch:MonitorPoint[]=[],page:MonitorData;const reset=recover;if(reset)cursor=0;
    do{page=await api<MonitorData>(`/api/ui/tasks/${encodeURIComponent(task!)}/monitor?compact=true&after=${cursor}&limit=2000&${versionQuery(executionVersion)}`,{signal:controller.signal});if(closed)return;if(page.task_id!==task)throw Error('监控数据任务身份不匹配');
     assertVersion(page,executionVersion);batch=mergePoints(batch,page.points);if(page.has_more&&page.next_cursor<=cursor)throw Error('历史游标未推进，已暂停补齐');cursor=page.next_cursor;
    }while(page.has_more&&!closed);
    if(closed)return;setPoints(old=>reset?batch:batch.length?mergePoints(old,batch):old);setSnapshot(old=>mergeMonitorCounters(old,page!));setLoading(false);setError('');recover=false;
   }catch(e){if(!closed){recover=true;setLoading(false);setError((e as Error).message)}}finally{if(!closed)timer=setTimeout(poll,2500)}}
  void poll();return()=>{closed=true;controller.abort();clearTimeout(timer)};
 },[task,executionVersion]);
 const scoped=!!snapshot&&snapshot.task_id===task&&(!executionVersion||snapshot.execution_version===executionVersion);
 const currentSnapshot=scoped?snapshot:null,currentPoints=scoped?points:[];
 const jobs=useMemo(()=>[...new Set([...(currentSnapshot?.jobs||[]).map(j=>j.job_id||j.id).filter(Boolean),...currentPoints.map(p=>p.job_id)])],[currentSnapshot,currentPoints]);
 const active=currentSnapshot?.jobs.find(j=>['CREATED','RUNNING'].includes(j.worker_state));
 const job=jobs.includes(selected)?selected:active?.job_id||jobs.at(-1)||'';
 const actual=useMemo(()=>currentPoints.filter(p=>p.job_id===job),[currentPoints,job]);
 const meta=currentSnapshot?.jobs.find(j=>(j.job_id||j.id)===job),last=actual.reduce<MonitorPoint|undefined>((latest,p)=>!latest||p.iteration>latest.iteration?p:latest,undefined);
 const status=executionStatus(version,currentSnapshot?.runs?.length?currentSnapshot.runs:runs,currentSnapshot?.jobs||runs.flatMap(run=>run.jobs||[]),meta);
 const guard=meta?.thermal_guard;
 const balance=(n:unknown)=>typeof n==='number'&&Number.isFinite(n)?(100*n).toPrecision(4)+'%':'待核验';
 return <><div className="monitor-kpis"><div><span>求解状态</span><strong>{!task?'未选择任务':loading&&!version&&!runs.length?'恢复中':status.label}</strong>{(executionVersion||meta?.inlet_angles_deg)&&<small>{status.detail}</small>}{active?.inlet_angles_deg&&<small>运行中 {active.inlet_angles_deg.join('° / ')}°</small>}</div><IterationProgress meta={meta} disconnected={!!error}/><div><span>质量 Gate</span><strong>{meta?.gate?.status||last?.gate?.status||'待核验'}</strong>{guard&&<small>已核验窗口误差 · 质量 {balance(guard.mass_error_max)} · 热量 {balance(guard.heat_error_max)}</small>}</div><div><span>数据同步</span><strong>{error?'正在恢复':loading?'读取历史':currentSnapshot?'已同步':'等待数据'}</strong><small>{meta?.updated_at?'Job 更新 '+new Date(meta.updated_at).toLocaleTimeString():''}</small><small>{currentSnapshot?.server_time?'同步 '+new Date(currentSnapshot.server_time).toLocaleTimeString():''}</small>{typeof meta?.remaining_budget_seconds==='number'&&<small>Campaign 剩余 {Math.floor(meta.remaining_budget_seconds/60)} 分 {meta.remaining_budget_seconds%60} 秒</small>}</div></div>
 {status.error&&<div className="sync-banner" role="alert">执行失败：{status.error} · {status.detail}</div>}
 {guard?.samples>0&&<details className="below"><summary>最新实测窗口 Gate · {guard.passed?'PASS':'FAIL'}</summary><p>{guard.samples} 点 · 残差 {guard.residual_window_pass===undefined?'未知':guard.residual_window_pass?'PASS':'FAIL'} · 质量 {balance(guard.mass_error_max)} · 热量 {balance(guard.heat_error_max)}</p><p>最高温跨度 {guard.temperature_spans_K?.heater_max_temperature?.toFixed(6)??'未知'} K · 平均温跨度 {guard.temperature_spans_K?.heater_avg_temperature?.toFixed(6)??'未知'} K</p></details>}
 <div className="monitor-selector"><label>当前作业<select aria-label="选择监控作业" value={job} onChange={e=>setSelected(e.target.value)} disabled={!jobs.length}>{!jobs.length&&<option value="">尚无真实 Job</option>}{jobs.map(id=>{const j=currentSnapshot?.jobs.find(v=>(v.job_id||v.id)===id);return <option value={id} key={id}>{j?.inlet_angles_deg?`${j.trial_id} · ${j.inlet_angles_deg.join('° / ')}° · `+id:id}</option>})}</select></label><span>{loading?'正在恢复完整历史…':'每 2.5 秒读取服务端记录'} · {actual.length} 个采样点</span></div>
 {error&&<div className="sync-banner" role="status">监控连接正在恢复，保留最后一次真实数据。{error}</div>}
 <ConvergenceChart key={job} points={actual}/><ExperimentReport key={(task||'empty')+(executionVersion||'')} task={task} executionVersion={executionVersion}/></>;
}

// Stateless presentation also exercised by server-rendered UI regressions.
export function IterationProgress({meta,disconnected=false}:{meta?:import('../monitor').IterationCounters;disconnected?:boolean}){
 return <div><span>本次新增迭代</span><strong>{actualIterations(meta)??'未知'}</strong><small>Fluent 原生累计：{counter(meta?.native_iteration_latest)??'未知'}</small><small>当前分段：{segmentIterations(meta)}</small><small>{disconnected||meta?.counter_status==='last_verified'?'最后核验记录，等待同步':meta?.counter_source==='unknown'||actualIterations(meta)===null?'暂无可靠执行计数':'已核验记录'}</small></div>;
}
