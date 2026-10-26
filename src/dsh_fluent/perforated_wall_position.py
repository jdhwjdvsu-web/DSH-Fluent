"""Discrete Point-Point array positions, via Fluent's formal input-file command.

No model names, hole counts, search domains or solver policies are inferred here.
Only mesh-verified concentric cylindrical surfaces are supported in v1. Candidate
mapping is checked before importing and before any Runner initialization/solve.
"""
from __future__ import annotations

import copy
import hashlib
import inspect
import json
import math
from pathlib import Path
import re

import numpy as np

KIND = 'perforated_wall_position.v1'
FIELDS = ('axial_shift', 'axial_pitch', 'circumferential_shift', 'circumferential_pitch')
GEOMETRY_RULE_VERSION = 'mesh_certified_cylinder_local_frame.v2'
NATIVE_TAGGING_RULE_VERSION = 'fluent_native_tagging.v1'
NATIVE_DECOMPOSITION_RULE_VERSION = 'fluent_native_tagging_decomposed.v1'
NATIVE_RULES = {NATIVE_TAGGING_RULE_VERSION, NATIVE_DECOMPOSITION_RULE_VERSION}
BASIC_POLICY = 'FLUENT_NATIVE_BASIC.v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False).encode()).hexdigest()


def native_mesh(solver, surface):
    from ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest, SurfaceDataType
    request = SurfaceFieldDataRequest(surfaces=[surface], data_types=[
        SurfaceDataType.Vertices, SurfaceDataType.FacesConnectivity,
        SurfaceDataType.FacesCentroid, SurfaceDataType.FacesNormal])
    data = solver.fields.field_data.get_field_data(request)[surface]
    vertices = data.vertices.reshape((-1, 3)).tolist()
    faces = [f.tolist() for f in data.connectivity]
    if not faces or len(faces) > 200000 or len(vertices) > 400000:
        raise ValueError('Empty or oversized native position mesh')
    return {'vertices': vertices, 'faces': faces,
            'normals': data.face_normals.reshape((-1, 3)).tolist()}


def local_cylinder_patch(mesh, holes):
    """Evidence selection near original definitions, never a search-domain bound."""
    vertices=np.asarray(mesh['vertices']); endpoints=np.asarray([h[k] for h in holes for k in ('point1','point2_or_vector')])
    reach=4*max(h['diameter'] for h in holes)
    distance=np.full(len(vertices),np.inf)
    for point in endpoints:
        distance=np.minimum(distance,np.linalg.norm(vertices-point,axis=1))
    selected=[i for i,face in enumerate(mesh['faces']) if min(distance[face])<=reach]
    if len(selected)<12:
        raise ValueError('Insufficient native wall patch near original hole axes')
    ids=sorted({j for i in selected for j in mesh['faces'][i]}); mapping={old:new for new,old in enumerate(ids)}
    return {'vertices':vertices[ids].tolist(),
            'faces':[[mapping[j] for j in mesh['faces'][i]] for i in selected],
            'normals':[mesh['normals'][i] for i in selected]}


def cylinder_frame(mesh):
    """Fit axis from face normals, radius/centre from native vertices; fail closed."""
    vertices, normals = np.asarray(mesh['vertices']), np.asarray(mesh['normals'])
    if not np.isfinite(vertices).all() or not np.isfinite(normals).all():
        raise ValueError('Nonfinite mesh')
    lengths = np.linalg.norm(normals, axis=1)
    if np.any(lengths <= 0):
        raise ValueError('Degenerate wall normal')
    normals = normals / lengths[:, None]
    _, singular, vectors = np.linalg.svd(normals, full_matrices=False)
    if len(singular) != 3 or singular[1] < 0.01 * singular[0]:
        raise ValueError('Mesh is not an unambiguous cylindrical wall; normalized normal singular values='+repr(singular.tolist()))
    axis = vectors[-1]
    axis *= 1 if axis[np.argmax(np.abs(axis))] > 0 else -1
    seed = np.eye(3)[np.argmin(np.abs(axis))]
    e1 = seed - np.dot(seed, axis) * axis
    e1 /= np.linalg.norm(e1)
    e2 = np.cross(axis, e1)
    x, y = vertices @ e1, vertices @ e2
    matrix = np.column_stack([2*x, 2*y, np.ones(len(x))])
    if np.linalg.cond(matrix) > 1e8:
        raise ValueError('Cylinder fit is ill-conditioned')
    cx, cy, c = np.linalg.lstsq(matrix, x*x+y*y, rcond=None)[0]
    radius = math.sqrt(c+cx*cx+cy*cy)
    # Native mesh normals can be noisy or faceted. Use them only to seed a
    # five-parameter cylinder fit; vertices must independently support the fit.
    seed_axis=axis.copy(); seed_e1=e1.copy(); seed_e2=e2.copy()
    parameters=np.array([0.,0.,cx,cy,radius])
    def residuals(parameters):
        a=seed_axis+parameters[0]*seed_e1+parameters[1]*seed_e2; a/=np.linalg.norm(a)
        o=parameters[2]*seed_e1+parameters[3]*seed_e2
        p=vertices-o; radial=p-(p@a)[:,None]*a
        return np.linalg.norm(radial,axis=1)-parameters[4]
    for _ in range(40):
        r=residuals(parameters)
        jac=np.column_stack([(residuals(parameters+np.eye(5)[j]*1e-7)-r)/1e-7 for j in range(5)])
        if np.linalg.cond(jac)>1e8:
            raise ValueError('Local cylinder axis fit is ambiguous')
        step=np.linalg.lstsq(jac,-r,rcond=None)[0]
        parameters+=step
        if np.linalg.norm(step)<1e-11:
            break
    axis=seed_axis+parameters[0]*seed_e1+parameters[1]*seed_e2; axis/=np.linalg.norm(axis)
    origin=parameters[2]*seed_e1+parameters[3]*seed_e2; origin-=np.dot(origin,axis)*axis
    e1=seed-np.dot(seed,axis)*axis; e1/=np.linalg.norm(e1); e2=np.cross(axis,e1)
    radius=float(parameters[4]); residual=np.abs(residuals(parameters))
    if radius <= 0 or max(residual) > max(1e-8, radius*1e-4):
        raise ValueError('Wall is not a constant-radius cylinder')
    return {'axis': axis.tolist(), 'origin': origin.tolist(),
            'e1': e1.tolist(), 'e2': e2.tolist(), 'radius_m': radius,
            'fit_max_error_m': float(max(residual)),
            'axial_mesh_extent_m': [float(min(vertices@axis)), float(max(vertices@axis))],
            'source': 'native wall vertices and normals; not endpoint assumptions'}


def _clusters(values, tolerance):
    centres = []
    assignments = []
    for value in values:
        close = [i for i,c in enumerate(centres) if abs(value-c) <= tolerance]
        if len(close) > 1:
            raise ValueError('Ambiguous array grouping')
        if not close:
            centres.append(float(value))
            close = [len(centres)-1]
        assignments.append(close[0])
    order = sorted(range(len(centres)), key=lambda i: centres[i])
    return [centres[i] for i in order], [order.index(i) for i in assignments]


