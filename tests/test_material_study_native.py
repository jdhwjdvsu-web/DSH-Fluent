"""Offline contract, real generated transaction structure and native guard fixtures."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from dsh_fluent import material_study as study
from dsh_fluent.codegen import build_evaluate_point_code, build_extension_code
from dsh_fluent.spec import ExperimentSpec
from dsh_simulation_agent.capability_unlock.material_study import _verify_native_aluminum
from dsh_simulation_agent.capability_unlock.resources import digest


ROOT = Path(__file__).resolve().parents[1]


def binding():
    core = {'contract': study.contract(study.fixed_materials()), 'scope_sha256': '1' * 64,
            'task_id': 'p1-task-' + '1' * 32, 'session_id': 'simulation-' + '2' * 32,
            'mapping_review_id': 'delegated-review-123', 'mapping_proof_sha256': '2' * 64,
            'code_sha256': '3' * 64}
    return {**core, 'binding_sha256': digest(core)}


def experiment():
    raw = json.loads((ROOT / 'config/fluent/scientific-presets/thermal-continuation-reference.json')
                     .read_text(encoding='utf-8'))['spec']
    raw['parameters'] = [study.parameter_dict()]
    raw['design_points'] = [{'name': g, 'values': {study.SELECTOR: i}} for i, g in enumerate('ABCDE')]
    raw['reports'].extend(study.reports())
    raw['objective']['report'] = study.TEMP_REPORTS[1]
    raw['execution_contract'][study.KEY] = binding()
    return ExperimentSpec.from_dict(raw)


def test_frozen_matrix_and_binding_reject_modified_rows():
    assert study.is_binding(binding())
    bad = binding()
    bad['contract']['materials']['A']['thermal_conductivity'] = 300
    assert not study.is_binding(bad)
    bad = binding()
    bad['scope_sha256'] = '4' * 64
    assert not study.is_binding(bad)
    for invalid in (True, None, 1.1, -1, 5):
        with pytest.raises(ValueError, match='EXACT_SELECTOR'):
            study.material_group(binding()['contract'], {study.SELECTOR: invalid})
    alternative = study.fixed_materials()
    alternative['C']['thermal_conductivity'] = 394.0
    assert (study.contract(alternative)['sha256']
            != study.contract(study.fixed_materials())['sha256'])
    alternative['C']['thermal_conductivity'] = 15
    with pytest.raises(ValueError, match='OUTSIDE_GRADE_BOUNDS'):
        study.contract(alternative)


def test_native_aluminum_database_requires_actual_values():
    expected = study.fixed_materials()['A']
    fixture = {'value': {'aluminum_readback': expected}, 'native_output': {'text': (
        'Density kg/m^3 constant 2719\n'
        'Cp (Specific Heat) J/(kg K) constant 871\n'
        'Thermal Conductivity W/(m K) constant 202.4\n')}}
    assert _verify_native_aluminum(fixture)['native_database_aluminum'] == expected
    fixture['native_output']['text'] = fixture['native_output']['text'].replace('202.4', '200.0')
    with pytest.raises(ValueError, match='ALUMINUM_DATABASE_PROOF_MISSING'):
        _verify_native_aluminum(fixture)


def test_copy_inputs_rejects_unverified_source_and_makes_independent_files(tmp_path, monkeypatch):
    case, data = tmp_path / 'study.cas.h5', tmp_path / 'study.dat.h5'
    case.write_bytes(b'offline case fixture')
    data.write_bytes(b'offline data fixture')
    with pytest.raises(ValueError, match='INPUT_SHA256_MISMATCH:case'):
        study.copy_inputs(case, data, tmp_path / 'rejected')
    monkeypatch.setattr(study, 'CASE_SHA256', study.file_sha256(case))
    monkeypatch.setattr(study, 'DATA_SHA256', study.file_sha256(data))
    one = study.copy_inputs(case, data, tmp_path / 'one')
    two = study.copy_inputs(case, data, tmp_path / 'two')
    assert not Path(one['case']).samefile(two['case'])
    assert not Path(one['case']).samefile(case)
    assert not Path(one['data']).samefile(data)
    assert study.file_sha256(two['data']) == study.file_sha256(data)


def test_codegen_reloads_inputs_and_maps_before_existing_solve():
    spec = experiment()
    code = build_evaluate_point_code(spec, spec.design_points[1])
    p = code.index("__vp_material_readback = _native_material")
    assert code.index("solver.settings.file.read_case") < code.index("solver.settings.file.read_data") < p
    assert p < code.index("solver.settings.solution.run_calculation.iterate")
    assert "solver.settings.material_study" not in code
    assert "'apply=True'" not in code
    assert "apply=True)" in code and "apply=False)" in code
    assert "housing-base-temperature" in code
    compile(code, "worker-material-evaluation", "exec")
    extension = build_extension_code(spec, spec.design_points[1])
    assert "__vp_material_readback = _native_material" in extension
    assert "apply=True)" not in extension and "read_data" not in extension
    compile(extension, "worker-material-extension", "exec")
    proof = study.proof_code(binding()['contract'], 'A')
    assert 'list_properties(name=' in proof and '.iterate(' not in proof
    compile(proof, 'material-mapping-only', 'exec')


def test_measurements_use_readback_and_complete_native_window():
    spec = experiment()
    point = study.material_group(binding()['contract'], {study.SELECTOR: 0})
    native = {'point': point, 'protected_state_unchanged': True, 'properties_readback': point['properties'],
              'housing_volume_m3': study.HOUSING_VOLUME}
    raw_reports = {r['name']: {'value': 300, 'unit': r['unit']} for r in study.reports()}
    history = [{name: 300.0 for name in study.TEMP_REPORTS} for _ in range(201)]
    values = study.evaluate_measurements(spec, {study.SELECTOR: 0}, {'material_study_readback': native},
                                         raw_reports, history, 250)
    assert values['thermal_resistance_K_per_W'] == pytest.approx(.0185)
    assert values['housing_mass_kg'] == pytest.approx(study.HOUSING_VOLUME * 2719)
    assert values['temperature_window'][0]['iteration'] == 50
    assert values['temperature_window'][-1]['iteration'] == 250
    with pytest.raises(ValueError, match='201_NATIVE'):
        study.evaluate_measurements(spec, {study.SELECTOR: 0}, {'material_study_readback': native},
                                    raw_reports, history[:-1], 250)


class Node:
    def __init__(self, get, set=None):
        self._get, self._set = get, set

    def get_state(self):
        return deepcopy(self._get())

    def set_state(self, value):
        self._set(value)

    def is_active(self):
        return False

    def __getitem__(self, key):
        return Node(lambda: self._get()[key], lambda value: self._get().__setitem__(key, value))

    def __getattr__(self, key):
        return self[key]

    def get_object_names(self):
        return list(self._get())

    def create(self, *, name):
        self._get()[name] = {}


def fake_solver(*, invalid_air=False):
    catalog = {'aluminum': {k: {'option': 'value', 'value': v}
                            for k, v in study.fixed_materials()['A'].items()}}
    zones = {'solid': {
        'solid_heater': {'general': {'material': 'aluminum'},
                         'sources': {'enable': True, 'terms': {'energy': [
                             {'option': 'value', 'value': 555555.5555555562}]}}},
        'solid_housing': {'general': {'material': 'aluminum'}, 'sources': {'enable': False}}},
        'fluid': {'fluid_air': {'general': {'material': 'air'}}}}
    def state(value):
        return Node(lambda: value)
    def assign(value):
        zones['solid']['solid_housing']['general']['material'] = value
        if invalid_air:
            zones['fluid']['fluid_air']['general']['material'] = 'modified'
    cell_zones = state(zones)
    cell_zones.solid = {'solid_housing': SimpleNamespace(general=SimpleNamespace(material=Node(
        lambda: zones['solid']['solid_housing']['general']['material'], assign)))}
    wall = {'thermal': {'thermal_condition': 'Coupled', 'wall_thickness': {'value': 0},
                        'heat_generation_rate': {'value': 0}, 'enable_shell_conduction': False,
                        'contact_resistance': None}}
    volume_report = SimpleNamespace(get_volume=lambda cell_zones: {
        cell_zones[0]: .00018 if cell_zones == ['solid_heater'] else study.HOUSING_VOLUME
    })
    settings = SimpleNamespace(
        results=SimpleNamespace(report=SimpleNamespace(volume_integrals=volume_report)),
        setup=SimpleNamespace(models=state({}),
        boundary_conditions=state({}), materials=SimpleNamespace(solid=state(catalog), fluid=state({})),
        cell_zone_conditions=cell_zones),
        solution=SimpleNamespace(methods=state({}), controls=state({}),
                                 monitor=SimpleNamespace(residual=state({}))))
    settings.setup.boundary_conditions.wall = state({study.BASE: wall, study.BASE_SHADOW: wall})
    ids = {'solid_housing': 3, 'solid_heater': 2, study.BASE: 60, study.BASE_SHADOW: 113}
    fields = SimpleNamespace(solution_variable_info=SimpleNamespace(
        get_zones_info=lambda: {k: SimpleNamespace(zone_id=v) for k,v in ids.items()}),
        reduction=SimpleNamespace(area=lambda **_: .0036),
        field_data=SimpleNamespace(is_data_valid=lambda: True))
    return SimpleNamespace(settings=settings, fields=fields), zones, catalog


def test_native_algorithm_preserves_original_aluminum_and_only_changes_housing():
    fixed = study.fixed_materials()
    spec = study.contract(fixed)
    solver, zones, catalog = fake_solver()
    baseline = study.material_group(spec, {study.SELECTOR: 0})
    displaced = study.material_group(spec, {study.SELECTOR: 2})
    assert study._native_material(solver, baseline, fixed['A'], apply=True)['protected_state_unchanged']
    assert set(catalog) == {'aluminum'}
    assert study._native_material(solver, displaced, fixed['A'], apply=True)['protected_state_unchanged']
    assert zones['solid']['solid_housing']['general']['material'] == displaced['object']
    assert zones['solid']['solid_heater']['general']['material'] == 'aluminum'
    assert catalog['aluminum']['thermal_conductivity']['value'] == 202.4
    assert study._native_material(solver, displaced, fixed['A'], apply=False)['properties_readback'] == fixed['C']

    changed, _, _ = fake_solver(invalid_air=True)
    with pytest.raises(ValueError, match='PROTECTED_NATIVE_STATE_CHANGED'):
        study._native_material(changed, displaced, fixed['A'], apply=True)


def test_artifact_capture_requires_ack_and_real_signatures(tmp_path):
    (tmp_path / 'temperature.png').write_bytes(b'not a png')
    (tmp_path / 'result.cas.h5').write_bytes(b'\x89HDF\r\n\x1a\n')
    receipt = {'temperature_image': {'status': 'REQUEST_ACK'}, 'case_data': {'status': 'REQUEST_ACK'}}
    archive = study.artifact_capture(tmp_path, study.CAPTURE_MARKER + json.dumps(receipt))
    assert archive['status'] == 'EVIDENCE_INCOMPLETE'
    assert set(archive['files']) == {'case'}
    compile(study.capture_code(tmp_path), 'material-result-capture', 'exec')
