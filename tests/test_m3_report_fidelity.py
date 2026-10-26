"""Offline full-module tests of trusted diagnostics; never contact Fluent."""
import contextlib
import hashlib
import io
import json
import threading
from types import SimpleNamespace

import pytest

from dsh_simulation_agent.capability_unlock import native
from dsh_simulation_agent.capability_unlock.authorization import BeforeMutationError
from dsh_simulation_agent.capability_unlock.tools import EXTRA
from jsonschema import Draft202012Validator, ValidationError


@pytest.fixture
def owned(tmp_path):
    folder=tmp_path/'receipts';folder.mkdir()
    item=native.OwnedNative(tmp_path,tmp_path,folder,'NEVER_EXECUTED')
    item.task='task-offline';item.session='session-offline'
    item.gateway=SimpleNamespace(lock=threading.RLock(),requests=0,evidence=folder,
        case_sha='a'*64,endpoint='OFFLINE_NO_NETWORK',check_identity=lambda _:None,
        authorized_mutation=None)
    return item


def identity(generation=1):
    return dict(mcp_server_epoch_id='fixture-epoch',connection_generation=generation,
                case_load_generation=1,context_generation=1)


def receipt(diagnostic):
    path=native.Path(diagnostic['raw_path'])
    assert hashlib.sha256(path.read_bytes()).hexdigest()==diagnostic['raw_sha256']
    return json.loads(path.read_text(encoding='utf-8'))


def test_success_retains_existing_value_and_identity_receipt(owned,monkeypatch):
    async def call(endpoint,operation,arguments,**kwargs):
        assert endpoint=='OFFLINE_NO_NETWORK'
        return identity() if operation=='session_status' else {'status':'ok','stdout':'UNLOCK_RESULT={"fixture": true}'}
    monkeypatch.setattr(native,'call',call)
    result=owned.host('STATIC_OFFLINE_EXPRESSION')
    assert result['value']=={'fixture':True}
    raw=receipt({'raw_path':result['evidence'],'raw_sha256':result['sha256']})
    assert raw['case_sha256']=='a'*64 and raw['mutates_model'] is False
    assert owned.gateway.authorized_mutation['generation']==['fixture-epoch',1,1,1]


@pytest.mark.parametrize('fail_at',['identity_before','native_call','identity_after'])
def test_transport_failure_preserves_phase_chain_and_hash(owned,monkeypatch,fail_at):
    status_calls=0
    async def call(endpoint,operation,arguments,**kwargs):
        nonlocal status_calls
        if operation=='session_status':
            status_calls+=1
            phase='identity_before' if status_calls==1 else 'identity_after'
        else:phase='native_call'
        if phase==fail_at:
            try:raise ConnectionError('OFFLINE_CAUSE')
            except ConnectionError as exc:raise TimeoutError('OFFLINE_TIMEOUT') from exc
        return identity() if operation=='session_status' else {'status':'ok','stdout':'UNLOCK_RESULT={}'}
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(native.NativeOperationError) as caught:owned.host('STATIC')
    diagnostic=caught.value.native_diagnostic
    assert diagnostic['phase']==fail_at
    assert [x['type'] for x in diagnostic['exception_chain']]==['TimeoutError','ConnectionError']
    assert diagnostic['raw_sha256'] in str(caught.value)
    assert receipt(diagnostic)['status']=='ERROR'
    assert owned.gateway.authorized_mutation is None


def test_original_upstream_error_is_not_replaced_by_inactive_false(owned,monkeypatch):
    upstream={'status':'error','error_code':'FixtureInactiveObject','message':'OFFLINE native inactive',
              'exception_type':'FixtureInactiveError','cause':{'code':'OFFLINE_CAUSE_CODE'}}
    async def call(endpoint,operation,arguments,**kwargs):
        return identity() if operation=='session_status' else upstream
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(native.NativeOperationError) as caught:owned.host('STATIC')
    diagnostic=caught.value.native_diagnostic
    assert diagnostic['phase']=='native_result' and diagnostic['upstream_error']==upstream
    assert receipt(diagnostic)['result']==upstream


def test_changed_generation_never_acquires_new_authorized_continuity(owned,monkeypatch):
    count=0
    async def call(endpoint,operation,arguments,**kwargs):
        nonlocal count
        if operation=='session_status':
            count+=1;return identity(count)
        return {'status':'ok','stdout':'UNLOCK_RESULT={}'}
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(native.NativeOperationError,match='CONTINUITY_LOST') as caught:owned.host('STATIC',mutates=True)
    diagnostic=caught.value.native_diagnostic
    assert diagnostic['phase']=='continuity_after' and diagnostic['mutates_model'] is True
    assert owned.gateway.authorized_mutation is None
    assert receipt(diagnostic)['after']['connection_generation']==2