def array_layout(state, frame, expected_layout=None):
    if state.get('uniform') != 'Discrete' or state['holes_setup']['method'] != 'Point-Point':
        raise ValueError('Position v1 requires native Discrete Point-Point axes')
    holes = state['holes_setup']['injection_hole']
    if not 1 <= len(holes) <= 10000 or len(holes) != state['injection_hole_count']:
        raise ValueError('Hole count mismatch')
    points = np.asarray([h['point1'] for h in holes]) - frame['origin']
    axial = points @ np.asarray(frame['axis'])
    angles = np.arctan2(points @ np.asarray(frame['e2']), points @ np.asarray(frame['e1']))
    # Circular unwrapping around the observed mean, independent of file ordering.
    mean = math.atan2(float(np.sin(angles).mean()), float(np.cos(angles).mean()))
    angles = mean + (angles-mean+math.pi) % (2*math.pi)-math.pi
    rows, ri = _clusters(axial, max(1e-7,frame['fit_max_error_m']*4))
    columns, ci = _clusters(angles, max(1e-6,frame['fit_max_error_m']*4/frame['radius_m']))
    pairs = list(zip(ri,ci))
    if len(rows) < 2 or len(columns) < 2 or len(set(pairs)) != len(holes) or len(rows)*len(columns) != len(holes):
        raise ValueError('Not a complete multi-row multi-column array')
    if expected_layout and list(expected_layout) != [len(rows),len(columns)]:
        raise ValueError('Configured array layout does not match native geometry')
    return {'rows': len(rows), 'columns': len(columns), 'row_index': ri,
            'column_index': ci, 'axial_centres_m': rows, 'angular_centres_deg': np.degrees(columns).tolist(),
            'axial_pitch_m': float(np.mean(np.diff(rows))),
            'circumferential_pitch_deg': float(np.degrees(np.mean(np.diff(columns)))),
            'identity_order': list(range(len(holes))),
            'baseline_spacing_deviations_preserved': True}


def parse_input(text):
    """Parse the documented discrete dynamic incompressible/CD format, no names."""
    lines = text.splitlines(keepends=True)
    tokens = [(i,line.split('//',1)[0].strip()) for i,line in enumerate(lines)]
    tokens = [(i,s) for i,s in tokens if s]
    if len(tokens) < 7:
        raise ValueError('Invalid perforated-wall input file')
    count = int(tokens[0][1]); urf = float(tokens[1][1]); cursor = 2; groups = []
    for _ in range(count):
        surface = tokens[cursor][1]; coupling = tokens[cursor+1][1].split()
        mode = tokens[cursor+2][1].lower().split(); dynamic = tokens[cursor+3][1].lower().split()
        header = tokens[cursor+4][1].lower().split()
        if (len(coupling) != 2 or coupling[0].lower() != 'coupled'
                or mode != ['discrete','point-point','ext-discrete']
                or dynamic != ['dynamic','incompressible']
                or header != ['%','x1','y1','z1','x2','y2','z2','diameter','cd']):
            raise ValueError('Unsupported native input format/options; no lossy rewrite')
        cursor += 5; rows = []; indices = []
        while cursor < len(tokens):
            fields = tokens[cursor][1].split()
            try:
                values = [float(x) for x in fields]
            except ValueError:
                break
            if len(values) != 8 or not all(math.isfinite(x) for x in values) or values[6] <= 0 or values[7] <= 0:
                raise ValueError('Invalid candidate hole row')
            rows.append(values); indices.append(tokens[cursor][0]); cursor += 1
        if not rows:
            raise ValueError('Empty hole table')
        groups.append({'surface':surface, 'extraction':coupling[1], 'rows':rows, 'line_indices':indices})
    if cursor != len(tokens) or not 0 < urf <= 1:
        raise ValueError('Invalid input footer or relaxation')
    return {'group_count':count, 'urf':urf, 'groups':groups, 'lines':lines}


def match_input(text, model):
    parsed = parse_input(text)
    setup = model['model_setup']
    if len(setup['injection']) != parsed['group_count'] or setup['urf'] != parsed['urf']:
        raise ValueError('Input/native model group count or relaxation mismatch')
    for file_group, group in zip(parsed['groups'],setup['injection']):
        if (group['injection_thread'] != file_group['surface'] or group['extraction_thread'] != file_group['extraction']
                or group['uniform'] != 'Discrete' or group['holes_setup']['method'] != 'Point-Point'
                or group['static'] != 'Dynamic' or group['discrete_ext'] is not True
                or group['coupled'] is not True
                or group['formulation'] != 'Incompressible' or group['dynamic_setup']['method'] != 'Cd'):
            raise ValueError('Input/native options mismatch')
        holes = group['holes_setup']['injection_hole']; dynamic = group['dynamic_setup']['dynamic_injection']
        rows = [h['point1']+h['point2_or_vector']+[h['diameter'],d['cd']] for h,d in zip(holes,dynamic)]
        if rows != file_group['rows'] or len(rows) != group['injection_hole_count']:
            raise ValueError('Input/native complete hole definition mismatch')
    return parsed


def transform(adapter, values):
    if set(values) != set(FIELDS) or any(isinstance(x,bool) or not math.isfinite(float(x)) for x in values.values()):
        raise ValueError('Four finite position parameters are required together')
    if values['axial_pitch'] <= 0 or values['circumferential_pitch'] <= 0:
        raise ValueError('Pitch must be positive')
    layout = adapter['layout']; frame = adapter['frame']; holes = adapter['state']['holes_setup']['injection_hole']
    baseline = {'axial_shift':0.,'axial_pitch':layout['axial_pitch_m'],
                'circumferential_shift':0.,'circumferential_pitch':layout['circumferential_pitch_deg']}
    if values == baseline:
        return copy.deepcopy(holes)  # exact no-op, including decimal input roundoff
    axis = np.asarray(frame['axis']); origin = np.asarray(frame['origin']); result = []
    for i,hole in enumerate(holes):
        dz = values['axial_shift']+(layout['row_index'][i]-(layout['rows']-1)/2)*(values['axial_pitch']-baseline['axial_pitch'])
        angle = math.radians(values['circumferential_shift']+(layout['column_index'][i]-(layout['columns']-1)/2)*(values['circumferential_pitch']-baseline['circumferential_pitch']))
        def moved(point):
            p = np.asarray(point)-origin
            return (origin+p*math.cos(angle)+np.cross(axis,p)*math.sin(angle)+axis*np.dot(axis,p)*(1-math.cos(angle))+axis*dz).tolist()
        new = copy.deepcopy(hole)
        new['point1'], new['point2_or_vector'] = moved(hole['point1']), moved(hole['point2_or_vector'])
        result.append(new)
    return result


def render_candidate(adapter, holes):
    parsed = match_input(adapter['source_text'],adapter['model_state'])
    group = parsed['groups'][adapter['index']]
    if len(holes) != len(group['rows']):
        raise ValueError('Candidate hole count changed')
    if holes == adapter['state']['holes_setup']['injection_hole']:
        return adapter['source_text']
    lines = list(parsed['lines'])
    for i,hole in zip(group['line_indices'],holes):
        # Replace six coordinates only. Preserve all whitespace, comments, and
        # original diameter/CD tokens, headers, other pairs, and line endings.
        matches = list(re.finditer(r'\S+',lines[i].split('//',1)[0]))
        coords = hole['point1']+hole['point2_or_vector']; line = lines[i]
        for token,value in reversed(list(zip(matches[:6],coords))):
            line = line[:token.start()]+format(value,'.17g')+line[token.end():]
        lines[i] = line
    text = ''.join(lines); parse_input(text)
    return text


