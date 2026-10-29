// Explicit isolated DEVELOPMENT FIXTURE. No connection to DSH, Worker or Fluent.
// Run only for UI interaction tests: node tests/fixture-server.mjs
import http from 'node:http';
import {readFile} from 'node:fs/promises';
import {resolve,extname} from 'node:path';
const task='UI-FIXTURE-NOT-A-SOLVER-TASK',now=()=>new Date().toISOString();
const model={model_id:'fixture-model',name:'开发测试 · 双入口散热模型',kind:'100w',case_file:'FIXTURE.cas.h5',data_file:'FIXTURE.dat.h5',case_sha256:'DEVELOPMENT-FIXTURE-NOT-REAL-EVIDENCE',data_sha256:'FIXTURE',identity_status:'FIXTURE',native_evidence:'NOT_REAL',connection:'NOT_REAL',loaded:false};
const draft=stage=>({version:1,sha:'FIXTURE-'+stage,payload:{content:{summary:'【开发测试数据】验证三阶段审阅卡、状态恢复和消息布局。本页面没有启动 Fluent，不代表任何真实科研结论。',mode:'NONE',evidence:['UI FIXTURE ONLY'],uncertainties:['所有曲线均为组件测试数据'],blockers:[],budget:'测试界面，无真实计算预算',gate:'NOT_RUN',verification_strategy:'NOT_RUN',variables:stage==='mapping'?[{name:'入口方向',meaning:'界面测试',unit:'°',range:'−45 至 +45',object:'FIXTURE inlet',native_path:'NOT_REAL',software_support:'FIXTURE',case_binding:'FIXTURE',verification:'NOT_VERIFIED'}]:undefined},evidence_event_ids:[],trust:'FIXTURE'}});
const state={task:{id:task,session_id:'fixture-session',stopped:0},binding:{model,model_id:model.model_id,goal:'【开发测试】检查页面交互，不启动求解。',binding_sha256:'FIXTURE'},identity_status:'FIXTURE',stages:Object.fromEntries(['prior','mapping','execution'].map(s=>[s,{draft:draft(s),status:s==='prior'?'AWAITING_REVIEW':'WAITING_FOR_ANALYSIS'}])),messages:[],plans:[],blockers:[],execution_enabled:false,current_jobs:[],capability:{native:{connection:'FIXTURE · 未连接真实 Fluent'},execution_plans:[],execution_runs:[]}};
const events=[{id:1,kind:'user.message',payload:{text:'【开发测试】请检查双入口散热任务的科学定义和数据来源。'},created_at:now()},{id:2,kind:'session.event',payload:{type:'assistant/message',data:{message:{content:[{type:'text',text:'这是明确标记的前端开发测试环境。\n\n当前页面用于检查对话、审阅和曲线交互，**所有数据均不属于真实 Fluent 求解结果**。\n\n正式验收将连接同一 API 合同下的真实后端。先验、映射与执行方案仍保留三个独立的科研审阅步骤。'}]}}},created_at:now()}];
let mode='thinking',drop=false,offline=false,reportFail=false;const started=Date.now();const streams=new Set();const stats={mutations:[],gets:0};
const points=Array.from({length:2400},(_,i)=>({id:i+1,job_id:'FIXTURE-JOB',trial_id:'UI-FIXTURE',iteration:i+1,residuals:{continuity:.02*Math.exp(-i/300)+1e-5,'x-velocity':.005*Math.exp(-i/250)+1e-7,energy:1e-4*Math.exp(-i/200)+1e-10},temperatures:{'FIXTURE temperature':{value:300+28*(1-Math.exp(-i/250)),unit:'K'}},gate:null,observed_at:null,elapsed_seconds:null,source:'DEVELOPMENT_FIXTURE_NOT_FLUENT'}));
const activity=()=>({schema_version:1,task_id:task,state:mode,since:new Date(started).toISOString(),last_activity_at:now(),server_time:now(),elapsed_seconds:Math.floor((Date.now()-started)/1000),connection:'connected',job_state:'FIXTURE',tool_name:mode==='tool_running'?'FIXTURE tool':null});
const emit=e=>{events.push(e);for(const res of streams)res.write('event: agent\ndata: '+JSON.stringify(e)+'\n\n')};
function json(res,data,status=200){res.writeHead(status,{'content-type':'application/json'});res.end(JSON.stringify(data))}
http.createServer(async(req,res)=>{const u=new URL(req.url,'http://127.0.0.1');let body='';for await(const chunk of req)body+=chunk;const data=body?JSON.parse(body):{};
 if(u.pathname==='/__fixture/control'){mode=data.mode||mode;drop=data.drop??drop;offline=data.offline??offline;reportFail=data.reportFail??reportFail;if(data.append)for(let i=0;i<data.append;i++)emit({id:events.at(-1).id+1,kind:'session.event',created_at:now(),payload:{type:'assistant/message',data:{message:{content:[{type:'text',text:`【开发测试消息 ${events.length}】只用于长对话滚动与恢复测试，不是实际求解结果。`} ]}}}});if(offline)for(const r of streams)r.destroy();return json(res,{mode,drop,offline,reportFail})}
 if(u.pathname==='/__fixture/stats')return json(res,stats);
 if(u.pathname.startsWith('/api/')){stats.gets++;if(offline){res.destroy();return}
  if(req.method==='POST')stats.mutations.push({path:u.pathname,body:data});
  if(u.pathname.endsWith('/bootstrap'))return json(res,{offline_fixture:true,development:false,credential_available:false,human_control:'FIXTURE',route:{effective_profile:'UI-FIXTURE',commit:'NOT_A_RUNTIME',ui_code_sha256:'DEVELOPMENT'},native_compaction:'未连接真实DSH',context_capacity:'NOT_VERIFIED'});
  if(u.pathname==='/api/ui/models')return json(res,{models:[model]});
  if(u.pathname==='/api/ui/tasks')return req.method==='POST'?json(res,{task:state.task}):json(res,{tasks:[{task_id:task,model_id:model.model_id,model,goal:state.binding.goal}]});
  if(u.pathname==='/api/ui/history')return json(res,{jobs:[],source:'FIXTURE',current_task_jobs:0});
  if(u.pathname===`/api/ui/tasks/${task}`)return json(res,{...state,activity:activity()});
  if(u.pathname.endsWith('/activity'))return json(res,activity());
  if(u.pathname.endsWith('/events'))return json(res,{events:events.filter(e=>e.id>Number(u.searchParams.get('after')||0)).slice(0,500)});
  if(u.pathname.endsWith('/stream')){res.writeHead(200,{'content-type':'text/event-stream','cache-control':'no-cache','connection':'keep-alive'});res.write(': fixture\n\n');streams.add(res);req.on('close',()=>streams.delete(res));return}
  if(u.pathname.endsWith('/monitor')){const after=Number(u.searchParams.get('after')||0),batch=points.filter(p=>p.id>after).slice(0,2000);return json(res,{schema_version:1,task_id:task,server_time:now(),points:batch,next_cursor:batch.at(-1)?.id||after,has_more:batch.at(-1)?.id<points.length,jobs:[{job_id:'FIXTURE-JOB',state:'DEVELOPMENT FIXTURE',iterations:2400}],runs:[],availability:'available'})}
  if(u.pathname.endsWith('/report'))return json(res,{task_id:task,completeness:'FIXTURE',pdf_url:`/api/ui/tasks/${task}/report.pdf`});
  if(u.pathname.endsWith('/report.pdf')){if(reportFail)return json(res,{code:'FIXTURE_REPORT_FAILURE'},500);res.writeHead(200,{'content-type':'application/pdf'});res.end('%PDF-1.4\n% DEVELOPMENT FIXTURE ONLY\n%%EOF');return}
  if(u.pathname.endsWith('/messages')){if(state.messages.some(m=>m.id===data.message_id))return json(res,{accepted:true,duplicate:true});state.messages.push({id:data.message_id,text:data.text,status:'completed',result:null});emit({id:events.at(-1).id+1,kind:'user.message',created_at:now(),payload:{text:data.text}});if(drop){res.destroy();return}return json(res,{accepted:true})}
  if(u.pathname.includes('/reviews/')){const stage=u.pathname.split('/').at(-1);if(state.stages[stage].review?.id===data.request_id)return json(res,{review:state.stages[stage].review,duplicate:true});state.stages[stage].status=data.decision==='accept'?'REVIEWED':'CHANGES_REQUESTED';state.stages[stage].review={id:data.request_id,...data};const next={prior:'mapping',mapping:'execution'}[stage];if(next)state.stages[next].status='AWAITING_REVIEW';if(drop){res.destroy();return}return json(res,{review:state.stages[stage].review})}
  if(u.pathname.endsWith('/native'))return json(res,{pending:[],questions:[],tool_names:[],fixture:true,cwd:'FIXTURE',permission_mode:'workspace-write'});
  if(u.pathname.endsWith('/source-changes'))return json(res,{files:[],changes:[]});
  return json(res,{});
 }
 try{const file=resolve('dist','.'+(u.pathname==='/'?'/index.html':u.pathname));if(!file.startsWith(resolve('dist')))return json(res,{},403);const bytes=await readFile(file);res.writeHead(200,{'content-type':({'.html':'text/html','.js':'text/javascript','.css':'text/css'})[extname(file)]||'application/octet-stream'});res.end(bytes)}catch{json(res,{},404)}
}).listen(18848,'127.0.0.1',()=>console.log('Explicit UI FIXTURE http://127.0.0.1:18848/?task='+task));
