# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Read-only native control metadata; no Case-name or topology assumptions."""

from __future__ import annotations


MARKER = "VEGAPUNK_NATIVE_CONTROLS="


def discovery_code() -> str:
    reads = {
        "perforated_wall": "solver.settings.setup.boundary_conditions.perforated_wall.get_state()",
        # Patch-variable allowed_values needs command-domain context and can
        # emit a native Scheme error without raising Python exceptions. Fields
        # are candidates only; actual patchability is proven by field readback.
        "patch_variables": "solver.fields.field_data.scalar_fields.allowed_values()",
        "scalar_fields": "solver.fields.field_data.scalar_fields.allowed_values()",
        "surface_names": "solver.fields.field_data.surfaces.allowed_values()",
        "model_flags": "{n: solver.rp_vars(n) for n in ('perforated/model-on?', 'perforated/model-setup-valid?', 'perforated/cht-coupling?', 'perforated/flux-postprocessing?')}",
    }
    lines = ["import json", "__vp_native = {'warnings': []}"]
    for key, expression in reads.items():
        lines.extend([
            "try:", f"    __vp_native[{key!r}] = {expression}",
            "except Exception as __vp_error:",
            f"    __vp_native['warnings'].append({key!r} + ': ' + str(__vp_error)[:240])",
        ])
    lines.extend(mesh_frame_lines())
    lines.extend(position_array_lines())
    lines.append(f"print({MARKER!r} + json.dumps(__vp_native, allow_nan=False))")
    return "\n".join(lines) + "\n"


def position_array_lines():
    """Native definitions are candidates, not qualified geometry or domains.

    Layout/axis fitting is client-side qualification, preserving the existing
    MCP import allowlist and avoiding full wall meshes in the LLM context.
    """
    return [
        "__vp_native['position_arrays'] = []",
        "for __vp_i, __vp_g in enumerate(__vp_native.get('perforated_wall', {}).get('model_setup', {}).get('injection', [])):",
        "    if __vp_g.get('uniform') == 'Discrete' and __vp_g.get('holes_setup', {}).get('method') == 'Point-Point':",
        "        __vp_native['position_arrays'].append({'index': __vp_i, 'surface': __vp_g['injection_thread'], 'extraction_surface': __vp_g.get('extraction_thread'), 'hole_count': __vp_g['injection_hole_count'], 'layout_status': 'REQUIRES_NATIVE_MESH_QUALIFICATION', 'qualification_required': True, 'search_domain_approved': False})",
    ]


def mesh_frame_lines() -> list[str]:
    """Fetch native mesh frames for discrete holes of any count, without writes."""
    return '''
try:
    import math
    from ansys.fluent.core.fields.field_data_interfaces import SurfaceFieldDataRequest, SurfaceDataType
    __vp_native['axis_groups'] = []
    for __vp_group_index, __vp_group in enumerate(__vp_native.get('perforated_wall', {}).get('model_setup', {}).get('injection', [])):
        if __vp_group.get('uniform') != 'Discrete' or __vp_group.get('holes_setup', {}).get('method') not in ('Point-Point', 'Point-Direction'):
            continue
        __vp_surface = __vp_group['injection_thread']
        __vp_request = SurfaceFieldDataRequest(surfaces=[__vp_surface], data_types=[SurfaceDataType.FacesCentroid, SurfaceDataType.FacesNormal])
        __vp_data = solver.fields.field_data.get_field_data(__vp_request)[__vp_surface]
        __vp_centroids = __vp_data.face_centroids.reshape((-1, 3)).tolist()
        __vp_normals = __vp_data.face_normals.reshape((-1, 3)).tolist()
        __vp_frames = []
        for __vp_hole in __vp_group['holes_setup']['injection_hole']:
            __vp_p = __vp_hole['point1']
            __vp_q = __vp_hole['point2_or_vector']
            __vp_d = [q-p for p,q in zip(__vp_p,__vp_q)] if __vp_group['holes_setup']['method'] == 'Point-Point' else __vp_q
            __vp_origins = [__vp_p, __vp_q] if __vp_group['holes_setup']['method'] == 'Point-Point' else [__vp_p]
            __vp_distance = [min(sum((a-b)**2 for a,b in zip(c,p))**0.5 for p in __vp_origins) for c in __vp_centroids]
            __vp_i = min(range(len(__vp_distance)), key=lambda i: __vp_distance[i])
            __vp_n = __vp_normals[__vp_i]
            __vp_n = [x/sum(y*y for y in __vp_n)**0.5 for x in __vp_n]
            __vp_u = [x/sum(y*y for y in __vp_d)**0.5 for x in __vp_d]
            __vp_angle = math.degrees(math.asin(min(1,abs(sum(a*b for a,b in zip(__vp_u,__vp_n))))))
            __vp_frames.append({'normal': __vp_n, 'nearest_face': __vp_i, 'distance_m': float(__vp_distance[__vp_i]), 'baseline_angle_deg': __vp_angle})
        __vp_native['axis_groups'].append({'index': __vp_group_index, 'state': __vp_group, 'frames': __vp_frames, 'surface': __vp_surface, 'reference': 'inclination from local native injection-wall tangent plane; tangential azimuth and normal sign preserved', 'face_count': len(__vp_centroids)})
except Exception as __vp_error:
    __vp_native['warnings'].append('native mesh frames: ' + str(__vp_error)[:240])
'''.strip().splitlines()
