export type MonitorPoint={id:number;job_id:string;trial_id?:string;iteration:number;added_iteration?:number|null;sample_scope?:string;residuals:Record<string,number|null>;temperatures:Record<string,{value:number|null;unit:string}>;balances?:Record<string,{value:number|null;unit:string}>;gate:any;observed_at:string|null;elapsed_seconds:number|null;source:string};
export type CurveKind='residuals'|'temperatures'|'balances';
export type MonitorData={execution_version?:string;schema_version:number;task_id:string;server_time:string;points:MonitorPoint[];next_cursor:number;has_more:boolean;jobs:any[];runs:any[];availability:string};
export type Sample={x:number;y:number|null;point:MonitorPoint};
export function mergePoints(old:MonitorPoint[],incoming:MonitorPoint[]){
 const map=new Map(old.map(p=>[p.id,p]));for(const p of incoming)if(Number.isFinite(p.id)&&Number.isFinite(p.iteration))map.set(p.id,p);
 return [...map.values()].sort((a,b)=>a.id-b.id);
}
// Preserve endpoints, gaps and extrema per bucket. Source samples are never averaged or interpolated.
export function downsample(samples:Sample[],limit=700):Sample[]{
 if(samples.length<=limit)return samples;
 const result:Sample[]=[samples[0]],size=Math.ceil((samples.length-2)/Math.max(1,Math.floor((limit-2)/3)));
 for(let start=1;start<samples.length-1;start+=size){const bucket=samples.slice(start,Math.min(samples.length-1,start+size));
  const valid=bucket.filter(p=>p.y!==null&&Number.isFinite(p.y));const picks:Sample[]=[];
  if(valid.length){picks.push(valid.reduce((a,b)=>a.y!<b.y!?a:b),valid.reduce((a,b)=>a.y!>b.y!?a:b));}
  const gap=bucket.find(p=>p.y===null);if(gap)picks.push(gap);
  result.push(...[...new Set(picks)].sort((a,b)=>bucket.indexOf(a)-bucket.indexOf(b)));
 }result.push(samples.at(-1)!);
 // Extrema may come from different observed segments. Keep a gap between any
 // selected pair separated by missing data, even when a bucket holds many gaps.
 const safe:Sample[]=[];let cursor=0;
 for(const selected of result){let gap:Sample|undefined;while(cursor<samples.length&&samples[cursor]!==selected){if(samples[cursor].y===null)gap=samples[cursor];cursor++}
  if(gap&&safe.at(-1)?.y!==null&&selected.y!==null)safe.push(gap);safe.push(selected);cursor++;
 }return safe;
}
export function analysisPoints(points:MonitorPoint[]){return points.filter(p=>p.sample_scope==='current_job'&&typeof p.added_iteration==='number'&&p.added_iteration>0)}
export function seriesFor(points:MonitorPoint[],kind:CurveKind,key:string,axis:'added'|'native'='added'):Sample[]{
 const byIteration=new Map<string,{sample:Sample;conflict:boolean}>();
 for(const point of analysisPoints(points)){
  const raw=kind==='residuals'?point.residuals?.[key]:point[kind]?.[key]?.value;
  const sample:Sample={x:axis==='added'?point.added_iteration!:point.iteration,y:typeof raw==='number'&&Number.isFinite(raw)&&(kind!=='residuals'||raw>0)?raw:null,point};
  const identity=JSON.stringify([point.job_id,point.iteration,point.added_iteration]),old=byIteration.get(identity);
  if(!old){byIteration.set(identity,{sample,conflict:false});continue}
  if(old.conflict)continue;
  if(old.sample.y!==null&&sample.y!==null&&Math.abs(old.sample.y-sample.y)>1e-12*Math.max(1,Math.abs(old.sample.y),Math.abs(sample.y))){
   byIteration.set(identity,{sample:{...sample,y:null},conflict:true});
  }else if(sample.y!==null&&(old.sample.y===null||point.id>old.sample.point.id))byIteration.set(identity,{sample,conflict:false});
 }
 // Cursor order remains immutable in mergePoints; scientific display order is
 // the measured iteration. Late complete-file backfill must never draw a
 // diagonal from a completed Gate window back to the start of the Job.
 return [...byIteration.values()].map(v=>v.sample).sort((a,b)=>a.x-b.x||a.point.job_id.localeCompare(b.point.job_id)||a.point.id-b.point.id);
}
export function withIterationGaps(samples:Sample[]):Sample[]{
 const result:Sample[]=[];
 for(const sample of samples){const previous=result.at(-1);
  if(previous&&previous.y!==null&&sample.y!==null&&(previous.point.job_id!==sample.point.job_id||sample.x-previous.x>1))result.push({...sample,y:null});
  result.push(sample);
 }return result;
}

export type IterationCounters={iterations?:number|null;iterations_added?:number|null;native_iteration_start?:number|null;native_iteration_latest?:number|null;segment_index?:number|null;segment_iterations_completed?:number|null;segment_iterations_requested?:number|null;counter_source?:string;counter_status?:string};
export const counter=(value:unknown)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0?value:null;
// Native chart coordinates must never substitute for work performed in this Job.
export function actualIterations(job:IterationCounters|undefined,_last?:MonitorPoint){
 return counter(job?.iterations_added!==undefined?job.iterations_added:job?.iterations);
}
export function segmentIterations(job:IterationCounters|undefined){
 const done=counter(job?.segment_iterations_completed),requested=counter(job?.segment_iterations_requested),index=counter(job?.segment_index);
 return done===null?'未知':`${index===null?'':`第 ${index} 段 · `}${done}${requested===null?'':` / ${requested}`}`;
}
// Replayed historical checkpoints can arrive with newer event IDs. Keep only
// counter facts monotonic within the same task/version/Job and load anchor.
// Unknown input stays unknown; retaining old numbers would hide truncated logs.
export function mergeMonitorCounters(previous:MonitorData|null,incoming:MonitorData):MonitorData{
 if(!previous||previous.task_id!==incoming.task_id||previous.execution_version!==incoming.execution_version)return incoming;
 const fields=['iterations_added','native_iteration_start','native_iteration_latest','segment_index','segment_iterations_completed','segment_iterations_requested','counter_source'] as const;
 return {...incoming,jobs:incoming.jobs.map(job=>{
  const old=previous.jobs.find(j=>(j.job_id||j.id)===(job.job_id||job.id));
  if(!old||!job.job_id&&!job.id||counter(job.iterations_added)===null||counter(old.iterations_added)===null||counter(job.native_iteration_start)===null||old.native_iteration_start!==job.native_iteration_start)return job;
  if(job.iterations_added>=old.iterations_added)return job;
  const retained={...job};for(const key of fields)retained[key]=old[key];retained.counter_status='last_verified';return retained;
 })};
}
export function pointsForKind(points:MonitorPoint[],kind:CurveKind){
 const kinds:CurveKind[]=['residuals','temperatures','balances'];
 const hasValues=(point:MonitorPoint,metric:CurveKind)=>Object.values(point[metric]||{}).some(entry=>{const value=typeof entry==='object'&&entry!==null?entry.value:entry;return typeof value==='number'&&Number.isFinite(value)});
 return points.filter(point=>hasValues(point,kind)||!kinds.some(metric=>hasValues(point,metric)));
}
