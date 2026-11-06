"""Read-only replay of zero-iteration receipts/HDF; never imports a solver client.

Run with the existing Fluent Python (h5py), not by starting Fluent.
"""
import argparse
import ast
import hashlib
import json
from pathlib import Path

import h5py
import numpy as np


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify(folder,identity,profile):
    answer={'scope':'ZERO_ITERATION_API_ONLY_NOT_JOB_FINAL','job_id':None,
            'actual_added_iterations':0,'scientific_gate':'NOT_RUN',
            'diagnostic_status':'EVIDENCE_INCOMPLETE','requests':[],'files':{}}
    for path in sorted(folder.glob('request-*.json')):
        code=json.loads(path.read_text(encoding='utf8'))['code']
        forbidden={'iterate','calculate','hybrid_initialize','standard_initialize','dual_time_iterate','execute_commands'}
        calls={n.func.attr for n in ast.walk(ast.parse(code)) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute)}
        assert not calls&forbidden, 'NONZERO_SOLVER_CALL_IN_TECHNICAL_VALIDATION'
        answer['requests'].append({'path':str(path.resolve()),'sha256':sha(path),'iteration_calls':0})
    receipt=json.loads((folder/'response-01.json').read_text(encoding='utf8'))
    assert receipt['ok'] and sha(receipt['evidence'])==receipt['sha256']
    value=receipt['value'];answer['courant']=value['courant']
    assert value['courant']['initial_courant']==1. and value['courant']['pseudo_courant']==.5
    answer['native_receipt']={'path':receipt['evidence'],'sha256':receipt['sha256']}
    answer['response']={'path':str((folder/'response-01.json').resolve()),'sha256':sha(folder/'response-01.json')}
    copy=folder/'copy'
    for kind,name in [('case','input.cas.h5'),('data','input.dat.h5')]:
        assert sha(copy/name)==identity[kind]['sha256']==sha(identity[kind]['path'])
    answer['input_identity']=identity
    answer['physical_field_comparison']={}
    with h5py.File(copy/'input.dat.h5') as source,h5py.File(copy/'capture-zero/final.dat.h5') as saved:
        for name in ['SV_T','SV_H']:
            key=f'results/1/phase-1/cells/{name}/1';a=source[key];b=saved[key]
            assert all(np.array_equal(a.attrs[k],b.attrs[k]) for k in ['minId','maxId'])
            equal=bool(np.array_equal(a[:],b[:]))
            answer['physical_field_comparison'][name]={'count':len(a),'same_global_id_range':True,
                'exactly_equal':equal,'max_abs_change':float(np.max(abs(a[:]-b[:])))}
            assert equal,'PHYSICAL_FIELD_CHANGED'
    for name in ['input.cas.h5','input.dat.h5','capture-zero/final.cas.h5','capture-zero/final.dat.h5']:
        path=copy/name;answer['files'][name]={'path':str(path.resolve()),'sha256':sha(path),'bytes':path.stat().st_size}
    snapshot=value['native_field_snapshot'];answer['units']=snapshot['units']
    with h5py.File(copy/'input.cas.h5') as case:
        topology=case['meshes/1/faces/zoneTopology'];names=topology['name'][0].decode().split(';')
        face_zones={name:{key:int(topology[key][i]) for key in ['id','c0','c1','shadowZoneId','minId','maxId']} for i,name in enumerate(names)}
        answer['outlets']=[]
        for row in snapshot['outlets']:
            zone=face_zones[row['name']];assert zone['c0']==1 and zone['c1']==0 and zone['id']==row['zone_id']
            assert abs(sum(row['raw_face_mass'])+row['native_mass_report'])<1e-12
            area=np.array(row['raw_face_area_vectors']).reshape(-1,3)
            answer['outlets'].append({**{key:row[key] for key in ['name','zone_id','face_count','mass_out','mass_in','native_mass_report','static_enthalpy_out','static_enthalpy_in','postprocessing_max_abs_difference_J_kg']},
                'topology':zone,'native_area_vector_sum_m2':area.sum(axis=0).tolist(),
                'mass_qualification':'API_QUALIFIED_KG_S_OUTWARD_POSITIVE',
                'enthalpy_qualification':'STORED_STATIC_PRODUCT_ONLY; SOLVER_ENERGY_FLUX_UNQUALIFIED'})
        answer['heater_walls']=[]
        for row in snapshot['heater_walls']:
            zone=face_zones[row['name']];shadow=face_zones[row['shadow_excluded']]
            assert zone['c0']==2 and zone['shadowZoneId']==shadow['id'] and zone['id']==row['zone_id']
            answer['heater_walls'].append({**{key:row[key] for key in ['name','shadow_excluded','neighbor_kind','outward_heat_rate','area_m2','area_average_heat_flux','shadow_pair_imbalance_W']},'topology':zone})
    answer['hotspots']=snapshot['hotspots']
    answer['field_cadence']=profile['field_cadence']
    answer['temperature_file_iteration_rows']='NOT_TESTED_AT_ZERO_ITERATIONS'
    answer['real_extension_append']='NOT_TESTED_AT_ZERO_ITERATIONS'
    closed=json.loads((folder/'CLOSED.json').read_text(encoding='utf8'))
    assert closed['resource_released'] and not closed.get('cleanup_unconfirmed')
    answer['resource_released']=True
    return answer


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);p.add_argument('--identity',required=True,type=Path);p.add_argument('--profile',required=True,type=Path)
    args=p.parse_args();result=verify(args.folder,json.loads(args.identity.read_text(encoding='utf8')),json.loads(args.profile.read_text(encoding='utf8')))
    target=args.folder/'VERIFICATION.json';target.write_text(json.dumps(result,indent=2,ensure_ascii=False),encoding='utf8')
    print(json.dumps({'verification':str(target.resolve()),'courant':result['courant'],'physical_field_comparison':result['physical_field_comparison'],'diagnostic_status':result['diagnostic_status']},indent=2))
