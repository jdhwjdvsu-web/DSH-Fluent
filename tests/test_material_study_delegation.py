"""Offline tests of the original review API with a material-study authority."""
from uuid import uuid4

import pytest

from test_development_upload import HDF, create, dev, upload
from test_scientific_review_workflow import publish

from dsh_simulation_agent.capability_unlock import fixed_grid
from dsh_simulation_agent.ui_v05.delegations import MATERIAL_STUDY_SCOPE
from dsh_simulation_agent.ui_v05.domain import fingerprint


@pytest.fixture
def study(dev, monkeypatch):
    app, client, headers = dev
    case = upload(client, headers).json()['model']
    model = upload(client, headers, 'data', case['model_id'], HDF + b'DATA').json()['model']
    task = create(client, headers, model['model_id'])
    monkeypatch.setattr(fixed_grid, 'CASE', model['case_sha256'])
    monkeypatch.setattr(fixed_grid, 'DATA', model['data_sha256'])

    async def idle(value, message):
        app.state.store.set_message(message.message_id, 'agent_idle')

    def scope(task_id, stage, draft):
        assert task_id == task['id'] and draft['stage'] == stage
        return draft['payload']['content'].get('offline_study_sha')

    monkeypatch.setattr(app.state, 'run_message', idle)
    monkeypatch.setattr(app.state, 'material_study_review_scope', scope, raising=False)
    body = {
        'scope': MATERIAL_STUDY_SCOPE, 'task_id': task['id'], 'session_id': task['session_id'],
        'actor': 'Codex', 'authorization_reference': 'OFFLINE-material-study-scope',
        'authorization_source': 'OFFLINE scope fixture for the fixed five-material study and three reviews.',
        'case_sha256': model['case_sha256'], 'data_sha256': model['data_sha256'],
    }
    admin = {'origin': headers['origin'], 'authorization': 'Bearer ' + app.state.security.admin}
    return app, client, headers, task, model, body, admin


def register(client, headers, body):
    return client.post('/internal/diagnostic-delegations', headers=headers, json=body)


def review(client, headers, task, stage, draft, *, feedback='OFFLINE bounded materials review', request_id=None):
    return client.post(f"/api/ui/tasks/{task['id']}/reviews/{stage}", headers=headers, json={
        'request_id': request_id or uuid4().hex, 'draft_sha': draft['sha'],
        'decision': 'accept', 'feedback': feedback,
    })


def test_material_delegation_requires_admin_fixed_inputs_and_named_session(study):
    app, client, headers, task, model, body, admin = study
    assert register(client, headers, body).status_code == 403
    assert register(client, admin, {**body, 'session_id':'simulation-' + '0'*32}).status_code == 409
    assert register(client, admin, {**body, 'case_sha256':'0'*64}).status_code == 409
    assert register(client, admin, {**body, 'scope':'different_study'}).status_code == 422
    result = register(client, admin, body)
    assert result.status_code == 200, result.text
    grant = result.json()
    assert grant['delegation']['allowed_stages'] == ['prior','mapping','execution']
    assert grant['delegation']['session_id'] == task['session_id']
    assert grant['delegation']['owner_id']
    assert 'credential' not in grant['delegation']
    assert register(client, admin, body).status_code == 409
    events = app.state.store.events(task['id'])
    assert events[-1]['kind'] == 'ui.material_study_delegation_registered'
    assert grant['credential'] not in str(events)
    p = publish(app, task, 'prior', {'mode':'NONE','offline_study_sha':fingerprint('ABCDE')})
    assert review(client, headers, task, 'prior', p).status_code == 403
    other = create(client, headers, model['model_id'])
    other_draft = publish(app, other, 'prior', {'mode':'NONE'})
    auth = {**headers,'x-ui-delegation':grant['credential']}
    assert review(client, auth, other, 'prior', other_draft).status_code == 403


def test_material_delegation_freezes_three_reviews_and_preserves_original_submission(study, monkeypatch):
    app, client, headers, task, _, body, admin = study
    grant = register(client, admin, body).json()
    auth = {**headers,'x-ui-delegation':grant['credential']}
    scope = fingerprint('ABCDE')
    starts = []

    def start(task_id, session_id, plan_id):
        starts.append((task_id, session_id, plan_id))
        return {'status':'OFFLINE_BROKER_BOUNDARY'}

    monkeypatch.setattr(app.state.capability.execution, 'start', start)
    for stage in ('prior','mapping','execution'):
        content = {'mode':'NONE','offline_study_sha':scope}
        if stage == 'execution':
            content['plan_id'] = 'OFFLINE_MATERIAL_PLAN'
        draft = publish(app, task, stage, content)
        assert not starts
        assert review(client, auth, task, stage, draft, feedback=' ').status_code == 409
        assert review(client, auth, task, stage, {'sha':'0'*64}).status_code == 409
        request_id = uuid4().hex
        result = review(client, auth, task, stage, draft, request_id=request_id)
        assert result.status_code == 200, result.text
        row = result.json()['review']
        authority = row['authority']
        assert authority['kind'] == 'USER_DELEGATED_CODEX'
        assert authority['stage'] == stage
        assert authority['draft_sha256'] == draft['sha']
        assert authority['dependency_sha256'] == row['dependency_sha']
        assert authority['study_sha256'] == scope
        assert authority['case_sha256'] == body['case_sha256']
        assert row['created_at'] and row['feedback'] and row['decision'] == 'accept'
        duplicate = review(client, auth, task, stage, draft, request_id=request_id)
        assert duplicate.status_code == 200 and duplicate.json()['duplicate']
    assert starts == [(task['id'],task['session_id'],'OFFLINE_MATERIAL_PLAN')]


def test_material_delegation_rejects_missing_scope_and_changed_science(study):
    app, client, headers, task, _, body, admin = study
    grant = register(client, admin, body).json()
    auth = {**headers,'x-ui-delegation':grant['credential']}
    prior = publish(app, task, 'prior', {'mode':'NONE'})
    unavailable = review(client, auth, task, 'prior', prior)
    assert unavailable.status_code == 409 and 'SCOPE_UNVERIFIED' in unavailable.text
    prior = publish(app, task, 'prior', {'mode':'NONE','physical_facts':['ABCDE'],
                                       'offline_study_sha':fingerprint('ABCDE')})
    assert review(client, auth, task, 'prior', prior).status_code == 200
    mapping = publish(app, task, 'mapping', {'offline_study_sha':fingerprint('ABCDE plus another point')})
    changed = review(client, auth, task, 'mapping', mapping)
    assert changed.status_code == 409 and 'SCOPE_CHANGED' in changed.text
    previous = publish(app, task, 'mapping', {'offline_study_sha':fingerprint('ABCDE')})
    assert review(client, auth, task, 'mapping', previous).status_code == 200
    revised = publish(app, task, 'prior', {'mode':'NONE','physical_facts':['changed'],
                                         'offline_study_sha':fingerprint('ABCDE')})
    state = app.state.reviews.current(task['id'])
    assert state['stages']['mapping']['status'] == 'STALE'
    assert review(client, auth, task, 'mapping', previous).status_code == 409
    assert review(client, auth, task, 'prior', revised).status_code == 200
    assert review(client, auth, task, 'mapping', previous).status_code == 409
