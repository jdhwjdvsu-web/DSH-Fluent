"""NO-SOLVE native footprint evidence. Does not authorize prior or execution.

V2 replaces the representative-face cardinality rule for this observability
channel only. Historical v1 receipts and parameter bindings remain untouched.
"""
from dataclasses import asdict, dataclass
from collections import Counter
import math
import numpy as np

from .effusion import NearestPolicy, digest, unit

DIRECT = 'DIRECT_NATIVE_PER_HOLE'
DECOMPOSED = 'NATIVE_TAGS + DETERMINISTIC_DECOMPOSITION'


@dataclass(frozen=True)
class FootprintPolicy:
    version: str = 'effusion-footprint.v1'
    geometry_join_tolerance_m: float = 1e-8
    identity_tolerance_m: float = 1e-9
    rule: str = ('Minimum distance from infinite axis to polygon minus cylinder radius, '
                 'clamped to zero; use unchanged nearest tolerance/gap/orientation. '
                 'Triangulate planar convex mesh polygons; reject ambiguous ownership. '
                 'Native surface polygons joined bijectively to Case IDs by vertices, not order.')


@dataclass(frozen=True)
class NativeHoleTagSet:
    hole_id: str
    native_object_id: str | None
    tagged_face_ids: tuple[int, ...]
    wall_zone_id: int
    centroids: tuple
    normals: tuple
    source_api: str
    runtime_generation: str
    case_digest: str
    export_digest: str
    provenance: str
    identity_match_method: str

    def __post_init__(self):
        if self.provenance not in (DIRECT, DECOMPOSED):
            raise ValueError('OFFLINE_OR_UNKNOWN_PROVENANCE_REJECTED')
        if not all((self.source_api, self.runtime_generation, self.case_digest, self.export_digest)):
            raise ValueError('NATIVE_SOURCE_CONTEXT_REQUIRED')
        if not self.identity_match_method or self.identity_match_method == 'INPUT_ORDER':
            raise ValueError('GEOMETRIC_IDENTITY_MATCH_REQUIRED')
        if (not self.tagged_face_ids or len(set(self.tagged_face_ids)) != len(self.tagged_face_ids)
                or len(self.centroids) != len(self.tagged_face_ids)
                or len(self.normals) != len(self.tagged_face_ids)):
            raise ValueError('INVALID_NATIVE_FOOTPRINT_SCHEMA')
        if any(isinstance(f, bool) or not isinstance(f, int) or f <= 0 for f in self.tagged_face_ids):
            raise ValueError('INVALID_FACE_ID')
        for point, normal in zip(self.centroids, self.normals):
            if len(point) != 3 or not all(math.isfinite(x) for x in point):
                raise ValueError('INVALID_CENTROID')
            unit(normal)

    def public_dict(self):
        return {**asdict(self), 'tagged_face_count': len(self.tagged_face_ids)}


def axis_polygon_distance(position, direction, polygon):
    """Exact projected axis-to-convex-planar-polygon distance, not centroid proxy."""
    p, d, vertices = np.array(position), np.array(unit(direction)), np.array(polygon)
    if vertices.ndim != 2 or vertices.shape[0] < 3 or vertices.shape[1] != 3 or not np.isfinite(vertices).all():
        raise ValueError('INVALID_POLYGON')
    delta = vertices-p
    projected = delta - np.outer(delta @ d, d)
    for i in range(1, len(vertices)-1):
        a, b, c = projected[[0, i, i+1]]
        v0, v1, v2 = b-a, c-a, -a
        aa, ab, bb = v0@v0, v0@v1, v1@v1
        den = aa*bb-ab*ab
        if den > 1e-30:
            u, v = (bb*(v2@v0)-ab*(v2@v1))/den, (aa*(v2@v1)-ab*(v2@v0))/den
            if u >= -1e-12 and v >= -1e-12 and u+v <= 1+1e-12:
                return 0.0
    distances = []
    for a, b in zip(projected, np.roll(projected, -1, axis=0)):
        edge = b-a
        t = min(1., max(0., float(-a@edge/(edge@edge)))) if edge@edge > 0 else 0.
        distances.append(float(np.linalg.norm(a+t*edge)))
    return min(distances)


