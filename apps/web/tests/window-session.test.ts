import test from 'node:test';
import assert from 'node:assert/strict';
import {launchIdentity,workspaceKey} from '../src/windowSession.ts';
test('launch identity survives refresh and never shares window storage keys',()=>{
 const a=new URL('http://localhost/?fresh=1'),b=new URL('http://localhost/?fresh=1');
 const first=launchIdentity(a),second=launchIdentity(b);
 assert.notEqual(first,second);assert.equal(launchIdentity(new URL(a)),first);
 assert.notEqual(workspaceKey(first,'task'),workspaceKey(second,'task'));
 assert.equal(first.length,32);
});