def _mesh_geometry(mesh):
    vertices = np.asarray(mesh['vertices']); triangles = []; boundary = {}
    unique_vertices, welded=np.unique(vertices,axis=0,return_inverse=True)
    for face in mesh['faces']:
        for j in range(len(face)):
            edge = tuple(sorted((int(welded[face[j]]),int(welded[face[(j+1)%len(face)]]))))
            boundary[edge] = boundary.get(edge,0)+1
        triangles.extend([[face[0],face[j],face[j+1]] for j in range(1,len(face)-1)])
    edges=[edge for edge,n in boundary.items() if n==1]
    if not edges or any(n>2 for n in boundary.values()):
        raise ValueError('Wall boundary topology is not verifiable')
    return (vertices[np.asarray(triangles,dtype=int)],
            unique_vertices[[e[0] for e in edges]],unique_vertices[[e[1] for e in edges]])


def _intersection(mesh, p, q, prepared=None, *, details=False):
    p = np.asarray(p); direction = np.asarray(q)-p
    tri,a,b = prepared if prepared is not None else _mesh_geometry(mesh)
    e1=tri[:,1]-tri[:,0]; e2=tri[:,2]-tri[:,0]
    h = np.cross(np.broadcast_to(direction,e2.shape),e2); det=np.einsum('ij,ij->i',e1,h)
    good = np.abs(det)>1e-15; inv=np.zeros(len(det)); inv[good]=1/det[good]
    s=p-tri[:,0]; u=inv*np.einsum('ij,ij->i',s,h); cross=np.cross(s,e1)
    v=inv*(cross@direction); t=inv*np.einsum('ij,ij->i',e2,cross)
    ids=np.where(good & (u>=-1e-9) & (v>=-1e-9) & (u+v<=1+1e-9))[0]
    if not len(ids) or max(t[ids])-min(t[ids])>1e-5:
        raise ValueError('Hole axis has no unique native polygon/wall intersection')
    index=ids[0]; normal=np.cross(e1[index],e2[index]); normal/=np.linalg.norm(normal)
    centre=p+float(np.mean(t[ids]))*direction
    axis=direction/np.linalg.norm(direction)
    # Actual circular bore cylinder vs boundary segment, not a bounding circle
    # of its elongated projected ellipse (which rejects safe oblique holes).
    ap=a-p; ap-=np.outer(ap@axis,axis)
    d=b-a; d-=np.outer(d@axis,axis)
    den=np.einsum('ij,ij->i',d,d)
    fraction=np.clip(-np.einsum('ij,ij->i',ap,d)/np.maximum(den,1e-30),0,1)
    clearance=float(np.min(np.linalg.norm(ap+fraction[:,None]*d,axis=1)))
    if details:
        ends=np.cumsum([len(face)-2 for face in mesh['faces']])
        face_ids=np.searchsorted(ends,ids,side='right').tolist()
        return centre,normal,clearance,{'triangle_indices':ids.tolist(),'face_indices':face_ids}
    return centre,normal,clearance


def _surface_cylinder(mesh, holes):
    try:
        patch=local_cylinder_patch(mesh,holes)
    except ValueError as exc:
        if 'Insufficient native wall patch' not in str(exc):
            raise
        patch=mesh  # Coarse synthetic/native meshes must still prove a cylinder.
    return cylinder_frame(patch)


def _cylinder_direction(mesh, frame, centre, direction, detail, footprint_radius, *, vertices=None):
    """Smooth normal only where native vertices certify the same cylinder.

    Polygon hits remain mandatory. Never extrapolate a cylinder into a cone,
    curved transition or unknown wall patch; keep the original fit tolerance.
    Check footprint-near vertices and every vertex of each intersected face.
    """
    vertices=np.asarray(mesh['vertices']) if vertices is None else vertices
    axis=np.asarray(frame['axis']); origin=np.asarray(frame['origin'])
    face_vertices={i for face in detail['face_indices'] for i in mesh['faces'][face]}
    nearby=np.where(np.linalg.norm(vertices-centre,axis=1)<=2*footprint_radius)[0]
    ids=sorted(face_vertices | set(nearby.tolist()))
    points=vertices[ids]-origin; radial=points-(points@axis)[:,None]*axis
    error=float(np.max(np.abs(np.linalg.norm(radial,axis=1)-frame['radius_m'])))
    tolerance=max(1e-8,frame['radius_m']*1e-4)
    if error>tolerance:
        raise ValueError('Candidate footprint is not on the mesh-certified cylindrical wall patch')
    normal=centre-origin; normal-=float(normal@axis)*axis; normal/=np.linalg.norm(normal)
    tangent=np.cross(axis,normal)
    components=[float(direction@normal),float(direction@tangent),float(direction@axis)]
    return components,normal,{'vertex_count':len(ids),'max_cylinder_vertex_error_m':error,
                              'cylinder_vertex_tolerance_m':tolerance,'frame':frame}


