// Real browser + desktop .lnk chain. No route mocks, approvals, Jobs or Fluent.
const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),cp=require('node:child_process');
const root=path.resolve(__dirname,'../../..'),out=path.join(root,'evidence/window-session-tests/browser');fs.mkdirSync(out,{recursive:true});
const assets=JSON.parse(fs.readFileSync(path.join(path.dirname(root),'runtime-assets.json'),'utf8'));
const base='http://127.0.0.1:18848',workspace=path.join(root,'workspace/ui-v05/desktop-18848');
const shortcut=path.join(process.env.USERPROFILE,'Desktop/DSH-Fluent.lnk');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function ready(p){await p.waitForFunction(()=>!!document.querySelector('[data-testid="workspace-session"]')?.getAttribute('title'),null,{timeout:45000});}
async function session(p){return await p.getByTestId('workspace-session').getAttribute('title');}
async function windowId(p){const client=await p.context().newCDPSession(p);const r=await client.send('Browser.getWindowForTarget');await client.detach();return r.windowId;}
async function data(p,route){return p.evaluate(async route=>{const r=await fetch(route);if(!r.ok)throw Error(route+': '+r.status);return r.json()},route);}
function desktopOpen(){cp.execFileSync(assets.platform_python,['-B','-X','utf8','-c','import os,sys;os.startfile(sys.argv[1])',shortcut],{windowsHide:true});}
async function freshWindow(context,previous){desktopOpen();for(let i=0;i<300;i++){const p=context.pages().find(p=>!previous.has(p)&&p.url().startsWith(base));if(p){await ready(p);return p}await sleep(200)}throw Error('Desktop shortcut did not open an independent application page');}

