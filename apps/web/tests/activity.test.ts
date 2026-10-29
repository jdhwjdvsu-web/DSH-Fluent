import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import {build} from 'vite';
const require=createRequire(import.meta.url);
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:fileURLToPath(new URL('../src/components/ActivityStatus.tsx',import.meta.url)),formats:['cjs']},rollupOptions:{external:['react','react/jsx-runtime']}}});
const result=Array.isArray(built)?built[0]:built;const compiled=result.output.find(item=>item.type==='chunk')!;
const module={exports:{} as any};new Function('require','exports','module',compiled.code)(require,module.exports,module);
const {activityView}=module.exports;
test('thinking animates only while server evidence is fresh and browser is connected',()=>{const a={state:'thinking',received_at:10000,elapsed_seconds:8};assert.equal(activityView(a,true,12000).animate,true);assert.equal(activityView(a,true,12000).elapsed,10);assert.equal(activityView(a,false,12000).animate,false);assert.match(activityView(a,false,12000).label,/连接中断/);assert.equal(activityView(a,true,30000).animate,false);assert.match(activityView(a,true,30000).label,/待核对/)});
test('missing activity and completion never masquerade as continued thinking',()=>{assert.equal(activityView(undefined,true,12000).animate,false);assert.equal(activityView({state:'completed',received_at:10000},true,12000).animate,false)});

test('waiting for an active server job identifies Fluent without masking disconnects or stale evidence',()=>{for(const job_state of ['CREATED','RUNNING']){const a={state:'waiting',job_state,received_at:10000};assert.equal(activityView(a,true,12000).label,'等待 Fluent');assert.equal(activityView(a,true,12000).animate,true);assert.equal(activityView(a,false,12000).animate,false);assert.match(activityView(a,true,30000).label,/待核对/)}assert.equal(activityView({state:'waiting',job_state:'SUCCEEDED',received_at:10000},true,12000).label,'等待后端')});
