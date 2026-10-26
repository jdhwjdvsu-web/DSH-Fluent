/** Thin owned stdio transport over native SessionController and approval/request.
 * No Agent Loop, Session persistence, permission service or coding tools here.
 */
import {createInterface} from 'node:readline';
import {writeFileSync,readFileSync,existsSync} from 'node:fs';
import {join} from 'node:path';
import {randomUUID} from 'node:crypto';
import {workspaceGuard} from './workspace-policy.mjs';
export const name='simulation-standard-host-transport';
export const inject=['sessionController','tools','agents','approval','permissionPresets','sandboxPolicy','sessionPersistence'];
const send=value=>process.stdout.write('@@DSH_NATIVE@@'+JSON.stringify(value)+'\n');
export function apply(ctx,config){
 const approvals=new Map(),asked=new Map(),questions=new Map();let agent,closing=false;
 const sessionId=config.session_id;
 ctx.on('session/event',(session,event)=>{
  if(session.id!==sessionId)return;
  if(event.type==='approval/asked')asked.set(event.data.callId,event.data);
  send({kind:'notification',notification:{method:'session.event',params:{sessionId,event}}});
 });
 // This deployment never permits an unconfined execution, even after a UI answer.
 ctx.tools.guard(exec=>{
  let args=exec.arguments;try{if(typeof args==='string')args=JSON.parse(args)}catch{}
  return workspaceGuard(config.cwd,exec.name,args);
 });
 ctx.on('tools/result',(exec,result)=>{
  if(exec.agent?.id===sessionId&&exec.name==='pwsh'&&!result.isError&&result.value&&typeof result.value==='object'&&Number.isInteger(result.value.exitCode)){
   const v=result.value;
   send({kind:'native.process_result',result:{session_id:sessionId,call_id:exec.callId,exitCode:v.exitCode,sandbox:v.sandbox,aborted:v.aborted,timeoutMs:v.timeoutMs,source:'NATIVE_TOOLS_RESULT_CANONICAL_VALUE'}});
  }
 });
 ctx.on('approval/request',async(req,next)=>{
  if(req.agent.id!==sessionId)return next();
  const record=asked.get(req.callId);
  if(!record?.id||approvals.has(record.id))return 'unavailable';
  const pending=Promise.withResolvers();
  const item={id:record.id,session_id:sessionId,tool_name:req.toolName,call_id:req.callId,reason:req.reason,status:'PENDING',scope:'DSH_NATIVE_TOOL_ONLY',fingerprint:config.identity_sha256};
  const finish=outcome=>{if(!approvals.has(item.id))return;approvals.delete(item.id);pending.resolve(outcome);send({kind:'native.approval_closed',approval:{...item,status:outcome}})};
  approvals.set(item.id,{item,finish});
  req.signal?.addEventListener('abort',()=>finish('cancelled'),{once:true});
  if(req.signal?.aborted)finish('cancelled');else send({kind:'native.approval_pending',approval:item});
  return await pending.promise;
 });
 ctx.on('user-questions/request',async(req,next)=>{
  if(req.agent?.id!==sessionId)return next();
  const id='native-question-'+randomUUID(),pending=Promise.withResolvers();
  const item={id,session_id:sessionId,questions:req.questions,call_id:req.wait?.callId,status:'PENDING',scope:'DSH_NATIVE_QUESTION_ONLY'};
  questions.set(id,{item,resolve:pending.resolve,reject:pending.reject});
  const abort=()=>{if(questions.delete(id)){pending.reject(Error('NATIVE_QUESTION_CANCELLED'));send({kind:'native.question_closed',question:{...item,status:'cancelled'}})}};
  req.signal?.addEventListener('abort',abort,{once:true});
  if(req.signal?.aborted)abort();else send({kind:'native.question_pending',question:item});
  return await pending.promise;
 });
 setImmediate(async()=>{
  try{
   await ctx.get('loader')?.await();
   if(existsSync(config.marker)){
    await ctx.sessionController.selectModel({sessionId,provider:config.provider,model:config.model});
   }else{
    const created=await ctx.sessionController.create({sessionId,cwd:config.cwd,agentPreset:'standard'});
    if(created.sessionId!==sessionId||created.agentPreset!=='standard')throw Error('NATIVE_SESSION_IDENTITY_MISMATCH');
    await ctx.sessionController.selectModel({sessionId,provider:config.provider,model:config.model});
    writeFileSync(config.marker,sessionId);
   }
   agent=ctx.agents.get(sessionId);
   if(!agent||agent.session.header.cwd!==config.cwd)throw Error('NATIVE_WORKSPACE_IDENTITY_MISMATCH');
   const roster=ctx.tools.schemas(agent);
   writeFileSync(config.registry_file,JSON.stringify({session_id:sessionId,profile:config.profile,agent_preset:ctx.get('agentPresets')?.composedPreset(agent.ctx),tools:roster,services:['sessionController','approval','permissionPresets','sessionPersistence','agentPresets'].map(name=>({name,loaded:!!ctx.get(name)})),sandbox:{mode:ctx.sandboxPolicy.resolve({session:agent.session}).mode,platform:'win32',expected_enforcement:'partial',read_isolation:'NOT_PROVIDED_BY_NATIVE_WINDOWS_ACL'}},null,2));
   send({kind:'ready',session_id:sessionId,profile:config.profile,preset:'standard',cwd:config.cwd,tool_names:roster.map(t=>t.name),permission_mode:ctx.sandboxPolicy.resolve({session:agent.session}).mode,approval_channel:'NATIVE_APPROVAL_REQUEST_WATERFALL',native_host_http_origin:ctx.get('webServer')?.getOrigin(),fixture:config.fixture});
   const lines=createInterface({input:process.stdin});
   lines.on('line',line=>{void dispatch(line)});
   lines.on('close',()=>{closing=true;for(const a of [...approvals.values()])a.finish('cancelled');for(const q of questions.values())q.reject(Error('NATIVE_QUESTION_CANCELLED'));questions.clear()});
  }catch(error){send({kind:'error',code:'NATIVE_HOST_START_FAILED',detail:String(error).slice(0,1200)});process.stdin.resume()}
 });
 async function dispatch(line){
  let command;
  try{
   command=JSON.parse(line);
   if(command.session_id!==undefined&&command.session_id!==sessionId)throw Error('SESSION_IDENTITY_MISMATCH');
   if(command.method?.startsWith('native_')&&command.fingerprint!==config.identity_sha256)throw Error('NATIVE_CONTROL_IDENTITY_MISMATCH');
   if(command.method==='native_approval'){
    const current=approvals.get(command.approval_id);
    if(!current||command.fingerprint!==config.identity_sha256||!['allowed-once','rejected'].includes(command.decision))throw Error('NATIVE_APPROVAL_STALE_OR_INVALID');
    current.finish(command.decision);send({kind:'control_result',id:command.id,result:{accepted:true,approval_id:command.approval_id}});return;
   }
   if(command.method==='native_policy'){
    if(!['read-only','workspace-write'].includes(command.mode)||approvals.size)throw Error('NATIVE_POLICY_NOT_ALLOWED');
    ctx.permissionPresets.set(agent.session,command.mode);
    send({kind:'control_result',id:command.id,result:{mode:command.mode,channel:'NATIVE_PERMISSION_PRESET'}});return;
   }
   if(command.method==='native_question'){
    const current=questions.get(command.question_id);
    if(!current||command.fingerprint!==config.identity_sha256||!Array.isArray(command.answers)||command.answers.length!==current.item.questions.length)throw Error('NATIVE_QUESTION_STALE_OR_INVALID');
    for(const q of current.item.questions){const a=command.answers.find(a=>a.id===q.id);if(!a||!Array.isArray(a.selected)||a.selected.some(s=>!q.options?.some(o=>o.label===s))||(!q.multiSelect&&a.selected.length>1)||(!a.selected.length&&!a.custom?.trim()))throw Error('NATIVE_QUESTION_ANSWER_INVALID')}
    questions.delete(command.question_id);current.resolve({answers:command.answers});send({kind:'native.question_closed',question:{...current.item,status:'answered'}});send({kind:'control_result',id:command.id,result:{accepted:true,question_id:command.question_id}});return;
   }
   if(command.method==='native_cancel'){
    const result=await ctx.sessionController.cancel({sessionId});send({kind:'control_result',id:command.id,result});return;
   }
   if(command.method==='shutdown'){process.stdin.destroy();return}
   if(command.method!=='prompt'||typeof command.text!=='string'||closing)throw Error('INVALID_COMMAND');
   const before=agent.session.events?.length;
   await ctx.sessionController.prompt({requestId:command.id,sessionId,mode:'queue',content:[{type:'text',text:command.text}]},new AbortController().signal);
   send({kind:'receipt',id:command.id,receipt:{accepted:true,messageId:command.id}});
   await agent.whenIdle();
   await ctx.get('subagents')?.drainDescendants?.([agent]);
   send({kind:'idle',id:command.id,source:'NATIVE_AGENT_WHEN_IDLE'});
  }catch(error){send({kind:command?.method?.startsWith('native_')?'control_error':'error',id:command?.id,code:cleanCode(error),detail:String(error).slice(0,1000)})}
 }
}
function cleanCode(error){const value=error?.code??error?.message??'NATIVE_HOST_ERROR';return /^[A-Z][A-Z0-9_]{1,95}$/.test(value)?value:'NATIVE_HOST_ERROR'}
