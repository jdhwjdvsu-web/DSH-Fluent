import copy
import math
from types import SimpleNamespace

import numpy as np
import pytest

from dsh_fluent import perforated_wall_position as pw


def mesh(radius):
    vertices=[]; faces=[]; normals=[]
    angles=np.linspace(-0.5,0.5,41)
    for z in (-0.5,0.5):
        vertices.extend([[radius*math.cos(a),radius*math.sin(a),z] for a in angles])
    for j in range(40):
        faces.append([j,j+1,42+j,41+j])
        angle=(angles[j]+angles[j+1])/2
        normals.append([math.cos(angle),math.sin(angle),0.])
    return {'vertices':vertices,'faces':faces,'normals':normals}


def fixture(tmp_path, rows=3, columns=4):
    holes=[]; cds=[]; lines=['// preserved header\r\n','1\r\n','0.1\r\n','arbitrary-wall\r\n',
        'coupled other-wall\r\n','discrete point-point ext-discrete\r\n',
        'dynamic incompressible\r\n','% x1 y1 z1 x2 y2 z2 diameter cd\r\n']
    for row in range(rows):
        for col in range(columns):
            a=(col-(columns-1)/2)*0.05; z=(row-(rows-1)/2)*0.03
            p=[1.12*math.cos(a),1.12*math.sin(a),z]
            q=[0.98*math.cos(a),0.98*math.sin(a),z+0.03]
            holes.append({'point1':p,'point2_or_vector':q,'diameter':0.002}); cds.append({'cd':0.4})
            lines.append('  '.join(map(repr,p+q+[0.002,0.4]))+'\r\n')
    state={'injection_thread':'arbitrary-wall','extraction_thread':'other-wall','coupled':True,
           'uniform':'Discrete','injection_hole_count':len(holes),'discrete_ext':True,
           'static':'Dynamic','formulation':'Incompressible','holes_setup':{'method':'Point-Point','injection_hole':holes},
           'dynamic_setup':{'method':'Cd','dynamic_injection':cds}}
    model={'setup_method':'Manual Input','model_setup':{'ninjections':1,'urf':0.1,'injection':[state]}}
    meshes={'injection':mesh(1.),'extraction':mesh(1.1)}
    frame=pw.cylinder_frame(meshes['injection']); layout=pw.array_layout(state,frame,[rows,columns])
    text=''.join(lines)
    adapter={'kind':pw.KIND,'index':0,'state':state,'model_state':model,'frame':frame,'layout':layout,
        'source_text':text,'source_input_sha256':pw.hashlib.sha256(text.encode()).hexdigest(),
        'case_sha256':'a'*64,'task_id':'arbitrary-task','surface':'arbitrary-wall',
        'mesh_sha256':{side:pw.digest(m) for side,m in meshes.items()},'reference':'mesh-verified SI cylinder',
        'artifact_directory':str(tmp_path/'candidates'),
        'qualification':{'nonzero_readback_pass':True,'geometry_pass':True,'restore_pass':True,
                         'geometry_rule_version':pw.GEOMETRY_RULE_VERSION,
                         'scope':'ZERO_ITERATION_NONZERO_IMPORT_AND_SOURCE_RELOAD'}}
    adapter['adapter_sha256']=pw.digest(adapter)
    (tmp_path/'native_meshes.json').write_text(pw.json.dumps(meshes),encoding='utf-8')
    values={'axial_shift':0.,'axial_pitch':layout['axial_pitch_m'],'circumferential_shift':0.,
            'circumferential_pitch':layout['circumferential_pitch_deg']}
    return adapter,meshes,values


@pytest.mark.parametrize('rows,columns',[(7,5),(2,3),(3,4),(4,2)])
def test_arbitrary_array_and_zero_exact(tmp_path,rows,columns):
    adapter,meshes,values=fixture(tmp_path,rows,columns)
    pw.validate_adapter(adapter)
    assert pw.array_layout(adapter['state'],adapter['frame'],[rows,columns])['identity_order']==list(range(rows*columns))
    holes=pw.transform(adapter,values)
    assert holes==adapter['state']['holes_setup']['injection_hole']
    assert pw.render_candidate(adapter,holes)==adapter['source_text']
    assert pw.geometry_gate(adapter,holes,meshes)['passed']


