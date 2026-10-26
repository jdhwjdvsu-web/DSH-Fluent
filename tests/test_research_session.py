"""ResearchSessionGrant offline adversaries. No Fluent or paid Agent calls."""
import copy
import json
from pathlib import Path
import time
from types import SimpleNamespace
import pytest

from dsh_simulation_agent.capability_unlock.resources import BeforeMutationError, sha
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


















from test_development_upload import dev,upload,create,HDF
