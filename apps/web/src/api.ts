export type Model = {model_id:string; name:string; kind:string; case_file:string; data_file:string|null; case_sha256:string; data_sha256:string|null; identity_status:string; native_evidence:string; parameter_count?:number; connection:string; loaded:boolean};
export type Stage = 'prior'|'mapping'|'execution';
export type DraftContent = {summary:string;mode?:string;physical_facts?:string[];mechanism?:string;evidence:string[];scope?:string;constraints?:string[];uncertainties:string[];blockers:string[];variables?:{name:string;meaning:string;unit:string;range:string;object:string;native_path:string;software_support:string;case_binding:string;verification:string}[];objective?:{report:string;direction:string;unit:string;definition:string};budget?:string;gate?:string;verification_strategy?:string};
export type Draft = {version:number;sha:string;payload:{content:DraftContent;evidence_event_ids:number[];trust:string;native_readback:string;formal_frozen_prior:boolean}};
export type Review = {id:string;stage:Stage;draft_sha:string;decision:string;feedback:string;created_at?:string};
export type EventRow = {id:number;kind:string;payload:any;created_at:string};
export type Projection = {task:{id:string;session_id:string;stopped:number};binding:{model:Model;model_id:string;goal:string;binding_sha256:string};identity_status:string;stages:Record<Stage,{draft:Draft|null;review:Review|null;status:string}>;reviews:Review[];messages:{id:string;text:string;status:string;result:string|null}[];plans:any[];blockers:string[];execution_enabled:boolean;current_jobs:unknown[]};
export type History = {jobs:any[];comparison:any;source:string;current_task_jobs:number};

let human='';
export class ApiError extends Error {constructor(public status:number, public code:string){super(code)}}
export async function api<T=any>(path:string, init:RequestInit={}):Promise<T>{
  const headers=new Headers(init.headers); if(init.body && typeof init.body==='string')headers.set('content-type','application/json');
  if(init.method && init.method!=='GET')headers.set('x-ui-human-control',human);
  const response=await fetch(path,{...init,headers,credentials:'same-origin'});
  const data=await response.json().catch(()=>({code:'INVALID_RESPONSE'}));
  if(!response.ok)throw new ApiError(response.status,typeof data.detail==='string'?data.detail:data.code||JSON.stringify(data.detail));
  return data;
}
export async function bootstrap(){
  const ticket=new URLSearchParams(location.hash.slice(1)).get('access');
  if(ticket){history.replaceState(null,'',location.pathname+location.search);await api('/api/ui/authorize',{method:'POST',body:JSON.stringify({ticket})})}
  const result=await api('/api/ui/bootstrap');human=result.human_control;return result}
export const post=<T=any>(path:string, data:unknown={})=>api<T>(path,{method:'POST',body:JSON.stringify(data)});
export const uid=()=>crypto.randomUUID();
export function sendMessage(task:string,text:string,id='p1-message-'+uid()){
  return post('/api/agent-v1/tasks/'+task+'/messages',{text,message_id:id});
}

// A fresh view replays persistent rows. Reconnects are GET-only and never resend mutations.
export function connectEvents(task:string,onRows:(rows:EventRow[])=>void,onConnection:(s:string)=>void){
  let closed=false, cursor=0, source:EventSource|undefined, timer:number|undefined;
  const seen=new Set<number>();
  function deliver(rows:EventRow[]){const fresh=rows.filter(r=>!seen.has(r.id));for(const r of fresh){seen.add(r.id);cursor=Math.max(cursor,r.id)}if(fresh.length)onRows(fresh)}
  async function open(){
    onConnection('正在恢复事件');
    try{
      while(!closed){const {events}=await api<{events:EventRow[]}>('/api/agent-v1/tasks/'+task+'/events?after='+cursor);if(closed)return;deliver(events);if(events.length<500)break;}
      if(closed)return;
      source=new EventSource('/api/agent-v1/tasks/'+task+'/stream?after='+cursor);
      source.addEventListener('agent',e=>{if(!closed)deliver([JSON.parse((e as MessageEvent).data)])});
      source.onopen=()=>onConnection('实时事件已连接');
      source.onerror=()=>onConnection('连接中断 · 自动补齐事件');
    }catch{if(!closed){onConnection('连接失败 · 等待重连');timer=window.setTimeout(open,2000)}}
  }
  void open();
  return ()=>{closed=true;source?.close();if(timer)clearTimeout(timer)};
}

export function visibleText(e:EventRow){
  if(e.kind!=='session.event' || e.payload.type!=='assistant/message')return '';
  return (e.payload.data?.message?.content||[]).filter((b:any)=>b.type==='text').map((b:any)=>b.text||'').join('\n');
}
export function observable(e:EventRow){
  const p=e.payload;
  if(e.kind==='ui.event_omitted')return null;
  if(e.kind==='session.event'){
    if(p.type==='assistant/message')return null;
    const allowed=['turn/start','turn/end','tool/start','tool/end','compaction/start','compaction/end','llm/start','llm/end'];
    if(!allowed.includes(p.type))return null;
    return {title:p.type,detail:p.type==='turn/end'?JSON.stringify(p.data?.reason||{}):'DSH 原生运行事件',failed:p.data?.reason?.kind==='error'};
  }
  if(e.kind==='tool.call')return {title:'调用 '+p.name,detail:JSON.stringify(p.arguments),failed:false};
  if(e.kind==='tool.result')return {title:(p.ok?'完成 ':'失败 ')+p.tool,detail:JSON.stringify(p.ok?{source:p.source,data:p.data}:p.error),failed:!p.ok};
  if(e.kind.startsWith('ui.')||['task.created','message.failed','RUNTIME_LOST','RUNTIME_CLOSED','STOP_REQUESTED','plan.proposed','bridge.idle','bridge.ready'].includes(e.kind))
    return {title:e.kind,detail:JSON.stringify(p),failed:['message.failed','RUNTIME_LOST'].includes(e.kind)};
  return null;
}
