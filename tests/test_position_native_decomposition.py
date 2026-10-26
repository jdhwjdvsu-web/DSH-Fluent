"""Synthetic native-tag sets; this file never contacts Fluent or claims real qualification."""
import copy
import pytest
from dsh_fluent.pre_simulation.native_hole_tags import position_native_decomposition,DECOMPOSED

CONTEXT=dict(source_api='OFFLINE_FIXTURE',runtime_generation='OFFLINE',case_digest='a'*64,export_digest='b'*64)

@pytest.fixture
def inputs():
    holes=[{'point1':[i*.01,0.,0.],'point2_or_vector':[i*.01,0.,1.],'diameter':.002} for i in range(35)]
    sides={}
    for side,zone,z,sign in [('injection',109,0.,1),('extraction',110,1.,-1)]:
        faces=[]
        for i,h in enumerate(holes):
            x=h['point1'][0]
            for j,offset in enumerate([-.0002,.0002]):
                faces.append(dict(face_id=zone*1000+i*2+j,wall_zone_id=zone,native_tag_value=sign,
                    native_geometry_verified=True,centroid=[x+offset,0,z],normal=[0,0,1],
                    polygon=[[x+offset-.0001,-.0001,z],[x+offset+.0001,-.0001,z],
                             [x+offset+.0001,.0001,z],[x+offset-.0001,.0001,z]]))
        sides[side]=dict(faces=faces,wall_zone_id=zone,identity_method='BIJECTIVE_POLYGON_TO_BOUND_CASE_FACE_ID',
            complete_native_marked_face_set=True,geometry_join_bijective=True)
    return holes,sides

def test_position_only_35_both_sides_and_multiple_faces_not_angle_gate(inputs):
    holes,sides=inputs
    result=position_native_decomposition(holes,sides,context=CONTEXT)
    assert result['passed'] and result['provenance']==DECOMPOSED and not result['solver_executed']
    assert all(v['verified_holes']==35 and v['native_face_count']==70 for v in result['sides'].values())
    reordered=copy.deepcopy(sides)
    for s in reordered.values():s['faces'].reverse()
    other=position_native_decomposition(list(reversed(holes)),reordered,context=CONTEXT)
    for side in sides:
        a={r['hole_id']:set(r['tagged_face_ids']) for r in result['sides'][side]['records']}
        b={r['hole_id']:set(r['tagged_face_ids']) for r in other['sides'][side]['records']}
        assert a==b

@pytest.mark.parametrize('mutation',['missing_hole','duplicated_hole','wrong_diameter','missing_side','empty_side',
    'unknown_identity','unknown_coverage','unknown_join','array_index','duplicate_face','wrong_sign','wrong_wall',
    'missing_footprint','unassigned_tag','ambiguous','geometry_unknown','bad_polygon','overlap_sides'])
def test_incomplete_unknown_ambiguous_and_forged_inputs_rejected(inputs,mutation):
    holes,sides=inputs;faces=sides['injection']['faces']
    if mutation=='missing_hole':holes.pop()
    if mutation=='duplicated_hole':holes[1]=holes[0]
    if mutation=='wrong_diameter':holes[0]['diameter']=.003
    if mutation=='missing_side':sides.pop('extraction')
    if mutation=='empty_side':sides['extraction']['faces']=[]
    if mutation=='unknown_identity':sides['injection']['identity_method']='UNKNOWN'
    if mutation=='unknown_coverage':sides['injection']['complete_native_marked_face_set']='PASS'
    if mutation=='unknown_join':sides['injection']['geometry_join_bijective']=1
    if mutation=='array_index':faces[0]['face_id']=0
    if mutation=='duplicate_face':faces[1]['face_id']=faces[0]['face_id']
    if mutation=='wrong_sign':faces[0]['native_tag_value']=-1
    if mutation=='wrong_wall':faces[0]['wall_zone_id']=999
    if mutation=='missing_footprint':del faces[:2]
    if mutation=='unassigned_tag':
        faces[0]['polygon']=[[100,0,0],[101,0,0],[101,1,0],[100,1,0]];faces[0]['centroid']=[100.5,.5,0]
    if mutation=='ambiguous':holes[1]['point1'][0]=.0001;holes[1]['point2_or_vector'][0]=.0001
    if mutation=='geometry_unknown':faces[0]['native_geometry_verified']='PASS'
    if mutation=='bad_polygon':faces[0]['polygon'][0][2]=.001
    if mutation=='overlap_sides':sides['extraction']['faces'][0]['face_id']=faces[0]['face_id']
    with pytest.raises(ValueError):position_native_decomposition(holes,sides,context=CONTEXT)
