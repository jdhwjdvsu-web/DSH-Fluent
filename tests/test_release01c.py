"""Explicit offline fault injection; never a real model or Fluent acceptance."""
import json
import time
from types import SimpleNamespace
from uuid import uuid4

import pytest
from test_preview_security import env, authorize, task
from dsh_simulation_agent.bridge import NativeTurnError


def test_bad_evidence_recovery_is_scoped_and_not_a_draft(env):
    app, client = env
    headers, _ = authorize(app, client)
    first, _ = task(app, client, headers)
    other, _ = task(app, client, headers)
    app.state.store.event(first['id'], 'tool.result', {'ok': True, 'tool': 'workbench_context'})
    own = app.state.store.events(first['id'])[-1]['id']
    app.state.store.event(other['id'], 'tool.result', {'ok': True, 'tool': 'workbench_context'})
    foreign = app.state.store.events(other['id'])[-1]['id']
    content = {'summary': 'Offline test only', 'evidence': [], 'uncertainties': ['No scan'], 'blockers': ['No execution'],
               'mode': 'NONE', 'physical_facts': [], 'mechanism': 'Unknown', 'scope': 'Offline', 'constraints': []}
    result = app.state.tools.call('workbench_publish', {'stage': 'prior', 'content': content, 'evidence_event_ids': [foreign]},
        task_id=first['id'], session_id=first['session_id'], call_id='offline-invalid-reference')
    assert result['ok'] is False
    recovery = result['error']['recovery']
    assert recovery['evidence_query_tool'] == 'workbench_context'
    ids = [x['event_id'] for x in recovery['eligible_recent_events']]
    assert own in ids and foreign not in ids
    assert app.state.reviews.current(first['id'])['stages']['prior']['draft'] is None
    result = app.state.tools.call('workbench_publish', {'stage': 'prior', 'content': content, 'evidence_event_ids': [own]},
        task_id=first['id'], session_id=first['session_id'], call_id='offline-valid-reference')
    assert result['ok'] is True
    assert result['data']['status'] == 'AWAITING_HUMAN_REVIEW'


def test_schema_error_exposes_field_not_raw_input(env):
    app, client = env
    headers, _ = authorize(app, client)
    t, _ = task(app, client, headers)
    result = app.state.tools.call('workbench_publish', {'stage': 'prior', 'content': {}, 'evidence_event_ids': ['1']},
        task_id=t['id'], session_id=t['session_id'], call_id='offline-schema')
    assert result['ok'] is False
    assert result['error']['code'] == 'INVALID_TOOL_INPUT'
    assert result['error']['input_path'] == ['content']
    assert 'summary' in result['error']['required_fields']


@pytest.mark.parametrize('code,category', [('TRANSPORT','PROVIDER_TRANSPORT'), ('TIMEOUT','PROVIDER_TIMEOUT'),
    ('AUTH','PROVIDER_REJECTION'), ('RATE_LIMIT','PROVIDER_REJECTION'), ('SERVER','PROVIDER_REJECTION'),
    ('CONTEXT_WINDOW_EXCEEDED','CONTEXT_LIMIT')])
def test_native_failure_preserves_code_and_never_idle(env, monkeypatch, tmp_path, code, category):
    app, client = env
    headers, _ = authorize(app, client)
    t, _ = task(app, client, headers)
    monkeypatch.setenv('DSH_FLUENT_API_KEY', 'OFFLINE_DUMMY_NOT_A_CREDENTIAL')
    # This test injects an in-process Fault, not a built native SDK or a model.
    # Scope the presence receipt to this test; never forge a real build receipt.
    receipt = tmp_path / 'OFFLINE_FAULT_INJECTION_ONLY.json'
    receipt.write_text(json.dumps({'fixture': 'OFFLINE_FAULT_INJECTION_ONLY'}), encoding='utf-8')
    monkeypatch.setattr(app.state.tools, 'preview_runtime_manifest', receipt)
    class Fault:
        proc = SimpleNamespace(returncode=None)
        async def run(self, *args): raise NativeTurnError(code)
        async def close(self): pass
    app.state.bridges[t['id']] = Fault()
    mid = 'p1-message-' + uuid4().hex
    response = client.post('/api/agent-v1/tasks/'+t['id']+'/messages',headers=headers,
        json={'message_id':mid,'text':'Explicit offline failure injection'})
    assert response.status_code == 202
    for _ in range(100):
        record = client.get('/api/agent-v1/tasks/'+t['id']+'/messages/'+mid).json()
        if record['status']=='failed':break
        time.sleep(.01)
    assert record['status']=='failed'
    result=json.loads(record['result'])
    assert result['error']==code and result['category']==category
    assert result['origin']=='NATIVE_TURN_END' and result['automatic_retry'] is False
    assert result['root_cause']=='NOT_AVAILABLE_FROM_UPSTREAM'


def test_unbuilt_runtime_rejects_before_injected_bridge(env, monkeypatch, tmp_path):
    app, client = env
    headers, _ = authorize(app, client)
    t, _ = task(app, client, headers)
    monkeypatch.setenv('DSH_FLUENT_API_KEY', 'OFFLINE_DUMMY_NOT_A_CREDENTIAL')
    monkeypatch.setattr(app.state.tools, 'preview_runtime_manifest', tmp_path / 'absent.json')
    calls = []
    class NeverCalled:
        proc = SimpleNamespace(returncode=None)
        async def run(self, *args):
            calls.append(args)
            raise AssertionError('Missing runtime must reject before bridge execution')
        async def close(self): pass
    app.state.bridges[t['id']] = NeverCalled()
    response = client.post('/api/agent-v1/tasks/'+t['id']+'/messages', headers=headers,
        json={'message_id': 'p1-message-' + uuid4().hex, 'text': 'Explicit missing-runtime test'})
    assert response.status_code == 409
    assert response.json()['detail'] == 'DSH_RUNTIME_NOT_INSTALLED'
    assert calls == []

@pytest.fixture(autouse=True)
def explicit_offline_route(monkeypatch):
    from dsh_simulation_agent import api
    original = api.load_connection
    def load(path):
        value = original(path)
        value.update(provider='offline-qualification-fixture', model='offline-fixture', base_url='http://127.0.0.1:1/v1')
        return value
    monkeypatch.setattr(api, 'load_connection', load)
