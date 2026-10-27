/** Own a fixed native DSH Host; transport only, no replacement Agent/Session. */
import {readFileSync,writeFileSync,mkdirSync,existsSync} from 'node:fs';
import {join,dirname,resolve} from 'node:path';
import {pathToFileURL,fileURLToPath} from 'node:url';
import {createHash} from 'node:crypto';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import {createRequire} from 'node:module';
import {selectRuntime,isolatedEnvironment} from './runtime.mjs';
import {applyNetworkSettings,selectNetworkSettings} from './network.mjs';
const ROOT=resolve(dirname(fileURLToPath(import.meta.url)),'../..');
const assets=JSON.parse(readFileSync(join(ROOT,'../runtime-assets.json')));
const taskRoot=resolve(process.argv[2]);
const input=JSON.parse(readFileSync(join(taskRoot,'bridge-input.json')));
const send=v=>process.stdout.write(JSON.stringify(v)+'\n');
const runtime=selectRuntime();
const spec=JSON.parse(readFileSync(join(ROOT,'plugins/simulation-agent-standard/profile.json')));
const fixture=process.env.DSH_NATIVE_OFFLINE==='1';
const cwd=resolve(input.native_workspace);
if(!cwd.startsWith(resolve(ROOT,'../dev')+'\\')&&!cwd.startsWith(resolve(ROOT,'../dev')+'/'))throw Error('NATIVE_WORKSPACE_OUTSIDE_ISOLATED_COPY');
const network=selectNetworkSettings(assets,ROOT);
const env=applyNetworkSettings(isolatedEnvironment(join(taskRoot,'runtime')),network.root,network.sha256);
env.PATH=[assets.execution_runtime,join(assets.execution_runtime,'node'),join(assets.execution_runtime,'pwsh'),join(env.SystemRoot,'System32')].join(';');
env.DSH_TELEMETRY_DISABLED='1';env.DSH_PERMISSION_MODE='workspace-write';
env.PYTHONDONTWRITEBYTECODE='1';
env.PYTEST_DISABLE_PLUGIN_AUTOLOAD='1';
env.SIMULATION_TOOL_TOKEN=process.env.SIMULATION_TOOL_TOKEN;
let connection={...input.connection},fixtureServer;
if(fixture){
 const {startFixture}=await import('./native-fixture.mjs');
 const candidateFile=join(ROOT,'../candidate.json');
 const validation=existsSync(candidateFile)?JSON.parse(readFileSync(candidateFile)):null;
 fixtureServer=await startFixture({cwd,taskRoot,validation});
 connection={provider:'deepseek-official',model:'deepseek-v4-pro',protocol:'deepseek-messages',base_url:fixtureServer.url,context_window:131072,max_tokens:8192,timeout_seconds:60};
 env.DSH_FLUENT_API_KEY='explicit-offline-fixture-only';
}else{
 if(!process.env.DSH_FLUENT_API_KEY)throw Error('MODEL_CREDENTIAL_MISSING');
 env.DSH_FLUENT_API_KEY=process.env.DSH_FLUENT_API_KEY;
}
for(const p of [env.DSH_HOME,env.HOME,env.APPDATA,env.LOCALAPPDATA,env.TEMP])mkdirSync(p,{recursive:true});
const profile=join(env.DSH_HOME,'profiles',spec.name);mkdirSync(profile,{recursive:true});
const context=createRequire(join(runtime.checkout,'package.json'))('js-yaml').load(readFileSync(join(ROOT,'plugins/simulation-agent/p25-context.patch.yml'),'utf8'));
let standard=readFileSync(join(runtime.checkout,'packages/bundle/web-app/presets/standard.patch.yml'),'utf8').replaceAll('\r\n','\n');
const compaction=context.find(r=>r.id==='compaction-basic')?.config;
const compactionLines=Object.entries(compaction??{}).map(([k,v])=>'                  '+k+': '+JSON.stringify(v)).join('\n');
standard=standard.replace("              - id: compaction-basic\n                name: '@deepseek-ai/dsh-compaction-basic'", "              - id: compaction-basic\n                name: '@deepseek-ai/dsh-compaction-basic'\n                config:\n"+compactionLines);
standard=standard.replace('thresholdChars: 8192','thresholdChars: 32768').replace('headChars: 4096','headChars: 16384').replace('tailChars: 1024','tailChars: 8192');
writeFileSync(join(profile,'standard.patch.yml'),standard);
const digest=bytes=>createHash('sha256').update(bytes).digest('hex');
const identity={upstream:runtime.manifest.commit,security_id:runtime.manifest.security_id,profile:spec.name,session:input.session_id,cwd,fixture,connection:input.connection,tools:input.tools,network_sha256:network.sha256,
 files:Object.fromEntries(['plugins/simulation-agent-standard/host.mjs','plugins/simulation-agent-standard/bootstrap.mjs','plugins/simulation-agent-standard/profile.json','plugins/simulation-agent-standard/workspace-policy.mjs','plugins/simulation-agent-standard/sandbox.mjs','src/dsh_simulation_agent/p3/sandbox.py','scripts/native_appcontainer_run.py','plugins/simulation-agent/plugin.mjs','services/dsh-bridge/native-standard.mjs','services/dsh-bridge/native-fixture.mjs','services/dsh-bridge/runtime.mjs','services/dsh-bridge/network.mjs'].map(p=>[p,digest(readFileSync(join(ROOT,p)))])),standard_patch_sha256:digest(standard)};
