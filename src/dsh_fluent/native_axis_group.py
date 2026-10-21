# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Native perforated-wall axis groups of arbitrary size; no Case-specific geometry.

Inclination is measured from the local injection-wall tangent plane. Anchor,
axis length, normal sign and tangential azimuth are frozen by scanned evidence.
"""
from __future__ import annotations

import copy
import hashlib
import inspect
import json
import math

KIND = 'perforated_wall_axis_group.v1'


def validate_adapter(value):
    if value is None:
        return None
    if not isinstance(value, dict) or value.get('kind') != KIND:
        raise ValueError('Unsupported native control adapter')
    if not isinstance(value.get('index'), int) or isinstance(value['index'], bool) or value['index'] < 0:
        raise ValueError('Invalid native injection group index')
    state = value['state']
    holes = state['holes_setup']['injection_hole']
    frames = value['frames']
    if state.get('uniform') != 'Discrete' or state['holes_setup']['method'] not in ('Point-Point', 'Point-Direction'):
        raise ValueError('Only native discrete axis definitions are supported')
    if not 1 <= len(holes) <= 10000 or len(frames) != len(holes) or state.get('injection_hole_count') != len(holes):
        raise ValueError('Native hole count/frame mismatch')
    for hole, frame in zip(holes, frames):
        for vector in (hole['point1'], hole['point2_or_vector'], frame['normal']):
            if len(vector) != 3 or any(isinstance(x, bool) or not math.isfinite(float(x)) for x in vector):
                raise ValueError('Invalid native axis/frame vector')
        if not math.isfinite(float(hole['diameter'])) or hole['diameter'] <= 0:
            raise ValueError('Invalid hole diameter')
        if not math.isfinite(frame['distance_m']) or not 0 <= frame['distance_m'] <= hole['diameter']:
            raise ValueError('No sufficiently close injection-wall mesh frame')
        if not math.isclose(sum(x*x for x in frame['normal']), 1.0, abs_tol=1e-8):
            raise ValueError('Native mesh normal must be unit length')
    # This also checks nonzero direction and nondegenerate tangent projections.
    rotate_axes(value, 45.0)
    json.dumps(value, allow_nan=False)
    return copy.deepcopy(value)


def rotate_axes(adapter, angle_deg):
    if not math.isfinite(angle_deg) or not 0 < angle_deg < 90:
        raise ValueError('Inclination from wall tangent plane must lie strictly between 0 and 90 deg')
    result = []
    method = adapter['state']['holes_setup']['method']
    for hole, frame in zip(adapter['state']['holes_setup']['injection_hole'], adapter['frames']):
        p, q, n = hole['point1'], hole['point2_or_vector'], frame['normal']
        d = [b-a for a,b in zip(p,q)] if method == 'Point-Point' else list(q)
        length = sum(x*x for x in d)**0.5
        if length <= 1e-12:
            raise ValueError('Degenerate native hole axis')
        u = [x/length for x in d]
        dot = sum(a*b for a,b in zip(u,n))
        t = [a-dot*b for a,b in zip(u,n)]
        tlen = sum(x*x for x in t)**0.5
        if tlen <= 1e-10 or abs(dot) <= 1e-10:
            raise ValueError('Native hole axis lacks an unambiguous tangent/normal sign')
        sign = 1 if dot > 0 else -1
        theta = math.radians(angle_deg)
        new_d = [length*(math.cos(theta)*a/tlen + sign*math.sin(theta)*b) for a,b in zip(t,n)]
        result.append([a+b for a,b in zip(p,new_d)] if method == 'Point-Point' else new_d)
    return result


def parameters(signature):
    from .model_profile import UIParameter
    result = []
    for group in signature.get('native_controls', {}).get('axis_groups', []):
        try:
            adapter = validate_adapter({'kind': KIND, **group})
        except (ValueError, KeyError, TypeError):
            continue
        digest = hashlib.sha256(json.dumps(adapter, sort_keys=True).encode()).hexdigest()[:12]
        angle = sum(f['baseline_angle_deg'] for f in adapter['frames']) / len(adapter['frames'])
        result.append(UIParameter(
            key='native_axis_inclination_' + digest,
            label=f"{group['surface']} · 原生孔轴组共同倾角 ({len(group['frames'])} 孔)",
            category='perforated_wall', zone=group['surface'],
            collection_path='setup.boundary_conditions.perforated_wall',
            object_name=str(group['index']), property_path='model_setup.injection',
            unit='deg', hard_min=0.01, hard_max=89.99,
            recommended_min=None, recommended_max=None, default_value=angle, step=0,
            description=group['reference'] + '; 固定 point1 锚点、孔径、轴长、流量系数，修改原生轴，不是入口方向代理；范围须审批。',
            rule_id='common_cooling_hole_axis_inclination', native_control=adapter,
        ))
    return result


def update_lines(parameters, values):
    selected = [p for p in parameters if p.name in values and (p.native_control or {}).get('kind') == KIND]
    if not selected:
        return [], set()
    lines = ['import math', inspect.getsource(rotate_axes), '__vp_native_axis_evidence = []']
    names = set()
    for parameter in selected:
        adapter = validate_adapter(parameter.native_control)
        value = float(values[parameter.name])
        rotate_axes(adapter, value)
        names.add(parameter.name)
        lines.extend([
            f'__vp_axis_adapter = {adapter!r}',
            f'__vp_axis_angle = {value!r}',
            "if solver.rp_vars('perforated/model-on?') is not True:",
            "    raise ValueError('Native perforated-wall model is disabled')",
            f"__vp_axis_node = solver.settings.setup.boundary_conditions.perforated_wall.model_setup.injection[{adapter['index']}]",
            "if __vp_axis_node.get_state() != __vp_axis_adapter['state']:",
            "    raise ValueError('Native axis-group baseline changed since approval')",
            "__vp_axis_targets = rotate_axes(__vp_axis_adapter, __vp_axis_angle)",
            "for __vp_j, __vp_target in enumerate(__vp_axis_targets):",
            "    __vp_axis_node.holes_setup.injection_hole[__vp_j].point2_or_vector.set_state(__vp_target)",
            "__vp_axis_after = __vp_axis_node.get_state()",
            "__vp_axis_read = __vp_axis_after['holes_setup']['injection_hole']",
            "for __vp_h, __vp_target in zip(__vp_axis_read, __vp_axis_targets):",
            "    if any(abs(a-b) > 1e-10 for a,b in zip(__vp_h['point2_or_vector'], __vp_target)):",
            "        raise ValueError('Native axis update readback mismatch')",
            "__vp_axis_protected = dict(__vp_axis_after)",
            "__vp_axis_protected['holes_setup'] = dict(__vp_axis_after['holes_setup'])",
            "__vp_axis_protected['holes_setup']['injection_hole'] = [dict(h, point2_or_vector=b['point2_or_vector']) for h,b in zip(__vp_axis_read, __vp_axis_adapter['state']['holes_setup']['injection_hole'])]",
            "if __vp_axis_protected != __vp_axis_adapter['state']:",
            "    raise ValueError('Native hole count, anchors, diameter, coefficients or other settings changed')",
            f"__vp_applied[{parameter.name!r}] = __vp_axis_angle",
            "__vp_native_axis_evidence.append({'passed': True, 'kind': __vp_axis_adapter['kind'], 'group_index': __vp_axis_adapter['index'], 'hole_count': len(__vp_axis_read), 'angle_deg': __vp_axis_angle, 'reference': __vp_axis_adapter['reference'], 'native_readback': __vp_axis_after, 'protected_state_unchanged': True})",
        ])
    return lines, names
