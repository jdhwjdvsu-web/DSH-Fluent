"""OFFLINE: real Grants/ApprovalService/ExecutionBroker/OwnedNative, fake IO only.

No model request, Fluent process, Case load, initializer, solve, or production DB.
"""
import copy
import json
import os
import threading
from pathlib import Path
from types import SimpleNamespace as NS

import psutil
import pytest

from dsh_simulation_agent.capability_unlock import native, execution
from dsh_simulation_agent.capability_unlock.native import OwnedNative
from dsh_simulation_agent.capability_unlock.authorization import Grants, digest, sha
from dsh_simulation_agent.capability_unlock.approvals import ApprovalService
from dsh_simulation_agent.capability_unlock.tools import verified_lease_authority
from dsh_simulation_agent.p4.native import NativeGateway


class Timer:
    timers=[]
    def __init__(self,delay,callback,args=()):
        self.delay=delay;self.callback=callback;self.args=args;self.cancelled=False
        self.timers.append(self)
    def start(self):pass
    def cancel(self):self.cancelled=True
    def fire(self):self.callback(*self.args)  # also simulate a callback already queued


class Store:
    def __init__(self,route):
        self.state={'id':'task','session_id':'session','stopped':False,'route':route}
        self.events=[];self.messages={}
    def task(self,task):
        assert task=='task';return self.state
    def event(self,task,kind,payload,*key):self.events.append((kind,payload))
    def get_message(self,mid):return self.messages[mid]
    def message(self,task,mid,text):self.messages[mid]={'task_id':task,'text':text}
    def set_message(self,mid,*a,**kw):self.messages[mid].update(kw)