class NativeHoleTagExporter:
    """Normalize explicit native records; never infer tags from offline candidates."""
    def normalize_direct(self, objects, definitions, *, context, wall_zone_id):
        output = []
        for obj in objects:
            matches = [h for h in definitions if
                       np.linalg.norm(np.array(obj['position'])-h['position']) <= 1e-9
                       and np.linalg.norm(np.array(unit(obj['direction']))-unit(h['direction'])) <= 1e-9
                       and abs(obj['diameter']-h['diameter']) <= 1e-9]
            if len(matches) != 1:
                raise ValueError('NATIVE_OBJECT_IDENTITY_AMBIGUOUS_OR_MISSING')
            if obj.get('wall_zone_id') != wall_zone_id:
                raise ValueError('WALL_ZONE_MISMATCH')
            output.append(NativeHoleTagSet(matches[0]['hole_id'], obj.get('native_object_id'),
                tuple(obj['tagged_face_ids']), wall_zone_id, tuple(obj['centroids']), tuple(obj['normals']),
                **context, provenance=DIRECT, identity_match_method='SOURCE_POINT_AXIS_DIAMETER'))
        return output

    def decompose(self, faces, definitions, *, context, wall_zone_id, provenance):
        if provenance != 'NATIVE_COMBINED_TAGGED_FACES':
            raise ValueError('NATIVE_COMBINED_INPUT_REQUIRED')
        if len({f['face_id'] for f in faces}) != len(faces):
            raise ValueError('DUPLICATE_NATIVE_FACE')
        policy = NearestPolicy()
        owners = {h['hole_id']: [] for h in definitions}
        audit = []
        for face in faces:
            candidates = []
            if face['wall_zone_id'] != wall_zone_id:
                audit.append({'face_id': face['face_id'], 'status': 'WRONG_WALL_ZONE'})
                continue
            if face.get('native_geometry_verified') is not True:
                audit.append({'face_id': face['face_id'], 'status': 'NATIVE_GEOMETRY_REQUIRED'})
                continue
            for h in definitions:
                if abs(np.dot(unit(face['normal']), unit(h['direction']))) < policy.minimum_axis_normal_cosine:
                    continue
                distance = axis_polygon_distance(h['position'], h['direction'], face['polygon'])
                clearance = max(0., distance-h['diameter']/2)
                candidates.append((clearance, h['hole_id'], distance))
            candidates.sort()
            best = candidates[0] if candidates else (float('inf'), None, float('inf'))
            runner = candidates[1][0] if len(candidates)>1 else None
            status = policy.classify(distance=best[0], runner_up=runner, correct_zone=True, aligned=bool(candidates))
            audit.append({'face_id': face['face_id'], 'hole_id': best[1] if status=='VERIFIED_NEAREST' else None,
                'status': status, 'cylinder_clearance_m': best[0] if math.isfinite(best[0]) else None,
                'axis_polygon_distance_m': best[2] if math.isfinite(best[2]) else None,
                'runner_up_clearance_m': runner, 'cylinder_intersects': best[2] <= next(
                    (h['diameter']/2 for h in definitions if h['hole_id']==best[1]), 0)})
            if status == 'VERIFIED_NEAREST':
                owners[best[1]].append(face)
        records = [NativeHoleTagSet(hole, None, tuple(f['face_id'] for f in fs), wall_zone_id,
            tuple(f['centroid'] for f in fs), tuple(f['normal'] for f in fs), **context,
            provenance=DECOMPOSED, identity_match_method='FROZEN_AXIS_CYLINDER_POLYGON_UNIQUE_OWNERSHIP')
            for hole, fs in owners.items() if fs]
        return records, audit


