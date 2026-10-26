"""Offline durable-operation and budget contracts; no solver or model."""
import pytest
from concurrent.futures import ThreadPoolExecutor
from dsh_simulation_agent.capability_unlock.operations import Operations
from dsh_simulation_agent.capability_unlock.resources import BeforeMutationError,safe_path

def test_no_approval_table_and_atomic_idempotent_reservation(tmp_path):
    ledger=Operations(tmp_path);calls=[]
    def run():return ledger.execute('t','same','position_apply',{'x':1},lambda:calls.append(1) or {'value':1})
    with ThreadPoolExecutor(2) as pool:assert list(pool.map(lambda _:run(),range(2)))==[{'value':1}]*2
    assert calls==[1]
    with ledger.db() as db:
        assert {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}=={'operations'}
        assert not {'actor','approved','grant_id','fingerprint'} & {r[1] for r in db.execute('PRAGMA table_info(operations)')}
    assert Operations(tmp_path).execute('t','same','position_apply',{'x':1},lambda:pytest.fail('replayed'))=={'value':1}

def test_uncertain_mutation_cannot_replay_under_new_key(tmp_path):
    ledger=Operations(tmp_path)
    def fail():raise RuntimeError('native timeout')
    with pytest.raises(RuntimeError):ledger.execute('t','first','position_apply',{},fail)
    for key in ('first','second'):
        with pytest.raises(ValueError,match='UNCERTAIN'):
            ledger.execute('t',key,'position_apply',{},lambda:pytest.fail('unsafe replay'))

def test_safe_preflight_and_failed_read_allow_recovery(tmp_path):
    ledger=Operations(tmp_path)
    def fail():raise BeforeMutationError('out of domain')
    with pytest.raises(BeforeMutationError):ledger.execute('t','first','position_apply',{},fail)
    assert ledger.execute('t','fixed','position_apply',{'x':1},lambda:{'ok':True})['ok']

def test_finite_budget_is_reserved_before_dispatch(tmp_path):
    ledger=Operations(tmp_path)
    assert ledger.execute('t','one','trial',{},lambda:{'ok':True},iterations=20,iteration_limit=30)['ok']
    with pytest.raises(ValueError,match='BUDGET'):
        ledger.execute('t','two','trial',{},lambda:pytest.fail('over budget'),iterations=20,iteration_limit=30)

def test_conflicting_request_and_path_escape_rejected(tmp_path):
    ledger=Operations(tmp_path);ledger.execute('t','one','inspect',{},lambda:{})
    with pytest.raises(ValueError,match='IDEMPOTENCY'):ledger.execute('t','one','inspect',{'different':1},lambda:{})
    with pytest.raises(ValueError,match='OUTSIDE'):safe_path(tmp_path,tmp_path.parent/'outside')
