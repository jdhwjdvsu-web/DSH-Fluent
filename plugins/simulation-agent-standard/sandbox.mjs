/** Native ctx.sandbox provider adapter; model-facing pwsh/approval remain upstream. */
import {pathToFileURL} from 'node:url';
import {writeFileSync,mkdirSync} from 'node:fs';
import {join,resolve} from 'node:path';
import {randomUUID} from 'node:crypto';
const {SandboxProvider}=await import(pathToFileURL('D:/dsh-fluent/runtime-prep/20261021T100808Z-9b5ad5e5/build-02/source/vendor/deepseek-harness/packages/sandbox/sandbox/lib/index.js').href);
export const name='native-existing-appcontainer-sandbox';
export default class NativeAppContainer extends SandboxProvider{
 constructor(ctx,config){super(ctx);this.config=config;}
 async confine(argv,policy){
  if(!['read-only','workspace-write'].includes(policy.mode)||resolve(policy.workspaceRoot)!==resolve(this.config.cwd))throw Error('NATIVE_SANDBOX_POLICY_REJECTED');
  const directory=join(this.config.taskRoot,'native-executions');mkdirSync(directory,{recursive:true});
  const id=randomUUID(),file=join(directory,id+'.json');
  writeFileSync(file,JSON.stringify({workspace:policy.workspaceRoot,mode:policy.mode,argv:[...argv],receipt:join(directory,id+'.receipt.json')}));
  return {argv:[this.config.python,this.config.runner,file],enforcement:'partial',denialSignatures:['Access is denied','Permission denied','UnauthorizedAccess','拒绝访问'],runnerFailureRules:[{allowedExitCodes:[125],fatalSignatures:['NATIVE_APPCONTAINER_RUNNER_FAILURE']}]};
 }
}