def geometry_gate(adapter, holes, meshes):
    """Native polygon hits + certified cylinder local direction, both walls."""
    if (adapter.get('qualification') or {}).get('geometry_rule_version') in NATIVE_RULES:
        return native_tagging_gate(adapter, holes, meshes)
    old=adapter['state']['holes_setup']['injection_hole']; evidence=[]
    if len(old)!=len(holes):
        raise ValueError('Hole count changed')
    for side in ('injection','extraction'):
        mesh=meshes[side]; centres=[]; radii=[]; records=[]
        prepared=_mesh_geometry(mesh)
        vertices=np.asarray(mesh['vertices'])
        frame=_surface_cylinder(mesh,old)
        reference=adapter['frame']; uncertainty=max(1e-6,4*(frame['fit_max_error_m']+reference['fit_max_error_m']))
        if (abs(float(np.dot(frame['axis'],reference['axis'])))<1-1e-9
                or np.linalg.norm(np.asarray(frame['origin'])-reference['origin'])>uncertainty):
            raise ValueError('Native wall cylinder is not coaxial with the qualified transform')
        for identity,(before,after) in enumerate(zip(old,holes)):
            c,n,clearance,detail=_intersection(mesh,after['point1'],after['point2_or_vector'],prepared,details=True)
            bc,bn,_,bdetail=_intersection(mesh,before['point1'],before['point2_or_vector'],prepared,details=True)
            d=np.asarray(after['point2_or_vector'])-after['point1']; bd=np.asarray(before['point2_or_vector'])-before['point1']
            length=np.linalg.norm(d); old_length=np.linalg.norm(bd)
            if not math.isclose(length,old_length,rel_tol=1e-10,abs_tol=1e-12) or after['diameter']!=before['diameter']:
                raise ValueError('Original local hole-axis direction/length/diameter not protected')
            # The old first-triangle normal jumps across fan triangles, even
            # inside one cylindrical polygon. Use the certified curved surface
            # frame for physical direction, retain facets as audit evidence.
            bp=after['diameter']/2
            components,smooth,certificate=_cylinder_direction(mesh,frame,c,d/length,detail,bp,vertices=vertices)
            bcomponents,bsmooth,_=_cylinder_direction(mesh,frame,bc,bd/old_length,bdetail,bp,vertices=vertices)
            dot=abs(components[0]); old_dot=abs(bcomponents[0])
            if max(abs(x-y) for x,y in zip(components,bcomponents))>1e-3:
                raise ValueError('Original local hole-axis direction/length/diameter not protected')
            if dot<=1e-5:
                raise ValueError('Grazing axis is not safely mappable')
            radius=after['diameter']/(2*dot)
            _,_,certificate=_cylinder_direction(mesh,frame,c,d/length,detail,radius,vertices=vertices)
            _cylinder_direction(mesh,frame,bc,bd/old_length,bdetail,after['diameter']/(2*old_dot),vertices=vertices)
            if clearance<=after['diameter']/2:
                raise ValueError(f'Hole footprint reaches native wall boundary: {side} identity {identity}')
            centres.append(c); radii.append(radius)
            records.append({'identity':identity,'intersection':c.tolist(),'axis_normal_cosine':dot,
                            'baseline_axis_normal_cosine':old_dot,'boundary_axis_clearance_m':clearance,
                            'conservative_footprint_radius_m':radius,
                            'local_direction_components':components,'baseline_local_direction_components':bcomponents,
                            'smooth_normal':smooth.tolist(),'baseline_smooth_normal':bsmooth.tolist(),
                            'facet_normal':n.tolist(),'baseline_facet_normal':bn.tolist(),
                            'facet_cosine_error':abs(abs(float(d/length@n))-abs(float(bd/old_length@bn))),
                            'polygon_hit':detail,'cylinder_certificate':certificate})
        for i in range(len(centres)):
            for j in range(i):
                if np.linalg.norm(centres[i]-centres[j]) <= radii[i]+radii[j]:
                    raise ValueError('Hole footprints overlap')
        evidence.append({'side':side,'hole_intersections':records,'mesh_sha256':digest(mesh)})
    return {'passed':True,'sides':evidence,'axis_normal_cosine_tolerance':1e-3,
            'geometry_rule_version':GEOMETRY_RULE_VERSION,
            'method':'native polygon hits; mesh-certified cylinder signed local frame; exact bore-axis/boundary-edge distance; conservative collision footprint circles',
            'endpoint_is_not_wall_intersection':True}


def discover(solver, source_text, case_sha256, task_id, expected_layout=None, index=0, meshes=None):
    model=solver.settings.setup.boundary_conditions.perforated_wall.get_state()
    match_input(source_text,model); state=model['model_setup']['injection'][index]
    meshes=meshes or {'injection':native_mesh(solver,state['injection_thread']),
                     'extraction':native_mesh(solver,state['extraction_thread'])}
    holes=state['holes_setup']['injection_hole']
    frame=cylinder_frame(local_cylinder_patch(meshes['injection'],holes))
    outer=cylinder_frame(local_cylinder_patch(meshes['extraction'],holes))
    frame['scope']='native cylindrical patch near original hole definitions; NOT approved position domain'
    uncertainty=max(1e-6,4*(frame['fit_max_error_m']+outer['fit_max_error_m']))
    if (abs(float(np.dot(frame['axis'],outer['axis'])))<1-1e-9
            or np.linalg.norm(np.asarray(frame['origin'])-outer['origin'])>uncertainty):
        raise ValueError('Coupled wall cylinders are not coaxial')
    layout=array_layout(state,frame,expected_layout)
    adapter={'kind':KIND,'index':index,'state':state,'model_state':model,'frame':frame,'layout':layout,
             'source_text':source_text,'source_input_sha256':hashlib.sha256(source_text.encode()).hexdigest(),
             'case_sha256':case_sha256,'task_id':task_id,'surface':state['injection_thread'],
             'mesh_sha256':{side:digest(mesh) for side,mesh in meshes.items()},
             'reference':'SI cylinder axial translation and rigid rotation about mesh-verified axis; circumferential units deg',
             'qualification':None}
    baseline=geometry_gate(adapter,state['holes_setup']['injection_hole'],meshes)
    return adapter,meshes,baseline


def validate_adapter(value, *, require_qualification=True):
    if not isinstance(value,dict) or value.get('kind')!=KIND:
        raise ValueError('Unsupported position adapter')
    required={'index','state','model_state','frame','layout','source_text','case_sha256','task_id','mesh_sha256','reference'}
    if not required <= set(value) or not value['task_id'] or not re.fullmatch('[0-9a-f]{64}',value['case_sha256']):
        raise ValueError('Position adapter execution identity is invalid')
    if value.get('adapter_sha256') != digest({k:v for k,v in value.items() if k!='adapter_sha256'}):
        raise ValueError('Position adapter/qualification identity changed')
    qualification=value.get('qualification') or {}
    if qualification.get('policy')==BASIC_POLICY:
        return validate_basic_adapter(value)
    if require_qualification and (qualification.get('nonzero_readback_pass') is not True or qualification.get('restore_pass') is not True or qualification.get('geometry_pass') is not True or qualification.get('scope')!='ZERO_ITERATION_NONZERO_IMPORT_AND_SOURCE_RELOAD'):
        raise ValueError('Position adapter lacks nonzero native qualification and recovery')
    if require_qualification and qualification.get('geometry_rule_version') not in {GEOMETRY_RULE_VERSION, *NATIVE_RULES}:
        raise ValueError('Position geometry policy changed; requires new native qualification and approval')
    if qualification.get('geometry_rule_version') in NATIVE_RULES:
        binding = value.get('native_evidence_binding') or {}
        if (binding.get('task_id') != value['task_id'] or binding.get('case_sha256') != value['case_sha256']
                or binding.get('source_input_sha256') != value.get('source_input_sha256')
                or not binding.get('session_id') or not binding.get('grant_id')
                or not binding.get('generation')
                or any(not re.fullmatch('[0-9a-f]{64}', str(binding.get(k, '')))
                       for k in ('code_sha256', 'resource_sha256', 'frame_sha256'))):
            raise ValueError('Trusted native tagging identity binding required')
    if hashlib.sha256(value['source_text'].encode()).hexdigest()!=value['source_input_sha256']:
        raise ValueError('Position source input changed')
    match_input(value['source_text'],value['model_state'])
    if array_layout(value['state'],value['frame'],[value['layout']['rows'],value['layout']['columns']])!=value['layout']:
        raise ValueError('Position layout changed')
    return copy.deepcopy(value)