const identity_sha256=digest(JSON.stringify(identity));
const frozen=join(taskRoot,'native-profile-identity.json');
if(existsSync(frozen)&&JSON.parse(readFileSync(frozen)).sha256!==identity_sha256)throw Error('NATIVE_PROFILE_IDENTITY_CHANGED_NEW_SESSION_REQUIRED');
writeFileSync(frozen,JSON.stringify({sha256:identity_sha256,...identity},null,2));
const c=connection;
const provider=c.protocol==='deepseek-messages'?[{id:'llm-deepseek',config:{baseURL:c.base_url,apiKeyEnv:'DSH_FLUENT_API_KEY',maxTokens:c.max_tokens,streamIdleTimeoutMs:c.timeout_seconds*1000,retryPolicy:{mode:'normal',maxRetries:0},models:[{id:c.model,contextWindow:c.context_window,inputModalities:['text']}]}}]:[{id:'llm-deepseek',disabled:true},{id:'llm-pi-ai',config:{providers:{[c.provider]:{apiKeyEnv:'DSH_FLUENT_API_KEY',api:c.protocol,baseURL:c.base_url,compat:c.compat,models:[{id:c.model,contextWindow:c.context_window,maxTokens:c.max_tokens,input:['text'],reasoningEfforts:c.reasoning_levels}],timeoutMs:c.timeout_seconds*1000,streamIdleTimeoutMs:c.timeout_seconds*1000,retryPolicy:{mode:'normal',maxRetries:0}}}}}];
const patch=[...provider,
 ...['web-startup','web-runtime','sdk-jsonrpc-server','api-remotes','session-title-llm','hmr','desktop-product-telemetry','product-analytics','sandbox'].map(id=>({id,disabled:true})),
 {id:'pwsh-sandbox',config:{pwshPath:join(assets.execution_runtime,'pwsh/pwsh.exe'),timeoutMs:45000}},
 {id:'agent-default-model',config:{provider:c.provider,model:c.model}},
 {id:'sandbox-policy',config:{mode:'workspace-write',workspaceRoot:cwd}},
 {id:'approval',config:{policy:'ask'}},
 {id:'permission',config:{presets:{'read-only':{sandbox:'read-only',approval:'ask'},'workspace-write':{sandbox:'workspace-write',approval:'ask'}}}},
 {id:'system-prompt',config:{includeHarnessIdentity:true,includeRuntimeContext:true,personaSuffix:context.find(r=>r.id==='system-prompt')?.config?.personaSuffix,personaPrefix:'You are the sole native DSH Standard engineering agent. Use native read/write/edit/search/pwsh for isolated development. Existing fluent_* tools autonomously operate independent experiment copies, with parameter validation, native Gate, compute budgets and real-result checks. Scientific workflow has exactly three server-enforced HUMAN UI reviews, never approve on behalf of the user. Start with workbench_context, read the current Task goal and Case evidence, autonomously analyze prior and workbench_publish prior, then STOP. After the real UI prior review, scan the native model, verify parameter/objective mapping using current evidence and the registered adapters, publish mapping with native_snapshot_id and plan_object, then STOP. After the UI mapping review call simulation_prepare with the approved scientific contract; it generates the canonical execution review, then STOP. Third UI review automatically submits the existing Runner. Never ask for a fourth approval or another Run click. Native connect/scan/safe recovery/validation are automatic. Numerical failures are diagnostics, never approval requests. Monitor actual jobs and report actual Gate and independent verification evidence, never historical results as new results. Discover proposal_schema and plan_object_schema via capability_operations; preserve the current approved model-specific ranges, points, physics, scientific preset and finite budgets. No compute before all three reviews. Never infer Fluent or scientific success from code tests. This checkout is isolated; active services, original Case/Data and historical evidence are protected. Discover current facts instead of relying on fixed case assumptions.'}},
 {insert:[{id:'native-appcontainer-sandbox',name:pathToFileURL(join(ROOT,'plugins/simulation-agent-standard/sandbox.mjs')).href,config:{cwd,taskRoot,python:assets.platform_python,runner:join(ROOT,'scripts/native_appcontainer_run.py')}},
 {id:'simulation-standard-bootstrap',name:pathToFileURL(join(ROOT,'plugins/simulation-agent-standard/bootstrap.mjs')).href,config:{platformUrl:new URL(input.tool_endpoint).origin}},
 {id:'simulation-agent-tools',name:pathToFileURL(join(ROOT,'plugins/simulation-agent/plugin.mjs')).href,config:{endpoint:input.tool_endpoint,tools:input.tools,timeoutMs:input.tool_timeout_ms??5000,nativeStandard:true,sessionId:input.session_id}},
 {id:'simulation-standard-host',name:pathToFileURL(join(ROOT,'plugins/simulation-agent-standard/host.mjs')).href,config:{session_id:input.session_id,profile:spec.name,cwd,provider:c.provider,model:c.model,marker:join(taskRoot,'native-session-created'),identity_sha256,registry_file:join(taskRoot,'native-tool-registry.json'),fixture}}]}];
