"""Synthetic Case topology + live-shaped arrays. No actual Fluent instance."""
import copy,json,subprocess
from pathlib import Path
import numpy as np
import pytest
from test_m3_report_fidelity import owned
from dsh_fluent.pre_simulation.native_hole_tags import join_native_tagged_faces,position_native_decomposition
from dsh_simulation_agent.capability_unlock.authorization import sha

@pytest.fixture
def data():
    holes=[dict(point1=[i*.01,0,0],point2_or_vector=[i*.01,0,1],diameter=.002) for i in range(35)]
    surfaces={};catalog={};topology={}
    for wall,zone,z,sign,start in [('wall-liner',109,0,1,1000),('wall-liner-cold',110,1,-1,2000)]:
        vertices=[];faces=[];centroids=[]
        for i in range(36):
            x=i*.01;ids=list(range(len(vertices),len(vertices)+4));faces.append(ids)
            vertices.extend([[x-.0002,-.0002,z],[x+.0002,-.0002,z],[x+.0002,.0002,z],[x-.0002,.0002,z]])
            centroids.append([x,0,z])
        topology[zone]=dict(vertices=vertices,faces=faces,start=start)
        surfaces[wall]=dict(vertices=vertices,connectivity=list(reversed(faces)),
            tagged_face_values=list(reversed([sign]*35+[0])),centroids=list(reversed(centroids)),
            normals=[[0,0,1]]*36,field='tagged-face')
        catalog[wall]={'zone_id':zone}
    class Mesh:
        def get_surface_names(self):return ['wall-liner','wall-liner-cold']
        def get_surface_ids(self):return [109,110]
        def get_vertices(self,zone):return np.asarray(topology[zone]['vertices']).reshape(-1)
        def get_connectivity(self,zone):return np.asarray([x for f in topology[zone]['faces'] for x in [len(f),*f]])
        def get_surface_locs(self,zone):return topology[zone]['start'],topology[zone]['start']+35
    return Mesh(),surfaces,catalog,holes,topology

def test_geometry_join_not_native_row_order_and_complete_35_hole_proof(data):
    mesh,samples,walls,holes,_=data
    sides=join_native_tagged_faces(mesh,samples,walls)
    assert sides['injection']['faces'][0]['face_id']==1035
    assert {x['face_id'] for x in sides['extraction']['faces']}==set(range(2001,2036))
    proof=position_native_decomposition(holes,sides,context=dict(source_api='OFFLINE_ONLY',
        runtime_generation='OFFLINE',case_digest='a'*64,export_digest='b'*64))
    assert all(x['verified_holes']==35 for x in proof['sides'].values())
    assert not proof['cfd_authorized']

@pytest.mark.parametrize('mutation',['wrong_wall','missing_values','wrong_sign','nan','bool_tag','field_name',
    'bad_indices','duplicate_native_face','moved_vertex','duplicate_case_vertex','case_range','bad_normal','centroid'])
def test_identity_drift_ambiguity_coverage_and_invalid_geometry_reject(data,mutation):
    mesh,samples,walls,holes,topology=data;r=samples['wall-liner']
    if mutation=='wrong_wall':walls['wall-liner']['zone_id']=999
    if mutation=='missing_values':r['tagged_face_values'].pop()
    if mutation=='wrong_sign':r['tagged_face_values'][1]=-1
    if mutation=='nan':r['tagged_face_values'][1]=float('nan')
    if mutation=='bool_tag':r['tagged_face_values'][1]=True
    if mutation=='field_name':r['field']='temperature'
    if mutation=='bad_indices':r['connectivity'][1][0]=99999
    if mutation=='duplicate_native_face':r['connectivity'][2]=r['connectivity'][1]
    if mutation=='moved_vertex':
        # Decouple raw observation from synthetic file vertices.
        r['vertices']=copy.deepcopy(r['vertices']);r['vertices'][r['connectivity'][1][0]][0]+=.0001
    if mutation=='duplicate_case_vertex':topology[109]['vertices'].append(copy.deepcopy(topology[109]['vertices'][0]))
    if mutation=='case_range':topology[109]['faces'].pop()
    if mutation=='bad_normal':r['normals'][1]=[1,0,0]
    if mutation=='centroid':r['centroids'][1]=[10,10,10]
    with pytest.raises(ValueError):join_native_tagged_faces(mesh,samples,walls)

def test_real_file_only_reader_subprocess_and_server_registry(owned,data,tmp_path):
    _,samples,walls,holes,topology=data
    python=Path(r'D:\dsh-fluent\.venv-fluent\Scripts\python.exe')
    assert python.exists(),'Installed file-reader runtime required for this offline module test'
    case=tmp_path/'OFFLINE_MESH_ONLY.cas.h5'
    generate='''import sys,json,h5py,numpy as np
t=json.load(sys.stdin)
with h5py.File(sys.argv[1],"w") as h:
    m=h.create_group("meshes/1");f=m.create_group("faces");z=f.create_group("zoneTopology")
    z["id"]=[109,110];z["name"]=np.array([b"wall-liner;wall-liner-cold"])
    z["minId"]=[1,37];z["maxId"]=[36,72]
    verts=[];nodes=[];sizes=[]
    for zone in ["109","110"]:
        base=len(verts);verts+=t[zone]["vertices"]
        for face in t[zone]["faces"]:sizes.append(len(face));nodes.extend([base+i+1 for i in face])
    f.create_group("nodes/1")["nodes"]=nodes;f["nodes/1"]["nnodes"]=sizes
    m.create_group("nodes/coords")["1"]=verts
'''
    child=subprocess.run([str(python),'-I','-B','-c',generate,str(case)],input=json.dumps(topology),
        text=True,capture_output=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert child.returncode==0,child.stderr
    owned.root=Path(__file__).parents[1];owned.python=python
    owned.gateway.generation=('fixture-epoch',1,1)
    model={'model_setup':{'injection':[{'holes_setup':{'injection_hole':holes}}]}}
    raw=tmp_path/'OFFLINE_RAW.json';raw.write_text('{}')
    owned.host=lambda _:dict(value=model,evidence=str(raw),sha256=sha(raw))
    binding=dict(task_id=owned.task,session_id=owned.session,case_sha256=sha(case),code_sha256='c'*64,
        generation=list(owned.gateway.generation),resource_sha256={'case':sha(case)})
    result=owned._associate_native_faces(dict(surface_samples=samples,walls=walls,native_definition=model),
        {'case':case},binding,dict(evidence=str(raw),sha256=sha(raw)))
    assert result['verified_holes_per_side']=={'injection':35,'extraction':35}
    assert result['association_sha256'] in owned.native_marking_records
    record=json.loads(Path(result['association_path']).read_text())
    assert record['sides']['injection']['source_face_range_1based']==[1,36]
    assert record['sides']['extraction']['source_face_range_1based']==[37,72]
    assert not result['cfd_authorized']