def test_nonzero_four_components_length_and_local_direction(tmp_path):
    adapter,meshes,values=fixture(tmp_path)
    values.update(axial_shift=0.0003,axial_pitch=values['axial_pitch']+0.0001,
                  circumferential_shift=0.01,circumferential_pitch=values['circumferential_pitch']+0.001)
    holes=pw.transform(adapter,values)
    for before,after in zip(adapter['state']['holes_setup']['injection_hole'],holes):
        assert before['point1']!=after['point1'] and before['point2_or_vector']!=after['point2_or_vector']
        d=np.asarray(after['point2_or_vector'])-after['point1']; bd=np.asarray(before['point2_or_vector'])-before['point1']
        assert np.linalg.norm(d)==pytest.approx(np.linalg.norm(bd),abs=1e-12)
        normal=np.asarray(after['point1'])[:2]; oldnormal=np.asarray(before['point1'])[:2]
        assert np.dot(d[:2],normal/np.linalg.norm(normal))==pytest.approx(np.dot(bd[:2],oldnormal/np.linalg.norm(oldnormal)),abs=1e-12)
    assert pw.geometry_gate(adapter,holes,meshes)['passed']
    text=pw.render_candidate(adapter,holes)
    assert text.startswith('// preserved header\r\n')
    assert all(row[-2:]==[0.002,0.4] for row in pw.parse_input(text)['groups'][0]['rows'])


@pytest.mark.parametrize('field,value,message',[('axial_shift',2.,'intersection'),
    ('axial_pitch',0.0001,'overlap'),('circumferential_pitch',0.001,'overlap')])
def test_bounds_and_overlap_fail_closed(tmp_path,field,value,message):
    adapter,meshes,values=fixture(tmp_path); values[field]=value
    with pytest.raises(ValueError,match=message):
        pw.geometry_gate(adapter,pw.transform(adapter,values),meshes)


def test_axis_change_layout_and_input_errors(tmp_path):
    adapter,meshes,values=fixture(tmp_path)
    bad=pw.transform(adapter,values); bad[0]['point2_or_vector'][2]+=0.001
    with pytest.raises(ValueError,match='protected'):
        pw.geometry_gate(adapter,bad,meshes)
    with pytest.raises(ValueError,match='layout'):
        pw.array_layout(adapter['state'],adapter['frame'],[8,9])
    for text in ('garbage',adapter['source_text'].replace('point-point','point-direction'),
                 adapter['source_text'].replace('0.002','nan')):
        with pytest.raises(ValueError):
            pw.parse_input(text)


class Node:
    def __init__(self,model): self.model=copy.deepcopy(model); self.fail=False; self.tamper=False
    def get_state(self): return copy.deepcopy(self.model)
    def read_input_file(self,file_name):
        if self.fail: raise RuntimeError('native application failure')
        text=pw.Path(file_name).read_text()
        rows=pw.parse_input(text)['groups'][0]['rows']
        group=self.model['model_setup']['injection'][0]
        for h,row in zip(group['holes_setup']['injection_hole'],rows):
            h['point1']=row[:3]; h['point2_or_vector']=row[3:6]
        if self.tamper: group['dynamic_setup']['dynamic_injection'][0]['cd']=0.3


def solver_fake(adapter):
    node=Node(adapter['model_state'])
    setup=SimpleNamespace(boundary_conditions=SimpleNamespace(perforated_wall=node),
        get_state=lambda:{'boundary_conditions':{'perforated_wall':node.get_state()},'energy':True})
    constant=SimpleNamespace(get_state=lambda:{'protected':True},is_active=lambda:True)
    solution=SimpleNamespace(methods=constant,controls=constant,monitor=SimpleNamespace(residual=constant))
    solver=SimpleNamespace(settings=SimpleNamespace(setup=setup,solution=solution),
        rp_vars=lambda key:True if key=='perforated/model-on?' else [True])
    return solver,node


def test_formal_file_import_readback_and_artifact_identity(tmp_path,monkeypatch):
    adapter,meshes,values=fixture(tmp_path); values['axial_shift']=0.0003
    solver,node=solver_fake(adapter)
    monkeypatch.setattr(pw,'native_mesh',lambda solver,surface:meshes['injection' if surface=='arbitrary-wall' else 'extraction'])
    receipt=pw.apply_candidate(solver,adapter,values,adapter['artifact_directory'],
        task_id=adapter['task_id'],case_sha256=adapter['case_sha256'])
    assert receipt['changed_identities']==list(range(12))
    assert receipt['geometry_mapping']['passed'] and receipt['protected_state_unchanged']
    assert pw.hashlib.sha256(pw.Path(receipt['candidate_file']).read_bytes()).hexdigest()==receipt['candidate_sha256']
    node.model=copy.deepcopy(adapter['model_state'])
    node.tamper=True
    with pytest.raises(ValueError,match='protected'):
        pw.apply_candidate(solver,adapter,values,adapter['artifact_directory'],task_id=adapter['task_id'],case_sha256=adapter['case_sha256'])


