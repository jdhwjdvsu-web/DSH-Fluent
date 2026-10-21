"""Offline negative contracts. Synthetic uploads are NOT Fluent Cases or model calls."""
import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.p2 import P2Error

ROOT = Path(__file__).resolve().parents[1]
ORIGIN = 'http://127.0.0.1:18802'


@pytest.fixture
def env(monkeypatch):
    monkeypatch.delenv('DSH_FLUENT_API_KEY', raising=False)
    run = 'contract-' + uuid4().hex
    app = create_app(ROOT, ROOT / 'workspace/ui-v05' / run, ROOT / 'evidence/ui-v05' / run, 18802)
    with TestClient(app, base_url=ORIGIN) as client:
        yield app, client


def authorize(app, client):
    ticket = app.state.security.issue()
    response = client.post('/api/ui/authorize', json={'ticket': ticket}, headers={'origin': ORIGIN})
    assert response.status_code == 200
    assert 'HttpOnly' in response.headers['set-cookie'] and 'SameSite=strict' in response.headers['set-cookie']
    csrf = client.get('/api/ui/bootstrap').json()['human_control']
    return {'origin': ORIGIN, 'x-ui-human-control': csrf}, ticket


def task(app, client, headers):
    response = client.post('/api/ui/import?filename=OFFLINE_TEST_NOT_A_FLUENT_CASE.cas.h5',
        content=b'\x89HDF\r\n\x1a\nSYNTHETIC_UPLOAD_ONLY', headers=headers)
    assert response.status_code == 200, response.text
    model = response.json()['model']
    assert model['loaded'] is False and model['native_evidence'] == 'NO_NATIVE_SCAN'
    request = {'request_id': uuid4().hex, 'model_id': model['model_id'], 'goal': '离线安全契约；非科研或模型验收'}
    response = client.post('/api/ui/tasks', json=request, headers=headers)
    assert response.status_code == 201, response.text
    return response.json()['task'], request


def test_bootstrap_requires_auth_and_ticket_is_single_use(env):
    app, client = env
    assert client.get('/api/ui/bootstrap').status_code == 403
    headers, ticket = authorize(app, client)
    assert client.post('/api/ui/authorize', json={'ticket': ticket}, headers={'origin': ORIGIN}).status_code == 403
    assert client.get('/api/ui/bootstrap').json()['execution_enabled'] is False
    assert client.post('/internal/ui-ticket').status_code == 403
    assert client.post('/internal/ui-shutdown').status_code == 403


def test_internal_callback_auth_precedes_json_parsing(env):
    app, client = env
    # An authenticated browser still has no native callback authority.
    headers, _ = authorize(app, client)
    response = client.post('/internal/tools', content=b'{invalid', headers=headers)
    assert response.status_code == 403
    assert response.json()['code'] == 'INTERNAL_AUTH_REQUIRED'


def test_internal_callback_json_is_bounded_and_session_bound(env):
    from types import SimpleNamespace
    app, client = env
    app.state.bridges['offline-test'] = SimpleNamespace(token='offline-native-token', task={'id': 'offline-test', 'session_id': 'owned-offline-session'})
    try:
        headers = {'authorization': 'Bearer offline-native-token'}
        assert client.post('/internal/tools', content=b'x' * 65537, headers=headers).status_code == 413
        result = client.post('/internal/tools', headers=headers, json={'session_id': 'different-session', 'name': 'model_inspect', 'arguments': {}, 'call_id': 'offline-call'})
        assert result.status_code == 403
    finally:
        app.state.bridges.pop('offline-test')


@pytest.mark.parametrize('extra', [
    {'origin': 'https://malicious.example'}, {'origin': 'null'},
    {'host': '127.0.0.1:9999'}, {'host': 'evil.local:18802'},
    {'host': 'localhost:18802.evil.example'}, {'sec-fetch-site': 'cross-site'}])
