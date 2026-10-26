"""Full-module offline contract/transport tests; never a live Fluent test."""
import asyncio,json
from pathlib import Path
import pytest
from jsonschema import ValidationError
from dsh_simulation_agent.capability_unlock.native import ResearchGateway,OwnedNative
from dsh_simulation_agent.p4 import native as transport

SCHEMA=Path(__file__).parent/'fixtures/m2-mcp-read-schemas.json'

@pytest.fixture
def gateway(tmp_path,monkeypatch):
    case=tmp_path/'offline.cas';case.write_bytes(b'OFFLINE_NOT_FLUENT')
    g=ResearchGateway('http://127.0.0.1:1/NEVER_CONTACTED',case,tmp_path/'evidence',{})
    g.schemas=json.loads(SCHEMA.read_text(encoding='utf-8'))
    calls=[];identities=[]
    async def fake(endpoint,name,args):
        calls.append((name,args))
        if name=='session_status':return {'fixture':True}
        return {'status':'ok','fixture':True,'results':{'is_active':False,'kind':'Command','arguments':['surface_names','report_of']}}
    monkeypatch.setattr(transport,'call',fake)
    monkeypatch.setattr(g,'check_identity',lambda s:identities.append(s))
    return g,calls,identities

@pytest.mark.parametrize('path',[
 'solution','solution.report_definitions','solution/report-definitions/surface',
 'results.report.surface_integrals','results/report/surface-integrals/area-weighted-avg',
 'results.report.surface_integrals.get_area_weighted_avg',
 'results.report.surface_integrals.facet_max','results.report.surface_integrals.get_facet_max'])
def test_exact_metadata_paths_use_existing_inherited_transport(gateway,path):
    g,calls,identities=gateway
    result=g.research('describe_path',{'paths':[path]},task='t',session='s')
    assert calls[0][0]=='session_status' and calls[1][0]=='describe_path' and len(calls)==2
    assert len(identities)==1 and g.requests==1
    assert result['result']['results']['is_active'] is False
    receipt=json.loads(Path(result['raw_path']).read_text())
    assert receipt['write'] is False and receipt['task']=='t' and receipt['session']=='s'

@pytest.mark.parametrize('name,args',[
 ('get_help',{'path':'results.report.surface_integrals.get_area_weighted_avg'}),
 ('get_active_status',{'paths':['solution','results.report.surface_integrals']}),
 ('probe_path',{'paths':['solution.report_definitions']}),
 ('get_allowed_values',{'paths':['results.report.surface_integrals.facet_max']})])
def test_installed_metadata_schemas_are_reused(gateway,name,args):
    g,calls,_=gateway;g.research(name,args,task='t',session='s')
    assert calls[-1][0]==name

@pytest.mark.parametrize('path',[
 'results','results.report','results.report.surface_integrals_bad',
 'results.report.surface_integrals.facet_maximum','results.report.surface_integrals.get_area_weighted_avg.execute',
 'results.report.volume_integrals.get_maximum','results.report.surface_integrals[anything]',
 'solution.report_definitions_evil','solution.methods_evil','solution.controls_evil',
 'solution.monitor.residual_evil','setup_evil.boundary_conditions','setup/../results/report',
 'results//report/surface-integrals','results.report.surface_integrals.__class__'])
def test_prefix_alias_traversal_and_namespace_expansion_denied_before_transport(gateway,path):
    g,calls,_=gateway
    with pytest.raises(PermissionError):g.research('get_help',{'path':path},task='t',session='s')
    assert calls==[]

@pytest.mark.parametrize('operation',[
 'get_state','run_code','execute_command','get_area_weighted_avg','area_weighted_avg','facet_max','set_state'])
def test_new_diagnostic_access_cannot_execute_compute_or_state(operation,gateway):
    g,calls,_=gateway
    with pytest.raises(PermissionError):
        g.research(operation,{'paths':['results.report.surface_integrals.area_weighted_avg']},task='t',session='s')
    assert calls==[]

def test_existing_engineering_state_paths_preserved(gateway):
    g,calls,_=gateway
    g.research('get_state',{'paths':['setup.boundary_conditions.wall','solution.report_definitions']},task='t',session='s')
    assert calls[-1][0]=='get_state'

def test_empty_or_oversized_metadata_batch_rejected(gateway):
    g,calls,_=gateway
    with pytest.raises(PermissionError):
        g.research('probe_path',{'paths':[]},task='t',session='s')
    with pytest.raises(PermissionError):
        g.research('describe_path',{'paths':['solution']*3},task='t',session='s')
    assert calls==[]
    with pytest.raises(ValidationError):
        g.research('get_help',{'paths':['solution']},task='t',session='s')
    assert calls==[]