def native_tagging_gate(adapter, holes, evidence):
    """Validate a normalized native receipt, never synthesize tags or mesh hits.

    This checks content only. The trusted admission service MUST additionally
    match its hash against the server-owned receipt registry. A self-authored
    JSON document, a total face count or model-valid boolean is not authority.
    No Fluent marker API is inferred or invoked by this validator.
    """
    binding = adapter.get('native_evidence_binding')
    rule=(adapter.get('qualification') or {}).get('geometry_rule_version')
    if rule not in NATIVE_RULES:raise ValueError('Unsupported native marking rule')
    old = adapter['state']['holes_setup']['injection_hole']
    state = adapter['state']
    if (not binding or adapter['model_state'].get('setup_method') != 'Manual Input'
            or state.get('uniform') != 'Discrete' or state['holes_setup'].get('method') != 'Point-Point'):
        raise ValueError('Native tagging requires a bound Manual Input Discrete Point-Point model')
    if (not isinstance(evidence, dict) or evidence.get('schema') != rule
            or evidence.get('binding') != binding or evidence.get('frame_sha256') != digest(adapter['frame'])
            or binding.get('frame_sha256') != digest(adapter['frame'])
            or evidence.get('target_holes_sha256') != digest(holes)
            or evidence.get('native_readback_sha256') != digest(holes)
            or evidence.get('native_model_valid') is not True
            or evidence.get('all_holes_marked') is not True
            or evidence.get('protected_conditions_unchanged') is not True
            or evidence.get('footprints_inside_target_walls') is not True
            or evidence.get('nonoverlapping_footprints') is not True):
        raise ValueError('Native tagging identity/completeness/protection evidence missing or UNKNOWN')
    source = evidence.get('native_source') or {}
    if (not source.get('api_path') or not source.get('semantics')
            or any(not re.fullmatch('[0-9a-f]{64}', str(source.get(k, '')))
                   for k in ('raw_receipt_sha256', 'schema_sha256', 'semantic_reference_sha256'))):
        raise ValueError('Native tagging requires traceable API, Schema and coverage semantics')
    rows = evidence.get('holes')
    if not isinstance(rows, list) or len(rows) != len(old) or len(holes) != len(old):
        raise ValueError('Native tagging hole identities incomplete')
    if any(not isinstance(r, dict) or type(r.get('identity')) is not int for r in rows) or [r['identity'] for r in rows] != list(range(len(old))):
        raise ValueError('Native tagging duplicate/missing/reordered hole identity')
    values = evidence.get('parameter_vector')
    if not isinstance(values, dict) or not position_readback_matches(holes, transform(adapter, values)):
        raise ValueError('Native tagging parameters do not produce the observed coordinates')
    for i, (before, after, row) in enumerate(zip(old, holes, rows)):
        if (after.get('diameter') != before['diameter']
                or set(after) != set(before)
                or any(after[k] != before[k] for k in before if k not in {'point1', 'point2_or_vector'})
                or row.get('point_pair_sha256') != digest([after['point1'], after['point2_or_vector']])
                or row.get('local_axis_relation_preserved') is not True):
            raise ValueError('Native tagging protected hole definition/direction mismatch')
        if not position_readback_matches([row.get('native_readback', {})], [after]):
            raise ValueError('Native tagging full Point-Point readback mismatch')
        for side, wall in [('injection', state['injection_thread']), ('extraction', state['extraction_thread'])]:
            tags = (row.get('sides') or {}).get(side) or {}
            faces = tags.get('face_ids')
            if (tags.get('wall') != wall or tags.get('status') != 'MARKED'
                    or not isinstance(faces, list) or not faces
                    or any(type(f) is not int or f < 0 for f in faces) or len(set(faces)) != len(faces)):
                raise ValueError(f'Native tagging target wall/face evidence invalid: {i} {side}')
        d = np.asarray(after['point2_or_vector']) - after['point1']
        bd = np.asarray(before['point2_or_vector']) - before['point1']
        if not np.isfinite(d).all() or abs(float(np.linalg.norm(d) - np.linalg.norm(bd))) > 1e-11:
            raise ValueError('Native tagging hole axis length changed')
    decomposition={}
    if rule==NATIVE_DECOMPOSITION_RULE_VERSION:
        from .pre_simulation.native_hole_tags import position_native_decomposition, DECOMPOSED
        if source.get('provenance')!=DECOMPOSED:
            raise ValueError('Combined native provenance must not claim DIRECT_NATIVE_PER_HOLE')
        context={'source_api':source['api_path'],'runtime_generation':digest(binding['generation']),
                 'case_digest':binding['case_sha256'],'export_digest':source['raw_receipt_sha256']}
        sides=evidence.get('combined_native_sides')
        if not isinstance(sides,dict):raise ValueError('Raw native combined faces required')
        for side,key in [('injection','injection_thread'),('extraction','extraction_thread')]:
            if (sides.get(side,{}).get('wall')!=state[key]
                    or sides[side].get('binding')!=binding):
                raise ValueError('Combined native side identity drift')
        proof=position_native_decomposition(holes,sides,context=context)
        for side in ('injection','extraction'):
            by_pair={r['hole_id']:r for r in proof['sides'][side]['records']}
            for hole,row in zip(holes,rows):
                from .pre_simulation.effusion import digest as definition_digest
                identity=definition_digest([hole['point1'],hole['point2_or_vector']])
                if set(row['sides'][side]['face_ids'])!=set(by_pair[identity]['tagged_face_ids']):
                    raise ValueError('Claimed per-hole faces differ from independent decomposition')
        decomposition={'provenance':DECOMPOSED,'independent_decomposition_sha256':digest(proof)}
    return {'passed': True, 'geometry_rule_version': rule,
            'native_tagging_sha256': digest(evidence), 'hole_count': len(rows),
            'method': ('Native marked faces independently associated to full Point-Point definitions' if decomposition else
                       'Fluent native all-hole marking plus complete Point-Point readback; no custom polygon mapping'),
            'binding': copy.deepcopy(binding), 'native_source': copy.deepcopy(source), **decomposition}


def protected_model(after, adapter):
    normalized=copy.deepcopy(after)
    target=normalized['model_setup']['injection'][adapter['index']]['holes_setup']['injection_hole']
    for hole,old in zip(target,adapter['state']['holes_setup']['injection_hole']):
        hole['point1']=old['point1']; hole['point2_or_vector']=old['point2_or_vector']
    return normalized == adapter['model_state']


def position_readback_matches(actual, wanted):
    if len(actual)!=len(wanted):
        return False
    for read,target in zip(actual,wanted):
        for key in ('point1','point2_or_vector'):
            if len(read.get(key,[]))!=3:
                return False
            for a,b in zip(read[key],target[key]):
                if isinstance(a,bool) or not math.isfinite(float(a)) or abs(a-b)>1e-11:
                    return False
    return True


def changed_position_identities(after, before, tolerance=1e-10):
    if len(after)!=len(before):
        raise ValueError('Hole identity count changed')
    return [i for i,(h,b) in enumerate(zip(after,before))
            if any(sum((x-y)**2 for x,y in zip(h[k],b[k]))**0.5>tolerance
                   for k in ('point1','point2_or_vector'))]


def _active_state(node):
    active=node.is_active()
    return {'active':active,'readback':node.get_state() if active else None,
            'scope':'native readback' if active else 'inactive before initialization; values not claimed read back'}


def _active_path(solver, path):
    node=solver.settings; visited=[]
    for part in path.split('.'):
        if hasattr(node,'is_active') and not node.is_active():
            return {'active':False,'inactive_parent':'.'.join(visited),
                    'readback':None,'scope':'inactive before initialization; values not claimed read back'}
        node=getattr(node,part); visited.append(part)
    return _active_state(node)