class HoleSetConsistencyGateV2:
    def evaluate(self, records, *, expected_hole_ids, native_faces, context,
                 geometry_audit, definitions_verified, mapping_version):
        ids = [r.hole_id for r in records]
        owned = [face for r in records for face in r.tagged_face_ids]
        counts = Counter(owned)
        face_lookup = {f['face_id']: f for f in native_faces}
        checks = {
            'expected_35_definitions': len(expected_hole_ids)==35 and len(set(expected_hole_ids))==35,
            'all_35_nonempty_footprints': len(ids)==35 and set(ids)==set(expected_hole_ids) and len(set(ids))==35,
            'no_duplicate_ownership': all(n==1 for n in counts.values()),
            'all_native_faces_accounted_for': set(owned)==set(face_lookup) and len(face_lookup)==len(native_faces),
            'native_context_consistent': bool(records) and all(all(getattr(r,k)==v for k,v in context.items()) for r in records),
            'wall_zone_consistent': bool(records) and all(face_lookup.get(f,{}).get('wall_zone_id')==r.wall_zone_id for r in records for f in r.tagged_face_ids),
            'native_geometry_verified': bool(native_faces) and all(f.get('native_geometry_verified') is True for f in native_faces),
            'exported_geometry_matches_native_faces': bool(records) and all(
                f in face_lookup and np.allclose(c,face_lookup[f]['centroid'],rtol=0,atol=1e-8)
                and np.allclose(unit(n),unit(face_lookup[f]['normal']),rtol=0,atol=1e-8)
                for r in records for f,c,n in zip(r.tagged_face_ids,r.centroids,r.normals)),
            'geometric_ownership_verified': bool(geometry_audit) and len(geometry_audit)==len(native_faces)
                and {a['face_id'] for a in geometry_audit}==set(face_lookup)
                and all(a['status']=='VERIFIED_NEAREST' and any(r.hole_id==a['hole_id'] and a['face_id'] in r.tagged_face_ids for r in records) for a in geometry_audit),
            'angle_azimuth_definitions_verified': definitions_verified is True,
            'mapping_version_consistent': mapping_version=='effusion_hole_angle.v1:1',
        }
        verified_ids = {r.hole_id for r in records if r.hole_id in expected_hole_ids
            and ids.count(r.hole_id)==1 and checks['native_context_consistent']
            and checks['angle_azimuth_definitions_verified'] and checks['mapping_version_consistent']
            and all(counts[f]==1 and face_lookup.get(f,{}).get('native_geometry_verified') is True
                and face_lookup[f]['wall_zone_id']==r.wall_zone_id
                and np.allclose(c,face_lookup[f]['centroid'],rtol=0,atol=1e-8)
                and np.allclose(unit(n),unit(face_lookup[f]['normal']),rtol=0,atol=1e-8)
                and any(a['face_id']==f and a['hole_id']==r.hole_id and a['status']=='VERIFIED_NEAREST'
                    for a in geometry_audit)
                for f,c,n in zip(r.tagged_face_ids,r.centroids,r.normals))}
        return {'version': 'hole-consistency-gate.v2', 'pass': all(checks.values()), 'checks': checks,
            'native_verified_hole_footprints': len(verified_ids),
            'total_tagged_face_count': len(native_faces), 'unique_tagged_face_count': len(face_lookup),
            'missing_holes': sorted(set(expected_hole_ids)-set(ids)),
            'unassigned_native_faces': sorted(set(face_lookup)-set(owned)),
            'extra_owned_faces': sorted(set(owned)-set(face_lookup)),
            'duplicate_ownership': [f for f,n in counts.items() if n>1],
            'ambiguous_faces': [a['face_id'] for a in geometry_audit if a['status']=='AMBIGUOUS'],
            'face_count_distribution': dict(Counter(len(r.tagged_face_ids) for r in records)),
            'nearest_warning_classification': 'NATIVE_NEAREST_BUT_GEOMETRICALLY_VERIFIED' if all(checks.values()) else 'UNRESOLVED',
            'prior_execution_authority': False}