def test_identity_and_budget_still_gate_actual_transport(gateway,monkeypatch):
    g,calls,_=gateway
    def reject(s):raise PermissionError('LIVE_CASE_IDENTITY_UNKNOWN')
    monkeypatch.setattr(g,'check_identity',reject)
    with pytest.raises(PermissionError,match='IDENTITY_UNKNOWN'):
        g.research('get_help',{'path':'solution'},task='t',session='s')
    assert [name for name,_ in calls]==['session_status']
    calls.clear();g.requests=100
    with pytest.raises(PermissionError,match='BUDGET'):
        g.research('get_help',{'path':'solution'},task='t',session='s')
    assert calls==[]

def test_original_identity_checker_rejects_missing_attestation_and_changed_copy(tmp_path):
    case=tmp_path/'case';case.write_bytes(b'fixture')
    g=ResearchGateway('offline',case,tmp_path,{})
    with pytest.raises(PermissionError,match='IDENTITY_UNKNOWN'):g.check_identity({})
    case.write_bytes(b'changed')
    with pytest.raises(PermissionError,match='HASH_CHANGED'):g.check_identity({})

def test_owned_task_session_scope_unchanged(tmp_path):
    owned=OwnedNative(tmp_path,tmp_path,tmp_path,'NEVER_EXECUTED')
    owned.gateway=object();owned.task='t';owned.session='s'
    with pytest.raises(ValueError,match='OWNED_NATIVE_SESSION'):owned.require('other','s')
    with pytest.raises(ValueError,match='OWNED_NATIVE_SESSION'):owned.require('t','other')

def test_native_error_and_inactive_unknown_propagate(gateway,tmp_path,monkeypatch):
    g,_,_=gateway
    owned=OwnedNative(tmp_path,tmp_path,tmp_path,'NEVER_EXECUTED')
    owned.gateway=g;owned.task='t';owned.session='s'
    monkeypatch.setattr(g,'research',lambda *a,**k:{'result':{'status':'error','error_code':'probe_failed','message':'inactive fixture'},'raw_path':'fixture-receipt'})
    result=owned.research('describe_path',{'paths':['solution']},'t','s')
    assert result['native_error']=='probe_failed' and result['capability_conclusion']=='UNKNOWN'
    assert result['raw_path']=='fixture-receipt'
    monkeypatch.setattr(g,'research',lambda *a,**k:{'result':{'status':'ok','results':{'solution':{'is_active':None}}}})
    result=owned.research('describe_path',{'paths':['solution']},'t','s')
    assert result['result']['results']['solution']['is_active'] is None
    assert 'native_error' not in result

def test_platform_error_envelope_and_grant_binding_remain_real(tmp_path,monkeypatch):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from dsh_simulation_agent.ui_v05.app import create_app
    root=Path(__file__).resolve().parents[1]
    base='http://127.0.0.1:18819'
    run='m2-envelope-'+uuid4().hex
    app=create_app(root,root/'workspace/ui-v05'/run,root/'evidence/ui-v05'/run,18819,
        development=True,native_standard=True,offline_fixture=False)
    # No Agent/model turn or native launch; synthetic file expressly offline.
    with TestClient(app,base_url=base,headers={'Origin':base}) as client:
        client.post('/api/ui/authorize',json={'ticket':app.state.security.issue()}).raise_for_status()
        client.headers['x-ui-human-control']=client.get('/api/ui/bootstrap').json()['human_control']
        model=client.post('/api/ui/import?filename=OFFLINE_ONLY.cas.h5&kind=case',
            content=b'\x89HDF\r\n\x1a\nOFFLINE_NOT_FLUENT',headers={'content-type':'application/octet-stream'}).json()['model']
        task=client.post('/api/ui/tasks',json={'request_id':uuid4().hex,'model_id':model['model_id'],'goal':'OFFLINE_ONLY'}).json()['task']
        controller=app.state.capability;native=controller.native
        native.task=task['id'];native.session=task['session_id']
        error={'native_error':'probe_failed','message':'synthetic native metadata error','capability_conclusion':'UNKNOWN'}
        monkeypatch.setattr(native,'research',lambda *a,**k:error)
        with controller.grants.db() as db:
            pass
        resources=controller.resources(task['id'])
        grant=controller.grants.prepare(task['id'],task['session_id'],'R',
            {str(p):transport.sha(p) for p in resources.values()},['research'],{'operations':3,'seconds':30,'iterations':0})
        args={'grant':grant['id'],'operation':'describe_path','arguments':{'paths':['solution']}}
        before=app.state.tools.call('fluent_research',args,task_id=task['id'],session_id=task['session_id'],call_id='before')
        assert not before['ok']
        with controller.grants.db() as db:
            assert db.execute('select count(*) from operations').fetchone()[0]==0
        controller.grants.approve(grant['id'],grant['fingerprint'],task=task['id'],session=task['session_id'],actor='OFFLINE_TEST_HUMAN')
        result=app.state.tools.call('fluent_research',args,task_id=task['id'],session_id=task['session_id'],call_id='one')
        assert result['ok'] is False and result['error']['code']=='probe_failed'
        wrong=app.state.tools.call('fluent_research',args,task_id=task['id'],session_id='WRONG',call_id='wrong')
        assert not wrong['ok']