@pytest.fixture
def scope(tmp_path,monkeypatch):
    now=[1000.0]
    monkeypatch.setattr(native.time,'time',lambda:now[0])
    monkeypatch.setattr(native.threading,'Timer',Timer)
    Timer.timers=[]
    case=tmp_path/'OFFLINE_NOT_FLUENT.cas.h5';case.write_bytes(b'OFFLINE_ONLY')
    code=['a'*64];review=['b'*64]
    store=Store({'mode':'OFFLINE_LEASE_TEST'})
    owned=OwnedNative(tmp_path,tmp_path,tmp_path,Path('NEVER_LAUNCHED'))
    owned.task='task';owned.session='session'
    proc=NS(pid=os.getpid(),poll=lambda:None)
    created=psutil.Process(proc.pid).create_time()
    owned.proc=proc;owned.process_created=created
    gateway=NativeGateway('http://127.0.0.1:1/mcp',case,tmp_path,{'pid':proc.pid,'created':created})
    gateway.generation=('OFFLINE_EPOCH',1,1)
    gateway.authorized_mutation={'generation':['OFFLINE_EPOCH',1,1,2]}
    owned.gateway=gateway
    owned.status={'connection':'CONNECTED','data_valid':True,'solver_iterations_requested':0}
    io=[];closed=[]
    async def fake_call(endpoint,name,args,**kw):
        io.append(name)
        assert name=='session_status'
        return {'connected':True,'mcp_server_epoch_id':'OFFLINE_EPOCH','connection_generation':1,
                'case_load_generation':1,'context_generation':2}
    monkeypatch.setattr(native,'call',fake_call)
    def fake_close():
        closed.append(1);owned.gateway=None
        if owned.timer:owned.timer.cancel()
        owned.status.update(connection='DISCONNECTED',resource_released=True)
    owned._close_owned=fake_close
    c=NS(workspace=tmp_path,root=tmp_path,code_identity=lambda:code[0],native=owned,
         resources=lambda task:{'case':str(case)})
    c.grants=Grants(tmp_path,c.code_identity)
    security=NS(owns=lambda actor,task:None if actor=='OFFLINE_EXTERNAL_OWNER' else (_ for _ in ()).throw(ValueError('OWNER')))
    reviews=NS(current=lambda task:{'review_chain_sha256':review[0],
        'stages':{k:{'status':'REVIEWED'} for k in ('prior','mapping')}})
    c.app=NS(state=NS(store=store,security=security,reviews=reviews,route=store.state['route']))
    c.execution=execution.ExecutionBroker(c)
    c.status=lambda task:{'grants':[c.grants.get(row[0]) for row in _ids(c.grants)]}
    resources={str(case):sha(case)}
    payload={'offline_fixture':True,'no_scientific_claim':True}
    experiment=NS(native_spec=NS(connection=NS(endpoint=gateway.endpoint,job_endpoint=None)))
    monkeypatch.setattr(execution,'execution_payload',lambda *args:copy.deepcopy(payload))
    plan={'id':'execution-offline','task':'task','session':'session','payload':payload,
          'sha256':digest(payload),'files':resources,'code':code[0],'execution_kind':'OFFLINE_LEASE_TEST'}
    c.execution.plans[plan['id']]=(plan,experiment,None)
    service=ApprovalService(c)
    def fresh_r():
        g=c.grants.prepare('task','session','R',resources,['connect','research','disconnect','inspect'],
            {'operations':100,'seconds':600,'iterations':0})
        return c.grants.approve(g['id'],g['fingerprint'],task='task',session='session',actor='OFFLINE_EXTERNAL_OWNER')
    initial=fresh_r()
    rguard=lambda:verified_lease_authority(c,'task','session',initial['id'],'connect')
    owned._arm_lease(rguard(),rguard,generation=gateway.generation)
    def fresh_e():
        contract={'case':sha(case),'data':None,'mapping':{},'objective':{},'gate':'UNCHANGED_FIXTURE',
            'solver':{},'reviews':review[0],'verification':{'limit':0},'execution_plan':plan['id'],
            'compiled_payload_sha256':plan['sha256']}
        return c.grants.prepare('task','session','E',resources,['trial'],
            {'operations':1,'seconds':7200,'iterations':1000},contract=contract)
    def approve(g):return service.apply('task','OFFLINE_EXTERNAL_OWNER',category='E',
        target=g['id'],fingerprint=g['fingerprint'])
    return NS(c=c,n=owned,now=now,case=case,code=code,review=review,store=store,initial=initial,
        fresh_r=fresh_r,fresh_e=fresh_e,approve=approve,service=service,io=io,closed=closed)


def _ids(grants):
    with grants.db() as db:return db.execute('SELECT id FROM grants ORDER BY rowid').fetchall()


def renew(s,g):
    guard=lambda:verified_lease_authority(s.c,'task','session',g['id'],'connect')
    return s.n.connect(s.case,task='task',session='session',seconds=600,
        lease_authority=guard(),lease_guard=guard)


def test_new_r_renews_live_instance_without_load_or_initialization(scope):
    s=scope;s.now[0]=1500;g=s.fresh_r();old_gateway=s.n.gateway;old_timer=s.n.timer
    result=renew(s,g)
    assert s.n.gateway is old_gateway and result['data_valid'] is True
    assert s.io==['session_status'] and not s.closed
    assert s.n.lease_deadline==2100 and s.n.grant_id==g['id'] and old_timer.cancelled
    s.now[0]=1601;old_timer.fire()
    assert s.n.gateway is old_gateway and not s.closed


def test_duplicate_r_cannot_move_absolute_deadline(scope):
    s=scope;deadline=s.n.lease_deadline;version=s.n.lease_version
    s.now[0]+=100;renew(s,s.initial)
    assert s.n.lease_deadline==deadline and s.n.lease_version==version


