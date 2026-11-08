export type ResourceKind = 'case'|'data'|'input'|'combustion_table';
export type Model = {model_id:string; name:string; kind:string; case_file:string; data_file:string|null; input_file?:string|null; case_sha256:string; data_sha256:string|null; input_sha256?:string|null; identity_status:string; native_evidence:string; parameter_count?:number; connection:string; loaded:boolean; native?:any; resources?:Partial<Record<ResourceKind,{path:string;sha256:string;name:string;size_bytes:number;status:string}>>};
export type Stage = 'prior'|'mapping'|'execution';
export type DraftContent = {summary:string;mode?:string;physical_facts?:string[];mechanism?:string;evidence:string[];scope?:string;constraints?:string[];uncertainties:string[];blockers:string[];variables?:{name:string;meaning:string;unit:string;range:string;object:string;native_path:string;software_support:string;case_binding:string;verification:string}[];objective?:{report:string;direction:string;unit:string;definition:string};budget?:string;gate?:string;verification_strategy?:string};
export type Draft = {version:number;sha:string;payload:{content:DraftContent;evidence_event_ids:number[];trust:string;native_readback:string;formal_frozen_prior:boolean}};
export type Review = {id:string;stage:Stage;draft_sha:string;decision:string;feedback:string;created_at?:string;authority?:{kind:string;actor:string;authorization_reference:string;authorization_sha256:string;plan_sha256:string}};
export type EventRow = {id:number;kind:string;payload:any;created_at:string};
export type ExecutionVersion={version_id:string;number:number;status:string;execution_sha:string;plan_id:string;base_execution_sha:string;created_at:string;review_id?:string;campaign_id?:string;request_id?:string};
export type Projection = {execution_versions?:ExecutionVersion[];current_execution_version?:ExecutionVersion|string|null;activity?:AgentActivity;capability?:{native:any;execution_plans:any[];execution_runs:any[]};task:{id:string;session_id:string;stopped:number};binding:{model:Model;model_id:string;goal:string;binding_sha256:string};model_resources?:Model;identity_status:string;stages:Record<Stage,{draft:Draft|null;status:string;review?:Review}>;messages:{id:string;text:string;status:string;result:string|null}[];plans:any[];blockers:string[];execution_enabled:boolean;current_jobs:unknown[]};
export type AgentActivity = {state:string;since?:string;last_activity_at?:string;server_time?:string;received_at?:number;connection?:string;recovery?:string|null;job_state?:string;error?:{code:string;retryable:boolean}|null;tool_name?:string;detail?:string;elapsed_seconds?:number;stale?:boolean};
export type History = {jobs:any[];comparison:any;source:string;current_task_jobs:number};

let human='';
export const AUTH_MESSAGE='本地授权已失效，请通过原桌面快捷方式重新授权';
let authExpired=false;
const authListeners=new Set<(expired:boolean)=>void>();
export function authRequired(){return authExpired}
export function onAuthChange(listener:(expired:boolean)=>void){authListeners.add(listener);return ()=>{authListeners.delete(listener)}}
function setAuthExpired(value:boolean){authExpired=value;for(const listener of authListeners)listener(value)}
export function responseError(status:number,code:string){if(['LOCAL_AUTH_REQUIRED','HUMAN_CONTROL_REQUIRED'].includes(code))setAuthExpired(true);return new ApiError(status,code)}
export function uncertainResponse(error:unknown){return !(error instanceof ApiError)||['LOCAL_AUTH_REQUIRED','HUMAN_CONTROL_REQUIRED'].includes(error.code)||error.status>=500||error.status===408||error.code.includes('UNCERTAIN')}

