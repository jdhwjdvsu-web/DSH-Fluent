import {createRequire} from 'node:module';
import {readFileSync,writeFileSync,mkdirSync,readdirSync,statSync} from 'node:fs';
import {join} from 'node:path';
const require=createRequire('C:/Users/Lenovo/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/package.json');
const {chromium}=require('playwright');
const root='D:/dsh-fluent/workspace/capability-unlock-v2/20261021T182717Z/source';
const run=JSON.parse(readFileSync(join(root,'workspace/latest-development.json'),'utf8'));
const evidence=join(root,'../evidence');
const research=readdirSync(evidence).filter(n=>n.startsWith('research-')).sort((a,b)=>statSync(join(evidence,b)).mtimeMs-statSync(join(evidence,a)).mtimeMs)[0];
const task=JSON.parse(readFileSync(join(evidence,research,'task.json'),'utf8'));
const output=join(evidence,'browser-'+Date.now());mkdirSync(output);
const browser=await chromium.launch({channel:'msedge',headless:true});
const context=await browser.newContext({viewport:{width:1920,height:1080},deviceScaleFactor:1});
await context.addCookies(JSON.parse(readFileSync(join(run.workspace,'.acceptance-browser-cookies.json'),'utf8')));
const page=await context.newPage();const errors=[];page.on('pageerror',error=>errors.push(error.message));
try {
  await page.goto(`http://127.0.0.1:${run.port}/?task=${task.id}`,{waitUntil:'networkidle'});
  await page.getByText('研发资源与权限',{exact:true}).waitFor();
  await page.screenshot({path:join(output,'agent-workbench.png'),fullPage:false});
  const state=await page.evaluate(async()=>{
    const task=new URL(location.href).searchParams.get('task');
    return {capability:await(await fetch('/api/ui/tasks/'+task+'/capability')).json(),
      projection:await(await fetch('/api/ui/tasks/'+task)).json(),
      documentWidth:document.documentElement.scrollWidth,viewport:innerWidth};
  });
  await page.reload({waitUntil:'networkidle'});
  await page.getByText('研发资源与权限',{exact:true}).waitFor();
  await page.screenshot({path:join(output,'after-refresh.png'),fullPage:false});
  writeFileSync(join(output,'browser-result.json'),JSON.stringify({browser:await browser.version(),errors,
    same_task:new URL(page.url()).searchParams.get('task')===task.id,...state},null,2));
  console.log(JSON.stringify({output,errors,same_task:true,connection:state.capability.native.connection}));
}finally{await browser.close()}
