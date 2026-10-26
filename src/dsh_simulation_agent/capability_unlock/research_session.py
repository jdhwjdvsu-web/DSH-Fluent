"""Bounded research-session contract and trusted native mutation verification.

Generated adapters use these capabilities through P4 mediation, never run_code.
The supplied input.txt is reference material only; live axes are authoritative.
"""
import copy
import math
from pathlib import Path
from .resources import BeforeMutationError, digest, sha
from ..p4.native import save

CASE_SHA = '1ce730faf097cb3d07cf4b3a7342abb848223e01b04d2dfcdb71040946560cae'


def contract():
    return {
        'kind': 'NativeGeometryContract', 'version': 1,
        'instance': {'ownership':'NEW_DEDICATED_INSTANCE_ONLY','version':'26.1','cores':2},
        'expected_case_sha256': CASE_SHA,
        'objective': {'name':'wall_liner_avg_temp','surface':'wall-liner','type':'surface-areaavg','field':'temperature','unit':'K'},
        'holes': {'count':35,'diameter_m':0.002,'cd':0.4,'method':'Point-Point',
                  'injection':'wall-liner','extraction':'wall-liner-cold',
                  'max_changed_holes':1,'max_translation_norm_m':0.0001,
                  'indices':[0,34],'preserve_axis_direction_and_length':True},
        'operation_limits': {'hole_axis_apply':1,'objective_create':2,'save_reload':2,'connect':2,'adapter_test':8},
        'input_policy':'LIVE_NATIVE_BACKUP_FIRST; NEVER_IMPORT_EXTERNAL_INPUT',
        'sandbox':'EXISTING_P3_APPCONTAINER_NO_NETWORK_NO_HOST_FILES',
        'solver_iterations':0,
    }




def native_input(model):
    """Lossless round-trip of supported native axes, not the stale source file."""
    from dsh_fluent.perforated_wall_position import match_input
    setup=model['model_setup']
    lines=[str(setup['ninjections']),repr(setup['urf'])]
    for group in setup['injection']:
        lines += [group['injection_thread'],'coupled '+group['extraction_thread'],
                  'discrete point-point ext-discrete','dynamic incompressible',
                  '% x1 y1 z1 x2 y2 z2 diameter cd']
        holes=group['holes_setup']['injection_hole']; dynamics=group['dynamic_setup']['dynamic_injection']
        if len(holes)!=len(dynamics):raise ValueError('NATIVE_DYNAMIC_COUNT_MISMATCH')
        for h,d in zip(holes,dynamics):
            lines.append(' '.join(repr(v) for v in h['point1']+h['point2_or_vector']+[h['diameter'],d['cd']]))
    text='\n'.join(lines)+'\n'
    match_input(text,model)
    return text


def verify_native(model, scope):
    if model['model_setup']['ninjections']!=1 or len(model['model_setup']['injection'])!=1:
        raise ValueError('EXACTLY_ONE_APPROVED_WALL_PAIR_REQUIRED')
    g=model['model_setup']['injection'][0]; h=scope['holes']
    if (g['injection_hole_count']!=h['count'] or len(g['holes_setup']['injection_hole'])!=h['count']
        or g['injection_thread']!=h['injection'] or g['extraction_thread']!=h['extraction']
        or g['holes_setup']['method']!=h['method']):
        raise ValueError('NATIVE_HOLE_SCOPE_MISMATCH')
    if any(x['diameter']!=h['diameter_m'] for x in g['holes_setup']['injection_hole']) or any(x['cd']!=h['cd'] for x in g['dynamic_setup']['dynamic_injection']):
        raise ValueError('NATIVE_DIAMETER_OR_CD_MISMATCH')
    native_input(model)
    return g


def snapshot(native):
    return native.host('import json\ns=solver.settings\n'
        'v={"setup":s.setup.get_state(),"reports":s.solution.report_definitions.get_state()}\n'
        'for key,node in [("methods",s.solution.methods),("controls",s.solution.controls),("residual",s.solution.monitor.residual)]:\n'
        '    v[key]={"active":node.is_active(),"state":node.get_state() if node.is_active() else None}\n'
        'print("UNLOCK_RESULT="+json.dumps(v))\n')['value']


def inspect(native, output, scope):
    result=native.host('import json\nprint("UNLOCK_RESULT="+json.dumps(solver.settings.setup.boundary_conditions.perforated_wall.get_state()))\n')
    model=result['value']; verify_native(model,scope)
    output=Path(output); output.mkdir(parents=True,exist_ok=True)
    save(output/'native-axes.json',{'native':model,'receipt':result,'task':native.task,'session':native.session})
    text=native_input(model)
    with (output/'native-axes.txt').open('x',encoding='ascii') as f:f.write(text)
    return {'definition':model,'baseline_sha256':digest(model),'backup':str(output/'native-axes.json'),
            'backup_sha256':sha(output/'native-axes.json'),'native_input_backup':str(output/'native-axes.txt'),
            'source':'CURRENT_NATIVE_DEFINITION','external_input_applied':False,'hole_count':35}