writeFileSync(join(profile,'package.json'),JSON.stringify({private:true,dsh:{profile:{bundles:spec.bundles}}}));
writeFileSync(join(profile,'cordis.patch.yml'),JSON.stringify(patch,null,2));
const child=spawn(process.execPath,[runtime.cli,'--profile',spec.name,'--patch',join(profile,'standard.patch.yml')],{cwd,env,stdio:['pipe','pipe','pipe'],windowsHide:true});
const out=createInterface({input:child.stdout});
out.on('line',line=>{if(line.startsWith('@@DSH_NATIVE@@')){try{send(JSON.parse(line.slice(14)))}catch{send({kind:'error',code:'NATIVE_TRANSPORT_FRAME_ERROR'})}}});
const err=createInterface({input:child.stderr});let diagnostics='';
let activationFailure=false;
err.on('line',line=>{diagnostics=(diagnostics+line+'\n').slice(-12000);if(fixture)writeFileSync(join(taskRoot,'native-startup-diagnostic.log'),diagnostics);if(!activationFailure&&/entr(?:y|ies) did not activate/.test(line)){activationFailure=true;send({kind:'error',code:'NATIVE_PLUGIN_ACTIVATION_FAILED'})}});
process.stdin.pipe(child.stdin);
process.stdin.on('end',()=>child.stdin.end());
child.on('error',()=>send({kind:'error',code:'NATIVE_PROCESS_START_ERROR'}));
child.on('exit',async(code)=>{if(code!==0){writeFileSync(join(taskRoot,'native-startup-diagnostic.log'),diagnostics);send({kind:'error',code:'NATIVE_PROCESS_EXIT',exit_code:code})}await fixtureServer?.close();process.exitCode=code??1});
