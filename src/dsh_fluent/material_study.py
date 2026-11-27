"""Closed native contract for the reviewed 100 W housing comparison."""

from __future__ import annotations

from dataclasses import replace
import hashlib
from inspect import getsource
import json
from pathlib import Path
import re
import shutil

KEY = 'material_study'
SELECTOR = 'material_index'
CASE_SHA256 = 'dd85338d13aeb069645a44550ff5a03eb1ced72e00f17a2567b7944052ee15b8'
DATA_SHA256 = '9406eb6db44f427357952656ffb64a2d72203a86ad8cb6ed2ddafa0aae26794b'
BASE = 'interface-3_s_54'
BASE_SHADOW = BASE + '-shadow'
NAMES = ('Aluminum', '6063-T5', 'C11000', 'C26000', '304')
PROPERTIES = ('density', 'specific_heat', 'thermal_conductivity')
VALUES = ((2719, 871, 202.4), (2700, 900, 209), (8910, 385, 391.1),
          (8530, 377, 121.2), (7900, 500, 15))
LIMITS = {
    'B': ((2500, 3000), (750, 1050), (150, 260)),
    'C': ((8500, 9300), (325, 450), (320, 440)),
    'D': ((8000, 9000), (300, 500), (90, 155)),
    'E': ((7400, 8400), (400, 650), (10, 35)),
}
HOUSING_VOLUME = 0.016868308689420106
HOUSING_WALLS = tuple(f'interface-3_s_{n}' for n in (
    4, 5, 6, 7, 8, 9, 10, 11, 12, 19, 20, 21, 22, 23, 24, 25, 26, 27,
    28, 29, 30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42, 43, 44,
    46, 47, 52))
HEATER_WALLS = tuple(f'interface-3_s_{n}' for n in range(55, 60))
INLETS = ('ambient_inlet_minus', 'ambient_inlet_plus')
OUTLETS = tuple(f'pressure_outlet_{n:02d}' for n in range(1, 8))
TEMP_REPORTS = ('housing-temperature-max', 'housing-base-temperature')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, allow_nan=False,
        separators=(',', ':')).encode()).hexdigest()