def test_objective_preflight_keeps_before_mutation_class_and_evidence(owned,monkeypatch):
    upstream={'status':'error','message':"'<session>.settings.solution.report_definitions' is currently inactive."}
    async def call(endpoint,operation,arguments,**kwargs):
        return identity() if operation=='session_status' else upstream
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(BeforeMutationError) as caught:
        owned.objective('offline_avg','offline-wall',create=True)
    diagnostic=caught.value.native_diagnostic
    assert diagnostic['operation_phase']=='objective_preflight'
    assert diagnostic['mutates_model'] is False
    assert receipt(diagnostic)['result']==upstream
    assert owned.gateway.requests==1  # No write or retry.


def test_missing_expected_readback_is_not_success(owned,monkeypatch):
    async def call(endpoint,operation,arguments,**kwargs):
        return identity() if operation=='session_status' else {'status':'ok','stdout':'NO_RESULT'}
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(native.NativeOperationError,match='READBACK_MISSING') as caught:owned.host('STATIC')
    assert caught.value.native_diagnostic['phase']=='readback_decode'
    receipt(caught.value.native_diagnostic)


@pytest.mark.parametrize('bad_result',[None,['invalid-response-shape'],
    {'status':'ok','stdout':'UNLOCK_RESULT=not-json'}])
def test_malformed_native_result_has_a_receipt(owned,monkeypatch,bad_result):
    async def call(endpoint,operation,arguments,**kwargs):
        return identity() if operation=='session_status' else bad_result
    monkeypatch.setattr(native,'call',call)
    with pytest.raises(native.NativeOperationError) as caught:owned.host('STATIC')
    assert caught.value.native_diagnostic['phase'] in {'native_result','readback_decode'}
    receipt(caught.value.native_diagnostic)


def test_budget_and_foreign_session_fail_before_any_transport(owned,monkeypatch):
    async def denied(*a,**k):raise AssertionError('Transport must not run')
    monkeypatch.setattr(native,'call',denied)
    owned.gateway.requests=100
    with pytest.raises(ValueError,match='BUDGET'):owned.host('STATIC')
    with pytest.raises(ValueError,match='OWNED_NATIVE_SESSION'):owned.require('foreign','session-offline')
    assert not list(owned.gateway.evidence.iterdir())


def test_report_diagnostic_has_no_caller_selected_path_or_compute(owned,monkeypatch):
    calls=[]
    class Node:
        """OFFLINE FIXTURE METADATA."""
        def __init__(self,path=''):self.path=path
        def __getattr__(self,name):
            path=self.path+'.'+name if self.path else name
            if path=='solution.report_definitions.surface':
                raise AttributeError('OFFLINE inactive parent')
            return Node(path)
        def is_active(self):return self.path in {'solution','results.report.surface_integrals'}
        def __call__(self,*a,**k):raise AssertionError('No command may execute')
    async def call(endpoint,operation,arguments,**kwargs):
        calls.append(operation)
        if operation=='session_status':return identity()
        stdout=io.StringIO()
        with contextlib.redirect_stdout(stdout):
            exec(arguments['code'],{'solver':SimpleNamespace(settings=Node())})
        return {'status':'ok','stdout':stdout.getvalue()}
    monkeypatch.setattr(native,'call',call)
    result=owned.report_diagnose()
    assert calls==['session_status','run_code','session_status']
    assert result['value']['computed'] is False
    assert {x['path'] for x in result['value']['observations']}==native.ResearchGateway.REPORT_DIAGNOSTIC_PATHS
    assert result['native_error']=='NATIVE_REPORT_DIAGNOSTIC_ERROR'
    assert result['native_diagnostic']['errors'][0]['native_path']=='solution.report_definitions.surface'
    assert result['capability_conclusion']=='UNKNOWN'
    receipt(result['native_diagnostic'])


@pytest.mark.parametrize('arguments',[{'grant':'g','paths':['results']},
    {'grant':'g','code':'anything'},{'grant':'g','create':True},{'grant':'g','compute':True}])
def test_diagnostic_schema_rejects_path_code_and_mutation(arguments):
    schema=next(s for n,_,s in EXTRA if n=='fluent_report_diagnose')
    with pytest.raises(ValidationError):Draft202012Validator(schema).validate(arguments)