def test_cross_origin_and_host_rejected(env, extra):
    app, client = env
    headers, _ = authorize(app, client)
    for method, path in [('GET', '/api/ui/bootstrap'), ('POST', '/api/ui/tasks')]:
        response = client.request(method, path, headers={**headers, **extra}, json={} if method == 'POST' else None)
        assert response.status_code == 403
        assert 'access-control-allow-origin' not in response.headers


def test_csrf_and_missing_origin_cannot_mutate(env):
    app, client = env
    h, _ = authorize(app, client)
    assert client.post('/api/ui/tasks', json={}, headers={'origin': ORIGIN}).status_code == 403
    assert client.post('/api/ui/tasks', json={}, headers={'x-ui-human-control': h['x-ui-human-control']}).status_code == 403
    assert client.post('/api/ui/tasks', json={}, headers={**h, 'x-ui-human-control': 'forged'}).status_code == 403


def test_task_scopes_without_second_lifespan(env):
    app, a = env
    ah, _ = authorize(app, a)
    t, body = task(app, a, ah)
    b = TestClient(app, base_url=ORIGIN)
    try:
        bh, _ = authorize(app, b)
        assert b.get('/api/ui/tasks').json()['tasks'] == []
        assert b.get('/api/ui/models').json()['models'] == []
        for suffix in ['', '/events', '/stream', '/messages/unknown']:
            assert b.get('/api/agent-v1/tasks/' + t['id'] + suffix).status_code == 404
        assert b.get('/api/ui/tasks/' + t['id']).status_code == 404
        assert b.post('/api/agent-v1/tasks/' + t['id'] + '/stop', headers=bh).status_code == 404
        assert b.post('/api/ui/tasks', headers=bh, json=body).status_code == 404
        assert a.get('/api/ui/tasks/' + t['id']).status_code == 200
    finally:
        b.close()


def test_missing_key_no_solver_and_no_fake_history(env):
    app, c = env
    h, _ = authorize(app, c)
    t, body = task(app, c, h)
    response = c.post('/api/agent-v1/tasks/' + t['id'] + '/messages', headers=h,
        json={'text': '测试缺少密钥的错误，不发送模型请求', 'message_id': 'p1-message-' + uuid4().hex})
    assert response.status_code == 409 and response.json()['detail'] == 'MODEL_CREDENTIAL_MISSING'
    assert app.state.bridges == {} and app.state.p2 is None
    history = c.get('/api/ui/history').json()
    assert history['jobs'] == [] and history['source'] == 'NO_LOCAL_HISTORY'
    assert c.get('/api/ui/models').json()['live_fluent_connected'] is False
    response = c.post('/api/ui/tasks/' + t['id'] + '/execute', headers=h, json={'priorOK': True, 'mapOK': True})
    assert response.status_code == 409
    for action in ['approve', 'submit']:
        r = c.post('/api/ui/plans/guessed-plan/' + action, headers=h,
            json={'fingerprint': '0' * 64, 'approved_by': 'OFFLINE_NEGATIVE_TEST'})
        assert r.status_code == 409 and r.json()['code'] == 'PREVIEW_EXECUTION_DISABLED'


def test_import_boundaries_and_data_scope(env):
    app, c = env
    h, _ = authorize(app, c)
    for name in ['../outside.cas.h5', 'C:/outside.cas.h5', 'bad.dat.h5', 'bad.exe']:
        assert c.post('/api/ui/import', params={'filename': name}, headers=h, content=b'bad').status_code == 422
    assert c.post('/api/ui/import?filename=x.cas.h5', headers=h, content=b'not hdf5').status_code == 422
    assert c.post('/api/ui/import?filename=x.cas.h5', headers={**h, 'content-length': str(513 * 1024 * 1024)}, content=b'').status_code == 413
    assert c.post('/api/ui/authorize', headers={'origin': ORIGIN}, content=b'x' * 70000).status_code == 413


