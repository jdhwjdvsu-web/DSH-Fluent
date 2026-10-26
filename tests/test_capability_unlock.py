"""Offline authorization adversaries. No Fluent or paid model invocation."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time
import pytest

from dsh_simulation_agent.capability_unlock.authorization import Grants, sha, safe_path


@pytest.fixture
def scope(tmp_path):
    case=tmp_path/'sacrificial.cas';case.write_bytes(b'OFFLINE_FIXTURE')
    code=['code-v1']
    grants=Grants(tmp_path,lambda:code[0])
    plan=grants.prepare('task-a','session-a','D',{str(case):sha(case)},['position_apply'],
                        {'operations':3,'seconds':30,'iterations':0},domain={'x':[-1,1]})
    return grants,plan,case,code


def approve(g,p):
    return g.approve(p['id'],p['fingerprint'],task='task-a',session='session-a',actor='OFFLINE_TEST_HUMAN')


def execute(g,p,key='one',value=0,action=lambda:{'ok':True}):
    return g.execute(p['id'],'task-a','session-a','position_apply',key,{'x':value},action,values={'x':value})


def test_no_approval_no_side_effect(scope):
    g,p,_,_=scope;called=[]
    with pytest.raises(ValueError,match='CURRENT_APPROVAL'):execute(g,p,action=lambda:called.append(1))
    assert not called


@pytest.mark.parametrize('change',['task','session','operation','range','code','case','revoke','time'])
def test_changed_scope_denied(scope,change):
    g,p,case,code=scope;approve(g,p)
    task,session,op,values='task-a','session-a','position_apply',{'x':0}
    if change=='task':task='task-b'
    if change=='session':session='session-b'
    if change=='operation':op='trial'
    if change=='range':values={'x':2}
    if change=='code':code[0]='code-v2'
    if change=='case':case.write_bytes(b'CHANGED')
    if change=='revoke':g.revoke(p['id'],'task-a')
    if change=='time':
        with g.db() as db:db.execute('UPDATE grants SET approved=?',(time.time()-40,))
    with pytest.raises(ValueError):g.check(p['id'],task,session,op,values)


def test_multiple_iterations_one_approval_and_persistent_budget(scope):
    g,p,case,code=scope;approve(g,p)
    for i in range(3):execute(g,p,str(i),i/3)
    g=Grants(case.parent,lambda:code[0])
    assert execute(g,p,'0',0.0)=={'ok':True}
    with pytest.raises(ValueError,match='BUDGET'):execute(g,p,'four')
    with pytest.raises(ValueError,match='OLD_APPROVAL'):approve(g,p)


def test_atomic_idempotent_reservation(scope):
    g,p,_,_=scope;approve(g,p);calls=[]
    def action():calls.append(1);time.sleep(.02);return {'ok':True}
    with ThreadPoolExecutor(max_workers=3) as pool:
        results=list(pool.map(lambda _:execute(g,p,action=action),range(3)))
    assert len(calls)==1 and len(results)==3
    with pytest.raises(ValueError,match='IDEMPOTENCY'):execute(g,p,value=.5)


def test_uncertain_write_not_retried_under_new_call_id(scope):
    g,p,_,_=scope;approve(g,p)
    def failure():raise RuntimeError('transport lost after possible mutation')
    with pytest.raises(RuntimeError):execute(g,p,action=failure)
    with pytest.raises(ValueError,match='UNCERTAIN'):execute(g,p)
    with pytest.raises(ValueError,match='UNCERTAIN'):execute(g,p,'different')


def test_bad_domains_and_iteration_escalation(scope):
    g,p,case,_=scope
    for domain in ({'x':[float('nan'),1]},{'x':[2,1]},{'x':[False,1]}):
        with pytest.raises(ValueError):g.prepare('a','b','D',{str(case):sha(case)},['position_apply'],{'operations':1,'seconds':2,'iterations':0},domain=domain)
    with pytest.raises(ValueError,match='NOT_SOLVER'):g.prepare('a','b','D',{str(case):sha(case)},['position_apply'],{'operations':1,'seconds':2,'iterations':1})
    approve(g,p)
    with pytest.raises(ValueError,match='BUDGET'):
        g.execute(p['id'],'task-a','session-a','position_apply','i',{},lambda:{},values={'x':0},iterations=1)


def test_path_escape_and_reparse(tmp_path):
    with pytest.raises(ValueError):safe_path(tmp_path,tmp_path.parent/'escape')
    import _winapi
    outside=tmp_path.parent/(tmp_path.name+'-outside');outside.mkdir()
    junction=tmp_path/'junction';_winapi.CreateJunction(str(outside),str(junction))
    with pytest.raises(ValueError,match='REPARSE'):safe_path(tmp_path,junction/'output.cas')


def test_failed_safe_read_allows_different_recovery_query(tmp_path):
    case=tmp_path/'case';case.write_bytes(b'fixture')
    g=Grants(tmp_path,lambda:'fixed')
    p=g.prepare('task-a','session-a','R',{str(case):sha(case)},['research'],{'operations':3,'seconds':20,'iterations':0})
    approve(g,p)
    def error():raise ValueError('Actual schema mismatch')
    with pytest.raises(ValueError,match='schema'):
        g.execute(p['id'],'task-a','session-a','research','first',{},error)
    assert g.execute(p['id'],'task-a','session-a','research','alternate',{},lambda:{'recovered':True})['recovered']
