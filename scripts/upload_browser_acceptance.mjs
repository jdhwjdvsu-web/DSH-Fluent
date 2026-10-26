import {createRequire} from 'node:module';
import {readFileSync,writeFileSync,mkdirSync} from 'node:fs';
import {join} from 'node:path';
import {createHash} from 'node:crypto';
import assert from 'node:assert/strict';
const require=createRequire('C:/Users/Lenovo/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/package.json');
const {chromium}=require('playwright');
const root='D:/dsh-fluent/workspace/capability-unlock-v2/20261021T182717Z/source';
const repair=JSON.parse(readFileSync(join(root,'workspace/upload-repair-current.json'),'utf8')).repair;
const run=JSON.parse(readFileSync(join(root,'workspace/latest-development.json'),'utf8'));
const admin=JSON.parse(readFileSync(join(run.workspace,'.local-launch.json'),'utf8')).admin;
const origin=`http://127.0.0.1:${run.port}`;
const output=join(repair,'browser-fixed-'+Date.now());mkdirSync(output);
const paths={case:'D:/Vegapunk-Fluent/exports/effusion_refined_workbench/Effusion_Refined_700331_files/user_files/combustor_effusion_refined_candidate.cas.h5',
 input:'D:/Vegapunk-Fluent/cases/effusion_cooling_official_v261/extracted/effusion_cooling/input.txt',
 pairedCase:'D:/dsh-fluent/cases/100w-p2/zero_pseudo_final.cas.h5',data:'D:/dsh-fluent/cases/100w-p2/zero_pseudo_final.dat.h5'};
