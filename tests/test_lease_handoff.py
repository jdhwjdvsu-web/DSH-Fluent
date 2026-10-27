"""Offline connection lifetime and independent save/reload regressions."""
import asyncio,ast,json
from pathlib import Path
from types import SimpleNamespace as NS
import pytest
from dsh_simulation_agent.capability_unlock import native as module
from dsh_simulation_agent.capability_unlock.native import OwnedNative

class Socket:
    def __enter__(self):return self
    def __exit__(self,*a):pass
    def bind(self,*a):pass
    def getsockname(self):return ('127.0.0.1',19999)
    def connect_ex(self,*a):return 0
class Timer:
    def __init__(self,seconds,action):self.seconds=seconds;self.action=action
    def start(self):pass
    def cancel(self):pass

def test_real_connection_method_needs_no_grant_and_preserves_budget(tmp_path,monkeypatch):
    work=tmp_path/'work';out=tmp_path/'evidence';work.mkdir();out.mkdir()
    case=work/'copy.cas.h5';case.write_bytes(b'OFFLINE_CASE')
    item=OwnedNative(tmp_path,work,out,'NEVER_RUN')
    launched=[]
    monkeypatch.setattr(module,'discovery',lambda:{'processes':[]})
    monkeypatch.setattr(module,'socket',NS(socket=lambda *a,**kw:Socket()))
    monkeypatch.setattr(module.threading,'Timer',Timer)
    monkeypatch.setattr(module.subprocess,'Popen',lambda *a,**kw:launched.append(a) or NS(pid=1,poll=lambda:None))
    monkeypatch.setattr(module.psutil,'Process',lambda *_:NS(create_time=lambda:123))
    async def initialize(self):self.generation=('offline',1,1);return {'connected':True}
    monkeypatch.setattr(module.ResearchGateway,'initialize',initialize)
    state=item.connect(case,task='t',session='s',seconds=120)
    assert state['connection']=='CONNECTED' and 'lease' not in state
    assert item.timer.seconds==120 and len(launched)==1
    assert item.connect(case,task='t',session='s',seconds=120)['connection']=='CONNECTED'
    assert len(launched)==1 and case.read_bytes()==b'OFFLINE_CASE'
    with pytest.raises(ValueError):item.connect(case,task='t',session='s',seconds=0)

def test_real_save_reload_uses_new_file_and_compares_independently(tmp_path,monkeypatch):
    original=tmp_path/'copy.cas.h5';original.write_bytes(b'BASELINE')
    evidence=tmp_path/'evidence';evidence.mkdir()
    item=OwnedNative(tmp_path,tmp_path,evidence,'NEVER_RUN');item.task='t';item.session='s'
    gateway=NS(endpoint='OFFLINE',evidence=evidence,ownership={},case=original)
    item.gateway=gateway
    observations=[]
    def host(code,**kw):
        if 'write_case' in code:
            node=next(n for n in ast.walk(ast.parse(code)) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr=='write_case')
            Path(ast.literal_eval(node.keywords[0].value)).write_bytes(b'NEW_CASE')
        else:observations.append(item.gateway);return {'value':{'setup':{'temperature':300},'reports':{}}}
        return {'value':{'saved':True}}
    monkeypatch.setattr(item,'host',host)
    async def call(*a,**kw):return {'status':'ok'}
    async def initialize(self):return {'connected':True}
    monkeypatch.setattr(module,'call',call)
    monkeypatch.setattr(module.ResearchGateway,'initialize',initialize)
    result=item.save_reload(tmp_path/'new.cas.h5')
    assert result['readback_equal'] and len(observations)==2 and observations[0] is not observations[1]
    assert original.read_bytes()==b'BASELINE'
    with pytest.raises(ValueError,match='FRESH_OUTPUT'):item.save_reload(original)


def test_validated_execution_budget_replaces_read_budget_without_authorization(tmp_path,monkeypatch):
    item=OwnedNative(tmp_path,tmp_path,tmp_path,'NEVER_RUN')
    monkeypatch.setattr(module.threading,'Timer',Timer)
    item.reserve_runtime(30);old=item.timer
    item.reserve_runtime(120);current=item.timer
    assert current.seconds==120 and not hasattr(item,'lease')
    closed=[];monkeypatch.setattr(item,'close',lambda:closed.append(True))
    old.action()
    assert closed==[]
    with pytest.raises(ValueError):item.reserve_runtime(True)
    with pytest.raises(ValueError):item.reserve_runtime(14401)
