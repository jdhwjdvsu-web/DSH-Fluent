"""ResearchSessionGrant offline adversaries. No Fluent or paid Agent calls."""
import copy
import json
from pathlib import Path
import time
from types import SimpleNamespace
import pytest

from dsh_simulation_agent.capability_unlock.authorization import Grants, OPERATIONS, BeforeMutationError, sha
from dsh_simulation_agent.capability_unlock.research_session import contract,native_input,candidate,verify_native
from dsh_fluent.perforated_wall_position import match_input


@pytest.fixture
def native_state(tmp_path):
    # Synthetic serialization/permission fixture. Never rebuild missing historical
    # evidence or mistake this offline state for a current Fluent observation.
    import importlib.util
    path=Path(__file__).parent/'fluent/test_perforated_wall_position.py'
    spec=importlib.util.spec_from_file_location('offline_research_position_fixture',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    adapter,_,_=module.fixture(tmp_path,7,5)
    state=adapter['model_state'];group=state['model_setup']['injection'][0]
    group['injection_thread']='wall-liner';group['extraction_thread']='wall-liner-cold'
    return state


def test_live_baseline_round_trip_preserves_all_35_native_endpoints(native_state):
    original=copy.deepcopy(native_state)
    text=native_input(native_state)
    parsed=match_input(text,native_state)
    assert len(parsed['groups'][0]['rows'])==35
    assert native_state==original
    assert parsed['groups'][0]['rows'][0][3:6]==native_state['model_setup']['injection'][0]['holes_setup']['injection_hole'][0]['point2_or_vector']


@pytest.mark.parametrize('bad',[{'diameter':.003},{'count':34},{'cd':.5},{'method':'Point-Vector'},{'wall':'other'}])
def test_protected_native_fields_fail_closed(native_state,bad):
    g=native_state['model_setup']['injection'][0]
    if 'diameter' in bad:g['holes_setup']['injection_hole'][0]['diameter']=bad['diameter']
    if 'count' in bad:g['injection_hole_count']=bad['count']
    if 'cd' in bad:g['dynamic_setup']['dynamic_injection'][0]['cd']=bad['cd']
    if 'method' in bad:g['holes_setup']['method']=bad['method']
    if 'wall' in bad:g['injection_thread']=bad['wall']
    with pytest.raises(ValueError):verify_native(native_state,contract())


@pytest.mark.parametrize('index,delta',[(35,[0,0,.00001]),(-1,[0,0,.00001]),(True,[0,0,.00001]),(0,[0,0,0]),(0,[True,0,0]),(0,[float('nan'),0,0]),(0,[.0001,.0001,0])])
def test_translation_rejects_invalid_or_outside_norm(native_state,index,delta):
    with pytest.raises(ValueError):candidate(native_state,index,delta,contract())


def test_only_selected_hole_endpoints_translate_and_original_untouched(native_state):
    original=copy.deepcopy(native_state)
    holes=candidate(native_state,17,[0,0,.00005],contract())
    old=original['model_setup']['injection'][0]['holes_setup']['injection_hole']
    assert all(holes[i]==old[i] for i in range(35) if i!=17)
    assert holes[17]['diameter']==.002
    for key in ('point1','point2_or_vector'):
        assert holes[17][key]==[old[17][key][0],old[17][key][1],old[17][key][2]+.00005]
    assert native_state==original


@pytest.fixture
def rd(tmp_path):
    case=tmp_path/'copy.cas.h5';case.write_bytes(b'OFFLINE_FIXTURE')
    g=Grants(tmp_path,lambda:'fixed')
    p=g.prepare('task','session','RD',{str(case):sha(case)},sorted(OPERATIONS['RD']),
        {'operations':30,'seconds':60,'iterations':0},domain={k:[-.0001,.0001] for k in ('dx','dy','dz')},contract=contract())
    return g,p


def approve(g,p):g.approve(p['id'],p['fingerprint'],task='task',session='session',actor='OFFLINE_TEST_HUMAN')


def execute(g,p,op,key,fn=lambda:{'ok':True},**kwargs):
    return g.execute(p['id'],'task','session',op,key,{},fn,**kwargs)


def test_one_confirmation_allows_both_read_and_write_not_E(rd):
    g,p=rd
    with pytest.raises(ValueError,match='APPROVAL'):execute(g,p,'research','before')
    approve(g,p)
    execute(g,p,'research','read');execute(g,p,'objective_create','report')
    with pytest.raises(ValueError,match='OPERATION_NOT_APPROVED'):execute(g,p,'trial','solve')
    assert Grants(g.workspace,lambda:'fixed').get(p['id'])['status']=='APPROVED'


def test_nested_adapter_calls_share_budget_and_native_limit(rd):
    g,p=rd;approve(g,p)
    def mediated():
        execute(g,p,'hole_axis_apply','child',parent_key='adapter')
        return {'ok':True}
    execute(g,p,'adapter_test','adapter',mediated)
    assert len(g.get(p['id'])['operations_used'])==2
    with pytest.raises(ValueError,match='OPERATION_LIMIT'):execute(g,p,'hole_axis_apply','second')
    with pytest.raises(ValueError,match='PARENT_RESERVATION'):execute(g,p,'research','forged',parent_key='missing')


def test_preflight_failure_recovers_but_uncertain_mutation_stops_everything(rd):
    g,p=rd;approve(g,p)
    def preflight():raise BeforeMutationError('geometry rejected before import')
    with pytest.raises(BeforeMutationError):execute(g,p,'hole_axis_apply','bad',preflight)
    execute(g,p,'research','inspect-again')
    def uncertain():raise RuntimeError('transport lost after possible mutation')
    with pytest.raises(RuntimeError):execute(g,p,'hole_axis_apply','uncertain',uncertain)
    assert g.get(p['id'])['status']=='STOPPED_UNCERTAIN'
    with pytest.raises(ValueError,match='UNCERTAIN'):execute(g,p,'research','stop')


def test_nested_uncertain_write_cannot_be_hidden_by_adapter(rd):
    g,p=rd;approve(g,p)
    def action():
        def uncertain():raise RuntimeError('unknown write result')
        try:execute(g,p,'hole_axis_apply','child',uncertain,parent_key='parent')
        except RuntimeError:pass
        with pytest.raises(ValueError,match='UNCERTAIN'):execute(g,p,'research','recovery',parent_key='parent')
        return {'ok':True}
    execute(g,p,'adapter_test','parent',action)
    assert g.get(p['id'])['status']=='STOPPED_UNCERTAIN'


def test_expiry_revoke_identity_and_no_reissue(rd):
    g,p=rd;approve(g,p)
    with g.db() as db:db.execute('UPDATE grants SET approved=?',(time.time()-70,))
    assert g.get(p['id'])['status']=='EXPIRED'
    with pytest.raises(ValueError,match='TIME_BUDGET'):execute(g,p,'research','late')
    g.revoke(p['id'],'task');assert g.get(p['id'])['status']=='REVOKED'
    with pytest.raises(ValueError,match='OLD_APPROVAL'):approve(g,p)


from test_development_upload import dev,upload,create,HDF


def test_session_prepare_human_approval_ownership_and_offline_schema(dev,monkeypatch):
    app,c,h=dev
    mid=upload(c,h).json()['model']['model_id'];task=create(c,h,mid)
    controller=app.state.capability
    controller.tools.development=SimpleNamespace(directory=controller.workspace/'sandbox',schemas=lambda:[])
    path=f"/api/ui/tasks/{task['id']}/capability/research-session"
    assert c.post(path,headers=h).status_code==409  # actual fixed Case hash enforced
    import hashlib
    import dsh_simulation_agent.capability_unlock.research_session as module
    monkeypatch.setattr(module,'CASE_SHA',hashlib.sha256(HDF).hexdigest())
    r=c.post(path,headers=h);assert r.status_code==200,r.text
    p=r.json();assert p['status']=='AWAITING_APPROVAL' and p['payload']['level']=='RD'
    assert c.post(path,headers=h).json()['id']==p['id']
    common={'task_id':task['id'],'session_id':task['session_id'],'call_id':'offline-schema'}
    response=controller.tools.call('capability_operations',{},**common)
    assert response['ok'] and 'hole_axis_apply' in response['data']['grant_operation_ids']['D']
    schemas=response['data']['tools'];assert len({s['name'] for s in schemas})==len(schemas)
    assert not any('approve' in s['name'] for s in schemas)
    bad=controller.tools.call('capability_propose_development',{'operations':['fluent_hole_axis_apply'],'budget':{},'domain':{},'contract':{}},**{**common,'call_id':'wrong-name'})
    assert not bad['ok'] and 'hole_axis_apply' in bad['error']['valid_D_operations']
    connect=c.post(f"/api/ui/tasks/{task['id']}/capability/connect/{p['id']}",headers=h)
    assert connect.status_code==409 and 'APPROVAL' in connect.text
    assert controller.native.proc is None
    assert c.post(path+'/stop',headers=h).status_code==200
    assert controller.grants.get(p['id'])['status']=='REVOKED'


def test_p3_edit_and_unknown_operations_cannot_run_without_grant(dev):
    app,c,h=dev;task=create(c,h,upload(c,h).json()['model']['model_id'])
    controller=app.state.capability
    response=controller.tools.call('development_create',{},task_id=task['id'],session_id=task['session_id'],call_id='unauthorized')
    assert not response['ok']
    assert controller.native.proc is None