@pytest.mark.parametrize('change',['unapproved','expired','revoked','task','session','case','code','generation','actor','budget'])
def test_bad_r_renewal_is_refused_without_side_effect(scope,change):
    s=scope;s.now[0]+=1;g=s.fresh_r()
    if change=='unapproved':
        g=s.c.grants.prepare('task','session','R',{str(s.case):sha(s.case)},['connect'],{'operations':1,'seconds':600,'iterations':0})
    if change=='expired':s.now[0]+=601
    if change=='revoked':s.c.grants.revoke(g['id'],'task')
    if change=='task':s.n.task='another-task'
    if change=='session':s.n.session='another-session'
    if change=='case':s.case.write_bytes(b'CHANGED')
    if change=='code':s.code[0]='c'*64
    if change=='generation':s.n.gateway.generation=('CHANGED',1,1)
    if change=='actor':
        with s.c.grants.db() as db:db.execute('UPDATE grants SET actor=? WHERE id=?',('',g['id']))
    if change=='budget':
        g=s.c.grants.prepare('task','session','R',{str(s.case):sha(s.case)},['connect'],{'operations':1,'seconds':601,'iterations':0})
        g=s.c.grants.approve(g['id'],g['fingerprint'],task='task',session='session',actor='OFFLINE_EXTERNAL_OWNER')
    before=s.n.lease_version
    with pytest.raises((ValueError,PermissionError)):renew(s,g)
    assert s.n.lease_version==before and not s.closed and not s.c.execution.runs


def test_fake_private_authority_cannot_disagree_with_server_guard(scope):
    s=scope;s.now[0]+=1;g=s.fresh_r()
    guard=lambda:verified_lease_authority(s.c,'task','session',g['id'],'connect')
    forged=guard();forged['deadline']+=100
    with pytest.raises(ValueError,match='SERVER_LEASE_AUTHORITY_CHANGED'):
        s.n.bind_live_lease(forged,guard,version=s.n.lease_version)


def test_released_instance_is_not_renewed_or_resurrected(scope):
    s=scope;g=s.fresh_e();s.n.close()
    with pytest.raises(ValueError,match='OWNED_NATIVE_SESSION_REQUIRED'):s.approve(g)
    assert not s.c.grants.get(g['id'])['approved'] and not s.c.execution.runs


def test_e_button_approval_holds_live_lease_and_does_not_start_job(scope):
    s=scope;s.now[0]=1500;g=s.fresh_e();old_timer=s.n.timer
    result=s.approve(g)
    assert result['approval']['solver_started'] is False
    assert s.n.lease['level']=='E' and s.n.lease['grant']==g['id']
    assert s.n.lease_deadline==8700 and not s.c.execution.runs
    s.now[0]=1601;old_timer.fire()
    assert not s.closed and s.n.gateway and s.n.lease_deadline==8700


def test_chat_and_button_use_same_handoff(scope):
    s=scope;s.now[0]+=1;g=s.fresh_e()
    result=s.service.chat('task',NS(text='批准 '+g['id'],message_id='OFFLINE_CHAT'),'OFFLINE_EXTERNAL_OWNER')
    assert result['approval_result']['approval']['source']=='chat'
    assert s.n.lease['grant']==g['id'] and s.n.lease['level']=='E' and not s.c.execution.runs


def test_duplicate_e_approval_is_idempotent_and_never_restarts_budget(scope):
    s=scope;s.now[0]+=1;g=s.fresh_e();s.approve(g)
    deadline=s.n.lease_deadline;version=s.n.lease_version;approved=s.c.grants.get(g['id'])['approved']
    s.now[0]+=50;s.approve(s.c.grants.get(g['id']))
    assert s.n.lease_deadline==deadline and s.n.lease_version==version
    assert s.c.grants.get(g['id'])['approved']==approved and not s.c.execution.runs


