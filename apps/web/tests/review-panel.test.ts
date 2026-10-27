import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {createRequire} from 'node:module';
import React from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {build} from 'vite';
import {fileURLToPath} from 'node:url';

const require=createRequire(import.meta.url);
const built=await build({configFile:false,logLevel:'silent',build:{write:false,minify:false,lib:{entry:fileURLToPath(new URL('../src/components/ReviewPanel.tsx',import.meta.url)),formats:['cjs']},rollupOptions:{external:['react','react/jsx-runtime']}}});
const result=Array.isArray(built)?built[0]:built;
const compiled=result.output.find(item=>item.type==='chunk')!;
const module={exports:{} as any};
new Function('require','exports','module',compiled.code)(require,module.exports,module);
const Panel=module.exports.ReviewPanel;
const state=(status:string)=>({task:{id:'current-task'},binding:{model:{case_sha256:'abcdef012345'}},stages:{mapping:{status,draft:{version:2,payload:{content:{summary:'800 iterations'}}}}}});

test('resubmitted mapping card renders enabled human approval actions',()=>{
  const html=renderToStaticMarkup(React.createElement(Panel,{state:state('AWAITING_REVIEW'),stage:'mapping',onReview:async()=>{},busy:false}));
  assert.match(html,/批准映射审阅/);assert.match(html,/要求修改/);assert.doesNotMatch(html,/<button[^>]*disabled/);
});

test('approved card does not request another approval and busy card cannot submit',()=>{
  const approved=renderToStaticMarkup(React.createElement(Panel,{state:state('REVIEWED'),stage:'mapping',onReview:async()=>{}}));
  assert.doesNotMatch(approved,/批准映射审阅/);
  const busy=renderToStaticMarkup(React.createElement(Panel,{state:state('AWAITING_REVIEW'),stage:'mapping',onReview:async()=>{},busy:true}));
  assert.equal((busy.match(/<button[^>]*disabled/g)||[]).length,2);
});

test('sidebar review panel receives action handler and busy state',()=>{
  const source=readFileSync(new URL('../src/main.tsx',import.meta.url),'utf8');
  const panels=source.match(/<ReviewPanel\b[^>]*\/>/g)||[];
  assert.ok(panels.length>0);
  for(const panel of panels){assert.match(panel,/onReview=\{review\}/);assert.match(panel,/busy=\{busy\}/)}
});
