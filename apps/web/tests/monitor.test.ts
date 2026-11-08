import test from 'node:test';
import assert from 'node:assert/strict';
import {actualIterations,segmentIterations,mergeMonitorCounters,pointsForKind,downsample,mergePoints,seriesFor,withIterationGaps,type MonitorData,type MonitorPoint} from '../src/monitor.ts';
const point=(id:number,extra:Partial<MonitorPoint>={}):MonitorPoint=>({id,job_id:'fixture-only',iteration:id,added_iteration:id+1,sample_scope:'current_job',residuals:{energy:id===0?0:1/id},temperatures:{temperature:{value:0,unit:'K'}},gate:null,observed_at:null,elapsed_seconds:null,source:'TEST_ONLY',...extra});
test('history replay deduplicates immutable sample IDs and preserves source identity',()=>{const result=mergePoints([point(2),point(1)],[point(2),point(3)]);assert.deepEqual(result.map(p=>p.id),[1,2,3]);assert.ok(result.every(p=>p.source==='TEST_ONLY'))});
test('missing samples and invalid log residuals remain gaps, real zero temperature is retained',()=>{assert.equal(seriesFor([point(0)],'residuals','energy')[0].y,null);assert.equal(seriesFor([point(1)],'temperatures','temperature')[0].y,0);assert.equal(seriesFor([point(1)],'temperatures','missing')[0].y,null)});
test('large curve keeps endpoints, extrema and gaps without inventing averages',()=>{const samples=Array.from({length:10000},(_,i)=>({x:i,y:i===300?1000:i===301?-1000:i===400?null:Math.sin(i),point:point(i)}));const result=downsample(samples,700);assert.ok(result.length<=700);assert.equal(result[0],samples[0]);assert.equal(result.at(-1),samples.at(-1));assert.ok(result.some(p=>p.y===1000));assert.ok(result.some(p=>p.y===-1000));assert.ok(result.some(p=>p.y===null));assert.ok(result.every(p=>samples.includes(p)))});
test('downsampling never connects selected points across unobserved segments',()=>{const samples=Array.from({length:10000},(_,i)=>({x:i,y:i%3===0?null:Math.sin(i),point:point(i)}));const result=downsample(samples,500);for(let i=1;i<result.length;i++){const a=result[i-1],b=result[i];if(a.y!==null&&b.y!==null)assert.ok(samples.slice(a.x+1,b.x).every(p=>p.y!==null))}assert.ok(result.length<1000)});

test('run iteration KPI never substitutes native or requested counters for actual work',()=>{const last=point(1201,{iteration:3700});assert.equal(actualIterations({iterations:1200},last),1200);assert.equal(actualIterations({iterations:0},last),0);assert.equal(actualIterations(undefined,last),null);assert.equal(actualIterations(undefined,undefined),null);assert.equal(actualIterations({iterations:1200,iterations_added:null},last),null);assert.equal(actualIterations({iterations_added:NaN},last),null);assert.equal(actualIterations({iterations_added:-1},last),null);assert.equal(seriesFor([last],'residuals','energy','native')[0].x,3700)});