@pytest.mark.parametrize('change',['expiry','review','code','case','wrong_session','wrong_fingerprint','wrong_actor','generation'])
def test_e_rejects_stale_ownership_or_contract_before_approval(scope,change):
    s=scope;s.now[0]+=1;g=s.fresh_e()
    if change=='expiry':s.now[0]=1601
    if change=='review':s.review[0]='d'*64
    if change=='code':s.code[0]='c'*64
    if change=='case':s.case.write_bytes(b'CHANGED')
    if change=='wrong_session':s.store.state['session_id']='another'
    if change=='generation':s.n.gateway.authorized_mutation['generation'][0]='WRONG'
    kwargs={'category':'E','target':g['id'],'fingerprint':g['fingerprint']}
    if change=='wrong_fingerprint':kwargs['fingerprint']='f'*64
    actor='WRONG' if change=='wrong_actor' else 'OFFLINE_EXTERNAL_OWNER'
    with pytest.raises((ValueError,PermissionError)):s.service.apply('task',actor,**kwargs)
    assert not s.c.grants.get(g['id'])['approved'] and not s.c.execution.runs
    assert not any(k=='ui.approval' for k,_ in s.store.events)


def test_expiry_crossing_database_commit_is_compensated_not_reported_success(scope,monkeypatch):
    s=scope;s.now[0]=1599;g=s.fresh_e();original=s.c.grants.approve
    def crossed(*a,**kw):
        result=original(*a,**kw);s.now[0]=1601;return result
    monkeypatch.setattr(s.c.grants,'approve',crossed)
    with pytest.raises(ValueError,match='LIVE_OWNED_LEASE'):s.approve(g)
    result=s.c.grants.get(g['id'])
    assert result['approved'] and result['revoked'] and s.closed and not s.c.execution.runs
    assert not any(k=='ui.approval' for k,_ in s.store.events)


def test_queued_old_expiry_does_not_close_successful_e_handoff(scope):
    s=scope;entered=threading.Event();release=threading.Event();old_version=s.n.lease_version
    original=s.n.lease_guard
    def old_guard():entered.set();assert release.wait(3);return original()
    s.n.lease_guard=old_guard
    thread=threading.Thread(target=s.n._lease_tick,args=(old_version,));thread.start()
    assert entered.wait(3)
    s.now[0]=1500;g=s.fresh_e();s.approve(g);release.set();thread.join(3)
    assert not thread.is_alive() and not s.closed and s.n.lease['level']=='E'


@pytest.mark.parametrize('change',['revoked','task_stop','review','code','case','deadline'])
def test_held_e_releases_on_revocation_stop_identity_or_absolute_deadline(scope,change):
    s=scope;s.now[0]+=1;g=s.fresh_e();s.approve(g);timer=s.n.timer
    if change=='revoked':s.c.grants.revoke(g['id'],'task')
    if change=='task_stop':s.store.state['stopped']=True
    if change=='review':s.review[0]='d'*64
    if change=='code':s.code[0]='c'*64
    if change=='case':s.case.write_bytes(b'CHANGED')
    if change=='deadline':s.now[0]=s.n.lease_deadline+1
    timer.fire()
    assert s.closed and s.n.gateway is None and s.n.status['connection']=='DISCONNECTED'
    assert 'solver_stopped' not in s.n.status and not s.c.execution.runs


def test_r_cannot_shorten_or_replace_held_e(scope):
    s=scope;s.now[0]+=1;g=s.fresh_e();s.approve(g);deadline=s.n.lease_deadline
    s.now[0]+=1;r=s.fresh_r()
    with pytest.raises(ValueError,match='E_LEASE_CANNOT_BE_DOWNGRADED'):renew(s,r)
    assert s.n.lease_deadline==deadline


def test_start_without_atomic_e_handoff_cannot_create_run(scope):
    s=scope;s.now[0]+=1;g=s.fresh_e()
    s.c.grants.approve(g['id'],g['fingerprint'],task='task',session='session',actor='OFFLINE_EXTERNAL_OWNER')
    with pytest.raises(ValueError,match='EXACT_APPROVED_E_LEASE_REQUIRED'):
        s.c.execution.start('task','session',g['id'])
    assert not s.c.execution.runs


