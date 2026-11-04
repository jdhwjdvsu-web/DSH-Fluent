import test from 'node:test';
import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {fileURLToPath} from 'node:url';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {build} from 'vite';
const require=createRequire(import.meta.url);
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:fileURLToPath(new URL('../src/components/RunMonitor.tsx',import.meta.url)),formats:['cjs']},rollupOptions:{external:['react','react/jsx-runtime']}}});
const result=Array.isArray(built)?built[0]:built;const compiled=result.output.find(item=>item.type==='chunk')!;
const module={exports:{} as any};new Function('require','exports','module',compiled.code)(require,module.exports,module);
const Progress=module.exports.IterationProgress;
const render=(meta?:any,disconnected=false)=>renderToStaticMarkup(React.createElement(Progress,{meta,disconnected}));
test('actual UI separates added, native and segment iteration labels',()=>{
 const html=render({iterations_added:2500,native_iteration_latest:5000,segment_index:7,segment_iterations_completed:250,segment_iterations_requested:250});
 assert.match(html,/本次新增迭代<\/span><strong>2500/);assert.match(html,/Fluent 原生累计：5000/);assert.match(html,/当前分段：第 7 段 · 250 \/ 250/);
});
test('empty, partial and disconnected UI never label a request as performed work',()=>{
 assert.match(render({segment_iterations_requested:250}),/本次新增迭代<\/span><strong>未知/);
 assert.match(render(),/当前分段：未知/);
 assert.match(render(),/暂无可靠执行计数/);
 assert.match(render({iterations_added:1250,native_iteration_latest:3750},true),/最后核验记录，等待同步/);
});