def apply_candidate(solver, adapter, values, output_dir, *, task_id, case_sha256, qualification_probe=False, meshes=None):
    validate_adapter(adapter, require_qualification=not qualification_probe)
    if (adapter.get('qualification') or {}).get('geometry_rule_version') in NATIVE_RULES:
        raise ValueError('Current-session Fluent native marking collector required before position write')
    if task_id!=adapter['task_id'] or case_sha256!=adapter['case_sha256']:
        raise ValueError('Position execution task/Case identity mismatch')
    node=solver.settings.setup.boundary_conditions.perforated_wall
    if node.get_state()!=adapter['model_state']:
        raise ValueError('Position native baseline changed since qualification/approval')
    before_setup=solver.settings.setup.get_state()
    before_methods=_active_path(solver,'solution.methods')
    before_controls=_active_path(solver,'solution.controls')
    before_residual=_active_path(solver,'solution.monitor.residual')
    meshes=meshes or {'injection':native_mesh(solver,adapter['state']['injection_thread']),
            'extraction':native_mesh(solver,adapter['state']['extraction_thread'])}
    if {side:digest(mesh) for side,mesh in meshes.items()}!=adapter['mesh_sha256']:
        raise ValueError('Native wall mesh changed since qualification')
    holes=transform(adapter,values); geometry=geometry_gate(adapter,holes,meshes)
    text=render_candidate(adapter,holes); candidate_sha=hashlib.sha256(text.encode()).hexdigest()
    folder=Path(output_dir).resolve(); folder.mkdir(parents=True,exist_ok=True)
    path=folder/('position-'+digest({'task':task_id,'case':case_sha256,'adapter':adapter['adapter_sha256'],'values':values,'candidate':candidate_sha})+'.txt')
    if path.exists() and path.read_bytes()!=text.encode():
        raise ValueError('Candidate artifact collision')
    if not path.exists():
        with path.open('xb') as stream:
            stream.write(text.encode())
    node.read_input_file(file_name=str(path))
    import_state=node.get_state()
    if import_state['setup_method']!=adapter['model_state']['setup_method']:
        node.setup_method.set_state(adapter['model_state']['setup_method'])
    after=node.get_state(); actual=after['model_setup']['injection'][adapter['index']]['holes_setup']['injection_hole']
    if not position_readback_matches(actual,holes):
        raise ValueError('Position native import/readback failed')
    if not protected_model(after,adapter):
        raise ValueError('Position import changed protected perforated-wall settings')
    normalized=solver.settings.setup.get_state()
    normalized['boundary_conditions']['perforated_wall']=before_setup['boundary_conditions']['perforated_wall']
    if (normalized!=before_setup or _active_path(solver,'solution.methods')!=before_methods
            or _active_path(solver,'solution.controls')!=before_controls
            or _active_path(solver,'solution.monitor.residual')!=before_residual):
        raise ValueError('Position import changed non-target model/numerical conditions')
    valid=solver.rp_vars('perforated/model-setup-valid?')
    model_valid=solver.rp_vars('perforated/model-on?') is True and len(valid)>adapter['index'] and valid[adapter['index']] is True
    if not model_valid:
        raise ValueError('Fluent native perforated-wall mapping is not valid')
    changed=changed_position_identities(actual,adapter['state']['holes_setup']['injection_hole'])
    evidence={'passed':True,'kind':KIND,'group_index':adapter['index'],'task_id':task_id,'case_sha256':case_sha256,
              'adapter_sha256':adapter['adapter_sha256'],'parameter_vector':values,'candidate_sha256':candidate_sha,
              'candidate_file':str(path),'native_readback':after,'hole_count':len(actual),'changed_identities':changed,
              'protected_state_unchanged':True,'native_model_valid':True,'geometry_mapping':geometry,
              'protected_numerical_readback_scope':{'methods':before_methods,'controls':before_controls,'residual':before_residual},
              'import_setup_method':import_state['setup_method'],'source_setup_method_restored':after['setup_method']}
    receipt=path.with_suffix('.json')
    if not receipt.exists():
        with receipt.open('x',encoding='utf-8') as stream:
            json.dump(evidence,stream,ensure_ascii=True,indent=2,allow_nan=False)
    return evidence


def parameters(signature):
    from .model_profile import UIParameter
    result=[]
    for adapter in signature.get('native_controls',{}).get('position_groups',[]):
        adapter=validate_adapter(adapter); layout=adapter['layout']; suffix=adapter['adapter_sha256'][:12]
        for field in FIELDS:
            default={'axial_shift':0.,'axial_pitch':layout['axial_pitch_m'],
                     'circumferential_shift':0.,'circumferential_pitch':layout['circumferential_pitch_deg']}[field]
            unit='deg' if field.startswith('circumferential') else 'm'
            result.append(UIParameter(key='native_position_'+field+'_'+suffix,label=adapter['surface']+' · '+field,
                category='perforated_wall_position',zone=adapter['surface'],
                collection_path='setup.boundary_conditions.perforated_wall',object_name=str(adapter['index']),
                property_path='model_setup.injection',unit=unit,hard_min=1e-12 if field.endswith('pitch') else -1e6,
                hard_max=1e6,recommended_min=None,recommended_max=None,default_value=default,step=0,
                description='原生双端点位置阵列适配；四变量须完整联动；数值软件保护限不是物理域，禁止据此提出范围；几何边界和执行预算必须另行审批；不是倾角/入口方向代理。',
                rule_id='perforated_wall_'+field,native_control={**adapter,'field':field}))
    return result


