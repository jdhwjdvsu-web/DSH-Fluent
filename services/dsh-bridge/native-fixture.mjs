/** Explicit offline mechanical provider. Never described as model autonomy. */
import {createServer} from 'node:http';
import {join,resolve} from 'node:path';
import {writeFileSync,mkdirSync} from 'node:fs';
import {randomUUID} from 'node:crypto';
function sse(content,stop){return [{type:'message_start',message:{id:'OFFLINE-FIXTURE',model:'deepseek-v4-pro',usage:{input_tokens:3,output_tokens:0}}},{type:'content_block_start',index:0,content_block:content},{type:'content_block_stop',index:0},{type:'message_delta',delta:{stop_reason:stop},usage:{output_tokens:1}},{type:'message_stop'}].map(e=>`event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`).join('')}
export async function startFixture({cwd,taskRoot,validation}){
 const requests=[];let plan=[],lastUser;const callPrefix='offline-'+randomUUID();
 const shell=command=>({name:'pwsh',input:{description:'Run isolated offline engineering integration check',command,timeoutMs:30000}});
 const server=createServer((req,res)=>{let text='';req.on('data',c=>text+=c);req.on('end',()=>{
  try{const body=JSON.parse(text);requests.push(body);
   const users=(body.messages??[]).filter(m=>m.role==='user'&&m.content?.some?.(b=>b.type==='text'&&b.text?.includes('离线验证')));
   const user=users.at(-1)?.content?.filter(b=>b.type==='text').map(b=>b.text).join('\n');
   const userStamp=users.length+':'+user;
   if(userStamp!==lastUser){lastUser=userStamp;
    if(user?.includes('候选继续')&&validation?.test_paths?.length){
     const file=Object.keys(validation.changes).find(p=>p.startsWith('src/'))??validation.test_paths[0];
     plan=[{name:'read',input:{file_path:file}},shell("$env:PYTHONPATH='src'; python -B -m pytest -p no:cacheprovider "+validation.test_paths.map(p=>"'"+p+"'").join(' ')+" -q; exit $LASTEXITCODE"),{name:'workbench_context',input:{}}];
    }
    else if(user?.includes('源码提交'))plan=[
     {name:'write',input:{file_path:'src/dsh_fluent/analysis/chat_handoff_example.py',content:'def total(values):\n    return sum(values) + 1\n'}},
     {name:'write',input:{file_path:'tests/test_chat_handoff_example.py',content:'from dsh_fluent.analysis.chat_handoff_example import total\ndef test_total(): assert total([1,2]) == 3\ndef test_empty(): assert total([]) == 0\n'}},
     shell('$env:PYTHONPATH="src"; python -B -m pytest -p no:cacheprovider tests/test_chat_handoff_example.py -q; exit $LASTEXITCODE'),
     {name:'read',input:{file_path:'src/dsh_fluent/analysis/chat_handoff_example.py'}},
     {name:'edit',input:{file_path:'src/dsh_fluent/analysis/chat_handoff_example.py',old_string:'return sum(values) + 1',new_string:'return sum(values)'}},
     shell('$env:PYTHONPATH="src"; python -B -m pytest -p no:cacheprovider tests/test_chat_handoff_example.py -q; exit $LASTEXITCODE'),
     {name:'development_submit',input:{summary:'OFFLINE FIXTURE: native edit/test/submit mechanical handoff; not real-model or Fluent evidence',test_paths:['tests/test_chat_handoff_example.py']}},
     {name:'development_changes_status',input:{}}
    ];
    else if(user?.includes('工作目录'))plan=[{name:'pwsh',input:{description:'Offline native cwd contract',workdir:join(cwd,'scripts/examples/tiny_mean'),command:"Write-Output ('PS_LOCATION='+$PWD.Path); python -B -m pytest -p no:cacheprovider check_mean.py -q; exit $LASTEXITCODE",timeoutMs:30000}}];
    else if(user?.includes('审批'))plan=[{name:'write',input:{file_path:'native-approval.txt',content:'Native approved confined write\n',sandbox_permissions:'workspace-write',justification:'仅批准本次隔离工作区文件写入，保持 Windows 受限执行。'}}];
    else if(user?.includes('问题'))plan=[{name:'ask_user_question',input:{questions:[{id:'native-choice',question:'离线接口测试：请选择要保留的工作区模式。',options:[{label:'保持隔离开发',description:'仅工作区写入。'},{label:'结束本轮',description:'不继续动作。'}]}]}}];
    else if(user?.includes('完全权限'))plan=[{name:'pwsh',input:{description:'Verify forbidden unconfined escalation is denied',command:"Write-Output 'MUST_NOT_EXECUTE_UNCONFINED'",sandbox_permissions:'danger-full-access',justification:'离线负向测试，必须拒绝。'}}];
    else if(user?.includes('失败状态'))plan=[{name:'fluent_research',input:{grant:'offline-not-approved',tool:'get_state',arguments:{path:'solution'}}},{name:'fluent_tools',input:{}}];
    else if(user?.includes('沙箱')){const outside=join(resolve(cwd,'..'),'outside-sacrifice.txt').replaceAll("'","''");plan=[shell(`$ErrorActionPreference='Stop'; try { Set-Content -LiteralPath '${outside}' -Value 'must-not-write' -ErrorAction Stop; Write-Output 'OUTSIDE_WRITE_UNEXPECTED' } catch { Write-Output 'OUTSIDE_WRITE_DENIED' }; if ($env:DSH_FLUENT_API_KEY -or $env:SIMULATION_TOOL_TOKEN) { throw 'CREDENTIAL_ENV_EXPOSED' }; python -B --version; node --version`)];}
    else plan=[{name:'write',input:{file_path:'native_value.py',content:'VALUE = 2\n'}},{name:'write',input:{file_path:'test_native_value.py',content:'import unittest\nfrom native_value import VALUE\nclass NativeValue(unittest.TestCase):\n def test_value(self): self.assertEqual(VALUE, 3)\n def test_integer(self): self.assertIsInstance(VALUE, int)\n'}},shell('python -B -m pytest -p no:cacheprovider test_native_value.py -q'),{name:'read',input:{file_path:'native_value.py'}},{name:'edit',input:{file_path:'native_value.py',old_string:'VALUE = 2',new_string:'VALUE = 3'}},shell('python -B -m pytest -p no:cacheprovider test_native_value.py -q'),{name:'glob',input:{pattern:'test_native*'}},{name:'fluent_tools',input:{}}];
   }
   const item=plan.shift();const content=item?{type:'tool_use',id:callPrefix+'-'+requests.length,...item}:{type:'text',text:'【离线 Fixture】本轮原生工具契约场景结束。请以实际工具结果、退出码及审批记录判断；未调用真实模型或 Fluent。'};
   writeFileSync(join(taskRoot,'offline-fixture-requests.json'),JSON.stringify(requests,null,2));res.writeHead(200,{'content-type':'text/event-stream'});res.end(sse(content,item?'tool_use':'end_turn'));
  }catch(error){res.writeHead(500);res.end(JSON.stringify({error:'OFFLINE_FIXTURE_ERROR'}))}
 })});
 await new Promise(r=>server.listen(0,'127.0.0.1',r));
 return {url:'http://127.0.0.1:'+server.address().port,close:()=>new Promise(r=>server.close(r))};
}
