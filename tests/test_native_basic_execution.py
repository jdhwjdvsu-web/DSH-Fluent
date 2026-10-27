"""OFFLINE ONLY. Real modules, synthetic receipts; never a Fluent validation."""
import ast
import copy
import hashlib
import importlib.util
import json
import math
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from dsh_fluent import perforated_wall_position as pw
from dsh_fluent.position_qualification import admit_basic
from dsh_fluent.codegen import build_design_point_code
from dsh_fluent.spec import DesignPointSpec
from dsh_simulation_agent.capability_unlock.native import OwnedNative
from dsh_simulation_agent.capability_unlock.resources import sha
from dsh_simulation_agent.capability_unlock.execution import ExecutionBroker


@pytest.fixture
def basic(tmp_path):
    spec=importlib.util.spec_from_file_location('synthetic_position_fixture',Path(__file__).parent/'fluent/test_perforated_wall_position.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    a,meshes,values=module.fixture(tmp_path,7,5)
    g=a['state'];g['injection_thread']='wall-liner';g['extraction_thread']='wall-liner-cold'
    a['model_state']['model_setup']['injection'][0]=g
    a['surface']='wall-liner'
    a['source_text']=a['source_text'].replace('arbitrary-wall','wall-liner').replace('other-wall','wall-liner-cold')
    scaled=copy.deepcopy(g['holes_setup']['injection_hole'])
    for h in scaled:
        for key in ('point1','point2_or_vector'):h[key]=[x*.05 for x in h[key]]
    a['source_text']=pw.render_candidate(a,scaled)
    g['holes_setup']['injection_hole']=scaled
    for side,radius in [('injection',.05),('extraction',.055)]:
        vertices=[];faces=[];normals=[]
        for iz in range(13):
            for j in range(31):
                theta=-.15+j*.01;vertices.append([radius*math.cos(theta),radius*math.sin(theta),-.006+iz*.001])
        for iz in range(12):
            for j in range(30):
                i=iz*31+j;faces.append([i,i+1,i+32,i+31]);normals.append([math.cos(-.15+(j+.5)*.01),math.sin(-.15+(j+.5)*.01),0])
        meshes[side]=dict(vertices=vertices,faces=faces,normals=normals)
    case=tmp_path/'OFFLINE_ONLY.cas.h5';case.write_bytes(b'NOT_REAL_FLUENT')
    source=tmp_path/'input.txt';source.write_bytes(a['source_text'].encode())
    model=a['model_state']
    setup={'models':{'energy':{'enabled':True},'species':{'model':{'option':'none'}}},
        'boundary_conditions':{'wall':{'wall-liner':{},'wall-liner-cold':{}},'perforated_wall':model,
            'periodic':{'periodic-a':{},'periodic-b':{}},
            'mass_flow_inlet':{'inlet':{}},'pressure_outlet':{'outlet':{}}},
        'cell_zone_conditions':{'fluid':{'fluid':{}}}}
    v={'model':model,'setup':setup,'native_model_on':True,'native_model_valid':[True],
       'data_valid':True,'temperature_unit':{'unit_name':'K','scale_factor':1,'offset':0},'errors':[],
       'reports':{},'pressure':101325.,'numerics':{'methods':{},'controls':{},'monitor.residual':{}},
       'surfaces':{}}
    v['boundary_inventory']=[{'name':name,'type':kind,'definition':definition}
        for kind,items in setup['boundary_conditions'].items() if kind!='perforated_wall'
        for name,definition in items.items()]
    for wall,side,sign in [('wall-liner','injection',1),('wall-liner-cold','extraction',-1)]:
        mesh=meshes[side];v['surfaces'][wall]={**mesh,'tagged_face_values':[sign]*len(mesh['faces'])}
    n=OwnedNative(tmp_path,tmp_path,tmp_path,Path('OFFLINE_PYTHON_NOT_EXECUTED'))
    n.task='offline-task';n.session='offline-session'
    gateway=NS(generation=('OFFLINE_EPOCH',1,1,1),endpoint='http://127.0.0.1:1/mcp')
    n.require=lambda *args:gateway
    def host(code):
        raw={'code':code,'task':n.task,'session':n.session,'case_sha256':sha(case),'mutates_model':False,
             'result':{'status':'ok','stdout':'UNLOCK_RESULT='+json.dumps(v)}}
        p=tmp_path/('offline-'+hashlib.sha256(code.encode()).hexdigest()+'.json');p.write_text(json.dumps(raw))
        return dict(value=v,evidence=str(p),sha256=sha(p))
    n.host=host
    resources=dict(case=str(case),input=str(source))
    result=n.basic_snapshot(resources=resources,code_identity='a'*64,context_id='OFFLINE_NOT_APPROVAL')
    values={p['key'].split('native_position_',1)[1].rsplit('_',1)[0]:p['default_value'] for p in result['parameters']}
    entry=n.basic_records[result['snapshot_id']]
    admitted=admit_basic(entry['folder'],allowed_root=tmp_path,task_id=n.task,session_id=n.session,
        code_sha256='a'*64,generation=gateway.generation,trusted_receipts=entry['hashes'])
    return n,result,entry,admitted,values,resources,v


def test_real_collector_and_admission_unknown_enhanced_is_not_mapping_pass(basic):
    n,r,e,a,values,resources,v=basic
    assert r['native_basic_validation']=='PASS'
    assert a['solver_executed'] is False and a['per_hole_mapping_verification']=='NOT_VERIFIED'
    assert len(r['parameters'])==4 and r['enhanced_geometry_analysis']=='UNKNOWN'
    assert a['adapter']['state']['holes_setup']['injection_hole']==v['model']['model_setup']['injection'][0]['holes_setup']['injection_hole']
    from dsh_fluent.metric_catalog import resolve_metrics
    net=next(m for m in resolve_metrics(a['profile']['signature']) if m.source=='complete_native_external_boundary_inventory')
    assert {'periodic-a','periodic-b'}<=set(net.locations)


def test_missing_periodic_cannot_claim_complete_external_inventory(basic,tmp_path):
    n,r,e,a,values,resources,v=basic
    folder=Path(e['folder']);path=folder/'profile.json';p=json.loads(path.read_text())
    p['signature']['boundaries']=[b for b in p['signature']['boundaries'] if b['type']!='periodic']
    path.write_text(json.dumps(p));hashes={**e['hashes'],'profile.json':sha(path)}
    with pytest.raises(ValueError,match='COMPLETE_NATIVE_BOUNDARY'):
        admit_basic(folder,allowed_root=tmp_path,task_id=n.task,session_id=n.session,
            code_sha256='a'*64,generation=n.require().generation,trusted_receipts=hashes)


@pytest.mark.parametrize('mutation',['task','session','code','generation','hash','raw','case','kelvin','native_unknown','tags','missing_face','raw_sha','path'])
def test_admission_rejects_missing_identity_native_or_receipt(basic,mutation,tmp_path):
    n,r,e,a,values,resources,v=basic
    kw=dict(allowed_root=tmp_path,task_id=n.task,session_id=n.session,code_sha256='a'*64,generation=n.require().generation,
            trusted_receipts=copy.deepcopy(e['hashes']))
    folder=Path(e['folder'])
    if mutation in {'task','session','code'}:kw[{'task':'task_id','session':'session_id','code':'code_sha256'}[mutation]]='FOREIGN'
    elif mutation=='generation':kw['generation']=('OLD',0,0,0)
    elif mutation=='hash':kw['trusted_receipts']['native-raw.json']='f'*64
    elif mutation=='case':Path(resources['case']).write_bytes(b'CHANGED_OFFLINE')
    elif mutation=='path':kw['allowed_root']=folder
    elif mutation=='raw_sha':
        p=folder/'native-basic.json';x=json.loads(p.read_text());x['raw_receipt_sha256']='f'*64;p.write_text(json.dumps(x));kw['trusted_receipts'][p.name]=sha(p)
    else:
        p=folder/'native-raw.json';x=json.loads(p.read_text());d=json.loads(x['result']['stdout'].split('=',1)[1])
        if mutation=='raw':x['mutates_model']=True
        elif mutation=='kelvin':d['temperature_unit']['unit_name']='C'
        elif mutation=='native_unknown':d['native_model_valid']=[None]
        elif mutation=='tags':d['surfaces']['wall-liner']['tagged_face_values'][0]=-1
        elif mutation=='missing_face':d['surfaces']['wall-liner']['tagged_face_values'].pop()
        x['result']['stdout']='UNLOCK_RESULT='+json.dumps(d);p.write_text(json.dumps(x));kw['trusted_receipts'][p.name]=sha(p)
        receipt=folder/'native-basic.json';z=json.loads(receipt.read_text());z['raw_receipt_sha256']=sha(p);z['binding']['raw_receipt_sha256']=sha(p);receipt.write_text(json.dumps(z));kw['trusted_receipts'][receipt.name]=sha(receipt)
    with pytest.raises((ValueError,KeyError)):admit_basic(folder,**kw)


def test_baseline_is_noop_candidate_import_only_and_post_init_before_iterate(basic):
    n,r,e,a,values,resources,v=basic
    adapter=a['adapter'];out=adapter['artifact_directory']
    lines=pw.basic_update_lines(adapter,values,task_id=n.task,case_sha256=sha(resources['case']),output_dir=out)
    assert not any('read_input_file(' in x for x in lines) and not Path(out).exists()
    changed={**values,'axial_shift':.0001}
    lines=pw.basic_update_lines(adapter,changed,task_id=n.task,case_sha256=sha(resources['case']),output_dir=out)
    assert sum('read_input_file(' in x for x in lines)==1 and len(list(Path(out).glob('*.txt')))==1
    ast.parse('\n'.join(lines));ast.parse('\n'.join(pw.basic_pre_solve_lines()))
    assert 'UNKNOWN' in '\n'.join(lines) and 'geometry_mapping' not in '\n'.join(lines)


def test_compiler_stage_real_contract_and_runtime_code(basic,tmp_path,monkeypatch):
    n,r,e,a,values,resources,v=basic
    events=[];current=dict(session_id=n.session,stopped=False)
    controller=NS(root=tmp_path,workspace=tmp_path,resources=lambda _:resources,code_identity=lambda:'a'*64,native=n,
        app=NS(state=NS(store=NS(task=lambda _:current,event=lambda *args:events.append(args)))))
    broker=ExecutionBroker(controller);monkeypatch.setattr(broker,'_worker_endpoint',lambda:'http://127.0.0.1:18831/mcp')
    mean=next(m for m in r['metrics'] if m['report_type']=='surface-areaavg' and m['field_name']=='temperature' and m['locations']==('wall-liner',))
    maximum=next(m for m in r['metrics'] if m['report_type']=='surface-facetmax' and m['locations']==('wall-liner',))
    proposal={'research_question':'OFFLINE synthetic baseline and candidate',
        'variables':[{'id':p['key'].split('native_position_',1)[1].rsplit('_',1)[0],
             'name':p['label'],'semantic_key':p['rule_id'],'unit':p['unit'],'initial_value':p['default_value'],
             'minimum':p['default_value']-.0002 if not p['key'].split('native_position_',1)[1].startswith(('axial_pitch','circumferential_pitch')) else p['default_value']*.9,
             'maximum':p['default_value']+.0002 if not p['key'].split('native_position_',1)[1].startswith(('axial_pitch','circumferential_pitch')) else p['default_value']*1.1} for p in r['parameters']],
        'objective':{'semantic_metric':'static temperature','metric_key':mean['key'],'direction':'minimize','aggregation':'area-weighted','location':'wall-liner','unit':'K'},
        'diagnostic_metric_keys':[maximum['key']],
        'solver_requirements':{'initialization':'hybrid','iterations':10,'residual_thresholds':{'continuity':.001},'mass_balance_required':True},
        'termination':{'max_trials':2,'max_wall_time_seconds':120}}
    from offline_scientific_reviews import fixture_reviews
    fixture_reviews(controller,n.task,n.session,{'proposal':proposal,'bindings':{}})
    plan=broker.compile_basic(n.task,n.session,r['snapshot_id'],proposal,{**values,'axial_shift':.0001},120)
    assert plan['evaluations']==2 and plan['iterations']==20 and plan['status']=='QUALIFIED'
    _,experiment,registry=broker.plans[plan['id']]
    assert not hasattr(experiment,"execution_approval") and experiment.native_spec.connection.job_endpoint.endswith('18831/mcp')
    native=experiment.native_spec
    code=build_design_point_code(native,DesignPointSpec(name='baseline',values=native.design_points[0].values))
    assert 'read_input_file(' not in code
    assert code.index('hybrid_initialize()')<code.index('NATIVE_BASIC_TAG_STATE_INVALID')<code.index('.iterate(')
    ast.parse(code)
    with pytest.raises(ValueError,match='OUTSIDE_APPROVED_FIXED_PAIR'):
        build_design_point_code(native,DesignPointSpec(name='UNAPPROVED',values=native.design_points[0].values))
    # Exercise the unchanged whole Gate, not just AST or a fabricated flag.
    from dsh_fluent.validity import evaluate_result_gate
    descriptor=a['adapter']
    record=dict(policy=pw.BASIC_POLICY,adapter_sha256=descriptor['adapter_sha256'],
        task_id=n.task,session_id=n.session,case_sha256=sha(resources['case']),source_binding=descriptor['native_evidence_binding'],
        parameter_vector=values,point_pair_readback_verified=True,native_model_valid=True,
        protected_state_unchanged=True,native_basic_validation='PASS',native_readback=descriptor['model_state'],
        enhanced_geometry_analysis='UNKNOWN',per_hole_mapping_verification='NOT_VERIFIED',
        temperature_unit={'unit_name':'K','scale_factor':1,'offset':0},
        tagged_face_summary={wall:{'faces':2,'marked_faces':1} for wall in ['wall-liner','wall-liner-cold']},
        tagged_face_values={'wall-liner':[0,1],'wall-liner-cold':[0,-1]})
    reports={m.name:{'value':300 if m.kind=='surface' else 1,'unit':'K' if m.kind=='surface' else 'kg/s'} for m in native.reports}
    reports[native.optimization.native_mass_balance_report]['value']=0
    row=dict(status='completed',objective_value=300.,reports=reports,mass_flow_in=1.,mass_flow_out=1.,
        native_command_errors=[],native_position_evidence=[record],parameters=native.design_points[0].values,
        convergence={'required':True,'passed':True},residuals={'continuity':.0001})
    gate=evaluate_result_gate(native,row)
    assert gate.passed,gate.reasons
    for mutation in ['wrong_coordinate','wrong_tag','fake_pass','wrong_binding','bad_convergence','bad_mass']:
        bad=copy.deepcopy(row);r=bad['native_position_evidence'][0]
        if mutation=='wrong_coordinate':r['native_readback']['model_setup']['injection'][0]['holes_setup']['injection_hole'][0]['point1'][2]+=.01
        elif mutation=='wrong_tag':r['tagged_face_values']['wall-liner'][0]=-1
        elif mutation=='fake_pass':r['native_basic_validation']='UNKNOWN'
        elif mutation=='wrong_binding':r['source_binding']['session_id']='FOREIGN'
        elif mutation=='bad_convergence':bad['convergence']['passed']=False
        elif mutation=='bad_mass':bad['reports'][native.optimization.native_mass_balance_report]['value']=1.
        assert not evaluate_result_gate(native,bad).passed,mutation


@pytest.mark.parametrize('failure',['tags','native_valid','data_invalid','readback_drift'])
def test_native_pre_main_failure_prevents_iterate(basic,failure):
    n,r,e,a,values,resources,v=basic
    record={'group_index':0,'native_readback':a['adapter']['model_state']}
    native_state=copy.deepcopy(record['native_readback'])
    if failure=='readback_drift':native_state['model_setup']['urf']+=.1
    fields=NS(is_data_valid=lambda:failure!='data_invalid',get_field_data=lambda req:{
        'wall-liner':__import__('numpy').array([0,-1] if failure=='tags' else [0,1]),
        'wall-liner-cold':__import__('numpy').array([0,-1])})
    solver=NS(rp_vars=lambda key:([False] if failure=='native_valid' else [True]) if key.endswith('valid?') else True,
        fields=NS(field_data=fields),settings=NS(setup=NS(general=NS(units_settings=NS(units={'temperature':NS(get_state=lambda:dict(unit_name='K',scale_factor=1,offset=0))})),
            boundary_conditions=NS(perforated_wall=NS(get_state=lambda:native_state)))))
    called=[]
    code='\n'.join(pw.basic_pre_solve_lines())+'\niterate()'
    with pytest.raises(ValueError,match='NATIVE_BASIC_'):
        exec(code,dict(solver=solver,math=math,__vp_native_position_evidence=[record],iterate=lambda:called.append(True)))
    assert called==[]


def test_dedicated_worker_not_agent_endpoint(tmp_path):
    broker=ExecutionBroker(NS(root=tmp_path/'source',workspace=tmp_path))
    with pytest.raises(FileNotFoundError):broker._worker_endpoint()
