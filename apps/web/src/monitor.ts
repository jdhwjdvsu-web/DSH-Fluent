export type MonitorPoint={id:number;job_id:string;trial_id?:string;iteration:number;residuals:Record<string,number|null>;temperatures:Record<string,{value:number|null;unit:string}>;gate:any;observed_at:string|null;elapsed_seconds:number|null;source:string};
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
export function seriesFor(points:MonitorPoint[],kind:'residuals'|'temperatures',key:string):Sample[]{
 return points.map(point=>{const raw=kind==='residuals'?point.residuals?.[key]:point.temperatures?.[key]?.value;
  return {x:point.iteration,y:typeof raw==='number'&&Number.isFinite(raw)&&(kind!=='residuals'||raw>0)?raw:null,point};});
}

// Job iterations count work in this run; Fluent sample counters may include loaded Data history.
export function actualIterations(job:{iterations?:number|null}|undefined,last:MonitorPoint|undefined){
 return job?.iterations??last?.iteration??null;
}
export function pointsForKind(points:MonitorPoint[],kind:'residuals'|'temperatures'){
 const hasValues=(point:MonitorPoint,metric:'residuals'|'temperatures')=>Object.values(point[metric]||{}).some(entry=>{const value=typeof entry==='object'&&entry!==null?entry.value:entry;return typeof value==='number'&&Number.isFinite(value)});
 return points.filter(point=>hasValues(point,kind)||!hasValues(point,kind==='residuals'?'temperatures':'residuals'));
}