const explanations:Record<string,string>={
  TASK_EXECUTION_ACTIVE_NO_RESET:'当前模型仍有运行中的实验，请先结束实验后再新建任务。',
  TASK_OPERATION_ACTIVE_OR_UNCERTAIN_NO_RESET:'当前模型仍有未完成或结果不确定的操作，旧记录已保留，请先核实实际状态。',
  UNSAVED_NATIVE_STATE_PRESERVED:'当前 Fluent 会话有未保存修改，请先保存后再清空任务。',
  OWNED_CLEANUP_UNCONFIRMED_NO_RESET:'Fluent 会话尚未确认退出，任务记录暂时保留。',
  LOCAL_AUTH_REQUIRED:AUTH_MESSAGE,
  LAUNCH_TICKET_INVALID_OR_EXPIRED:'启动凭据已使用或超过有效期，请重新运行研发启动脚本。',
  HUMAN_CONTROL_REQUIRED:'页面授权已更新，请刷新页面后重试。',
  FILE_TYPE_DOES_NOT_MATCH_IMPORT_ENTRY:'文件类型与入口不符：模型入口只接受 .cas.h5；Data 请使用独立关联入口。',
  SELECT_CASE_BEFORE_ATTACHING_RESOURCE:'请先选择 Case，再关联 Data 或 input.txt。',
  HDF5_SIGNATURE_REQUIRED:'文件不是有效的 HDF5 格式，请选择真正的 Fluent .cas.h5 或 .dat.h5 文件。',
  IMPORT_SIZE_LIMIT_512_MIB:'Case/Data 文件超过 512 MiB 上传上限。',
  REQUEST_TOO_LARGE:'文件或请求超过大小限制（Case/Data 512 MiB；input.txt 8 MiB）。',
  INPUT_SIZE_LIMIT_8_MIB:'input.txt 超过 8 MiB 上传上限。',
  TABLE_SIZE_LIMIT_128_MIB:'Fluent 燃烧表超过 128 MiB 上传上限。',
  TABLE_CASE_BINDING_NOT_APPROVED:'此燃烧表尚未获准与当前 Case 关联，请核对具体资源身份。',
  TABLE_SHA256_MISMATCH:'燃烧表 SHA256 与本次获批原件不符。',
  TABLE_SIZE_OR_FILE_MISMATCH:'燃烧表大小与本次获批原件不符。',
  FLUENT_COMBUSTION_TABLE_SIGNATURE_REQUIRED:'需要 Fluent 燃烧 PDF 表，不接受普通 PDF 文档。',
  FLUENT_COMBUSTION_TABLE_ENTRY_REQUIRED:'请通过专用入口选择 combustor_effusion.pdf 燃烧表。',
  PERFORATED_INPUT_TXT_REQUIRED:'Perforated Wall 输入文件必须通过独立入口选择 .txt 文件。',
  INPUT_TEXT_ENCODING_UTF8_OR_ASCII_REQUIRED:'输入文件需为 ASCII 或 UTF-8 纯文本；本次未保存关联。',
  INPUT_MUST_BE_NONEMPTY_PLAIN_TEXT:'输入文件为空或含二进制控制字符，不能作为 input.txt 导入。',
  INVALID_FILENAME:'文件名包含不允许的路径或字符，请选择本地文件。',
  UPLOAD_STORAGE_FULL:'研发副本目录磁盘空间不足，上传未完成。',
  UPLOAD_STORAGE_WRITE_FAILED:'研发副本写入失败，请检查磁盘及工作区访问权限。',
};
export class ApiError extends Error {constructor(public status:number, public code:string){super(`${explanations[code]||'请求失败，请根据下列原因处理。'}（HTTP ${status} · ${code}）`)}}
export async function api<T=any>(path:string, init:RequestInit={}):Promise<T>{
  if(authExpired&&init.method&&!['GET','HEAD'].includes(init.method)&&path!=='/api/ui/authorize')throw responseError(403,'LOCAL_AUTH_REQUIRED');
  const headers=new Headers(init.headers); if(init.body && typeof init.body==='string')headers.set('content-type','application/json');
  if(init.method && init.method!=='GET')headers.set('x-ui-human-control',human);
  let response:Response;
  const timeout=AbortSignal.timeout(init.body instanceof Blob?180000:init.method==='POST'?45000:15000);
  const signal=init.signal?AbortSignal.any([init.signal,timeout]):timeout;
  try{response=await fetch(path,{...init,signal,headers,credentials:'same-origin'})}
  catch{throw new Error('连接中断，正在核对服务端状态。已启动的计算由 Worker 独立运行，请勿重复提交。')}
  const data=await response.json().catch(()=>{throw new ApiError(502,'INVALID_RESPONSE')});
  if(!response.ok)throw responseError(response.status,typeof data.detail==='string'?data.detail:data.code||JSON.stringify(data.detail)||'INVALID_RESPONSE');
  return data;
}
export async function bootstrap(){
  const params=new URLSearchParams(location.hash.slice(1));
  const ticket=params.get('access')||params.get('ticket');
  if(ticket){history.replaceState(null,'',location.pathname+location.search);await api('/api/ui/authorize',{method:'POST',body:JSON.stringify({ticket})})}
  const result=await api('/api/ui/bootstrap');human=result.human_control;setAuthExpired(false);return result}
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
      source.onopen=()=>{if(!closed)onConnection('实时事件已连接')};
      source.onerror=()=>{source?.close();if(!closed){onConnection('连接中断 · 自动补齐事件');timer=window.setTimeout(open,2000)}};
    }catch{if(!closed){onConnection('连接失败 · 等待重连');timer=window.setTimeout(open,2000)}}
  }
  void open();
  return ()=>{closed=true;source?.close();if(timer)clearTimeout(timer)};
}

