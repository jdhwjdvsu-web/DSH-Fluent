"""Offline end-to-end module contracts, never native CFD evidence."""
import copy
import hashlib
import numpy as np
import pytest
import test_m3_native_tagging as existing
from dsh_fluent import perforated_wall_position as pw, position_qualification as pq
from dsh_fluent.pre_simulation.native_hole_tags import DECOMPOSED

original_fixture=existing.fixture

def combined_fixture(folder):
    a,values,holes,proof=original_fixture(folder)
    a['qualification']['geometry_rule_version']=pw.NATIVE_DECOMPOSITION_RULE_VERSION
    proof['schema']=pw.NATIVE_DECOMPOSITION_RULE_VERSION
    proof['native_source']['provenance']=DECOMPOSED
    sides={}
    for side,zone,endpoint,sign,key in [('injection',109,'point1',1,'injection_thread'),
            ('extraction',110,'point2_or_vector',-1,'extraction_thread')]:
        faces=[]
        for i,h in enumerate(holes):
            center=np.asarray(h[endpoint]);axis=np.asarray(h['point2_or_vector'])-h['point1']
            normal=axis/np.linalg.norm(axis)
            u=np.cross(normal,[0.,0.,1.]);u=u/np.linalg.norm(u)*.00002
            v=np.cross(normal,u)
            fid=zone*10000+i+1
            faces.append(dict(face_id=fid,wall_zone_id=zone,native_tag_value=sign,
                native_geometry_verified=True,centroid=center.tolist(),normal=normal.tolist(),
                polygon=[(center+x*u+y*v).tolist() for x,y in [(-1,-1),(1,-1),(1,1),(-1,1)]]))
            proof['holes'][i]['sides'][side]['face_ids']=[fid]
        sides[side]=dict(faces=faces,wall_zone_id=zone,wall=a['state'][key],
            binding=copy.deepcopy(a['native_evidence_binding']),
            identity_method='BIJECTIVE_POLYGON_TO_BOUND_CASE_FACE_ID',
            complete_native_marked_face_set=True,geometry_join_bijective=True)
    proof['combined_native_sides']=sides
    a.pop('adapter_sha256');a['adapter_sha256']=pw.digest(a)
    return a,values,holes,proof

def test_full_geometry_module_recomputes_combined_associations(tmp_path):
    a,_,holes,proof=combined_fixture(tmp_path)
    pw.validate_adapter(a)
    result=pw.geometry_gate(a,holes,proof)
    assert result['provenance']==DECOMPOSED
    assert result['geometry_rule_version']==pw.NATIVE_DECOMPOSITION_RULE_VERSION
    assert len(result['independent_decomposition_sha256'])==64

@pytest.mark.parametrize('mutation',['direct_claim','scope_drift','claimed_face','unassigned',
    'duplicate','unknown_join','unknown_marking','wrong_wall','wrong_readback'])
def test_full_geometry_module_rejects_untrusted_or_incomplete_evidence(tmp_path,mutation):
    a,_,holes,p=combined_fixture(tmp_path)
    side=p['combined_native_sides']['injection']
    if mutation=='direct_claim':p['native_source']['provenance']='DIRECT_NATIVE_PER_HOLE'
    if mutation=='scope_drift':side['binding']['session_id']='FOREIGN'
    if mutation=='claimed_face':p['holes'][0]['sides']['injection']['face_ids']=[999999]
    if mutation=='unassigned':
        f=copy.deepcopy(side['faces'][0]);f['face_id']=999999;f['centroid']=[100,100,100]
        f['polygon']=[[100,100,100],[101,100,100],[101,101,100],[100,101,100]];side['faces'].append(f)
    if mutation=='duplicate':side['faces'].append(copy.deepcopy(side['faces'][0]))
    if mutation=='unknown_join':side['geometry_join_bijective']='UNKNOWN'
    if mutation=='unknown_marking':side['faces'][0]['native_tag_value']=None
    if mutation=='wrong_wall':side['wall']='FOREIGN'
    if mutation=='wrong_readback':p['holes'][0]['native_readback']['point1'][0]+=.01
    with pytest.raises(ValueError):pw.geometry_gate(a,holes,p)

def test_combined_admission_needs_server_registry_and_rechecks_contents(tmp_path,monkeypatch):
    def adapted(folder):
        a,v,h,p=combined_fixture(folder)
        case_sha=hashlib.sha256(b'OFFLINE_SYNTHETIC_NOT_A_FLUENT_CASE').hexdigest()
        a['case_sha256']=case_sha;a['native_evidence_binding']['case_sha256']=case_sha
        p['binding']['case_sha256']=case_sha
        for side in p['combined_native_sides'].values():side['binding']=copy.deepcopy(p['binding'])
        a.pop('adapter_sha256');a['adapter_sha256']=pw.digest(a)
        return a,v,h,p
    monkeypatch.setattr(existing,'fixture',adapted)
    folder,a,registry,profile=existing.artifacts(tmp_path)
    with pytest.raises(ValueError,match='Server-owned'):
        pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=a['task_id'])
    admitted=pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=a['task_id'],trusted_native_receipts=registry)
    assert admitted['adapter']['qualification']['geometry_rule_version']==pw.NATIVE_DECOMPOSITION_RULE_VERSION
    assert admitted['solver_executed_by_qualification'] is False
    (folder/'native_tagging.json').write_text('{}')
    with pytest.raises(ValueError):
        pq.admit(folder,allowed_root=tmp_path,profile=profile,task_id=a['task_id'],trusted_native_receipts=registry)

def test_combined_write_remains_closed_without_current_session_collector(tmp_path):
    a,v,_,_=combined_fixture(tmp_path)
    with pytest.raises(ValueError,match='collector required'):
        pw.apply_candidate(None,a,v,tmp_path/'no-write',task_id=a['task_id'],case_sha256=a['case_sha256'])
    assert not (tmp_path/'no-write').exists()