def position_native_decomposition(holes, sides, *, context):
    """Strict position-only verification of already native-tagged mesh faces.

    Not the angle gate; never creates tags or infers native IDs from ordering.
    Caller must authenticate the raw receipt and current binding server-side.
    No partial PASS: every related tagged face belongs uniquely to one of 35
    coordinate-identified Point-Point definitions, on each specified wall.
    """
    if len(holes)!=35 or set(sides)!={'injection','extraction'}:
        raise ValueError('POSITION_EXACT_35_AND_TWO_SIDES_REQUIRED')
    definitions=[]
    for h in holes:
        p=np.asarray(h['point1'],dtype=float);q=np.asarray(h['point2_or_vector'],dtype=float)
        if (p.shape!=(3,) or q.shape!=(3,) or not np.isfinite([p,q]).all()
                or h['diameter']!=.002):raise ValueError('POSITION_COMPLETE_SI_DEFINITION_REQUIRED')
        definitions.append(dict(hole_id=digest([h['point1'],h['point2_or_vector']]),
            position=p.tolist(),direction=unit(q-p),diameter=h['diameter']))
    expected={h['hole_id'] for h in definitions}
    if len(expected)!=35:raise ValueError('POSITION_DUPLICATE_POINT_PAIR_IDENTITY')
    output={};all_ids=set()
    for side in ('injection','extraction'):
        value=sides[side];faces=value['faces'];zone=value['wall_zone_id']
        if (value.get('identity_method')!='BIJECTIVE_POLYGON_TO_BOUND_CASE_FACE_ID'
                or value.get('complete_native_marked_face_set') is not True
                or value.get('geometry_join_bijective') is not True
                or type(zone) is not int or zone<=0 or not faces):
            raise ValueError('POSITION_NATIVE_FACE_IDENTITY_OR_COVERAGE_UNKNOWN')
        ids=[f['face_id'] for f in faces]
        if (any(type(i) is not int or i<=0 for i in ids) or len(set(ids))!=len(ids)
                or all_ids.intersection(ids)):
            raise ValueError('POSITION_DUPLICATE_OR_INVALID_GLOBAL_FACE_ID')
        all_ids.update(ids)
        sign=1 if side=='injection' else -1
        for f in faces:
            if (f.get('native_tag_value')!=sign or type(f.get('native_tag_value')) is bool
                    or f.get('native_geometry_verified') is not True
                    or f.get('wall_zone_id')!=zone):
                raise ValueError('POSITION_NATIVE_TAG_SIDE_OR_WALL_MISMATCH')
            polygon=np.asarray(f['polygon'],dtype=float)
            centroid=np.asarray(f['centroid'],dtype=float)
            normal=np.asarray(unit(f['normal']))
            if (polygon.ndim!=2 or polygon.shape[0]<3 or polygon.shape[1]!=3
                    or not np.isfinite(polygon).all() or centroid.shape!=(3,)
                    or not np.isfinite(centroid).all()
                    or np.max(np.abs((polygon-polygon[0])@normal))>1e-8):
                raise ValueError('POSITION_INVALID_NATIVE_FACE_GEOMETRY side='+side+' face_id='+str(f['face_id']))
            # The reused polygon routine requires a convex ordered polygon.
            edges=np.roll(polygon,-1,axis=0)-polygon
            turns=np.cross(edges,np.roll(edges,-1,axis=0))@normal
            if not (np.all(turns>=-1e-14) or np.all(turns<=1e-14)):
                raise ValueError('POSITION_NONCONVEX_NATIVE_FACE_REQUIRES_REVIEW')
        records,audit=NativeHoleTagExporter().decompose(faces,definitions,context=context,
            wall_zone_id=zone,provenance='NATIVE_COMBINED_TAGGED_FACES')
        assigned=[i for r in records for i in r.tagged_face_ids]
        if (len(records)!=35 or {r.hole_id for r in records}!=expected
                or len(assigned)!=len(set(assigned)) or set(assigned)!=set(ids)
                or len(audit)!=len(faces) or {a['face_id'] for a in audit}!=set(ids)
                or any(a['status']!='VERIFIED_NEAREST' or not a['cylinder_intersects'] for a in audit)):
            raise ValueError('POSITION_UNASSIGNED_AMBIGUOUS_OR_NONINTERSECTING_NATIVE_FACE')
        output[side]={'records':[r.public_dict() for r in records],'audit':audit,
                      'native_face_count':len(faces),'verified_holes':35}
    return {'version':'position-native-decomposition.v1','provenance':DECOMPOSED,
            'passed':True,'sides':output,'cfd_authorized':False}


