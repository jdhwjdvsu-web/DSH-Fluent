"""Read-only saved-field adapter. Input snapshots are never current-Job history."""
import hashlib
from pathlib import Path
from .diagnostic_evidence import split_transport


def field_values(group,ids):
    values={}
    for dataset in group.values():
        first=int(dataset.attrs['minId'][0]);last=int(dataset.attrs['maxId'][0])
        selected=[n for n in ids if first<=n<=last]
        if not selected:continue
        raw=dataset[()]
        for n in selected:
            if n in values:raise ValueError('OVERLAPPING_NATIVE_PARTITIONS')
            values[n]=float(raw[n-first])
    if set(values)!=set(ids):raise ValueError('MISSING_NATIVE_FACE_FIELD')
    return [values[n] for n in ids]


def saved_outlets(case,data,*,case_sha256,data_sha256,surfaces,positive_direction,scope):
    import h5py
    if scope not in {'LOADED_INPUT_ONLY','JOB_FINAL_SNAPSHOT'}:raise ValueError('EXPLICIT_FIELD_SCOPE_REQUIRED')
    for path,expected in [(case,case_sha256),(data,data_sha256)]:
        if hashlib.sha256(Path(path).read_bytes()).hexdigest()!=expected:raise ValueError('SNAPSHOT_HASH_MISMATCH')
    result={'scope':scope,'history':False,'source_case_sha256':case_sha256,'source_data_sha256':data_sha256,'outlets':[],
            'units_status':'NATIVE_STORAGE_UNITS_REQUIRE_API_QUALIFICATION','coordinate_status':'NOT_EXPORTED'}
    with h5py.File(case,'r') as mesh,h5py.File(data,'r') as fields:
        zones=mesh['meshes/1/faces/zoneTopology'];names=zones['name'][0].decode().split(';')
        for name in surfaces:
            if name not in names:raise ValueError('MISSING_APPROVED_SURFACE')
            i=names.index(name);ids=list(range(int(zones['minId'][i]),int(zones['maxId'][i])+1))
            base=fields['results/1/phase-1/faces']
            row={'surface':name,'zone_id':int(zones['id'][i]),'faces':len(ids),'status':'NOT_AVAILABLE'}
            try:
                mass=field_values(base['SV_FLUX'],ids);enthalpy=field_values(base['SV_H'],ids)
                row.update(status='READ_FROM_NATIVE_SNAPSHOT',raw_storage_directional=split_transport(mass,enthalpy,positive_direction=positive_direction))
            except (KeyError,ValueError) as error:row['reason']=str(error)
            result['outlets'].append(row)
    return result
