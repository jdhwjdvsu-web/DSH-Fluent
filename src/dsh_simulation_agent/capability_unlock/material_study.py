"""Task-owned, review-bound native proof for the 100 W material matrix."""
from datetime import datetime, timezone
import json
import re
from uuid import uuid4

from dsh_fluent.material_study import (
    CASE_SHA256,
    DATA_SHA256,
    contract,
    copy_inputs,
    fixed_materials,
    material_group,
    proof_code,
    PROPERTIES,
    SELECTOR,
)

from .resources import BeforeMutationError, safe_path, sha


def _folder(controller, task, session):
    current = controller.app.state.store.task(task)
    if current.get('stopped') or current['session_id'] != session:
        raise BeforeMutationError('MATERIAL_STUDY_TASK_SESSION_MISMATCH')
    return safe_path(controller.workspace, controller.workspace / 'material-studies' / task / session)


def _prior(controller, task):
    prior = controller.app.state.reviews.require(task, 'prior')['draft']
    plan = prior['payload']['content'].get('plan_object') or {}
    value = plan.get('material_study') or {}
    materials = value.get('materials')
    selected = ({group: {name: row.get(name) for name in PROPERTIES}
                 for group, row in materials.items()}
                if isinstance(materials, dict) and all(isinstance(r, dict) for r in materials.values())
                else None)
    return prior['sha'], contract(selected)


def _save(path, value):
    with path.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)


def _proof_reference(path, payload):
    return {**payload, 'evidence_path': str(path), 'proof_sha256': sha(path)}


def _verify_native_aluminum(receipt):
    expected = fixed_materials()['A']
    value = receipt['value']
    stdout = receipt['native_output']['text']
    rows = re.findall(r'(?im)^\s*(density|cp\s*\(specific heat\)|thermal conductivity)\s+'
                      r'.*?\bconstant\b\s+([0-9.eE+-]+)\s*$', stdout)
    if (value.get('aluminum_readback') != expected
            or [float(item[1]) for item in rows] != list(expected.values())):
        raise ValueError('MATERIAL_STUDY_NATIVE_ALUMINUM_DATABASE_PROOF_MISSING')
    return {**value, 'native_database_aluminum': expected}


def _source(controller, task):
    resources = controller.resources(task)
    if (set(resources) != {'case', 'data'} or sha(resources['case']) != CASE_SHA256
            or sha(resources['data']) != DATA_SHA256):
        raise BeforeMutationError('MATERIAL_STUDY_EXPECTS_ORIGINAL_PAIRED_INPUTS')
    return resources


def _enter(controller, task, session):
    native = controller.native_for(task, session)
    if native.gateway is not None:
        controller.check_release(task)
        native.release_idle()
    return native


def _leave(native):
    if native.gateway is not None:
        native.close(normal_only=True)
    if native.status.get('cleanup_unconfirmed'):
        raise RuntimeError('MATERIAL_STUDY_NATIVE_PROOF_CLEANUP_UNCONFIRMED')


def observe_baseline(controller, task, session):
    """Read the A input and Fluent built-in database before any scientific approval."""
    folder = _folder(controller, task, session)
    resources = _source(controller, task)
    native = _enter(controller, task, session)
    folder = safe_path(controller.workspace, folder / ('baseline-' + uuid4().hex))
    pair = copy_inputs(resources['case'], resources['data'], folder)
    try:
        controller.connect_native(task, session, pair, seconds=240)
        receipt = native.host(proof_code(contract(fixed_materials()), 'A'))
        value = _verify_native_aluminum(receipt)
    finally:
        _leave(native)
    if sha(pair['case']) != CASE_SHA256 or sha(pair['data']) != DATA_SHA256:
        raise ValueError('MATERIAL_STUDY_BASELINE_OBSERVATION_CHANGED_INPUTS')
    raw_source = safe_path(controller.evidence, receipt['evidence'], exists=True)
    raw_copy = folder / 'native-baseline-raw.json'
    with raw_copy.open('xb') as stream:
        stream.write(raw_source.read_bytes())
    if sha(raw_copy) != receipt['sha256']:
        raise ValueError('MATERIAL_STUDY_BASELINE_RAW_IDENTITY_CHANGED')
    record = {**value, 'status': 'NATIVE_CASE_AND_DATABASE_ALUMINUM_VERIFIED',
              'raw_evidence': str(raw_copy), 'raw_sha256': receipt['sha256'],
              'task': task, 'session': session, 'code_sha256': controller.code_identity(),
              'case_sha256': CASE_SHA256, 'data_sha256': DATA_SHA256,
              'material_write_calls': 0, 'solver_iterations_requested': 0}
    path = folder / 'native-baseline.json'
    _save(path, record)
    return {**record, 'evidence_path': str(path), 'evidence_sha256': sha(path)}