def join_native_tagged_faces(case_mesh, samples, walls, *, tolerance=1e-8):
    """Join observed marked polygons to bound Case topology IDs, never row IDs.

    Uses the installed PyFluent Case Mesh interface (zoneTopology minId/maxId
    and connectivity). Only geometrically unique matches are accepted. This
    establishes face identity for existing native tags, not new mesh tagging.
    """
    from itertools import product
    if tolerance!=FootprintPolicy().geometry_join_tolerance_m:
        raise ValueError('NATIVE_IDENTITY_TOLERANCE_MUST_BE_FROZEN')
    names=case_mesh.get_surface_names();zones=[int(x) for x in case_mesh.get_surface_ids()]
    if len(names)!=len(zones):raise ValueError('CASE_ZONE_CATALOG_INCONSISTENT')
    output={}
    for side,wall,sign in [('injection','wall-liner',1),('extraction','wall-liner-cold',-1)]:
        if names.count(wall)!=1:raise ValueError('CASE_WALL_NAME_AMBIGUOUS')
        zone=zones[names.index(wall)]
        if walls.get(wall,{}).get('zone_id')!=zone:raise ValueError('NATIVE_CASE_WALL_ZONE_MISMATCH')
        vertices=np.asarray(case_mesh.get_vertices(zone),dtype=float).reshape((-1,3))
        packed=case_mesh.get_connectivity(zone);start,end=case_mesh.get_surface_locs(zone)
        faces=[];cursor=0
        while cursor<len(packed):
            n=int(packed[cursor]);ids=[int(x) for x in packed[cursor+1:cursor+1+n]]
            if n<3 or len(ids)!=n or min(ids)<0 or max(ids)>=len(vertices) or len(set(ids))!=n:
                raise ValueError('CASE_FACE_TOPOLOGY_INVALID')
            faces.append(ids);cursor+=n+1
        if cursor!=len(packed) or len(faces)!=end-start+1 or start<0:
            raise ValueError('CASE_GLOBAL_FACE_RANGE_INCONSISTENT')
        row=samples[wall];conns=row.get('connectivity',[]);values=row.get('tagged_face_values',[])
        if (row.get('field')!='tagged-face' or len(conns)!=len(faces) or len(values)!=len(faces)
                or len(row.get('normals',[]))!=len(faces) or len(row.get('centroids',[]))!=len(faces)
                or any(type(v) not in (float,int) or not math.isfinite(v) or v not in (0,sign) for v in values)):
            raise ValueError('COMPLETE_NATIVE_TAG_VECTOR_AND_SIDE_REQUIRED')
        if not np.isfinite(vertices).all():raise ValueError('CASE_VERTEX_NONFINITE')
        buckets={}
        for index,v in enumerate(vertices):buckets.setdefault(tuple(np.floor(v/tolerance).astype(int)),[]).append(index)
        face_lookup={}
        for index,ids in enumerate(faces):
            key=tuple(sorted(ids))
            if key in face_lookup:raise ValueError('CASE_FACE_POLYGON_IDENTITY_AMBIGUOUS')
            # get_surface_locs is minId-1/maxId-1 in installed Case Mesh.
            face_lookup[key]=start+index+1
        native_vertices=np.asarray(row['vertices'],dtype=float)
        if native_vertices.ndim!=2 or native_vertices.shape[1]!=3 or not np.isfinite(native_vertices).all():
            raise ValueError('NATIVE_VERTEX_NONFINITE_OR_INVALID')
        observed=[];used=set();vertex_matches={}
        for index,value in enumerate(values):
            if value==0:continue
            conn=conns[index]
            if (not isinstance(conn,list) or len(conn)<3 or len(set(conn))!=len(conn)
                    or any(type(i) is not int or not 0<=i<len(native_vertices) for i in conn)):
                raise ValueError('NATIVE_FACE_CONNECTIVITY_INVALID')
            mapped=[]
            for i in conn:
                if i not in vertex_matches:
                    point=native_vertices[i];cell=np.floor(point/tolerance).astype(int)
                    candidates=[]
                    for delta in product((-1,0,1),repeat=3):
                        for c in buckets.get(tuple(cell+delta),[]):
                            if np.linalg.norm(vertices[c]-point)<=tolerance:candidates.append(c)
                    if len(candidates)!=1:
                        raise ValueError('NATIVE_CASE_VERTEX_MATCH_MISSING_OR_AMBIGUOUS wall='+wall+
                                         ' observed_vertex='+str(i)+' candidates='+str(len(candidates)))
                    vertex_matches[i]=candidates[0]
                mapped.append(vertex_matches[i])
            fid=face_lookup.get(tuple(sorted(mapped)))
            if fid is None or fid in used or len(set(mapped))!=len(mapped):
                raise ValueError('NATIVE_CASE_FACE_JOIN_NOT_BIJECTIVE')
            used.add(fid);polygon=native_vertices[conn];centroid=np.asarray(row['centroids'][index],dtype=float)
            normal=np.asarray(row['normals'][index],dtype=float)
            area=np.sum(np.cross(polygon-centroid,np.roll(polygon,-1,axis=0)-centroid),axis=0)
            if (centroid.shape!=(3,) or normal.shape!=(3,) or not np.isfinite([centroid,normal]).all()
                    or np.any(centroid<polygon.min(axis=0)-tolerance)
                    or np.any(centroid>polygon.max(axis=0)+tolerance)
                    or abs(float(np.dot(unit(normal),unit(area))))<1-1e-6):
                raise ValueError('NATIVE_FACE_GEOMETRY_CROSSCHECK_FAILED')
            observed.append({'face_id':fid,'wall_zone_id':zone,'native_tag_value':value,
                'native_geometry_verified':True,'polygon':polygon.tolist(),
                'centroid':centroid.tolist(),'normal':normal.tolist()})
        if not observed:raise ValueError('NATIVE_MARKED_SIDE_EMPTY')
        output[side]={'wall':wall,'wall_zone_id':zone,'faces':observed,
            'identity_method':'BIJECTIVE_POLYGON_TO_BOUND_CASE_FACE_ID',
            'complete_native_marked_face_set':True,'geometry_join_bijective':True,
            'source_face_range_1based':[start+1,end+1],'native_wall_face_count':len(conns),
            'marked_face_count':len(observed),'geometry_join_tolerance_m':tolerance}
    return output
