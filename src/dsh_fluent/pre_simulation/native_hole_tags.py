# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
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