def update_lines(parameters, values, *, task_id, case_sha256, output_dir, qualification_probe=False):
    selected=[p for p in parameters if p.name in values and (p.native_control or {}).get('kind')==KIND]
    if not selected:
        return [],set()
    groups={}
    for p in selected:
        control=dict(p.native_control); field=control.pop('field'); validate_adapter(control,require_qualification=not qualification_probe)
        group=groups.setdefault(control['adapter_sha256'],{'adapter':control,'values':{},'names':{}})
        if field in group['values']:
            raise ValueError('Duplicate position component')
        group['values'][field]=float(values[p.name]); group['names'][p.name]=field
    # Geometry + artifact IO stay in the existing Runner/codegen client. The
    # native transaction uses only the unchanged MCP math/json import allowlist.
    lines=['import math','import json','__vp_native_position_evidence = []']
    for function in (position_readback_matches,changed_position_identities,_active_state,_active_path):
        lines.extend(inspect.getsource(function).splitlines())
    for group in groups.values():
        if set(group['values'])!=set(FIELDS):
            raise ValueError('Position requires all four linked components')
        adapter=group['adapter']
        if (adapter.get('qualification') or {}).get('policy')==BASIC_POLICY:
            lines.extend(basic_update_lines(adapter,group['values'],task_id=task_id,case_sha256=case_sha256,output_dir=output_dir))
            for name,field in group['names'].items():
                lines.append(f'__vp_applied[{name!r}] = {group["values"][field]!r}')
            continue
        if (adapter.get('qualification') or {}).get('geometry_rule_version') in NATIVE_RULES:
            raise ValueError('Current-session Fluent native marking collector required before Runner code generation')
        if task_id!=adapter['task_id'] or case_sha256!=adapter['case_sha256']:
            raise ValueError('Position execution task/Case identity mismatch')
        folder=Path(output_dir).resolve()
        if folder!=Path(adapter['artifact_directory']).resolve():
            raise ValueError('Position candidate output identity mismatch')
        meshes=json.loads((folder.parent/'native_meshes.json').read_text(encoding='utf-8'))
        if {side:digest(mesh) for side,mesh in meshes.items()}!=adapter['mesh_sha256']:
            raise ValueError('Bound native geometry evidence changed')
        targets=transform(adapter,group['values']); geometry=geometry_gate(adapter,targets,meshes)
        text=render_candidate(adapter,targets); sha=hashlib.sha256(text.encode()).hexdigest()
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/('position-'+digest({'task':task_id,'case':case_sha256,'adapter':adapter['adapter_sha256'],'values':group['values'],'candidate':sha})+'.txt')
        if path.exists() and path.read_bytes()!=text.encode():
            raise ValueError('Position candidate artifact changed')
        if not path.exists():
            with path.open('xb') as stream:
                stream.write(text.encode())
        receipt={'kind':KIND,'group_index':adapter['index'],'task_id':task_id,'case_sha256':case_sha256,
                 'adapter_sha256':adapter['adapter_sha256'],'parameter_vector':group['values'],
                 'candidate_sha256':sha,'candidate_file':str(path),'geometry_mapping':geometry,
                 'hole_count':len(targets)}
        lines.extend([
            f'__vp_position_adapter = {adapter!r}', f'__vp_position_targets = {targets!r}',
            f'__vp_position_receipt = {receipt!r}',
            '__vp_position_node = solver.settings.setup.boundary_conditions.perforated_wall',
            "if __vp_position_node.get_state() != __vp_position_adapter['model_state']:",
            "    raise ValueError('Position baseline changed since qualification/approval')",
            '__vp_position_before_setup = solver.settings.setup.get_state()',
            "__vp_position_numeric = {p:_active_path(solver,p) for p in ('solution.methods','solution.controls','solution.monitor.residual')}",
            f'__vp_position_node.read_input_file(file_name={str(path)!r})',
            '__vp_position_import = __vp_position_node.get_state()',
            "if __vp_position_import['setup_method'] != __vp_position_adapter['model_state']['setup_method']:",
            "    __vp_position_node.setup_method.set_state(__vp_position_adapter['model_state']['setup_method'])",
            '__vp_position_after = __vp_position_node.get_state()',
            "__vp_position_actual = __vp_position_after['model_setup']['injection'][__vp_position_adapter['index']]['holes_setup']['injection_hole']",
            'if not position_readback_matches(__vp_position_actual,__vp_position_targets):',
            "    raise ValueError('Position native import/readback failed')",
            '__vp_position_protected = json.loads(json.dumps(__vp_position_after))',
            "for __vp_h, __vp_b in zip(__vp_position_protected['model_setup']['injection'][__vp_position_adapter['index']]['holes_setup']['injection_hole'],__vp_position_adapter['state']['holes_setup']['injection_hole']):",
            "    __vp_h['point1'] = __vp_b['point1']",
            "    __vp_h['point2_or_vector'] = __vp_b['point2_or_vector']",
            "if __vp_position_protected != __vp_position_adapter['model_state']:",
            "    raise ValueError('Position import changed protected perforated-wall settings')",
            '__vp_position_after_setup = solver.settings.setup.get_state()',
            "__vp_position_after_setup['boundary_conditions']['perforated_wall'] = __vp_position_before_setup['boundary_conditions']['perforated_wall']",
            "if __vp_position_after_setup != __vp_position_before_setup or {p:_active_path(solver,p) for p in __vp_position_numeric} != __vp_position_numeric:",
            "    raise ValueError('Position import changed non-target model/numerical conditions')",
            "__vp_position_valid = solver.rp_vars('perforated/model-setup-valid?')",
            "if solver.rp_vars('perforated/model-on?') is not True or len(__vp_position_valid) <= __vp_position_adapter['index'] or __vp_position_valid[__vp_position_adapter['index']] is not True:",
            "    raise ValueError('Native perforated-wall mapping invalid after position import')",
            "__vp_position_receipt.update(passed=True,native_model_valid=True,protected_state_unchanged=True,native_readback=__vp_position_after,protected_numerical_readback_scope=__vp_position_numeric)",
            "__vp_position_receipt['changed_identities'] = changed_position_identities(__vp_position_actual,__vp_position_adapter['state']['holes_setup']['injection_hole'])",
            '__vp_native_position_evidence.append(__vp_position_receipt)',
        ])
        for name,field in group['names'].items():
            lines.append(f'__vp_applied[{name!r}] = {group["values"][field]!r}')
    return lines,{p.name for p in selected}


def validate_basic_adapter(value):
    """A prepared, bound execution contract, NOT a candidate mapping PASS."""
    a=copy.deepcopy(value);q=a.get('qualification') or {};b=a.get('native_evidence_binding') or {}
    if (q.get('policy')!=BASIC_POLICY or q.get('status')!='PREPARED_FOR_GUARDED_EXECUTION'
            or q.get('native_basic_source_pass') is not True
            or q.get('enhanced_geometry_analysis') not in {'PASS','WARNING','UNKNOWN'}
            or q.get('per_hole_mapping_verification')!='NOT_VERIFIED'
            or b.get('task_id')!=a['task_id'] or b.get('case_sha256')!=a['case_sha256']
            or not b.get('session_id') or not b.get('generation') or not b.get('grant_id')
            or any(not re.fullmatch('[0-9a-f]{64}',str(b.get(k,''))) for k in
                   ('code_sha256','resource_sha256','frame_sha256','raw_receipt_sha256'))
            or b['frame_sha256']!=digest(a['frame'])
            or a['layout']['rows']!=7 or a['layout']['columns']!=5
            or hashlib.sha256(a['source_text'].encode()).hexdigest()!=a.get('source_input_sha256')):
        raise ValueError('NATIVE_BASIC_PREPARED_CONTRACT_IDENTITY_REQUIRED')
    match_input(a['source_text'],a['model_state'])
    g=a['state'];holes=g['holes_setup']['injection_hole']
    if (a['model_state']['setup_method']!='Manual Input' or g['uniform']!='Discrete'
            or g['holes_setup']['method']!='Point-Point' or len(holes)!=35
            or g['injection_thread']!='wall-liner' or g['extraction_thread']!='wall-liner-cold'
            or any(h['diameter']!=.002 for h in holes)
            or any(d['cd']!=.4 for d in g['dynamic_setup']['dynamic_injection'])
            or array_layout(g,a['frame'],[7,5])!=a['layout']):
        raise ValueError('NATIVE_BASIC_35_HOLE_SOURCE_CONTRACT_MISMATCH')
    return a


