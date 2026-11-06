import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {build} from 'vite';
const require=createRequire(import.meta.url);
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:fileURLToPath(new URL('../src/components/HistoryPage.tsx',import.meta.url)),formats:['cjs']},rollupOptions:{external:['react','react/jsx-runtime']}}});
const result=Array.isArray(built)?built[0]:built;const compiled=result.output.find(item=>item.type==='chunk')!;
const module={exports:{} as any};new Function('require','exports','module',compiled.code)(require,module.exports,module);
const Page=module.exports.HistoryPage;
function render(summary?:any){return renderToStaticMarkup(React.createElement(Page,{results:true,history:null,state:{task:{id:'OFFLINE'},binding:{model:{name:'OFFLINE MODEL'}},capability:{execution_runs:[{plan:'OFFLINE PLAN',status:'RUNNING',result:summary?{summary}:null,jobs:[{job_id:'OFFLINE JOB',trial_id:'candidate',state:'GATED',parameters:{ambient_inlet_plus_flow_direction_x_abcdef:Math.SQRT1_2,ambient_inlet_plus_flow_direction_y_abcdef:-Math.SQRT1_2,ambient_inlet_minus_flow_direction_x_abcdef:1,ambient_inlet_minus_flow_direction_y_abcdef:0},iterations:1000,objective_value:328,gate:{status:'PASS'},result:{solver_diagnostics:{large_trace:'DO_NOT_INLINE_RAW_ARRAY'},thermal_history_raw:['DO_NOT_INLINE_RAW_ARRAY']}}]}]}}}));}
test('UI displays actual semantic inlet angles with iterations temperature and Gate',()=>{const html=render();assert.match(html,/plus -45° \/ minus 0°/);assert.match(html,/1000/);assert.match(html,/328/);assert.match(html,/PASS/);assert.doesNotMatch(html,/DO_NOT_INLINE_RAW_ARRAY/);assert.match(html,/未运行或尚无可信回执/);assert.doesNotMatch(html,/已通过（BEST_VERIFIED）/)});
test('only server BEST_VERIFIED is presented as trusted verification; zero delta is retained',()=>{const html=render({best_status:'BEST_VERIFIED',best_value:328,best_params:{theta:0},verification:{status:'verified',absolute_difference:0}});assert.match(html,/已通过（BEST_VERIFIED）/);assert.match(html,/温差 0 K/);const untrusted=render({best_status:'BEST_OBSERVED',verification:{status:'verified',verified:true}});assert.doesNotMatch(untrusted,/已通过（BEST_VERIFIED）/)});

test('monitor renders version4 submit failure above empty curves without legacy success',()=>{
 const version={version_id:'v4',number:4,plan_id:'new',status:'FAILED_REQUIRES_REVIEW'};
 const html=renderToStaticMarkup(React.createElement(Page,{results:false,history:null,state:{task:{id:'OFFLINE'},binding:{model:{name:'OFFLINE MODEL'}},current_execution_version:version,execution_versions:[version],capability:{execution_runs:[{plan:'old',status:'FINISHED',jobs:[{state:'SUCCEEDED'}]},{plan:'new',status:'FAILED_REQUIRES_REVIEW',error:'BOUNDED_RUNTIME_SECONDS_REQUIRED',jobs:[]}]}}}));
 assert.match(html,/执行失败 · 提交前/);assert.match(html,/本执行版本 0 个 Job/);assert.match(html,/BOUNDED_RUNTIME_SECONDS_REQUIRED/);
 assert.match(html,/尚无真实残差数据/);assert.doesNotMatch(html,/SUCCEEDED|求解状态<\/span><strong>尚未提交/);
});

test('single-point diagnostic never renders an optimum or verified-best claim',()=>{
 const html=render({experiment_mode:'SINGLE_POINT_DIAGNOSTIC',diagnostic_status:'GATE_PASS',native_initial:{theta:0},approved_target:{theta:-45},native_readback:{theta:-45},verification:{status:'NOT_APPLICABLE_DIAGNOSTIC',verified:false}});
 assert.match(html,/单点诊断 · GATE_PASS/);assert.match(html,/单点诊断不生成最优结果验证/);assert.doesNotMatch(html,/最佳合格观测温度|已通过（BEST_VERIFIED）/);
});
