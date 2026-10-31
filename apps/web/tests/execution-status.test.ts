import test from 'node:test';
import assert from 'node:assert/strict';
import {currentJobStatus,executionStatus} from '../src/executionStatus.ts';

const version={version_id:'v4',number:4,plan_id:'new',status:'FAILED_REQUIRES_REVIEW'} as any;
const failed={plan:'new',status:'FAILED_REQUIRES_REVIEW',error:'BOUNDED_RUNTIME_SECONDS_REQUIRED',jobs:[]};
const historical={plan:'old',status:'FINISHED',jobs:[{job_id:'old-job',state:'SUCCEEDED'}]};

test('current pre-Job failure never inherits historical Task latest_job success',()=>{
 const state={current_execution_version:version,execution_versions:[version],activity:{job_state:'SUCCEEDED'},current_jobs:historical.jobs,capability:{execution_runs:[historical,failed]}} as any;
 const status=currentJobStatus(state);
 assert.equal(status.label,'执行失败 · 提交前');assert.equal(status.jobCount,0);
 assert.equal(status.detail,'本执行版本 0 个 Job');assert.equal(status.error,'BOUNDED_RUNTIME_SECONDS_REQUIRED');
 assert.doesNotMatch(JSON.stringify(status),/SUCCEEDED/);
});

test('run failure takes precedence over a stale active version status',()=>{
 assert.equal(executionStatus({...version,status:'EXECUTING'},[failed],[]).label,'执行失败 · 提交前');
 assert.equal(executionStatus(version,[],[]).label,'执行失败 · 提交前');
});

test('version-scoped active and historical jobs retain their real worker state',()=>{
 assert.equal(executionStatus({...version,status:'RUNNING'},[{plan:'new',status:'RUNNING'}],[{state:'RUNNING'}]).label,'RUNNING');
 assert.equal(executionStatus({...version,status:'FINISHED'},[{plan:'new',status:'FINISHED'}],[{state:'SUCCEEDED'}]).label,'SUCCEEDED');
 assert.equal(executionStatus({...version,status:'AWAITING_REVIEW'},[],[]).label,'待审批');
 assert.equal(executionStatus({...version,status:'PREPARING'},[],[]).label,'准备执行');
});

test('missing version metadata fails closed instead of consuming old runs',()=>{
 const result=currentJobStatus({current_execution_version:'unknown',activity:{job_state:'SUCCEEDED'},current_jobs:historical.jobs,capability:{execution_runs:[historical]}} as any);
 assert.equal(result.label,'正在核对执行版本');assert.equal(result.jobCount,0);
});
