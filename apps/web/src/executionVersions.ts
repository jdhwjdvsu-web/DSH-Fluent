import type {ExecutionVersion,Projection} from './api';
export function currentVersion(state?:Projection|null){const current=state?.current_execution_version;return typeof current==='string'?current:current?.version_id||''}
export function versionQuery(version?:string){return version?'execution_version='+encodeURIComponent(version):''}
export function assertVersion(data:{execution_version?:string|ExecutionVersion|null},expected?:string){if(!expected)return;const received=typeof data.execution_version==='string'?data.execution_version:data.execution_version?.version_id;if(received!==expected)throw Error('执行版本身份不匹配，已阻止混用历史结果。')}
export function versionRuns(runs:any[],version?:ExecutionVersion){return version?runs.filter(run=>run.plan===version.plan_id):runs}

export function resumeTask(params:URLSearchParams,reauthorized:boolean,intent:string|null){
 if(reauthorized&&intent&&(params.has('fresh')||params.has('reauthorize')))return intent;
 return params.has('fresh')?null:params.get('task');
}