def basic_update_lines(adapter, values, *, task_id, case_sha256, output_dir):
    """Bound import/readback only. The post-init native check is in codegen."""
    a=validate_adapter(adapter)
    if task_id!=a['task_id'] or case_sha256!=a['case_sha256']:
        raise ValueError('NATIVE_BASIC_TASK_CASE_MISMATCH')
    target=transform(a,values);baseline=position_readback_matches(target,a['state']['holes_setup']['injection_hole'])
    folder=Path(output_dir).resolve()
    if folder!=Path(a['artifact_directory']).resolve() or folder.is_symlink():
        raise ValueError('NATIVE_BASIC_OUTPUT_BINDING_MISMATCH')
    for cursor in (Path(output_dir).absolute(),*Path(output_dir).absolute().parents):
        if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(),'st_file_attributes',0)&0x400):
            raise ValueError('NATIVE_BASIC_CANDIDATE_REPARSE_REFUSED')
    candidate=None
    if not baseline:
        folder.mkdir(parents=True,exist_ok=True)
        text=render_candidate(a,target)
        candidate=folder/('native-basic-'+digest({'adapter':a['adapter_sha256'],'values':values})+'.txt')
        if candidate.exists() and candidate.read_bytes()!=text.encode():raise ValueError('NATIVE_BASIC_CANDIDATE_CHANGED')
        if not candidate.exists():
            with candidate.open('xb') as f:f.write(text.encode())
    lines=[f'__vp_position_adapter = {a!r}',f'__vp_position_targets = {target!r}',
        '__vp_position_node = solver.settings.setup.boundary_conditions.perforated_wall',
        '__vp_position_before_setup = solver.settings.setup.get_state()',
        "__vp_position_before_numeric = {p:_active_path(solver,p) for p in ('solution.methods','solution.controls','solution.monitor.residual')}",
        "if __vp_position_node.get_state() != __vp_position_adapter['model_state']:",
        "    raise ValueError('NATIVE_BASIC_BASELINE_STATE_MISMATCH')"]
    if candidate is not None:
        lines += [f'__vp_position_node.read_input_file(file_name={str(candidate)!r})',
            "if __vp_position_node.get_state()['setup_method'] != __vp_position_adapter['model_state']['setup_method']:",
            "    __vp_position_node.setup_method.set_state(__vp_position_adapter['model_state']['setup_method'])"]
    lines += ['__vp_position_after = __vp_position_node.get_state()',
        "__vp_position_actual = __vp_position_after['model_setup']['injection'][__vp_position_adapter['index']]['holes_setup']['injection_hole']",
        'if not position_readback_matches(__vp_position_actual,__vp_position_targets):',
        "    raise ValueError('NATIVE_BASIC_POINT_PAIR_READBACK_FAILED')",
        '__vp_position_normalized = json.loads(json.dumps(__vp_position_after))',
        "__vp_position_normalized['model_setup']['injection'][__vp_position_adapter['index']]['holes_setup']['injection_hole'] = __vp_position_adapter['state']['holes_setup']['injection_hole']",
        "if __vp_position_normalized != __vp_position_adapter['model_state']:",
        "    raise ValueError('NATIVE_BASIC_PROTECTED_PERFORATED_STATE_CHANGED')",
        '__vp_position_setup_after = solver.settings.setup.get_state()',
        "__vp_position_setup_after['boundary_conditions']['perforated_wall'] = __vp_position_before_setup['boundary_conditions']['perforated_wall']",
        "if __vp_position_setup_after != __vp_position_before_setup or {p:_active_path(solver,p) for p in __vp_position_before_numeric} != __vp_position_before_numeric:",
        "    raise ValueError('NATIVE_BASIC_NON_TARGET_CONDITIONS_CHANGED')",
        '__vp_native_position_evidence.append('+repr({'kind':KIND,'policy':BASIC_POLICY,
            'group_index':a['index'],'task_id':task_id,'session_id':a['native_evidence_binding']['session_id'],
            'case_sha256':case_sha256,'adapter_sha256':a['adapter_sha256'],'parameter_vector':values,
            'source_binding':a['native_evidence_binding'],'baseline_noop':baseline,
            'candidate_file':str(candidate) if candidate else None,
            'candidate_sha256':hashlib.sha256(candidate.read_bytes()).hexdigest() if candidate else None,
            'enhanced_geometry_analysis':'UNKNOWN','per_hole_mapping_verification':'NOT_VERIFIED'})+')',
        "__vp_native_position_evidence[-1].update(native_readback=__vp_position_after,protected_state_unchanged=True,point_pair_readback_verified=True)"]
    return lines


def basic_pre_solve_lines():
    """Runs after explicit initialization, BEFORE any main iterate call."""
    return [
        'from ansys.fluent.core.fields.field_data_interfaces import ScalarFieldDataRequest',
        '__vp_temperature_unit = solver.settings.setup.general.units_settings.units["temperature"].get_state()',
        'if __vp_temperature_unit.get("unit_name")!="K" or __vp_temperature_unit.get("scale_factor")!=1 or __vp_temperature_unit.get("offset")!=0:',
        "    raise ValueError('NATIVE_BASIC_KELVIN_READBACK_REQUIRED')",
        '__vp_pw_valid = solver.rp_vars("perforated/model-setup-valid?")',
        'if solver.rp_vars("perforated/model-on?") is not True:',
        "    raise ValueError('NATIVE_BASIC_MODEL_DISABLED')",
        'if not solver.fields.field_data.is_data_valid():',
        "    raise ValueError('NATIVE_BASIC_INITIAL_FIELD_INVALID')",
        "__vp_tag_summary = {}",
        "__vp_tag_arrays = {}",
        "for __vp_wall,__vp_sign in [('wall-liner',1),('wall-liner-cold',-1)]:",
        "    __vp_tags = solver.fields.field_data.get_field_data(ScalarFieldDataRequest(field_name='tagged-face',surfaces=[__vp_wall],node_value=False,boundary_value=True))[__vp_wall].tolist()",
        '    if not __vp_tags or not all(type(x) in (int,float) and math.isfinite(x) and x in (0,__vp_sign) for x in __vp_tags) or __vp_sign not in __vp_tags:',
        "        raise ValueError('NATIVE_BASIC_TAG_STATE_INVALID:' + __vp_wall)",
        '    __vp_tag_summary[__vp_wall] = {"faces":len(__vp_tags),"marked_faces":__vp_tags.count(__vp_sign),"allowed_values":[0,__vp_sign]}',
        '    __vp_tag_arrays[__vp_wall] = __vp_tags',
        "for __vp_item in __vp_native_position_evidence:",
        "    if len(__vp_pw_valid) <= __vp_item['group_index'] or __vp_pw_valid[__vp_item['group_index']] is not True:",
        "        raise ValueError('NATIVE_BASIC_MODEL_SETUP_INVALID')",
        "    __vp_post_init = solver.settings.setup.boundary_conditions.perforated_wall.get_state()",
        "    if __vp_post_init != __vp_item['native_readback']:",
        "        raise ValueError('NATIVE_BASIC_POST_INITIALIZATION_READBACK_DRIFT')",
        "    __vp_item.update(native_model_valid=True,native_basic_validation='PASS',tagged_face_summary=__vp_tag_summary,tagged_face_values=__vp_tag_arrays,temperature_unit=__vp_temperature_unit)",
    ]