const snapshot=(added:number|null,extra:any={}):MonitorData=>({schema_version:1,task_id:'offline-task',execution_version:'v1',server_time:'',points:[],next_cursor:0,has_more:false,runs:[],availability:'available',jobs:[{job_id:'job-a',iterations_added:added,native_iteration_start:2500,native_iteration_latest:added===null?null:2500+added,segment_index:2,segment_iterations_completed:added===null?null:added-1000,segment_iterations_requested:250,...extra}]});
test('late events and replay preserve verified counts but leave event IDs and charts untouched',()=>{
 const previous=snapshot(1250),late=snapshot(1000);late.points=[point(100,{iteration:3500})];late.next_cursor=100;
 const merged=mergeMonitorCounters(previous,late);assert.equal(merged.jobs[0].iterations_added,1250);assert.equal(merged.jobs[0].native_iteration_latest,3750);assert.equal(merged.jobs[0].counter_status,'last_verified');assert.equal(merged.next_cursor,100);assert.equal(merged.points,late.points);
 assert.equal(mergeMonitorCounters(merged,snapshot(1500)).jobs[0].iterations_added,1500);
});
test('empty or truncated recovery is unknown and never filled with cached work',()=>{
 assert.equal(mergeMonitorCounters(snapshot(1250),snapshot(null)).jobs[0].iterations_added,null);
 assert.equal(actualIterations(mergeMonitorCounters(null,snapshot(null)).jobs[0]),null);
});
test('Job, task, execution version and load anchor switches never inherit another counter',()=>{
 const old=snapshot(2500);
 for(const fresh of [snapshot(10,{job_id:'job-b'}),{...snapshot(10),task_id:'other'},{...snapshot(10),execution_version:'v2'},snapshot(10,{native_iteration_start:0})])assert.equal(mergeMonitorCounters(old,fresh).jobs[0].iterations_added,10);
});
test('segment counters are measured progress and a separate requested denominator',()=>{
 assert.equal(segmentIterations(undefined),'未知');assert.equal(segmentIterations({segment_iterations_requested:250}),'未知');
 assert.equal(segmentIterations({segment_index:7,segment_iterations_completed:200,segment_iterations_requested:250}),'第 7 段 · 200 / 250');
 assert.equal(segmentIterations({segment_iterations_completed:0}),'0');
});
test('separate metric records at the same native iteration are not false gaps or hover targets',()=>{
 const residual=point(1,{iteration:3500,temperatures:{}}),temperature=point(2,{iteration:3500,residuals:{},temperatures:{heater:{value:327.998,unit:'K'}}}),gap=point(3,{iteration:3501,residuals:{},temperatures:{}}),partial=point(4,{iteration:3502,residuals:{},temperatures:{heater:{value:null,unit:'K'},other:{value:0,unit:'K'}}});
 const samples=[point(0,{iteration:2500,temperatures:{}}),residual,temperature,gap,partial];
 const temperatures=pointsForKind(samples,'temperatures');assert.deepEqual(temperatures,[temperature,gap,partial]);assert.equal(temperatures[0].iteration,3500);assert.equal(temperatures[0].temperatures.heater.value,327.998);assert.deepEqual(seriesFor(temperatures,'temperatures','heater').map(p=>p.y),[327.998,null,null]);
 assert.deepEqual(pointsForKind(samples,'residuals'),[samples[0],residual,gap]);assert.equal(samples.length,5);
});

test('scientific series default to added work and exclude loaded or unknown samples on either axis',()=>{
 const points=[point(1,{iteration:2500,added_iteration:0,sample_scope:'loaded_data'}),point(2,{iteration:2501,added_iteration:1}),point(3,{iteration:3500,added_iteration:1000}),point(4,{iteration:9999,added_iteration:null,sample_scope:'unknown'})];
 assert.deepEqual(seriesFor(points,'residuals','energy').map(p=>p.x),[1,1000]);
 assert.deepEqual(seriesFor(points,'residuals','energy','native').map(p=>p.x),[2501,3500]);
});

test('late full history follows iteration order and deduplicates overlapping Gate observations without changing cursors',()=>{
 const observed=(id:number,n:number)=>point(id,{iteration:2500+n,added_iteration:n,temperatures:{T:{value:327+n*.001,unit:'K'}},residuals:{}});
 const window=Array.from({length:201},(_,i)=>observed(i+1,800+i));
 const complete=Array.from({length:1500},(_,i)=>observed(1000+i,i+1));
 const ledger=mergePoints(window,complete),ids=ledger.map(p=>p.id);
 for(const axis of ['added','native'] as const){const series=seriesFor(ledger,'temperatures','T',axis);
  assert.equal(series.length,1500);assert.deepEqual(series.map(p=>p.x),Array.from({length:1500},(_,i)=>i+1+(axis==='native'?2500:0)));
  assert.ok(series.every(p=>p.y===327+p.point.added_iteration!*.001));
 }
 assert.deepEqual(ledger.map(p=>p.id),ids);assert.equal(ledger.length,1701);
});
test('conflicting duplicate values remain a gap while complementary metrics retain their real measurement',()=>{
 const a=point(1,{iteration:2501,added_iteration:1,temperatures:{T:{value:328,unit:'K'}}});
 const absent=point(2,{iteration:2501,added_iteration:1,temperatures:{}});
 assert.equal(seriesFor([a,absent],'temperatures','T')[0].y,328);
 const conflict=point(3,{iteration:2501,added_iteration:1,temperatures:{T:{value:329,unit:'K'}}});
 assert.equal(seriesFor([a,conflict,a],'temperatures','T')[0].y,null);
});
test('missing iteration ranges remain disconnected before extrema downsampling',()=>{
 const a=point(1,{iteration:2501,added_iteration:1}),b=point(2,{iteration:2503,added_iteration:3});
 const result=withIterationGaps(seriesFor([b,a],'temperatures','temperature'));
 assert.deepEqual(result.map(p=>[p.x,p.y]),[[1,0],[3,null],[3,0]]);
 assert.equal(a.temperatures.temperature.value,0);assert.equal(b.temperatures.temperature.value,0);
});