export function visibleText(e:EventRow){
  if(e.kind==='ui.system_notification')return e.payload.text;
  if(e.kind==='ui.approval_notification')return e.payload.text;
  if(e.kind==='ui.approval_clarification')return e.payload.message+'\n'+(e.payload.pending||[]).map((p:any)=>`${p.category}：${p.id}`).join('\n');
  if(e.kind!=='session.event' || e.payload.type!=='assistant/message')return '';
  return (e.payload.data?.message?.content||[]).filter((b:any)=>b.type==='text').map((b:any)=>b.text||'').join('\n');
}
export function observable(e:EventRow){
  const p=e.payload;
  if(e.kind==='ui.event_omitted')return null;
  if(e.kind==='session.event'){
    if(p.type==='assistant/message')return null;
    if(p.type==='tool/call')return {title:'原生调用 '+p.data?.name,detail:JSON.stringify({callId:p.data?.callId,arguments:p.data?.arguments}),failed:false};
    if(p.type==='tool/result'){const failed=!!p.data?.message?.isError||Number(p.data?.meta?.exitCode||0)!==0;return {title:(failed?'原生失败 ':'原生结果 ')+p.data?.message?.toolCallId,detail:JSON.stringify(p.data),failed};}
    if(['approval/asked','approval/decided','permission/preset','sandbox/mode','approval/policy','compaction/prune'].includes(p.type))return {title:p.type,detail:JSON.stringify(p.data),failed:p.type==='approval/decided'&&p.data?.outcome!=='allowed-once'};
    const allowed=['turn/start','turn/end','tool/start','tool/end','compaction/start','compaction/end','llm/start','llm/end'];
    if(!allowed.includes(p.type))return null;
    return {title:p.type,detail:p.type==='turn/end'?JSON.stringify(p.data?.reason||{}):'DSH 原生运行事件',failed:p.data?.reason?.kind==='error'};
  }
  if(e.kind==='tool.call')return {title:'调用 '+p.name,detail:JSON.stringify(p.arguments),failed:false};
  if(e.kind==='tool.result'&&(p.pending||p.data?.pending||p.code==='OPERATION_PENDING'))return {title:'正在核对 '+p.tool,detail:JSON.stringify(p),failed:false};
  if(e.kind==='tool.result')return {title:(p.ok?'完成 ':'失败 ')+p.tool,detail:JSON.stringify(p.ok?{source:p.source,data:p.data}:p.error),failed:!p.ok};
  if(e.kind.startsWith('ui.')||['task.created','message.failed','RUNTIME_LOST','RUNTIME_CLOSED','STOP_REQUESTED','plan.proposed','bridge.idle','bridge.ready','bridge.native.approval_pending','bridge.native.approval_closed','bridge.native.question_pending','bridge.native.question_closed'].includes(e.kind))
    return {title:e.kind,detail:JSON.stringify(p),failed:['message.failed','RUNTIME_LOST'].includes(e.kind)};
  return null;
}
