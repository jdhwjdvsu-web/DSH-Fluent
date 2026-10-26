import {createRequire} from 'node:module';
import {readFileSync,writeFileSync} from 'node:fs';
import {join} from 'node:path';
import assert from 'node:assert/strict';
const require=createRequire('C:/Users/Lenovo/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/package.json');
const {chromium}=require('playwright');
const root='D:/dsh-fluent/workspace/capability-unlock-v2/20261021T182717Z/source';
const repair=JSON.parse(readFileSync(join(root,'workspace/upload-repair-current.json'),'utf8')).repair;
const run=JSON.parse(readFileSync(join(root,'workspace/latest-development.json'),'utf8'));
const expected=JSON.parse(readFileSync(join(repair,'browser-fixed-1792611527286/browser-result.json'),'utf8'));
const admin=JSON.parse(readFileSync(join(run.workspace,'.local-launch.json'),'utf8')).admin;
const origin=`http://127.0.0.1:${run.port}`;
const ticket=(await(await fetch(origin+'/internal/ui-ticket',{method:'POST',headers:{authorization:'Bearer '+admin}})).json()).ticket;
const browser=await chromium.launch({channel:'msedge',headless:true});
const context=await browser.newContext({viewport:{width:1920,height:1080},storageState:join(run.workspace,'.upload-browser-state.json')});
const page=await context.newPage();const errors=[];page.on('pageerror',e=>errors.push(e.message));
try{
 await page.goto(origin+'/#access='+ticket,{waitUntil:'networkidle'});
 await page.getByRole('button',{name:'准备连接与读取授权',exact:true}).waitFor();
 assert.equal(new URL(page.url()).searchParams.get('task'),expected.task.id);
 const state=await page.evaluate(async id=>({
   task:await(await fetch('/api/ui/tasks/'+id)).json(),models:await(await fetch('/api/ui/models')).json(),
   capability:await(await fetch('/api/ui/tasks/'+id+'/capability')).json()
 }),expected.task.id);
 assert.equal(state.task.task.session_id,expected.task.session_id);
 assert.equal(state.task.binding.model_id,expected.caseWithInput.model_id);
 assert.deepEqual(state.task.model_resources.resources,expected.caseWithInput.resources);
 assert.equal(state.models.models.length,4);
 assert.equal(state.capability.grants[0].status,'AWAITING_APPROVAL');
 assert.equal(state.capability.native.connection,'NOT_CONNECTED');
 assert.deepEqual(errors,[]);
 await page.screenshot({path:join(repair,'after-powershell51-cold-restart.png')});
 await context.storageState({path:join(run.workspace,'.upload-browser-state.json')});
 writeFileSync(join(repair,'cold-restart-result.json'),JSON.stringify({status:'PASS',sameTask:true,sameSession:true,models:4,errors,...state},null,2));
 console.log(JSON.stringify({status:'PASS',sameTask:true,sameSession:true,models:4,errors}));
}finally{await browser.close()}
