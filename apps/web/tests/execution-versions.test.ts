import test from 'node:test';
import assert from 'node:assert/strict';
import {currentVersion,versionQuery,assertVersion,versionRuns} from '../src/executionVersions.ts';
test('selected version cannot consume old campaign curves or reports',()=>{const old={plan:'old',jobs:[{iterations:1200}]},fresh={plan:'new',jobs:[]};assert.deepEqual(versionRuns([old,fresh],{plan_id:'new'} as any),[fresh]);assert.throws(()=>assertVersion({execution_version:'old'},'new'),/身份不匹配/);assert.throws(()=>assertVersion({},'new'));assertVersion({execution_version:'new'},'new');assert.equal(versionQuery('legacy:old'),'execution_version=legacy%3Aold');assert.equal(currentVersion({current_execution_version:{version_id:'new'}} as any),'new')});
