"""Native SDK schema and fake settings protocol only; never launch Fluent."""
from types import SimpleNamespace as NS
import pytest
from dsh_fluent.diagnostic_capture import setup_lines,read_report,archive


def spec():
    return NS(execution_contract={'diagnostic_capture':{'reports':['max','avg'],'required_metrics':['max','avg']}},
              reports=[],solver=NS(thermal_guard={'heat_net_report':'heat','mass_in_report':'in','mass_out_report':'out','temperature_reports':['max','avg']}))


def test_installed_native_sdk_261_contains_required_report_file_and_save_fields():
    from ansys.fluent.core.generated.solver.settings_261 import report_files_child,file
    assert {'file_name','frequency_of','frequency','report_defs','active','write_instantaneous_values'}<=set(report_files_child.child_names)
    assert 'write_case_data' in file.command_names


def test_base_extension_share_exact_configuration_without_reset_or_iterations(tmp_path):
    class Item:
        def __init__(self,state):self.state=state
        def get_state(self):return self.state
    class Files(dict):
        def get_object_names(self):return list(self)
        def __setitem__(self,name,state):super().__setitem__(name,Item(state))
    files=Files();solver=NS(settings=NS(solution=NS(monitor=NS(report_files=files))))
    base=setup_lines(spec(),tmp_path);extension=setup_lines(spec(),tmp_path,continuation=True)
    assert not any('iterate(' in line for line in base+extension)
    exec('\n'.join(base),{'solver':solver})
    first=files['vp-diagnostic'];exec('\n'.join(extension),{'solver':solver})
    assert files['vp-diagnostic'] is first and first.state['frequency']==1
    # Real 26.1 get_state doubles Windows separators. This must still refer to
    # the same owned file, not reset the definition on a 250-step extension.
    first.state['file_name']=first.state['file_name'].replace('/', '\\\\')
    exec('\n'.join(extension),{'solver':solver})
    with pytest.raises(ValueError):exec('\n'.join(base),{'solver':solver})
    first.state['frequency']=5
    with pytest.raises(ValueError,match='DEFINITION_CHANGED'):exec('\n'.join(extension),{'solver':solver})


def test_history_no_loaded_data_interpolation_or_cross_segment_reset(tmp_path):
    path=tmp_path/'iterations.out';path.write_text('"Iteration" "max" "avg"\n2500 330 329\n2501 330 329\n2503 331 330\n')
    result=read_report(path,native_start=2500,actual_added=3,names=['max','avg'])
    assert [r['added_iteration'] for r in result['records']]==[1,3]
    assert not result['complete'] and result['missing_count']==1
    (tmp_path/'final.cas.h5').write_bytes(b'OFFLINE');(tmp_path/'final.dat.h5').write_bytes(b'OFFLINE')
    result=archive(tmp_path,native_start=2500,actual_added=3,names=['max','avg'],required_metrics=['outlet_forward_mass'])
    assert result['status']=='INCOMPLETE' and result['missing_metrics']==['outlet_forward_mass']
    assert len(result['files']['final.dat.h5']['sha256'])==64


def test_numerical_readback_mismatch_blocks_before_any_solve():
    from dsh_fluent.diagnostic_capture import numerical_readback_lines
    s=spec();s.solver.initialization='none';s.solver.thermal_guard['pseudo_courant']=0.5
    s.execution_contract['diagnostic_request']={'solver_changes':{'thermal_guard.pseudo_courant':{'initial':1,'target':0.5}}}
    code='\n'.join(numerical_readback_lines(s));assert 'iterate(' not in code
    def solver(value):return NS(settings=NS(solution=NS(controls=NS(pseudo_time_method_local_time_step=NS(pseudo_time_courant_number=NS(get_state=lambda:value))))))
    scope={'solver':solver(0.5)};exec(code,scope)
    assert scope['__vp_diagnostic_numerics']['pseudo_courant']==0.5
    with pytest.raises(ValueError,match='READBACK_MISMATCH'):exec(code,{'solver':solver(1.0)})


def test_required_missing_measurement_is_rejected_before_codegen():
    s=spec();s.execution_contract['diagnostic_capture']['required_metrics'].append('unqualified_forward_enthalpy')
    with pytest.raises(ValueError,match='REQUIREMENTS_NOT_QUALIFIED'):setup_lines(s,'job-owned')


def test_native_hdf_partitions_require_complete_nonoverlapping_face_ids():
    from dsh_fluent.diagnostic_hdf import field_values
    class Data:
        def __init__(self,start,values):self.attrs={'minId':[start],'maxId':[start+len(values)-1]};self.values=values
        def __getitem__(self,key):return self.values
    assert field_values({'one':Data(3,[1.,2.]),'two':Data(7,[4.])},[3,7])==[1.,4.]
    with pytest.raises(ValueError,match='MISSING'):field_values({'one':Data(3,[1.])},[3,4])
    with pytest.raises(ValueError,match='OVERLAPPING'):field_values({'one':Data(3,[1.]),'two':Data(3,[2.])},[3])


def test_final_save_lost_response_preserves_uncertain_no_replay_state(tmp_path,monkeypatch):
    import asyncio
    from dsh_fluent.runner import FluentExperimentRunner,FluentStateUncertainError
    from dsh_fluent.diagnostic_capture import save_code
    from tests.fluent.test_validity import optimization_spec
    runner=FluentExperimentRunner(optimization_spec(),tmp_path)
    async def boundary(client,name,args,**kwargs):
        if name=='validate_code':return {'status':'ok'}
        raise OSError('OFFLINE_SAVE_ACK_LOST')
    monkeypatch.setattr(runner,'_call',boundary)
    with pytest.raises(FluentStateUncertainError):asyncio.run(runner._validated_run_code(object(),save_code(tmp_path)))
    assert runner._state_uncertain is True