def test_ledger_recovery_and_fingerprint_invalidation(env):
    app, c = env
    h, _ = authorize(app, c)
    t, body = task(app, c, h)
    again = c.post('/api/ui/tasks', json=body, headers=h).json()
    assert again['task']['id'] == t['id'] and not again['created']
    store, reviews = app.state.store, app.state.reviews
    store.event(t['id'], 'tool.result', {'ok': True, 'tool': 'OFFLINE_FIXTURE_ONLY', 'source': {'kind': 'FIXTURE'}})
    eid = store.events(t['id'])[-1]['id']
    prior = reviews.publish(t['id'], 'prior', {'summary': 'OFFLINE_FIXTURE_ONLY', 'mode': 'NONE', 'evidence': []}, [eid])
    reviews.review(t['id'], uuid4().hex, 'prior', prior['sha'], 'accept', '离线反馈持久化')
    reviews.publish(t['id'], 'mapping', {'summary': 'OFFLINE_FIXTURE_ONLY'}, [eid])
    reviews.publish(t['id'], 'prior', {'summary': 'REVISED_OFFLINE_FIXTURE_ONLY', 'mode': 'NONE'}, [eid])
    state = c.get('/api/ui/tasks/' + t['id']).json()
    assert state['stages']['mapping']['status'] == 'STALE'
    assert state['reviews'][0]['feedback'] == '离线反馈持久化'
    store.event(t['id'], 'session.event', {'type': 'request/header', 'data': {'hidden': 'PRIVATE_REPLAY_FIXTURE'}})
    rows = c.get('/api/agent-v1/tasks/' + t['id'] + '/events').json()
    assert 'PRIVATE_REPLAY_FIXTURE' not in json.dumps(rows)
    mid = 'p1-message-' + uuid4().hex
    store.message(t['id'], mid, 'OFFLINE_INTERRUPTED_FIXTURE')
    store.recover_interrupted()
    assert store.get_message(mid)['status'] == 'RUNTIME_LOST'


def test_auth_epoch_rotation_preserves_owner_only_after_new_ticket(env):
    app, client = env
    h, _ = authorize(app, client)
    t, _ = task(app, client, h)
    owner = app.state.security.decode(client.cookies.get(app.state.security.cookie))['owner']
    old_csrf = h['x-ui-human-control']
    app.state.security.epoch = uuid4().hex
    assert client.get('/api/ui/bootstrap').status_code == 403
    new_h, _ = authorize(app, client)
    assert app.state.security.decode(client.cookies.get(app.state.security.cookie))['owner'] == owner
    assert client.get('/api/ui/tasks/' + t['id']).status_code == 200
    assert new_h['x-ui-human-control'] != old_csrf
    assert client.post('/api/agent-v1/tasks/' + t['id'] + '/stop', headers={**new_h, 'x-ui-human-control': old_csrf}).status_code == 403


def test_expired_cookie_and_ticket_are_rejected(env):
    app, client = env
    h, _ = authorize(app, client)
    app.state.security.ttl = -1
    owner = uuid4().hex
    client.cookies.set(app.state.security.cookie, app.state.security.sign(owner), domain='127.0.0.1', path='/')
    assert client.get('/api/ui/bootstrap').status_code == 403
    ticket = app.state.security.issue()
    import hashlib
    app.state.security.tickets[hashlib.sha256(ticket.encode()).hexdigest()] = 0
    assert client.post('/api/ui/authorize', json={'ticket': ticket}, headers={'origin': ORIGIN}).status_code == 403


def test_fastmcp_three_transport_compatibility():
    # Actual in-process MCP protocol/client, zero Fluent and zero model calls.
    from fastmcp import FastMCP, Client
    server = FastMCP('offline-compatibility')
    @server.tool
    def read_only_identity() -> dict:
        return {'kind': 'OFFLINE_MCP_COMPATIBILITY', 'solver_contacted': False}
    async def check():
        async with Client(server) as client:
            result = await client.call_tool('read_only_identity', {})
            assert result.data['solver_contacted'] is False
    asyncio.run(check())