def test_failure_task_case_and_qualification_identity(tmp_path,monkeypatch):
    adapter,meshes,values=fixture(tmp_path); solver,node=solver_fake(adapter)
    monkeypatch.setattr(pw,'native_mesh',lambda solver,surface:meshes['injection' if surface=='arbitrary-wall' else 'extraction'])
    for task,sha in [('wrong',adapter['case_sha256']),(adapter['task_id'],'b'*64)]:
        with pytest.raises(ValueError,match='identity'):
            pw.apply_candidate(solver,adapter,values,adapter['artifact_directory'],task_id=task,case_sha256=sha)
    altered=copy.deepcopy(adapter); altered['frame']['radius_m']+=0.001
    with pytest.raises(ValueError,match='identity'):
        pw.validate_adapter(altered)
    node.fail=True
    with pytest.raises(RuntimeError,match='native application failure'):
        pw.apply_candidate(solver,adapter,values,adapter['artifact_directory'],task_id=adapter['task_id'],case_sha256=adapter['case_sha256'])


def test_legacy_geometry_qualification_cannot_authorize_new_rule(tmp_path):
    adapter,_,_=fixture(tmp_path)
    adapter['qualification'].pop('geometry_rule_version'); adapter.pop('adapter_sha256')
    adapter['adapter_sha256']=pw.digest(adapter)
    with pytest.raises(ValueError,match='requires new native qualification'):
        pw.validate_adapter(adapter)
    pw.validate_adapter(adapter,require_qualification=False)  # historical audit only


def test_same_length_azimuth_change_is_not_hidden_by_inclination(tmp_path):
    adapter,meshes,values=fixture(tmp_path)
    holes=pw.transform(adapter,values); hole=holes[0]
    p=np.asarray(hole['point1']); d=np.asarray(hole['point2_or_vector'])-p
    angle=0.04
    rotation=np.array([[math.cos(angle),-math.sin(angle),0.],
                       [math.sin(angle),math.cos(angle),0.],[0.,0.,1.]])
    hole['point2_or_vector']=(p+rotation@d).tolist()
    assert np.linalg.norm(rotation@d)==pytest.approx(np.linalg.norm(d))
    with pytest.raises(ValueError,match='protected'):
        pw.geometry_gate(adapter,holes,meshes)


def test_native_vertices_must_certify_smooth_normal(tmp_path):
    adapter,meshes,values=fixture(tmp_path)
    centre=np.asarray([1.,0.,0.]); detail={'face_indices':[20]}
    bad=copy.deepcopy(meshes['injection'])
    vid=bad['faces'][20][0]; bad['vertices'][vid][0]+=0.01
    with pytest.raises(ValueError,match='mesh-certified cylindrical'):
        pw._cylinder_direction(bad,adapter['frame'],centre,np.asarray([-1.,0.,0.]),detail,0.002)


def test_circumferential_shift_rotates_axis_not_global_translation(tmp_path):
    adapter,meshes,values=fixture(tmp_path)
    values['circumferential_shift']=0.5
    correct=pw.transform(adapter,values)
    assert pw.geometry_gate(adapter,correct,meshes)['passed']
    wrong=copy.deepcopy(correct)
    for before,after in zip(adapter['state']['holes_setup']['injection_hole'],wrong):
        d=np.asarray(before['point2_or_vector'])-before['point1']
        after['point2_or_vector']=(np.asarray(after['point1'])+d).tolist()
    with pytest.raises(ValueError,match='protected'):
        pw.geometry_gate(adapter,wrong,meshes)


@pytest.mark.parametrize('field,stationary_count',[('axial_pitch',5),('circumferential_pitch',7)])
def test_centred_pitch_qualifies_expected_changed_mask(tmp_path,field,stationary_count):
    adapter,meshes,values=fixture(tmp_path,7,5)
    values[field]+=0.0001
    old=adapter['state']['holes_setup']['injection_hole']; wanted=pw.transform(adapter,values)
    changed=pw.changed_position_identities(wanted,old)
    assert len(changed)==len(old)-stationary_count
    assert pw.position_readback_matches(wanted,wanted)
    assert pw.geometry_gate(adapter,wanted,meshes)['passed']
    assert pw.changed_position_identities(old,old)==[]


