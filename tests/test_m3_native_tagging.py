"""OFFLINE normalized receipt contracts. No real Fluent/tagging claim."""
import copy
import hashlib
import json
from pathlib import Path

import pytest

from test_m3_contract_gap import adapter_fixture
from dsh_fluent import perforated_wall_position as pw, position_qualification as pq


def fixture(tmp_path):
    a, _, values = adapter_fixture(tmp_path)
    a['qualification']['geometry_rule_version'] = pw.NATIVE_TAGGING_RULE_VERSION
    a['native_evidence_binding'] = dict(task_id=a['task_id'], case_sha256=a['case_sha256'],
        source_input_sha256=a['source_input_sha256'], session_id='OFFLINE_SESSION', context_id='OFFLINE_GRANT',
        generation=['OFFLINE_EPOCH', 1, 1, 3], code_sha256='c'*64, resource_sha256='d'*64,
        frame_sha256=pw.digest(a['frame']))
    values['axial_shift'] = .0003
    holes = pw.transform(a, values)
    proof = dict(schema=pw.NATIVE_TAGGING_RULE_VERSION, binding=copy.deepcopy(a['native_evidence_binding']),
        frame_sha256=pw.digest(a['frame']), target_holes_sha256=pw.digest(holes), native_readback_sha256=pw.digest(holes),
        native_model_valid=True, all_holes_marked=True, protected_conditions_unchanged=True,
        footprints_inside_target_walls=True, nonoverlapping_footprints=True, parameter_vector=values,
        native_source=dict(api_path='OFFLINE_SYNTHETIC_NOT_AN_API', semantics='OFFLINE complete per-hole fixture only',
            raw_receipt_sha256='e'*64, schema_sha256='f'*64, semantic_reference_sha256='a'*64),
        holes=[dict(identity=i, point_pair_sha256=pw.digest([h['point1'], h['point2_or_vector']]),
            local_axis_relation_preserved=True, native_readback=copy.deepcopy(h),
            sides={side:dict(wall=a['state'][key],status='MARKED',face_ids=[i])
                for side,key in [('injection','injection_thread'),('extraction','extraction_thread')]})
            for i,h in enumerate(holes)])
    a['qualification']['probe_parameter_vector']=values
    a.pop('adapter_sha256')
    a['adapter_sha256']=pw.digest(a)
    return a, values, holes, proof


def test_native_branch_content_contract_without_polygon_algorithm(tmp_path, monkeypatch):
    a, _, holes, proof=fixture(tmp_path)
    monkeypatch.setattr(pw,'_mesh_geometry',lambda *_:pytest.fail('native branch invoked custom polygons'))
    pw.validate_adapter(a)
    result=pw.geometry_gate(a,holes,proof)
    assert result['geometry_rule_version']==pw.NATIVE_TAGGING_RULE_VERSION
    assert result['hole_count']==35
    assert result['native_tagging_sha256']==pw.digest(proof)


@pytest.mark.parametrize('key',['all_holes_marked','native_model_valid','protected_conditions_unchanged',
    'footprints_inside_target_walls','nonoverlapping_footprints'])
@pytest.mark.parametrize('value',['UNKNOWN',None,False,1])
def test_unknown_and_truthy_flags_fail_closed(tmp_path,key,value):
    a, _, holes, proof=fixture(tmp_path);proof[key]=value
    with pytest.raises(ValueError,match='missing or UNKNOWN'):pw.geometry_gate(a,holes,proof)


@pytest.mark.parametrize('key',['task_id','session_id','case_sha256','source_input_sha256',
    'grant_id','generation','resource_sha256','code_sha256','frame_sha256'])
def test_native_receipt_scope_drift_rejected(tmp_path,key):
    a, _, holes, proof=fixture(tmp_path);proof['binding'][key]='FOREIGN'
    with pytest.raises(ValueError,match='identity'):pw.geometry_gate(a,holes,proof)


@pytest.mark.parametrize('mutation',['missing_hole','duplicate_identity','bool_identity','wrong_wall',
    'no_faces','wrong_point','axis_relation','changed_parameter','no_schema','no_coverage_semantics'])
def test_incomplete_or_forged_marking_rejected(tmp_path,mutation):
    a, _, holes, proof=fixture(tmp_path)
    if mutation=='missing_hole':proof['holes'].pop()
    if mutation=='duplicate_identity':proof['holes'][1]['identity']=0
    if mutation=='bool_identity':proof['holes'][1]['identity']=True
    if mutation=='wrong_wall':proof['holes'][0]['sides']['injection']['wall']='FOREIGN'
    if mutation=='no_faces':proof['holes'][0]['sides']['injection']['face_ids']=[]
    if mutation=='wrong_point':proof['holes'][0]['native_readback']['point1'][0]+=.1
    if mutation=='axis_relation':proof['holes'][0]['local_axis_relation_preserved']='PASS'
    if mutation=='changed_parameter':proof['parameter_vector']['axial_shift']+=.01
    if mutation=='no_schema':proof['native_source']['schema_sha256']=''
    if mutation=='no_coverage_semantics':proof['native_source']['semantics']=''
    with pytest.raises(ValueError):pw.geometry_gate(a,holes,proof)