def file_sha256(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def fixed_materials():
    return {group: dict(zip(PROPERTIES, map(float, values)))
            for group, values in zip('ABCDE', VALUES)}


def contract(properties):
    if not isinstance(properties, dict) or set(properties) != set('ABCDE'):
        raise ValueError('MATERIAL_STUDY_REQUIRES_EXACT_A_TO_E')
    reviewed = {}
    for group in 'ABCDE':
        values = properties[group]
        if (not isinstance(values, dict) or set(values) != set(PROPERTIES)
                or any(type(values[k]) not in {float, int} or not 0 < values[k] <= 20000
                       for k in PROPERTIES)):
            raise ValueError('MATERIAL_STUDY_PROPERTIES_OUTSIDE_APPROVED_MATRIX:' + group)
        reviewed[group] = {k: float(values[k]) for k in PROPERTIES}
        if group == 'A':
            if reviewed[group] != fixed_materials()['A']:
                raise ValueError('MATERIAL_STUDY_ORIGINAL_ALUMINUM_CHANGED')
        elif any(not lo <= reviewed[group][key] <= hi for key, (lo, hi) in zip(PROPERTIES, LIMITS[group])):
            raise ValueError('MATERIAL_STUDY_PROPERTY_OUTSIDE_GRADE_BOUNDS:' + group)
    data = {'version': '100w-housing-v1', 'case_sha256': CASE_SHA256, 'data_sha256': DATA_SHA256,
            'area_m2': 0.0036, 'base_face': BASE, 'base_face_id': 60,
            'housing_id': 3, 'heater_id': 2, 'housing_volume_m3': HOUSING_VOLUME,
            'heat_source_W': 100.0, 'inlet_reference_K': 298.15,
            'materials': reviewed}
    return {**data, 'sha256': _digest(data)}


def validate_contract(value):
    if not isinstance(value, dict) or contract(value.get('materials')) != value:
        raise ValueError('MATERIAL_STUDY_CONTRACT_MISMATCH')
    return value


def is_binding(binding):
    fields = {'contract', 'scope_sha256', 'task_id', 'session_id', 'mapping_proof_sha256',
              'mapping_review_id', 'code_sha256', 'binding_sha256'}
    if not isinstance(binding, dict) or set(binding) != fields:
        return False
    try:
        validate_contract(binding['contract'])
        formats = {'task_id': r'p1-task-[a-f0-9]{32}', 'session_id': r'simulation-[a-f0-9]{32}',
                   'mapping_review_id': r'[a-zA-Z0-9_-]{8,120}'}
        return (all(isinstance(binding[k], str)
                    and re.fullmatch(formats.get(k, r'[a-f0-9]{64}'), binding[k])
                    for k in fields - {'contract'})
                and _digest({k: v for k, v in binding.items() if k != 'binding_sha256'})
                == binding['binding_sha256'])
    except (ValueError, TypeError):
        return False


def parameter_dict():
    return {'name': SELECTOR, 'collection_path': 'material_study',
            'object_name': 'housing', 'property_path': 'selector',
            'unit': 'dimensionless', 'minimum': 0.0, 'maximum': 4.0, 'step': 1.0}


def material_group(value, parameters):
    verify = validate_contract(value)
    index = parameters.get(SELECTOR)
    if (set(parameters) != {SELECTOR} or type(index) not in {float, int}
            or index not in range(5)):
        raise ValueError('MATERIAL_STUDY_EXACT_SELECTOR_REQUIRED')
    order = int(index)
    group = 'ABCDE'[order]
    properties = verify['materials'][group]
    obj = 'aluminum' if group == 'A' else 'dsh-100w-housing-' + group.lower()
    result = {'group': group, 'label': NAMES[order], 'object': obj, 'properties': properties}
    return {**result, 'sha256': _digest(result)}


def reports(walls=HOUSING_WALLS, outlets=OUTLETS):
    def report(name, kind, report_type, locations, field='temperature', unit='K'):
        return {'name': name, 'kind': kind, 'report_type': report_type,
                'locations': list(locations), 'field_name': field, 'unit': unit}

    return [
        report(TEMP_REPORTS[0], 'volume', 'volume-max', ['solid_housing']),
        report('housing-temperature-mean', 'volume', 'volume-average', ['solid_housing']),
        report(TEMP_REPORTS[1], 'surface', 'surface-areaavg', [BASE]),
        report('housing-surface-temperature-max', 'surface', 'surface-facetmax', walls),
        report('housing-surface-temperature-mean', 'surface', 'surface-areaavg', walls),
        report('outlet-temperature-mass-average', 'surface', 'surface-massavg', outlets),
        report('housing-temperature-min', 'volume', 'volume-min', ['solid_housing']),
        {**report('housing-fluid-interface-heat', 'flux', 'flux-heattransfer', walls, None, 'W'),
         'flux_component': 'boundary'},
        {**report('heater-fluid-interface-heat', 'flux', 'flux-heattransfer', HEATER_WALLS, None, 'W'),
         'flux_component': 'boundary'},
        {**report('housing-heater-contact-heat', 'flux', 'flux-heattransfer', [BASE], None, 'W'),
         'flux_component': 'boundary'},
        {**report('fluid-port-heat', 'flux', 'flux-heattransfer', (*INLETS, *outlets), None, 'W'),
         'flux_component': 'boundary'},
    ]


def _native_material(solver, point, reference, *, apply):
    """Source is embedded in a fixed host transaction, including in the Worker."""
    import math

    s = solver.settings
    density, cp, conductivity = ('density', 'specific_heat', 'thermal_conductivity')
    housing = 'solid_housing'
    heater = 'solid_heater'
    base = 'interface-3_s_54'
    shadow = base + '-shadow'
    zones = solver.fields.solution_variable_info.get_zones_info()
    ids = {housing: 3, heater: 2, base: 60, shadow: 113}
    if any(zones.get(name).zone_id != expected for name, expected in ids.items()):
        raise ValueError('MATERIAL_STUDY_NATIVE_ZONE_ID_MISMATCH')
    for name in (base, shadow):
        thermal = s.setup.boundary_conditions.wall[name].thermal
        state = thermal.get_state()
        if (state.get('thermal_condition') != 'Coupled'
                or state.get('wall_thickness', {}).get('value') != 0
                or state.get('heat_generation_rate', {}).get('value') != 0
                or state.get('enable_shell_conduction') is not False
                or thermal.contact_resistance.is_active()):
            raise ValueError('MATERIAL_STUDY_INTERFACE_PROTECTION_FAILED')
        area = float(solver.fields.reduction.area(locations=[name]))
        if not math.isclose(area, 0.0036, rel_tol=1e-8):
            raise ValueError('MATERIAL_STUDY_INTERFACE_AREA_MISMATCH')

    solids = s.setup.materials.solid
    cell_zones = s.setup.cell_zone_conditions

    def values(obj):
        material = solids[obj].get_state()
        keys = (density, cp, conductivity)
        if any(material[key]['option'] not in {'constant', 'value'} for key in keys):
            raise ValueError('MATERIAL_STUDY_REQUIRES_NATIVE_CONSTANTS')
        return {key: material[key]['value'] for key in keys}

    def state():
        return {'models': s.setup.models.get_state(),
                'boundary_conditions': s.setup.boundary_conditions.get_state(),
                'fluid_materials': s.setup.materials.fluid.get_state(),
                'cell_zones': cell_zones.get_state(),
                'methods': s.solution.methods.get_state(),
                'controls': s.solution.controls.get_state(),
                'residual': s.solution.monitor.residual.get_state()}

    def zone_volume(name):
        query = s.results.report.volume_integrals.get_volume
        raw = query(cell_zones=[name])
        if isinstance(raw, dict):
            raw = raw.get(name, raw.get('net', raw.get('Net')))
        if isinstance(raw, (tuple, list)):
            matched = [entry[1] for entry in raw if isinstance(entry, (tuple, list))
                       and len(entry) == 2 and str(entry[0]).strip() == name]
            raw = matched[0] if len(matched) == 1 else raw[0] if len(raw) == 1 else raw
        if type(raw) in {float, int} and raw > 0 and math.isfinite(raw):
            return float(raw)
        raise ValueError('MATERIAL_STUDY_NATIVE_VOLUME_QUERY_FORMAT:' + str(raw)[:400])

    heater_volume = zone_volume(heater)
    housing_volume = zone_volume(housing)
    if (not math.isclose(heater_volume, 0.00018, rel_tol=1e-8)
            or not math.isclose(housing_volume, 0.016868308689420106, rel_tol=1e-8)):
        raise ValueError('MATERIAL_STUDY_ZONE_VOLUME_MISMATCH')

    before = state()
    before_catalog = solids.get_state()
    zone_rows = before['cell_zones']
    source = zone_rows['solid'][heater]['sources']['terms']['energy']
    source_value = source[0]['value']
    if (zone_rows['solid'][heater]['general']['material'] != 'aluminum'
            or len(source) != 1 or source[0]['option'] != 'value'
            or zone_rows['solid'][heater]['sources']['enable'] is not True
            or zone_rows['solid'][housing]['sources']['enable'] is not False
            or not math.isclose(source_value * heater_volume, 100, rel_tol=1e-8)
            or values('aluminum') != reference
            or not solver.fields.field_data.is_data_valid()):
        raise ValueError('MATERIAL_STUDY_BASELINE_STATE_MISMATCH')
    selected = point['object']
    if apply:
        if zone_rows['solid'][housing]['general']['material'] != 'aluminum':
            raise ValueError('MATERIAL_STUDY_HOUSING_NOT_ON_BASELINE')
        if point['group'] != 'A':
            if selected in solids.get_object_names():
                raise ValueError('MATERIAL_STUDY_DUPLICATE_NATIVE_OBJECT')
            solids.create(name=selected)
            solids[selected].set_state({key: {'option': 'constant', 'value': value}
                                        for key, value in point['properties'].items()})
            cell_zones.solid[housing].general.material.set_state(selected)
    current = state()
    if not solver.fields.field_data.is_data_valid():
        raise ValueError('MATERIAL_STUDY_PAIRED_SOLUTION_INVALID_AFTER_ASSIGNMENT')
    current_catalog = solids.get_state()
    if (current['cell_zones']['solid'][housing]['general']['material'] != selected
            or values(selected) != point['properties'] or values('aluminum') != reference):
        raise ValueError('MATERIAL_STUDY_NATIVE_READBACK_MISMATCH')
    # Reconstruct the sole permitted state change and demand exact overall equality.
    expected = before
    if apply:
        expected['cell_zones']['solid'][housing]['general']['material'] = selected
        if point['group'] != 'A':
            current_catalog.pop(selected)
    if expected != current or before_catalog != current_catalog:
        raise ValueError('MATERIAL_STUDY_PROTECTED_NATIVE_STATE_CHANGED')
    return {'point': point, 'properties_readback': values(selected),
            'aluminum_readback': values('aluminum'), 'protected_state_unchanged': True,
            'fluent_zone_ids': ids, 'heater_volume_m3': heater_volume,
            'housing_volume_m3': housing_volume,
            'heater_power_W': source_value * heater_volume, 'baseline_data_valid': True,
            'other_zone_materials': {name: row['general']['material']
                for kind in ('fluid', 'solid') for name, row in current['cell_zones'][kind].items()
                if name != housing}}


def native_lines(value, parameters, *, apply=True):
    checked = validate_contract(value)
    point = material_group(checked, parameters)
    return getsource(_native_material).splitlines() + [
        f"__vp_material_readback = _native_material(solver, {point!r}, {checked['materials']['A']!r}, apply={apply!r})"
    ]


def proof_code(value, group):
    parameters = {SELECTOR: float('ABCDE'.index(group))}
    lines = native_lines(value, parameters)
    if group == 'A':
        lines.append("solver.settings.setup.materials.database.list_properties(name='aluminum')")
    return '\n'.join(lines + [
        'import json',
        "print('UNLOCK_RESULT=' + json.dumps(__vp_material_readback, allow_nan=False))",
    ]) + '\n'


def validate_spec(spec, parameters=None):
    binding = (spec.execution_contract or {}).get(KEY)
    if binding is None:
        if any(p.name == SELECTOR or p.collection_path == KEY for p in spec.parameters):
            raise ValueError('MATERIAL_STUDY_SELECTOR_REQUIRES_SEALED_CONTRACT')
        return None
    if not is_binding(binding):
        raise ValueError('MATERIAL_STUDY_WORKER_BINDING_INVALID')
    value = binding['contract']
    guard = spec.solver.thermal_guard or {}
    followup = (spec.execution_contract or {}).get('material_followup') or {}
    checkpoint = followup.get('checkpoint')
    original = (CASE_SHA256, DATA_SHA256)
    source = (spec.connection.baseline_sha256, guard.get('data_sha256'))
    allowed = source == original or (checkpoint and followup.get('kind') == 'correct_e'
        and source == (checkpoint['case_sha256'], checkpoint['data_sha256']))
    if checkpoint and parameters is not None and material_group(value, parameters)['group'] != 'E':
        raise ValueError('MATERIAL_CHECKPOINT_REQUIRES_GROUP_E')
    if (len(spec.parameters) != 1 or spec.parameters[0].name != SELECTOR
            or spec.parameters[0].collection_path != KEY
            or not allowed
            or guard.get('window') != 201 or guard.get('heat_source_W') != 100
            or (spec.execution_contract or {}).get('execution_context_mode') != 'FRESH_CONTROLLED'
            or spec.solver.initialization != 'none'):
        raise ValueError('MATERIAL_STUDY_REQUIRES_ORIGINAL_CASE_DATA_AND_SOLVER')
    if parameters is not None:
        material_group(value, parameters)
    return value


def copy_inputs(case, data, directory, *, expected=None):
    paths = {'case': Path(case), 'data': Path(data)}
    if expected is None:
        expected = {'case': CASE_SHA256, 'data': DATA_SHA256}
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    output = {}
    for key, source in paths.items():
        if file_sha256(source) != expected[key]:
            raise ValueError('MATERIAL_STUDY_INPUT_SHA256_MISMATCH:' + key)
        destination = directory / source.name
        with source.open('rb') as original, destination.open('xb') as copy:
            shutil.copyfileobj(original, copy)
        if file_sha256(destination) != expected[key] or destination.samefile(source):
            raise ValueError('MATERIAL_STUDY_INDEPENDENT_COPY_MISMATCH:' + key)
        output[key] = str(destination.resolve())
    return output


def worker_copy(spec, parameters, directory):
    value = validate_spec(spec, parameters)
    if value is None:
        return spec
    followup = (spec.execution_contract or {}).get('material_followup') or {}
    checkpoint = followup.get('checkpoint')
    if checkpoint:
        expected = {key: checkpoint[key + '_sha256'] for key in ('case','data')}
        paths = copy_inputs(checkpoint['case'], checkpoint['data'], directory, expected=expected)
    else:
        expected = {'case': CASE_SHA256, 'data': DATA_SHA256}
        paths = copy_inputs(spec.connection.connect_kwargs['case_file_name'],
                            spec.solver.thermal_guard['data_file'], directory)
    conn = replace(spec.connection, baseline_sha256=expected['case'],
                   connect_kwargs={**spec.connection.connect_kwargs,'case_file_name':paths['case']})
    solver = replace(spec.solver, thermal_guard={**spec.solver.thermal_guard,
        'data_file': paths['data'],'data_sha256':expected['data']})
    return replace(spec, connection=conn, solver=solver)


def evaluate_measurements(spec, parameters, payload, reports, thermal_raw, last_iteration):
    from .codegen import normalize_computed_reports

    value = validate_spec(spec, parameters)
    expected = material_group(value, parameters)
    native = payload.get('material_study_readback') or {}
    if (native.get('point') != expected or native.get('protected_state_unchanged') is not True
            or native.get('properties_readback') != expected['properties']):
        raise ValueError('MATERIAL_STUDY_WORKER_READBACK_REQUIRED')
    samples = [normalize_computed_reports(item, set(TEMP_REPORTS)) for item in thermal_raw]
    if len(samples) != 201 or type(last_iteration) is not int or last_iteration < 201:
        raise ValueError('MATERIAL_STUDY_REQUIRES_201_NATIVE_SAMPLES')
    base = reports[TEMP_REPORTS[1]]['value']
    mass = expected['properties']['density'] * native['housing_volume_m3']
    return {'native_readback': native, 'group': expected['group'], 'material': expected['label'],
            'material_sha256': expected['sha256'], 'contract_sha256': value['sha256'],
            'reports': {row['name']: reports[row['name']] for row in globals()['reports']()},
            'observed_T_base_K': base, 'thermal_resistance_K_per_W': (base - 298.15) / 100,
            'housing_mass_kg': mass, 'temperature_window': [
                {'iteration': i, 'reports': sample}
                for i, sample in enumerate(samples, last_iteration - len(samples) + 1)]}


_CAPTURE_FILES = {'case': 'result.cas.h5', 'data': 'result.dat.h5',
                  'temperature_image': 'temperature.png', 'velocity_image': 'velocity.png'}
CAPTURE_MARKER = 'DSH_MATERIAL_CAPTURE='


def _capture(solver, destinations, housing_walls):
    """Read real solution fields and archive identical native post-processing views."""
    import json
    import math

    result = {}
    s = solver.settings
    housing = 'solid_housing'
    # Gradients can be unavailable when Fluent releases its temporary fields.
    # Never change the approved solver's memory controls to force availability.
    try:
        data = solver.fields.solution_variable_data
        gradient = data.get_data(variable_name='SV_T_G', zone_names=[housing])[housing].tolist()
        volumes = data.get_data(variable_name='SV_VOLUME', zone_names=[housing])[housing].tolist()
        if len(volumes) != 24030 or len(gradient) != 3 * len(volumes):
            raise ValueError('NATIVE_GRADIENT_CELL_SHAPE_MISMATCH')
        if (any(not math.isfinite(x) for x in gradient)
                or any(not math.isfinite(x) or x <= 0 for x in volumes)
                or not math.isclose(sum(volumes), 0.016868308689420106, rel_tol=1e-8)):
            raise ValueError('NATIVE_GRADIENT_CELL_VALUES_INVALID')
        magnitudes = [math.hypot(*gradient[i:i+3]) for i in range(0, len(gradient), 3)]
        result['gradient'] = {'status': 'NATIVE_READBACK', 'unit': 'K/m',
                              'volume_weighted_mean': sum(g*v for g, v in zip(magnitudes, volumes))/sum(volumes),
                              'max': max(magnitudes), 'cells': len(volumes),
                              'fields': ['SV_T_G', 'SV_VOLUME']}
    except Exception as exc:
        result['gradient'] = {'status': 'NOT_AVAILABLE', 'reason': str(exc)[:600]}
    try:
        setup = s.results.surfaces.plane_surface
        setup['material-flow-xy'] = {}
        plane = setup['material-flow-xy']
        plane.method.set_state('xy-plane')
        plane.z.set_state(0.04)
        if plane.method.get_state() != 'xy-plane' or not math.isclose(plane.z.get_state(), 0.04):
            raise ValueError('FLOW_PLANE_READBACK_MISMATCH')
        result['flow_plane'] = {'status': 'NATIVE_READBACK', 'axis': 'Z', 'position_m': 0.04}
    except Exception as exc:
        result['flow_plane'] = {'status': 'NOT_AVAILABLE', 'reason': str(exc)[:600]}
    for stem, field, surfaces in (
            ('temperature', 'temperature', housing_walls),
            ('velocity', 'velocity-magnitude', ['material-flow-xy'])):
        filename = stem + '.png'
        if stem == 'velocity' and result['flow_plane']['status'] != 'NATIVE_READBACK':
            result[stem+'_image'] = {'status': 'NOT_AVAILABLE', 'reason': 'FLOW_PLANE_NOT_CREATED'}
            continue
        try:
            name = 'material-study-' + stem
            contours = s.results.graphics.contour
            contours[name] = {}
            contour = contours[name]
            contour.field.set_state(field)
            contour.surfaces_list.set_state(surfaces)
            contour.filled.set_state(True)
            contour.node_values.set_state(True)
            if (contour.field.get_state() != field
                    or set(contour.surfaces_list.get_state()) != set(surfaces)):
                raise ValueError('CONTOUR_NATIVE_READBACK_MISMATCH')
            contour.display()
            s.results.graphics.views.auto_scale()
            picture = s.results.graphics.picture
            picture.use_window_resolution.set_state(False)
            picture.x_resolution.set_state(1600)
            picture.y_resolution.set_state(1000)
            picture.save_picture(file_name=destinations[stem + "_image"])
            result[stem+'_image'] = {'status': 'REQUEST_ACK', 'field': field,
                                     'surfaces': list(surfaces), 'filename': filename}
        except Exception as exc:
            result[stem+'_image'] = {'status': 'NOT_AVAILABLE', 'reason': str(exc)[:600]}
    try:
        s.file.write_case_data(file_name=destinations['case'])
        result['case_data'] = {'status': 'REQUEST_ACK'}
    except Exception as exc:
        result['case_data'] = {'status': 'NOT_AVAILABLE', 'reason': str(exc)[:600]}
    print('DSH_MATERIAL_CAPTURE=' + json.dumps(result, allow_nan=False))


def capture_code(directory):
    destinations = {key: str(Path(directory) / name) for key, name in _CAPTURE_FILES.items()}
    return getsource(_capture) + f'\n_capture(solver, {destinations!r}, {list(HOUSING_WALLS)!r})\n'


def artifact_capture(directory, stdout):
    directory = Path(directory)
    receipts = [line[len(CAPTURE_MARKER):] for line in stdout.splitlines()
                if line.startswith(CAPTURE_MARKER)]
    if len(receipts) != 1:
        return {'status': 'EVIDENCE_INCOMPLETE', 'reason': 'MATERIAL_CAPTURE_ACK_MISSING'}
    result = json.loads(receipts[0])
    files = {}
    for key, name in _CAPTURE_FILES.items():
        path = directory / name
        acknowledged = result.get('case_data' if key in {'case', 'data'} else key, {}).get('status')
        if acknowledged == 'REQUEST_ACK' and path.is_file() and not path.is_symlink() and path.stat().st_size:
            with path.open('rb') as stream:
                magic = stream.read(8)
            expected = b'\x89PNG\r\n\x1a\n' if name.endswith('.png') else b'\x89HDF\r\n\x1a\n'
            if magic == expected:
                files[key] = {'path': str(path.resolve()), 'bytes': path.stat().st_size, 'sha256': file_sha256(path)}
    status = 'NATIVE_ARTIFACTS_COMPLETE' if set(files) == set(_CAPTURE_FILES) else 'EVIDENCE_INCOMPLETE'
    return {'status': status, 'files': files, 'native_details': result}