def test_existing_spec_registry_and_runner_codegen_linkage(tmp_path):
    from dsh_fluent.spec import ParameterSpec
    from dsh_fluent.capability_registry import CapabilityRegistry
    adapter,_,values=fixture(tmp_path)
    controls=pw.parameters({'native_controls':{'position_groups':[adapter]}})
    assert len(controls)==4
    registry=CapabilityRegistry({}, {p.key:p for p in controls},{})
    assert len([c for c in registry.available() if c['executable']])==4
    specs=[ParameterSpec.from_dict(p.spec_dict(p.default_value-0.001,p.default_value+0.001),i) for i,p in enumerate(controls)]
    point_values={p.name:values[p.native_control['field']] for p in specs}
    lines,names=pw.update_lines(specs,point_values,task_id=adapter['task_id'],case_sha256=adapter['case_sha256'],output_dir=adapter['artifact_directory'])
    compile('\n'.join(lines),'<native-position>','exec')
    assert names==set(point_values)
    assert 'read_input_file(file_name=' in '\n'.join(lines)
    with pytest.raises(ValueError,match='four linked'):
        pw.update_lines(specs[:-1],point_values,task_id=adapter['task_id'],case_sha256=adapter['case_sha256'],output_dir=adapter['artifact_directory'])


def test_v3_compiler_preserves_four_controls_and_semantic_gate(tmp_path):
    from dsh_fluent.capability_registry import CapabilityRegistry
    from dsh_fluent.experiment_orchestrator import compile_resolved_experiment
    from dsh_fluent.codegen import build_design_point_code
    from dsh_fluent.validity import evaluate_result_gate
    from .test_experiment_orchestrator_v3 import executable_fan_case
    from .test_planning import profile
    adapter,meshes,values=fixture(tmp_path)
    controls=pw.parameters({'native_controls':{'position_groups':[adapter]}})
    old, resolved, template=executable_fan_case()
    registry=CapabilityRegistry(profile(),{p.key:p for p in controls},old.metrics)
    raw=resolved.model_dump(mode='json'); raw['mappings']=[]
    original=copy.deepcopy(raw['variables'][0]); raw['variables']=[]; raw['task']['variables']=[]
    for p in controls:
        field=p.native_control['field']; intent=copy.deepcopy(original['intent'])
        intent.update(id=field,name=field,semantic_key=p.rule_id,minimum=p.default_value-0.0001,
                      maximum=p.default_value+0.0001,initial_value=p.default_value,unit=p.unit)
        variable=copy.deepcopy(original); variable.update(intent=intent,mapping_id=None)
        variable['binding'].update(variable_id=field,classification='DIRECT',
            selected_capability_id='direct.'+p.rule_id+'.v1',candidate_parameter_ids=[p.key])
        raw['variables'].append(variable); raw['task']['variables'].append(intent)
    actual_profile=profile(); actual_profile['case_sha256']=adapter['case_sha256']
    experiment=compile_resolved_experiment(template,actual_profile,raw,registry,'http://localhost:18000/mcp')
    assert len(experiment.native_spec.parameters)==4
    assert experiment.native_spec.execution_contract['position_task_id']==adapter['task_id']
    code=build_design_point_code(experiment.native_spec,experiment.native_spec.design_points[0])
    assert code.index('__vp_position_node.read_input_file(')<code.index('hybrid_initialize()')
    assert "__vp_payload['native_position_evidence']" in code
    result={'parameters':values,'status':'completed','objective_value':1,
            'convergence':{'required':False,'passed':True},'reports':{},'constraints':[]}
    gate=evaluate_result_gate(experiment.semantic_spec,result)
    assert not next(c for c in gate.checks if c['name']=='native_position_array_integrity')['passed']
    result['native_position_evidence']=[{'adapter_sha256':adapter['adapter_sha256'],
        'passed':True,'native_model_valid':True,'protected_state_unchanged':True,
        'geometry_mapping':{'passed':True},'parameter_vector':values,
        'case_sha256':adapter['case_sha256'],'task_id':adapter['task_id']}]
    gate=evaluate_result_gate(experiment.semantic_spec,result)
    assert next(c for c in gate.checks if c['name']=='native_position_array_integrity')['passed']
    with pytest.raises(PermissionError,match='different runtime Task'):
        compile_resolved_experiment(template,actual_profile,raw,registry,'http://localhost:18000/mcp',task_id='stale')
    result['native_position_evidence'][0]['task_id']='stale'
    gate=evaluate_result_gate(experiment.semantic_spec,result)
    assert not next(c for c in gate.checks if c['name']=='native_position_array_integrity')['passed']
    raw['variables'].pop(); raw['task']['variables'].pop()
    with pytest.raises(ValueError,match='four linked'):
        compile_resolved_experiment(template,actual_profile,raw,registry,'http://localhost:18000/mcp')