(async()=>{
 const browser=await chromium.connectOverCDP('http://127.0.0.1:18849');const context=browser.contexts()[0];
 let record=fs.existsSync(path.join(out,'acceptance.json'))?JSON.parse(fs.readFileSync(path.join(out,'acceptance.json'),'utf8')):{};
 const phase=process.argv[2]||'prepare';
 if(phase==='prepare'){
  const old=context.pages().find(p=>p.url().startsWith(base));assert(old);await old.reload();await ready(old);
  record={started_at:new Date().toISOString(),scope:'REAL_ONLINE_UI_NO_SOLVER_NO_APPROVAL',old_url:old.url().split('#')[0],old_session:await session(old),old_window:await windowId(old)};
  const input=JSON.parse(fs.readFileSync(process.env.DSH_CASE_IDENTITY||path.join(path.dirname(root),'evidence/review-100w-20261104/input-identity.json'),'utf8'));
  await old.getByLabel('选择 Fluent Case',{exact:true}).setInputFiles(input.case.path);
  await old.locator('[data-model-id][aria-pressed="true"]').waitFor({timeout:45000});
  const message='这是网页与窗口会话隔离验收，不是科研实验。请仅回复“网页对话连接正常”。禁止启动或连接 Fluent，禁止求解、提交 Job、生成科学计划或审批草案，不调用任何工具。';
  await old.locator('#goalInput').fill(message);await old.getByRole('button',{name:'创建任务，交给 DSH',exact:false}).click();
  await old.waitForURL(u=>u.searchParams.has('task'),{timeout:60000});record.old_task=new URL(old.url()).searchParams.get('task');
  fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));
  let projection;for(let i=0;i<150;i++){projection=await data(old,'/api/ui/tasks/'+record.old_task);if(projection.messages.some(m=>!['queued','enqueued','running'].includes(m.status)))break;await sleep(1000)}
  record.message_status=projection.messages.map(m=>m.status);record.message_results=projection.messages.map(m=>m.result);
  record.old_projection_sha=require('node:crypto').createHash('sha256').update(JSON.stringify({messages:projection.messages,stages:projection.stages})).digest('hex');
  assert(!projection.current_jobs.length);await old.screenshot({path:path.join(out,'old-online-conversation.png'),fullPage:true});
  fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));
  console.log(JSON.stringify({phase,...record,message_results:record.message_results.map(x=>String(x).slice(0,350))}));
 }else if(phase==='windows'){
  const old=context.pages().find(p=>p.url().includes('task='+record.old_task));assert(old);const oldSession=await session(old);
  const before=new Set(context.pages());const b=await freshWindow(context,before);record.second_url=b.url().split('#')[0];record.second_session=await session(b);record.second_window=await windowId(b);
  assert.notEqual(record.second_session,oldSession);assert.notEqual(record.second_window,record.old_window);assert(!new URL(b.url()).searchParams.has('task'));
  assert.equal(await b.locator('#goalInput').inputValue(),'');assert.equal(await b.locator('[aria-label="三阶段审阅面板"] .status-sidebar').count(),0);
  await b.reload();await ready(b);assert.equal(await session(b),record.second_session);assert(!new URL(b.url()).searchParams.has('task'));record.refresh_preserved_session=true;
  const pages=[['模型与研究目标','model'],['Agent 工作台','agent'],['运行监控','monitor'],['结果与证据','results'],['能力与证据索引','evidence']];
  for(const [label,file] of pages){await b.getByRole('button',{name:label,exact:true}).click();await b.screenshot({path:path.join(out,'fresh-'+file+'.png'),fullPage:true});assert(!(await b.locator('main').innerText()).includes(record.old_task));}
  await b.getByRole('button',{name:'历史记录',exact:true}).click();await b.getByRole('heading',{name:/真实历史 Job/}).waitFor();const archive=await data(b,'/api/ui/archive');
  assert(archive.read_only);assert(archive.records.length>0&&archive.jobs.length>0);assert(archive.records.some(r=>r.reviews.length>0));
  record.archive_counts={tasks:archive.records.length,jobs:archive.jobs.length,reviews:archive.records.reduce((n,r)=>n+r.reviews.length,0),reports:archive.reports.length};
  for(const r of archive.reports.slice(0,1)){const response=await b.request.get(base+'/api/ui/archive/report/'+r.id);assert.equal(response.status(),200);record.archived_report_download=true;}
  await b.screenshot({path:path.join(out,'retained-real-history.png'),fullPage:true});await b.getByRole('button',{name:'关闭历史',exact:true}).click();
  const beforeC=new Set(context.pages());const c=await freshWindow(context,beforeC);record.third_session=await session(c);record.third_window=await windowId(c);record.third_url=c.url().split('#')[0];assert.notEqual(record.third_window,record.second_window);assert.notEqual(record.third_session,record.second_session);assert(!new URL(c.url()).searchParams.has('task'));
  const after=await data(old,'/api/ui/tasks/'+record.old_task);const digest=require('node:crypto').createHash('sha256').update(JSON.stringify({messages:after.messages,stages:after.stages})).digest('hex');assert.equal(digest,record.old_projection_sha);assert.equal(await session(old),record.old_session);record.old_window_unchanged=true;
  // CSRF in an already open window remains usable after subsequent launches.
  assert.equal((await old.evaluate(async()=>{const r=await fetch('/api/ui/bootstrap');return r.status})),200);
  await c.screenshot({path:path.join(out,'third-independent-window.png'),fullPage:true});await c.bringToFront();
  fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,...record,message_results:undefined}));
 }else if(phase==='report'){
  const old=context.pages().find(p=>p.url().includes('task='+record.old_task));assert(old);
  const replies=await old.locator('.message.agent .bubble').allTextContents();assert(replies.some(t=>t.includes('网页对话连接正常')));record.real_online_reply_verified=true;
  await old.getByRole('button',{name:'运行监控',exact:true}).click();await old.getByRole('button',{name:'↓ 生成实验报告',exact:true}).click();
  await old.getByRole('link',{name:'下载 PDF',exact:true}).waitFor({timeout:120000});
  const report=await data(old,'/api/ui/tasks/'+record.old_task+'/report');assert.equal(report.task_id,record.old_task);assert.equal(report.monitor.jobs.length,0);
  record.current_task_report_generated=true;record.report_has_no_fabricated_jobs=true;
  await old.screenshot({path:path.join(out,'current-task-report.png'),fullPage:true});fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,real_online_reply_verified:true,current_task_report_generated:true}));
 }else if(phase==='concurrent'){
  const before=new Set(context.pages());desktopOpen();desktopOpen();const added=[];
  for(let i=0;i<200;i++){for(const p of context.pages())if(!before.has(p)&&p.url().startsWith(base)&&!added.includes(p))added.push(p);if(added.length===2)break;await sleep(200)}
  assert.equal(added.length,2);for(const p of added)await ready(p);
  const ids=await Promise.all(added.map(session)),windows=await Promise.all(added.map(windowId));assert.equal(new Set(ids).size,2);assert.equal(new Set(windows).size,2);
  for(const p of added)assert(!new URL(p.url()).searchParams.has('task'));
  record.concurrent_sessions=ids;record.concurrent_windows=windows;fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,concurrent_sessions:ids,concurrent_windows:windows}));
 }else if(phase==='legacy-storage'){
  const old=context.pages().find(p=>p.url().includes('task='+record.old_task));assert(old);
  // Reproduce the old UI's saved pointers using the REAL acceptance Task.
  // These are storage regression inputs, never solver/approval/Job records.
  const projection=await data(old,'/api/ui/tasks/'+record.old_task);
  await old.evaluate(({task,model})=>{localStorage.setItem('dsh-reauth-task',task);localStorage.setItem('dsh-ui-v05-task',task);localStorage.setItem('dsh-ui-v05-model',model);localStorage.setItem('window-isolation-sentinel','retain-original-storage');},{task:record.old_task,model:projection.binding.model_id});
  const csrfBefore=(await data(old,'/api/ui/bootstrap')).human_control;
  const before=new Set(context.pages());const fresh=await freshWindow(context,before);assert(!new URL(fresh.url()).searchParams.has('task'));assert.equal(await fresh.locator('#goalInput').inputValue(),'');
  assert.equal(await fresh.evaluate(()=>localStorage.getItem('dsh-reauth-task')),record.old_task);
  assert.equal(await fresh.evaluate(()=>localStorage.getItem('dsh-ui-v05-task')),record.old_task);
  assert.equal(await fresh.evaluate(()=>localStorage.getItem('window-isolation-sentinel')),'retain-original-storage');
  assert.equal((await data(old,'/api/ui/bootstrap')).human_control,csrfBefore);
  const sid=await session(fresh);await fresh.reload();await ready(fresh);assert.equal(await session(fresh),sid);assert(!new URL(fresh.url()).searchParams.has('task'));
  record.legacy_storage_ignored_without_clearing=true;record.old_authorization_preserved=true;record.legacy_test_session=sid;
  await fresh.bringToFront();fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,legacy_storage_ignored_without_clearing:true,old_authorization_preserved:true,session:sid}));
 }else if(phase==='health'){
  const p=context.pages().at(-1);assert(p.url().startsWith(base));await p.reload();await ready(p);
  const errors=[];p.on('pageerror',e=>errors.push(e.message));
  record.api_health={};
  for(const endpoint of ['/api/ui/bootstrap','/api/ui/models','/api/ui/tasks','/api/ui/archive','/api/ui/tasks/'+record.old_task,'/api/ui/tasks/'+record.old_task+'/monitor','/api/ui/tasks/'+record.old_task+'/report']){
   const response=await p.request.get(base+endpoint);record.api_health[endpoint]=response.status();assert.equal(response.status(),200);
  }
  const boot=await data(p,'/api/ui/bootstrap');assert(boot.credential_available&&!boot.offline_fixture);record.real_backend_online=true;
  const archive=await data(p,'/api/ui/archive');
  record.archived_visible_replies=archive.records.reduce((n,r)=>n+(r.assistant_messages||[]).length,0);assert(record.archived_visible_replies>0);
  assert(archive.records.every(r=>r.messages.every(m=>!Object.hasOwn(m,'result'))));
  await p.getByRole('button',{name:'历史记录',exact:true}).click();
  await p.getByRole('heading',{name:/真实历史 Job/}).waitFor();
  await p.screenshot({path:path.join(out,'verified-retained-history.png'),fullPage:true});
  await p.getByRole('button',{name:'关闭历史',exact:true}).click();
  for(const [label,file] of [['模型与研究目标','model'],['Agent 工作台','agent'],['运行监控','monitor'],['结果与证据','results'],['能力与证据索引','evidence']]){
   await p.getByRole('button',{name:label,exact:true}).click();await p.screenshot({path:path.join(out,'verified-'+file+'.png'),fullPage:true});
  }
  assert.equal(errors.length,0);record.javascript_errors=errors;await p.getByRole('button',{name:'模型与研究目标',exact:true}).click();await p.bringToFront();
  record.finished_at=new Date().toISOString();fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,api_health:record.api_health,javascript_errors:errors}));
 }else if(phase==='restart'){
  const b=context.pages().find(p=>p.url().split('#')[0]===record.second_url);assert(b);const old=context.pages().find(p=>p.url().includes('task='+record.old_task));assert(old);
  const privateData=JSON.parse(fs.readFileSync(path.join(workspace,'.local-launch.json'),'utf8'));
  const r=await fetch(base+'/internal/ui-shutdown',{method:'POST',headers:{Authorization:'Bearer '+privateData.admin}});assert.equal(r.status,200);
  for(let i=0;i<100;i++){try{await fetch(base);await sleep(100)}catch{break}}
  const before=new Set(context.pages());const d=await freshWindow(context,before);
  await b.reload();await ready(b);assert.equal(await session(b),record.second_session);assert(!new URL(b.url()).searchParams.has('task'));
  await old.reload();await ready(old);assert.equal(await session(old),record.old_session);assert.equal(new URL(old.url()).searchParams.get('task'),record.old_task);
  const after=await data(old,'/api/ui/tasks/'+record.old_task);assert(after.messages.length>0);
  record.restart_preserved_sessions=true;record.restart_preserved_old_task=true;record.final_fresh_session=await session(d);await d.screenshot({path:path.join(out,'after-restart-fresh-window.png'),fullPage:true});await d.bringToFront();
  fs.writeFileSync(path.join(out,'acceptance.json'),JSON.stringify(record,null,2));console.log(JSON.stringify({phase,restart_preserved_sessions:true,restart_preserved_old_task:true,final_fresh_session:record.final_fresh_session}));
 }
 process.exit(0);
})().catch(e=>{console.error(e.stack);process.exit(1)});
