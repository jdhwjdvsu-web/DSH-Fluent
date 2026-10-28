import asyncio
from types import SimpleNamespace as NS

import pytest
from dsh_fluent_worker import termination


@pytest.mark.parametrize('condition',['closed','fluent_present','active','unknown_process','remote'])
def test_termination_requires_observed_local_process_absence(monkeypatch,condition):
    job=NS(experiment_spec={'connection':{'endpoint':'http://127.0.0.1:4567/mcp','allow_remote_endpoint':False,
           'connect_kwargs':{'case_file_name':'OFFLINE.cas.h5','product_version':'26.1.0'}}})
    if condition=='remote':job.experiment_spec['connection']['endpoint']='http://remote.invalid:4567/mcp'
    processes=[]
    if condition=='fluent_present':processes=[NS(pid=77,info={'pid':77,'name':'fluent.exe'})]
    if condition=='unknown_process':processes=[NS(pid=77,info={'pid':77,'name':None})]
    monkeypatch.setattr(termination.psutil,'process_iter',lambda *a:processes)
    monkeypatch.setattr(termination.psutil,'net_connections',lambda **k:[])
    proof=asyncio.run(termination.observe_termination(job,executor_active=condition=='active'))
    assert proof['confirmed'] is (condition=='closed')


def test_cancelled_native_dispatch_keeps_solver_state_uncertain():
    from dsh_fluent.runner import FluentExperimentRunner
    runner=object.__new__(FluentExperimentRunner);runner._state_uncertain=False
    runner.spec=NS(connection=NS(solve_timeout_seconds=600))
    async def call(client,name,args,**kwargs):
        if name=='validate_code':return {'status':'ok'}
        raise asyncio.CancelledError()
    runner._call=call
    with pytest.raises(asyncio.CancelledError):asyncio.run(runner._validated_run_code(None,'OFFLINE'))
    assert runner._state_uncertain


@pytest.mark.parametrize('connected',[False,True,None])
def test_live_mcp_must_explicitly_confirm_disconnection(monkeypatch,connected):
    import fastmcp
    job=NS(experiment_spec={'connection':{'endpoint':'http://127.0.0.1:4567/mcp','allow_remote_endpoint':False,
           'connect_kwargs':{'case_file_name':'OFFLINE.cas.h5','product_version':'26.1.0'}}})
    monkeypatch.setattr(termination.psutil,'process_iter',lambda *a:[])
    monkeypatch.setattr(termination.psutil,'net_connections',lambda **k:[NS(status='LISTEN',laddr=NS(port=4567))])
    class Client:
        def __init__(self,*a,**k):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def call_tool(self,name,args):
            assert name=='session_status' and args=={}
            return NS(data={'connected':connected})
    monkeypatch.setattr(fastmcp,'Client',Client)
    proof=asyncio.run(termination.observe_termination(job))
    assert proof['confirmed'] is (connected is False)
