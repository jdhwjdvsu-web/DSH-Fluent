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
