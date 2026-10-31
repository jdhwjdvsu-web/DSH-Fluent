import type {ExecutionVersion,Projection} from './api';
import {currentVersion,versionRuns} from './executionVersions.ts';

export function projectionVersion(state?:Projection|null){
 const id=currentVersion(state);
 return state?.execution_versions?.find(v=>v.version_id===id)||(typeof state?.current_execution_version==='object'?state.current_execution_version:undefined)||undefined;
}

// Only version-scoped records may describe a version. Task activity can refer to an older Job.
export function executionStatus(version:ExecutionVersion|undefined,runs:any[]=[],jobs:any[]=[],selectedJob?:any){
 const scoped=version?versionRuns(runs,version):runs;
 const run=scoped.at(-1),status=run?.status||version?.status;
 const job=selectedJob||jobs.at(-1),jobCount=jobs.length;
 const failed=!!run?.error||/FAILED|ERROR|EXHAUSTED/.test(`${status||''} ${version?.status||''}`);
 const label=failed?(jobCount?'执行失败':'执行失败 · 提交前'):
  job?.worker_state||job?.state||job?.status||
  ({AWAITING_REVIEW:'待审批',APPROVED:'已审批 · 等待提交',PREPARING:'准备执行',EXECUTING:'执行中',RUNNING:'执行中',FINISHED:'执行结束'} as Record<string,string>)[status]||status||'尚未提交';
 return {label,detail:`本执行版本 ${jobCount} 个 Job`,error:run?.error?String(run.error):'',jobCount};
}

export function currentJobStatus(state:Projection){
 const id=currentVersion(state),version=projectionVersion(state);
 if(id&&!version)return {label:'正在核对执行版本',detail:'本版作业身份待核对',error:'',jobCount:0};
 if(!version)return {label:state.activity?.job_state||`${state.current_jobs.length} 个任务作业`,detail:'任务作业（未分版本）',error:'',jobCount:state.current_jobs.length};
 const runs=versionRuns(state.capability?.execution_runs||[],version);
 return executionStatus(version,runs,runs.flatMap(run=>run.jobs||[]));
}