def build_mapping(controller, task, session, payload):
    """Use the existing owned MCP lifecycle; no initialization, iteration or solve."""
    folder = _folder(controller, task, session)
    if set(payload) != {'materials'}:
        raise BeforeMutationError('MATERIAL_STUDY_MAPPING_INPUT_FIELDS')
    prior_sha, approved = _prior(controller, task)
    if contract(payload['materials']) != approved:
        raise BeforeMutationError('MATERIAL_STUDY_MAPPING_DIFFERS_FROM_PRIOR')
    resources = _source(controller, task)
    native = _enter(controller, task, session)
    folder = safe_path(controller.workspace, folder / ('mapping-' + uuid4().hex))
    folder.mkdir(parents=True, exist_ok=False)
    groups = {}
    for index, group in enumerate('ABCDE'):
        point = material_group(approved, {SELECTOR: index})
        pair = copy_inputs(resources['case'], resources['data'], folder / group)
        try:
            controller.connect_native(task, session, pair, seconds=240)
            receipt = native.host(proof_code(approved, group), mutates=group != 'A')
            actual = receipt['value']
            if (actual.get('point') != point or actual.get('properties_readback') != point['properties']
                    or actual.get('aluminum_readback') != approved['materials']['A']
                    or actual.get('protected_state_unchanged') is not True
                    or actual.get('baseline_data_valid') is not True):
                raise ValueError('MATERIAL_STUDY_GROUP_PROOF_INVALID:' + group)
            if group == 'A':
                actual = _verify_native_aluminum(receipt)
            record = {**actual, 'raw_evidence': receipt['evidence'], 'raw_sha256': receipt['sha256'],
                      'resources': {'case': {'path': pair['case'], 'sha256': CASE_SHA256},
                                    'data': {'path': pair['data'], 'sha256': DATA_SHA256}}}
            groups[group] = record
            _save(folder / group / 'native-readback.json', record)
        finally:
            # Assignment is an in-memory probe on the sacrificial copy. The Worker
            # reapplies it from the same verified inputs and independently reads it.
            _leave(native)
        if sha(pair['case']) != CASE_SHA256 or sha(pair['data']) != DATA_SHA256:
            raise ValueError('MATERIAL_STUDY_MAPPING_CHANGED_INPUT_FILES')
    if _prior(controller, task)[0] != prior_sha:
        raise ValueError('MATERIAL_STUDY_PRIOR_CHANGED_DURING_MAPPING')
    path = folder / 'mapping-proof.json'
    result = {'status': 'MATERIAL_STUDY_NATIVE_READBACK_VERIFIED', 'task': task, 'session': session,
              'prior_sha256': prior_sha, 'code_sha256': controller.code_identity(),
              'contract': approved, 'groups': groups,
              'created_at': datetime.now(timezone.utc).isoformat(), 'solver_iterations_requested': 0}
    _save(path, result)
    return _proof_reference(path, result)


def mapping_proof(controller, task, session, proof_sha256):
    """Revalidate the current accepted prior, code, copies, and each raw readback."""
    if not isinstance(proof_sha256, str) or re.fullmatch('[a-f0-9]{64}', proof_sha256) is None:
        raise ValueError('MATERIAL_STUDY_PROOF_SHA256_REQUIRED')
    folder = _folder(controller, task, session)
    candidates = (safe_path(controller.workspace, path, exists=True)
                  for path in folder.glob('mapping-*/mapping-proof.json'))
    matches = [path for path in candidates if sha(path) == proof_sha256]
    if len(matches) != 1:
        raise ValueError('MATERIAL_STUDY_PROOF_MISSING_OR_AMBIGUOUS')
    path = matches[0]
    result = json.loads(path.read_text(encoding='utf-8'))
    prior_sha, approved = _prior(controller, task)
    if (result['prior_sha256'] != prior_sha or result['contract'] != approved
            or result['task'] != task or result['session'] != session
            or result['code_sha256'] != controller.code_identity()
            or result['status'] != 'MATERIAL_STUDY_NATIVE_READBACK_VERIFIED'
            or set(result['groups']) != set('ABCDE')):
        raise ValueError('MATERIAL_STUDY_PROOF_NO_LONGER_CURRENT')
    for index, group in enumerate('ABCDE'):
        record = result['groups'][group]
        expected = material_group(approved, {SELECTOR: index})
        evidence = safe_path(controller.evidence, record['raw_evidence'], exists=True)
        if (sha(evidence) != record['raw_sha256'] or record['point'] != expected
                or record['properties_readback'] != expected['properties']
                or record['aluminum_readback'] != approved['materials']['A']
                or record['protected_state_unchanged'] is not True):
            raise ValueError('MATERIAL_STUDY_GROUP_PROOF_CHANGED:' + group)
        for kind, fingerprint in (('case', CASE_SHA256), ('data', DATA_SHA256)):
            source = safe_path(controller.workspace, record['resources'][kind]['path'], exists=True)
            if not source.is_relative_to(path.parent / group) or sha(source) != fingerprint:
                raise ValueError('MATERIAL_STUDY_MAPPED_COPY_CHANGED:' + group)
    return _proof_reference(path, result)
