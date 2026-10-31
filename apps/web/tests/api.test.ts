import test from 'node:test';
import assert from 'node:assert/strict';
import {api,ApiError,authRequired,onAuthChange,uncertainResponse,bootstrap,visibleText,observable,connectEvents,sendMessage} from '../src/api.ts';

test('browser projection excludes hidden reasoning and provider replay',()=>{
  const row={id:1,kind:'session.event',created_at:'2026-01-01',payload:{type:'assistant/message',data:{message:{content:[{type:'reasoning',text:'HIDDEN'},{type:'text',text:'VISIBLE'}]}}}};
  assert.equal(visibleText(row),'VISIBLE');
  assert.equal(observable({...row,kind:'ui.event_omitted'}),null);
  assert.equal(observable({...row,payload:{type:'request/header'}}),null);
});

test('real tool failure remains failure, not idle success',()=>{
  const row={id:2,kind:'tool.result',created_at:'2026-01-01',payload:{tool:'read_native',ok:false,error:{code:'CAPABILITY_NOT_FOUND'}}};
  assert.equal(observable(row)?.failed,true);
  assert.match(observable(row)!.detail,/CAPABILITY_NOT_FOUND/);
});

test('offline client replay deduplicates IDs and never replays a mutation',async()=>{
  const requests:string[]=[];const delivered:number[]=[];let source:any;
  const previousFetch=globalThis.fetch,previousSource=(globalThis as any).EventSource;
  globalThis.fetch=(async(path:any,options:any)=>{requests.push((options?.method||'GET')+' '+path);return {ok:true,json:async()=>({events:[{id:7,kind:'task.created',payload:{},created_at:'2026-01-01'}]})} as Response}) as typeof fetch;
  class Events {handlers:Record<string,Function>={};closed=false;constructor(){source=this}addEventListener(name:string,fn:Function){this.handlers[name]=fn}close(){this.closed=true}}
  (globalThis as any).EventSource=Events;
  try{
    const close=connectEvents('OFFLINE_TEST',rows=>delivered.push(...rows.map(r=>r.id)),()=>{});
    await new Promise(resolve=>setTimeout(resolve,0));
    source.handlers.agent({data:JSON.stringify({id:7})});source.handlers.agent({data:JSON.stringify({id:8})});
    assert.deepEqual(delivered,[7,8]);assert.ok(requests.every(r=>r.startsWith('GET ')));close();assert.equal(source.closed,true);
  }finally{globalThis.fetch=previousFetch;(globalThis as any).EventSource=previousSource}
});

test('explicit stable message ID is preserved on a caller retry',async()=>{
  const previous=globalThis.fetch;const bodies:any[]=[];
  globalThis.fetch=(async(_path:any,options:any)=>{bodies.push(JSON.parse(options.body));return {ok:true,json:async()=>({accepted:true})} as Response}) as typeof fetch;
  try{await sendMessage('OFFLINE_TEST','same','p1-message-idempotent');await sendMessage('OFFLINE_TEST','same','p1-message-idempotent');assert.deepEqual(bodies[0],bodies[1])}finally{globalThis.fetch=previous}
});

test('SSE failure closes stream and explicitly backfills after last delivered cursor using GET only',async()=>{
 const prior={fetch:globalThis.fetch,source:(globalThis as any).EventSource,window:(globalThis as any).window};let source:any,reconnect:Function=()=>{};const paths:string[]=[],ids:number[]=[];
 globalThis.fetch=(async(path:any,options:any)=>{assert.equal(options?.method,undefined);paths.push(path);return {ok:true,json:async()=>({events:[{id:paths.length===1?5:6,kind:'task.created',payload:{},created_at:'2026-01-01'}]})} as Response}) as typeof fetch;
 class Events {handlers:Record<string,Function>={};closed=false;constructor(){source=this}addEventListener(name:string,fn:Function){this.handlers[name]=fn}close(){this.closed=true}}
 (globalThis as any).EventSource=Events;(globalThis as any).window={setTimeout:(fn:Function)=>{reconnect=fn;return 1}};
 try{const close=connectEvents('TEST',rows=>ids.push(...rows.map(r=>r.id)),()=>{});await new Promise(r=>setTimeout(r,0));const first=source;first.onerror();assert.equal(first.closed,true);reconnect();await new Promise(r=>setTimeout(r,0));assert.match(paths[1],/after=5$/);assert.deepEqual(ids,[5,6]);close()}finally{globalThis.fetch=prior.fetch;(globalThis as any).EventSource=prior.source;(globalThis as any).window=prior.window}
});

test('expired authorization blocks mutations, retains unknown receipt semantics and permits GET-only recovery',async()=>{
 const previous=globalThis.fetch;const priorLocation=(globalThis as any).location;const calls:string[]=[];const transitions:boolean[]=[];const stop=onAuthChange(v=>transitions.push(v));
 globalThis.fetch=(async(path:any,options:any)=>{calls.push((options?.method||'GET')+' '+path);return {ok:path==='/api/ui/bootstrap',status:403,json:async()=>path==='/api/ui/bootstrap'?{human_control:'test'}:{detail:'LOCAL_AUTH_REQUIRED'}} as Response}) as typeof fetch;
 try{await assert.rejects(api('/protected'),/本地授权已失效/);assert.equal(authRequired(),true);await assert.rejects(sendMessage('test','never send'),/本地授权已失效/);assert.deepEqual(calls,['GET /protected']);assert.equal(uncertainResponse(new ApiError(403,'LOCAL_AUTH_REQUIRED')),true);assert.equal(uncertainResponse(new ApiError(403,'HUMAN_CONTROL_REQUIRED')),true);assert.equal(uncertainResponse(new ApiError(409,'INVALID_PLAN')),false);(globalThis as any).location={hash:''};await bootstrap();assert.equal(authRequired(),false);assert.deepEqual(calls,['GET /protected','GET /api/ui/bootstrap']);assert.deepEqual(transitions,[true,true,false])}finally{stop();globalThis.fetch=previous;(globalThis as any).location=priorLocation}
});