def test_initial_courant_is_read_before_set_and_unknown_never_becomes_target():
    from dsh_fluent.diagnostic_capture import initial_readback_lines
    s=spec();s.solver.thermal_guard['pseudo_courant']=0.5
    s.execution_contract['diagnostic_request']={'solver_changes':{'thermal_guard.pseudo_courant':{'initial':1,'target':0.5}}}
    code='\n'.join(initial_readback_lines(s))
    def solver(value):return NS(settings=NS(solution=NS(controls=NS(pseudo_time_method_local_time_step=NS(pseudo_time_courant_number=NS(get_state=lambda:value))))))
    scope={'solver':solver(1)};exec(code,scope);assert scope['__vp_diag_initial_courant']==1
    for value in [0.5,None,'UNKNOWN',float('nan')]:
        with pytest.raises((ValueError,TypeError)):exec(code,{'solver':solver(value)})


def test_empty_file_and_conflicting_native_rows_remain_incomplete(tmp_path):
    path=tmp_path/'iterations.out';path.write_text('')
    assert not read_report(path,native_start=2500,actual_added=1000,names=['max'])['complete']
    path.write_text('"Iteration" "max"\n2501 330\n2501 331\n')
    with pytest.raises(ValueError,match='CONFLICTING'):read_report(path,native_start=2500,actual_added=1,names=['max'])


def test_profile_is_input_bound_and_does_not_claim_physical_enthalpy(tmp_path):
    import json
    from dsh_fluent.diagnostic_capture import resolve_profile,validate_contract
    s=spec();s.connection=NS(baseline_sha256='c'*64);s.solver.thermal_guard['data_sha256']='d'*64
    config=s.execution_contract['diagnostic_capture'];config['native_profile']='fixture'
    folder=tmp_path/'config/fluent/diagnostic-capture-profiles';folder.mkdir(parents=True)
    profile={'case_sha256':'c'*64,'data_sha256':'d'*64,'provides_metrics':['outlet_stored_static_enthalpy_flux']}
    (folder/'fixture.json').write_text(json.dumps(profile))
    resolved,path=resolve_profile(tmp_path,config,s)
    assert len(resolved['native_profile_sha256'])==64
    s.execution_contract['diagnostic_capture']=resolved
    resolved['required_metrics'].append('outlet_solver_advective_energy_flux')
    with pytest.raises(ValueError,match='REQUIREMENTS_NOT_QUALIFIED'):validate_contract(s)
    profile['case_sha256']='e'*64;(folder/'fixture.json').write_text(json.dumps(profile))
    with pytest.raises(ValueError,match='INPUT_IDENTITY_MISMATCH'):resolve_profile(tmp_path,config,s)


def test_save_ack_is_required_and_not_inferred_from_files():
    from dsh_fluent.diagnostic_capture import has_save_ack,MARKER
    assert has_save_ack(MARKER+"{'save_acknowledged': True}")
    for stdout in ['',MARKER+'{}',MARKER+"{'save_acknowledged': 'True'}",MARKER+'broken']:
        assert not has_save_ack(stdout)


def test_missing_field_snapshot_does_not_make_evidence_complete(tmp_path):
    (tmp_path/'iterations.out').write_text('"Iteration" "max"\n2501 330\n')
    for name in ['final.cas.h5','final.dat.h5']:(tmp_path/name).write_bytes(b'SYNTHETIC')
    result=archive(tmp_path,native_start=2500,actual_added=1,names=['max'],required_metrics=['max','hotspot'],
        qualified_metrics=['hotspot'],snapshots=[{'native_fields':{'status':'EVIDENCE_INCOMPLETE'}}])
    assert result['status']=='INCOMPLETE' and result['missing_metrics']==['hotspot']


def test_confirmed_saved_files_keep_hashes_when_actual_counter_is_unknown(tmp_path):
    for name in ['final.cas.h5','final.dat.h5']:(tmp_path/name).write_bytes(b'SYNTHETIC')
    result=archive(tmp_path,native_start=None,actual_added=None,names=['max'],required_metrics=['max'])
    assert result['reason']=='UNVERIFIED_EXECUTED_COUNTERS' and result['status']=='INCOMPLETE'
    assert result['provenance']['actual_added'] is None and 'history' not in result
    assert len(result['files'])==2 and result['files']['final.cas.h5']['path']==str((tmp_path/'final.cas.h5').resolve())


@pytest.mark.parametrize('version',[None,'Ansys Fluent 2027 R1'])
def test_unqualified_runtime_version_blocks_before_native_submission(tmp_path,monkeypatch,version):
    import asyncio
    from dataclasses import replace
    from tests.fluent.test_validity import optimization_spec
    from dsh_fluent.runner import FluentExperimentRunner,FluentExperimentError
    s=replace(optimization_spec(),execution_contract={'diagnostic_capture':{
        'reports':['outlet-temperature'],'required_metrics':['outlet-temperature'],
        'native_fields':{'native_version':'Ansys Fluent 2026 R1'}}})
    runner=FluentExperimentRunner(s,tmp_path);runner._client=object()
    async def check(*args):runner._session_observation=NS(fluent_version=version)
    async def forbidden(*args):pytest.fail('unqualified version must not submit solver code')
    monkeypatch.setattr(runner,'_check_session',check)
    monkeypatch.setattr(runner,'_validated_run_code',forbidden)
    with pytest.raises(FluentExperimentError,match='VERSION_NOT_QUALIFIED'):
        asyncio.run(runner.evaluate_point({'velocity':.55},name='offline-version'))
