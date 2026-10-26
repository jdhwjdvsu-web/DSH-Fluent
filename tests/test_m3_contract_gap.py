"""Offline contract probes of the unchanged baseline; no Fluent or API calls."""
import copy
import importlib.util
import json
from pathlib import Path

import pytest

from dsh_fluent import perforated_wall_position as position
from dsh_fluent import position_qualification
from dsh_fluent.numerical_policy import validate_policy


def adapter_fixture(tmp_path):
    source = Path(__file__).parent / 'fluent/test_perforated_wall_position.py'
    spec = importlib.util.spec_from_file_location('m3_existing_position_fixture', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.fixture(tmp_path, 7, 5)


def test_native_policy_cannot_be_enabled_by_changing_version_only(tmp_path):
    adapter, _, _ = adapter_fixture(tmp_path)
    candidate = copy.deepcopy(adapter)
    candidate['qualification']['geometry_rule_version'] = 'fluent_native_tagging.v1'
    candidate.pop('adapter_sha256')
    candidate['adapter_sha256'] = position.digest(candidate)
    with pytest.raises(ValueError, match='Trusted native tagging identity binding required'):
        position.validate_adapter(candidate)
    position.validate_adapter(adapter)


def test_native_tag_receipt_cannot_replace_polygon_mesh_input(tmp_path):
    adapter, _, values = adapter_fixture(tmp_path)
    # Synthetic transport shape only: never evidence of a Fluent marker or PASS.
    tags = {'source': 'OFFLINE_FIXTURE', 'tagged_faces': list(range(35))}
    with pytest.raises(KeyError, match='vertices'):
        position.geometry_gate(adapter, position.transform(adapter, values),
                               {'injection': tags, 'extraction': tags})


def test_admit_requires_legacy_mesh_file_before_any_other_admission(tmp_path):
    folder = tmp_path / 'native-only'
    folder.mkdir()
    for name in ('qualification_summary.json', 'qualified_position_adapter.json',
                 'native_import_readback.json', 'geometry_mapping_validation.json',
                 'source_restore.json', 'native_tagging.json'):
        (folder / name).write_text(json.dumps({'fixture': True}), encoding='utf-8')
    with pytest.raises(ValueError, match='Missing/invalid position qualification artifact'):
        position_qualification.admit(folder, allowed_root=tmp_path,
                                    profile={}, task_id='OFFLINE_ONLY')


def test_unchanged_numerics_does_not_require_dpm_change_qualification():
    assert validate_policy(None) is None


def test_short_case_identity_is_rejected_by_existing_contract(tmp_path):
    adapter, _, _ = adapter_fixture(tmp_path)
    adapter['case_sha256'] = '9938feb948c6c19e6337b16816c629af30a346a75b9e91f6412cc88c52bd2b'
    adapter.pop('adapter_sha256')
    adapter['adapter_sha256'] = position.digest(adapter)
    with pytest.raises(ValueError, match='execution identity is invalid'):
        position.validate_adapter(adapter)