const sha=p=>createHash('sha256').update(readFileSync(p)).digest('hex');
const before=Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,sha(p)]));
const ticket=async()=> (await (await fetch(origin+'/internal/ui-ticket',{method:'POST',headers:{authorization:'Bearer '+admin}})).json()).ticket;
const browser=await chromium.launch({channel:'msedge',headless:true});
const context=await browser.newContext({viewport:{width:1920,height:1080}});
const page=await context.newPage();const errors=[];const responses=[];
page.on('pageerror',e=>errors.push(e.message));
page.on('response',r=>{const u=new URL(r.url());if(u.pathname==='/api/ui/import')responses.push({path:u.pathname,kind:u.searchParams.get('kind'),filename:u.searchParams.get('filename'),status:r.status()})});
const result={browser:await browser.version(),originalsBefore:before};
async function choose(button,file){const pending=page.waitForEvent('filechooser');await page.getByRole('button',{name:button,exact:true}).click();await(await pending).setFiles(file)}
async function models(){return await page.evaluate(async()=> (await(await fetch('/api/ui/models')).json()).models)}
async function selected(){return await page.locator('button.model.selected').getAttribute('data-model-id')}
async function sameResource(mid){
 await page.getByTestId('model-resources').filter({visible:true}).waitFor();
 assert.equal(await page.getByTestId('model-resources').getAttribute('data-model-id'),mid);
 await page.waitForFunction(id=>document.querySelector('[data-testid="development-resources"]')?.getAttribute('data-model-id')===id,mid);
 const state=await page.evaluate(async id=>(await(await fetch('/api/ui/development?model_id='+id)).json()).model,mid);
 const model=(await models()).find(m=>m.model_id===mid);
 assert.deepEqual(state,model);assert.equal(state.loaded,false);assert.equal(state.connection,'NOT_CONNECTED');
 return state;
}
try{
 await page.goto(origin+'/#access='+await ticket(),{waitUntil:'networkidle'});
 assert.equal(await page.getByRole('alert').count(),0);
 assert.equal(await page.getByRole('button',{name:'导入已选择资源的独立副本',exact:true}).count(),0);
 assert.equal(await page.locator('input[aria-label="选择 Fluent Case"]').getAttribute('accept'),'.cas.h5');
 await page.screenshot({path:join(output,'01-model-home.png')});
 await choose('＋ 导入模型',paths.case);
 await page.getByRole('status').filter({hasText:'Case 已导入'}).waitFor({timeout:60000});
 const caseId=await selected();result.caseOnly=await sameResource(caseId);
 assert.equal(result.caseOnly.case_sha256,before.case);
 await page.reload({waitUntil:'networkidle'});assert.equal(await selected(),caseId);
 await sameResource(caseId);
 await choose('关联 input.txt',paths.input);
 await page.getByRole('status').filter({hasText:'input.txt 已关联'}).waitFor();
 const inputId=await selected();result.caseWithInput=await sameResource(inputId);assert.notEqual(inputId,caseId);
 assert.equal(result.caseWithInput.input_sha256,before.input);
 await page.locator('main').evaluate(el=>el.scrollTop=0);
 await page.screenshot({path:join(output,'02-case-imported.png')});
 await page.getByTestId('model-resources').scrollIntoViewIfNeeded();
 await page.screenshot({path:join(output,'03-input-associated.png')});
 await choose('＋ 导入模型',paths.data);
 await page.getByRole('alert').filter({hasText:'与入口不符'}).waitFor();
 result.wrongTypeVisible=await page.getByRole('alert').innerText();
 assert.equal(await selected(),inputId);
 await choose('＋ 导入模型',{name:'broken.cas.h5',mimeType:'application/octet-stream',buffer:Buffer.from('not HDF5')});
 await page.getByRole('alert').filter({hasText:'HDF5_SIGNATURE_REQUIRED'}).waitFor();
 result.invalidHdfVisible=await page.getByRole('alert').innerText();
 await page.locator('main').evaluate(el=>el.scrollTop=0);
 await page.screenshot({path:join(output,'04-upload-error.png')});
 // Intentional transport fault to verify visible failure and retry. Not a natural outage.
 await page.route('**/api/ui/import?**',route=>route.abort('failed'));
 await choose('关联 input.txt',paths.input);
 await page.getByRole('alert').filter({hasText:'传输中断'}).waitFor();
 result.injectedNetworkError=await page.getByRole('alert').innerText();
 await page.unroute('**/api/ui/import?**');
 await choose('关联 input.txt',paths.input);
 await page.getByRole('status').filter({hasText:'input.txt 已关联'}).waitFor();assert.equal(await selected(),inputId);
 // Validate real Data association with its own Case, not the unrelated effusion Case.
 await choose('＋ 导入模型',paths.pairedCase);
 await page.getByRole('status').filter({hasText:'Case 已导入'}).waitFor({timeout:60000});
 const pairedId=await selected();
 await choose('关联 Data（.dat.h5）',paths.data);
 await page.getByRole('status').filter({hasText:'Data 已关联'}).waitFor({timeout:60000});
 const dataId=await selected();result.caseWithData=await sameResource(dataId);
 assert.notEqual(pairedId,dataId);assert.equal(result.caseWithData.data_sha256,before.data);
 await page.getByTestId('model-resources').scrollIntoViewIfNeeded();await page.screenshot({path:join(output,'05-data-associated.png')});
 await page.reload({waitUntil:'networkidle'});assert.equal(await selected(),dataId);await sameResource(dataId);
 await page.locator(`button.model[data-model-id="${inputId}"]`).click();await sameResource(inputId);
 await page.locator('#goalInput').fill('本轮只验收网页上传和任务绑定。请简短确认当前任务关联的Case与input.txt名称和加载状态；不要启动或连接Fluent，不要提出授权，不修改参数，不初始化，不求解。');
 const creation=page.waitForResponse(r=>new URL(r.url()).pathname==='/api/ui/tasks'&&r.request().method()==='POST');
 await page.getByRole('button',{name:'创建任务，交给 DSH'}).click();
 const created=await(await creation).json();result.task=created.task;
 assert.equal(created.binding.model_id,inputId);
 await page.waitForFunction(id=>new URL(location.href).searchParams.get('task')===id,created.task.id);
 await page.getByRole('button',{name:'准备连接与读取授权',exact:true}).waitFor();
 await page.getByRole('button',{name:'准备连接与读取授权',exact:true}).click();
 await page.getByText(/R · AWAITING_APPROVAL/).waitFor({timeout:20000});
 result.capability=await page.evaluate(async id=>(await(await fetch('/api/ui/tasks/'+id+'/capability')).json()),created.task.id);
 assert.equal(result.capability.model.model_id,inputId);
 assert.equal(result.capability.grants.at(-1).status,'AWAITING_APPROVAL');
 assert.equal(Object.keys(result.capability.grants.at(-1).payload.files).length,2);
 assert.equal(result.capability.native.connection,'NOT_CONNECTED');
 await page.reload({waitUntil:'networkidle'});
 assert.equal(new URL(page.url()).searchParams.get('task'),created.task.id);
 result.projection=await page.evaluate(async id=>(await(await fetch('/api/ui/tasks/'+id)).json()),created.task.id);
 assert.equal(result.projection.task.session_id,created.task.session_id);
 assert.equal(result.projection.binding.model_id,inputId);
 assert.equal(result.projection.model_resources.input_sha256,before.input);
 await page.screenshot({path:join(output,'06-task-refresh.png')});
 await context.storageState({path:join(run.workspace,'.upload-browser-state.json')});
 // Old launcher fragments also authenticate; no stale-cookie dependency.
 const legacy=await browser.newContext();const lp=await legacy.newPage();
 await lp.goto(origin+'/#ticket='+await ticket(),{waitUntil:'networkidle'});
 result.legacyTicketBootstrap=await lp.evaluate(async()=>(await fetch('/api/ui/bootstrap')).status);
 assert.equal(result.legacyTicketBootstrap,200);await legacy.close();
 result.geometry=await page.evaluate(()=>({viewportWidth:innerWidth,documentWidth:document.documentElement.scrollWidth,viewportHeight:innerHeight}));
 assert.equal(result.geometry.documentWidth,result.geometry.viewportWidth);
 result.originalsAfter=Object.fromEntries(Object.entries(paths).map(([k,p])=>[k,sha(p)]));assert.deepEqual(result.originalsAfter,before);
 result.responses=responses;result.pageErrors=errors;assert.deepEqual(errors,[]);result.status='PASS';
 console.log(JSON.stringify({status:'PASS',output,case:caseId,input:inputId,data:dataId,task:created.task.id,pageErrors:errors,originalsUnchanged:true}));
}catch(e){result.status='FAIL';result.error=String(e);await page.screenshot({path:join(output,'failure.png')});throw e}
finally{writeFileSync(join(output,'browser-result.json'),JSON.stringify(result,null,2));await browser.close()}