def candidate(model, index, translation, scope):
    group=verify_native(model,scope)
    if type(index) is not int or not scope['holes']['indices'][0]<=index<=scope['holes']['indices'][1]:
        raise ValueError('HOLE_INDEX_OUTSIDE_APPROVED_SCOPE')
    if len(translation)!=3 or any(type(x) not in (int,float) or not math.isfinite(x) for x in translation):
        raise ValueError('FINITE_SI_TRANSLATION_REQUIRED')
    norm=math.sqrt(sum(x*x for x in translation))
    if not 1e-9<norm<=scope['holes']['max_translation_norm_m']:
        raise ValueError('TRANSLATION_OUTSIDE_APPROVED_DOMAIN')
    holes=copy.deepcopy(group['holes_setup']['injection_hole'])
    for key in ('point1','point2_or_vector'):
        holes[index][key]=[a+b for a,b in zip(holes[index][key],translation)]
    return holes


def apply_axis(native, output, scope, baseline_sha256, index, translation):
    from dsh_fluent.perforated_wall_position import (discover,geometry_gate,render_candidate,
        position_readback_matches,protected_model,changed_position_identities)
    from .proxy import SolverProxy
    # Everything in this block is read-only, so validation failures are recoverable.
    try:
        backup=inspect(native,output,scope); model=backup['definition']
        if digest(model)!=baseline_sha256:raise ValueError('NATIVE_BASELINE_CHANGED_REINSPECT')
        holes=candidate(model,index,translation,scope)
        solver=SolverProxy(native); group=model['model_setup']['injection'][0]
        meshes={side:solver.mesh(group[key]) for side,key in [('injection','injection_thread'),('extraction','extraction_thread')]}
        adapter,meshes,_=discover(solver,native_input(model),native.gateway.case_sha,native.task,meshes=meshes)
        geometry=geometry_gate(adapter,holes,meshes)
        text=render_candidate(adapter,holes)
        before=snapshot(native)
        if before['setup']['boundary_conditions']['perforated_wall']!=model:raise ValueError('NATIVE_BASELINE_CHANGED_REINSPECT')
        path=Path(output)/'candidate-native-axes.txt'
        with path.open('x',encoding='ascii') as f:f.write(text)
        save(Path(output)/'before-protected-state.json',before)
    except Exception as exc:
        raise BeforeMutationError(str(exc)) from exc
    # After dispatch, any error is uncertain and stops the entire execution session.
    node=solver.settings.setup.boundary_conditions.perforated_wall
    node.read_input_file(file_name=str(path))
    applied=node.get_state()
    if applied['setup_method']!=model['setup_method']:node.setup_method.set_state(model['setup_method'])
    after=snapshot(native); actual=after['setup']['boundary_conditions']['perforated_wall']
    got=actual['model_setup']['injection'][0]['holes_setup']['injection_hole']
    if not position_readback_matches(got,holes) or not protected_model(actual,adapter):
        raise ValueError('NATIVE_AXIS_OR_PROTECTED_PERFORATED_READBACK_FAILED')
    normalized=copy.deepcopy(after); normalized['setup']['boundary_conditions']['perforated_wall']=model
    if normalized!=before:raise ValueError('UNAPPROVED_CONDITION_CHANGED')
    valid=solver.rp_vars('perforated/model-setup-valid?')
    if solver.rp_vars('perforated/model-on?') is not True or not valid or valid[0] is not True:
        raise ValueError('NATIVE_PERFORATED_MAPPING_INVALID')
    changed=changed_position_identities(got,group['holes_setup']['injection_hole'])
    if changed!=[index]:raise ValueError('EXACTLY_ONE_SELECTED_HOLE_CHANGE_REQUIRED')
    result={'passed':True,'changed_indices':changed,'translation_m':translation,'native_readback':actual,
            'geometry':geometry,'protected_conditions_unchanged':True,'baseline_backup':backup['backup'],
            'native_mapping_valid':True,'tagged_face_per_hole':'NOT_VERIFIED','iterations':0}
    save(Path(output)/'axis-readback.json',result)
    return {k:v for k,v in result.items() if k!='geometry'}|{'geometry_pass':True,'evidence':str(Path(output)/'axis-readback.json')}