def artifacts(tmp_path):
    folder=tmp_path/'run';folder.mkdir();(folder/'candidates').mkdir()
    a, values, holes, proof=fixture(folder)
    case=tmp_path/'synthetic.cas.h5';case.write_bytes(b'OFFLINE_SYNTHETIC_NOT_A_FLUENT_CASE')
    a['case_sha256']=hashlib.sha256(case.read_bytes()).hexdigest()
    a['native_evidence_binding']['case_sha256']=a['case_sha256']
    proof['binding']=copy.deepcopy(a['native_evidence_binding'])
    geometry=pw.geometry_gate(a,holes,proof)
    native=copy.deepcopy(a['model_state'])
    native['model_setup']['injection'][0]['holes_setup']['injection_hole']=holes
    candidate=folder/'candidates/input.txt';candidate.write_bytes(pw.render_candidate(a,holes).encode())
    receipt=dict(task_id=a['task_id'],case_sha256=a['case_sha256'],native_readback=native,
        parameter_vector=values,changed_identities=pw.changed_position_identities(holes,a['state']['holes_setup']['injection_hole']),
        native_model_valid=True,passed=True,protected_state_unchanged=True,geometry_mapping=geometry,
        candidate_file=str(candidate),candidate_sha256=hashlib.sha256(candidate.read_bytes()).hexdigest())
    a['qualification']['readback_sha256']=pw.digest(receipt)
    a.pop('adapter_sha256');a['adapter_sha256']=pw.digest(a)
    summary=dict(status='QUALIFIED_NONZERO_AND_RESTORE',solver_iterations=0,initialization_executed=False,
        optuna_executed=False,solver_executed=False,source_case_unchanged=True,source_input_unchanged=True,
        zero_definition_exact=True,task_id=a['task_id'],source_case_sha256=a['case_sha256'],source_input_sha256=a['source_input_sha256'])
    restored=dict(passed=True,native_readback=a['model_state'],binding=a['native_evidence_binding'],
        native_tagging_verified=True,source_case_sha256=a['case_sha256'])
    docs=dict(zip(('qualification_summary.json','qualified_position_adapter.json','native_import_readback.json',
        'geometry_mapping_validation.json','source_restore.json','native_tagging.json'),
        (summary,a,receipt,geometry,restored,proof)))
    for name,value in docs.items():(folder/name).write_text(json.dumps(value),encoding='utf-8')
    expected={name:hashlib.sha256((folder/name).read_bytes()).hexdigest() for name in docs}
    profile=dict(case_file=str(case),case_sha256=a['case_sha256'],signature=dict(native_controls=dict(perforated_wall=a['model_state'])))
    return folder,a,expected,profile


def test_native_admission_requires_external_trusted_registry(tmp_path):
    folder,a,expected,profile=artifacts(tmp_path)
    with pytest.raises(ValueError,match='Server-owned'):
        pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=a['task_id'])
    result=pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=a['task_id'],trusted_native_receipts=expected)
    assert result['solver_executed_by_qualification'] is False
    assert 'native_meshes.json' not in result['artifact_sha256']
    assert result['adapter']['qualification']['geometry_rule_version']==pw.NATIVE_TAGGING_RULE_VERSION


@pytest.mark.parametrize('mutation',['receipt_changed','wrong_task','wrong_case','restore_missing','no_registry'])
def test_native_admission_refuses_tampering_or_old_authority(tmp_path,mutation):
    folder,a,expected,profile=artifacts(tmp_path);task=a['task_id']
    if mutation=='receipt_changed':(folder/'native_tagging.json').write_text('{}')
    if mutation=='wrong_task':task='FOREIGN'
    if mutation=='wrong_case':profile['case_sha256']='0'*64
    if mutation=='restore_missing':
        path=folder/'source_restore.json';v=json.loads(path.read_text());v['native_tagging_verified']='UNKNOWN';path.write_text(json.dumps(v))
        expected[path.name]=hashlib.sha256(path.read_bytes()).hexdigest()
    if mutation=='no_registry':expected={}
    with pytest.raises(ValueError):pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=task,trusted_native_receipts=expected)


def test_no_live_collector_no_native_write(tmp_path):
    a,values,_,_=fixture(tmp_path)
    with pytest.raises(ValueError,match='collector required before position write'):
        pw.apply_candidate(None,a,values,tmp_path/'must-not-create',task_id=a['task_id'],case_sha256=a['case_sha256'])
    assert not (tmp_path/'must-not-create').exists()
