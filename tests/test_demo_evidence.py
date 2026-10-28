"""Offline replay is read-only, source-bound and never a solver result."""
import hashlib,json
import pytest
from jsonschema import Draft202012Validator,ValidationError
from test_development_upload import dev
from dsh_simulation_agent.capability_unlock.tools import EXTRA

def test_replay_requires_published_evidence_and_rejects_changed_source(dev):
    app,client,headers=dev
    assert client.get('/api/ui/demo-evidence').status_code==404
    work=app.state.capability.workspace
    source=work/'offline-historical-record.json';source.write_text('OFFLINE SYNTHETIC RECORD')
    manifest={'mode':'HISTORICAL_REPLAY','cases':{'fixture':{'sources':[{'path':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}]}}}
    (work/'demo-evidence.json').write_text(json.dumps(manifest))
    before={p.name for p in work.iterdir()}
    assert client.get('/api/ui/demo-evidence').json()==manifest
    assert before=={p.name for p in work.iterdir()}
    assert all(n.proc is None for n in app.state.capability.native_sessions.values())
    source.write_text('CHANGED')
    response=client.get('/api/ui/demo-evidence')
    assert response.status_code==409 and response.json()['detail']=='HISTORICAL_SOURCE_CHANGED'

def test_connection_budget_is_optional_bounded_and_not_campaign_authority():
    schema=next(s for n,_,s in EXTRA if n=='fluent_connect')
    validator=Draft202012Validator(schema)
    validator.validate({});validator.validate({'seconds':1200})
    for value in (0,14401,1.5,'1200'):
        with pytest.raises(ValidationError):validator.validate({'seconds':value})