def test_duplicate_e_after_budget_reservation_does_not_probe_or_extend(scope):
    s=scope;s.now[0]+=1;g=s.fresh_e();s.approve(g)
    s.c.grants.execute(g['id'],'task','session','trial','OFFLINE_ONLY',{},lambda:{'offline':True},iterations=1000)
    assert s.c.grants.get(g['id'])['status']=='EXHAUSTED'
    before=(s.n.lease_version,s.n.lease_deadline,list(s.io))
    s.approve(s.c.grants.get(g['id']))
    assert (s.n.lease_version,s.n.lease_deadline,s.io)==before and not s.c.execution.runs


def test_expiry_can_interrupt_a_slow_native_identity_probe(scope,monkeypatch):
    s=scope;entered=threading.Event();release=threading.Event();errors=[]
    async def slow_call(*a,**kw):
        entered.set();assert release.wait(3)
        return {'mcp_server_epoch_id':'OFFLINE_EPOCH','connection_generation':1,'case_load_generation':1,'context_generation':2}
    monkeypatch.setattr(native,'call',slow_call)
    def attempt():
        try:s.approve(s.fresh_e())
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=attempt);thread.start();assert entered.wait(3)
    s.now[0]=1601;s.n.timer.fire();release.set();thread.join(3)
    assert not thread.is_alive() and errors and s.closed and not s.c.execution.runs
    assert not any(k=='ui.approval' for k,_ in s.store.events)


def test_expiry_can_interrupt_initial_connect_not_wait_for_fluent_startup(scope,tmp_path,monkeypatch):
    s=scope;entered=threading.Event();release=threading.Event();errors=[]
    work=tmp_path/'launch';evidence=tmp_path/'receipts';work.mkdir();evidence.mkdir()
    n=OwnedNative(tmp_path,work,evidence,Path('OFFLINE_NEVER_EXECUTED.exe'))
    stopped=[False]
    proc=NS(pid=os.getpid(),poll=lambda:1 if stopped[0] else None)
    monkeypatch.setattr(native.subprocess,'Popen',lambda *a,**kw:proc)
    class Gateway(NativeGateway):
        async def initialize(self):
            entered.set();assert release.wait(3);self.generation=('OFFLINE_EPOCH',1,1)
            return {'OFFLINE_ONLY':True}
    monkeypatch.setattr(native,'ResearchGateway',Gateway)
    def close():
        stopped[0]=True;n.gateway=None
        for stream in getattr(n,'streams',[]):stream.close()
        n.status.update(connection='DISCONNECTED',resource_released=True)
    n._close_owned=close
    # Existing loopback socket check is mocked; no real MCP/Fluent connection.
    monkeypatch.setattr(native.socket.socket,'connect_ex',lambda *a:0)
    guard=lambda:verified_lease_authority(s.c,'task','session',s.initial['id'],'connect')
    def attempt():
        try:n.connect(s.case,task='task',session='session',seconds=600,lease_authority=guard(),lease_guard=guard)
        except Exception as exc:errors.append(exc)
    thread=threading.Thread(target=attempt);thread.start();assert entered.wait(3)
    s.now[0]=1601;n.timer.fire()
    assert stopped[0] and thread.is_alive()  # cleanup did not wait for initialization IO
    release.set();thread.join(3)
    assert not thread.is_alive() and errors and n.gateway is None


# Regression for the REAL HTTP 500 observed in 18834: the approval callback
# executes in an ASGI event loop, unlike a direct synchronous service test.
def _asgi_approval_app(s):
    from fastapi import FastAPI
    from dsh_simulation_agent.capability_unlock.app import Controller
    app=FastAPI()
    for key,value in vars(s.c.app.state).items():setattr(app.state,key,value)
    app.state.tools=NS()
    app.state.security.owner=lambda request:request.headers.get('x-offline-test-owner','OFFLINE_EXTERNAL_OWNER')
    async def continued(task,result):
        s.store.events.append(('OFFLINE_NOTIFICATION',result['approval']))
    app.state.continue_approval=continued
    Controller.mount(s.c,app)  # The actual production async approval endpoint.
    return app


def test_actual_asgi_e_button_and_duplicate_do_not_nest_asyncio(scope,monkeypatch):
    import asyncio,httpx
    s=scope;s.now[0]+=1;g=s.fresh_e();main_thread=threading.get_ident();io_threads=[]
    original=native.call
    async def observed(*a,**kw):
        io_threads.append(threading.get_ident())
        return await original(*a,**kw)
    monkeypatch.setattr(native,'call',observed)
    app=_asgi_approval_app(s)
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,raise_app_exceptions=False),base_url='http://127.0.0.1') as client:
            url=f"/api/ui/tasks/task/capability/grants/{g['id']}/approve"
            first=await client.post(url,json={'fingerprint':g['fingerprint']})
            assert first.status_code==200,first.text
            deadline=s.n.lease_deadline;version=s.n.lease_version
            again=await client.post(url,json={'fingerprint':g['fingerprint']})
            assert again.status_code==200,again.text
            assert s.n.lease_deadline==deadline and s.n.lease_version==version
    asyncio.run(request())
    assert io_threads and all(value!=main_thread for value in io_threads)
    assert s.n.lease['level']=='E' and s.n.lease['grant']==g['id']
    assert not s.c.execution.runs and not s.closed


def test_chat_in_running_loop_offloads_before_acquiring_reentrant_lock(scope,monkeypatch):
    import asyncio
    s=scope;s.now[0]+=1;g=s.fresh_e();main_thread=threading.get_ident();threads=[]
    original=native.call
    async def observed(*a,**kw):
        threads.append(threading.get_ident())
        return await original(*a,**kw)
    monkeypatch.setattr(native,'call',observed)
    async def chat():
        return s.service.chat('task',NS(text='批准 '+g['id'],message_id='ASGI_CONTEXT_CHAT'),'OFFLINE_EXTERNAL_OWNER')
    result=asyncio.run(chat())
    assert result['approval_result']['approval']['source']=='chat'
    assert threads and all(value!=main_thread for value in threads)
    assert s.n.lease['grant']==g['id'] and not s.c.execution.runs


@pytest.mark.parametrize('failure',['expired','wrong_owner','io_failure','expiry_during_commit'])
def test_actual_asgi_rejects_without_runnable_receipt(scope,monkeypatch,failure):
    import asyncio,httpx
    s=scope;s.now[0]+=1;g=s.fresh_e();app=_asgi_approval_app(s)
    headers={}
    if failure=='expired':s.now[0]=1601
    if failure=='wrong_owner':headers['x-offline-test-owner']='NOT_OWNER'
    if failure=='io_failure':
        async def failed(*a,**kw):raise OSError('OFFLINE_MCP_TRANSPORT_FAILURE')
        monkeypatch.setattr(native,'call',failed)
    if failure=='expiry_during_commit':
        approve=s.c.grants.approve
        def cross(*a,**kw):
            value=approve(*a,**kw);s.now[0]=1601;return value
        monkeypatch.setattr(s.c.grants,'approve',cross)
    async def request():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app,raise_app_exceptions=False),base_url='http://127.0.0.1') as client:
            response=await client.post(f"/api/ui/tasks/task/capability/grants/{g['id']}/approve",json={'fingerprint':g['fingerprint']},headers=headers)
            assert response.status_code!=200
    asyncio.run(request())
    actual=s.c.grants.get(g['id'])
    if failure=='expiry_during_commit':
        assert actual['approved'] and actual['revoked'] and s.closed
    else:assert not actual['approved']
    assert not s.c.execution.runs
    assert not any(kind=='ui.approval' for kind,_ in s.store.events)
