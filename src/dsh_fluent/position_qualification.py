"""Task-scoped admission of zero-iteration position evidence, not CFD approval."""
import copy
import hashlib
import json
from pathlib import Path

from .perforated_wall_position import (validate_adapter, digest, transform, GEOMETRY_RULE_VERSION,
                                     NATIVE_TAGGING_RULE_VERSION, NATIVE_RULES,
                                     geometry_gate, protected_model, render_candidate, position_readback_matches,
                                     changed_position_identities)
from .profile_store import case_sha256


def admit_basic(directory, *, allowed_root, task_id, session_id, code_sha256, generation, trusted_receipts):
    """Separate native-basic admission; never calls/weakens historical admit.

    A prepared execution contract may contain UNKNOWN enhanced analysis. It
    cannot substitute UNKNOWN native state, or claim candidate write/mapping.
    """
    from .perforated_wall_position import BASIC_POLICY
    root=Path(allowed_root).resolve();folder=Path(directory).resolve()
    if folder==root or not folder.is_relative_to(root):raise ValueError('BASIC_QUALIFICATION_PATH_OUTSIDE_WORKSPACE')
    names=('native-basic.json','native-raw.json','position-adapter.json','profile.json')
    docs={}
    for name in names:
        p=folder/name
        for cursor in (p,*p.parents):
            if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(),'st_file_attributes',0)&0x400):
                raise ValueError('BASIC_QUALIFICATION_REPARSE_REFUSED')
            if cursor==root:break
        if not p.is_file() or p.stat().st_size>64*1024*1024:raise ValueError('BASIC_QUALIFICATION_FILE_MISSING_OR_LARGE')
        raw=p.read_bytes()
        if not isinstance(trusted_receipts,dict) or trusted_receipts.get(name)!=hashlib.sha256(raw).hexdigest():
            raise ValueError('BASIC_SERVER_OWNED_RECEIPT_HASH_REQUIRED')
        docs[name]=json.loads(raw)
    receipt,raw,a,profile=(docs[n] for n in names);b=receipt['binding']
    if (receipt.get('policy')!=BASIC_POLICY or b['task_id']!=task_id or b['session_id']!=session_id
            or b['code_sha256']!=code_sha256 or b['generation']!=list(generation)
            or raw.get('task')!=task_id or raw.get('session')!=session_id or raw.get('mutates_model') is not False
            or raw.get('case_sha256')!=b['case_sha256']
            or raw.get('result',{}).get('status')!='ok'
            or hashlib.sha256(raw.get('code','').encode()).hexdigest()!=receipt['collector_code_sha256']):
        raise ValueError('BASIC_CURRENT_NATIVE_IDENTITY_REQUIRED')
    if (receipt.get('raw_receipt_sha256')!=trusted_receipts['native-raw.json']
            or b.get('raw_receipt_sha256')!=trusted_receipts['native-raw.json']):
        raise ValueError('BASIC_RAW_RECEIPT_SHA_BINDING_REQUIRED')
    lines=str(raw['result'].get('stdout','')).splitlines()
    values=[json.loads(line[len('UNLOCK_RESULT='):]) for line in lines if line.startswith('UNLOCK_RESULT=')]
    if len(values)!=1:raise ValueError('BASIC_EXACT_NATIVE_READBACK_REQUIRED')
    v=values[0];g=v['model']['model_setup']['injection'][0]
    if (v.get('errors') or v.get('native_model_on') is not True
            or v.get('native_model_valid')!=[True] or v.get('data_valid') is not True
            or v.get('temperature_unit',{}).get('unit_name')!='K'
            or v['temperature_unit'].get('scale_factor')!=1 or v['temperature_unit'].get('offset')!=0):
        raise ValueError('BASIC_NATIVE_STATE_OR_KELVIN_UNVERIFIED')
    for wall,sign in [('wall-liner',1),('wall-liner-cold',-1)]:
        tags=v['surfaces'][wall]['tagged_face_values']
        if (not tags or any(type(x) not in (float,int) or not __import__('math').isfinite(x) or x not in (0,sign) for x in tags)
                or sign not in tags or len(tags)!=len(v['surfaces'][wall]['faces'])):raise ValueError('BASIC_NATIVE_TAGS_INVALID')
    a=validate_adapter(a)
    expected_inventory=[{'name':name,'type':kind,'definition':definition}
        for kind,items in v['setup']['boundary_conditions'].items()
        if kind not in {'perforated_wall','settings','non_reflecting_bc'} and items
        for name,definition in items.items()]
    expected_inventory=sorted(expected_inventory,key=lambda x:(x['type'],x['name']))
    actual_inventory=sorted(v.get('boundary_inventory',[]),key=lambda x:(x['type'],x['name']))
    if (not actual_inventory or actual_inventory!=expected_inventory
            or sorted(profile['signature']['boundaries'],key=lambda x:(x['type'],x['name']))!=expected_inventory):
        raise ValueError('COMPLETE_NATIVE_BOUNDARY_INVENTORY_REQUIRED')
    if (a['qualification']['policy']!=BASIC_POLICY or a['model_state']!=v['model']
            or a['native_evidence_binding']!=b or profile['case_sha256']!=b['case_sha256']
            or profile['signature']['native_controls']['position_groups']!=[a]
            or profile['signature']['native_controls']['perforated_wall']!=v['model']
            or Path(a.get('artifact_directory','')).resolve()!=folder/'candidates'
            or case_sha256(profile['case_file'])!=b['case_sha256']):
        raise ValueError('BASIC_DESCRIPTOR_PROFILE_OR_SOURCE_CASE_DRIFT')
    return {'adapter':a,'profile':profile,'source_native_basic_validation':'PASS',
            'candidate_status':'PREPARED_FOR_GUARDED_EXECUTION','enhanced_geometry_analysis':'UNKNOWN',
            'per_hole_mapping_verification':'NOT_VERIFIED','solver_executed':False,
            'artifacts':{name:str(folder/name) for name in names}}


def catalog_view(profile):
    """Non-mutating descriptor view; archived evidence never gains authority.

    Strict admission and Runner validation remain unchanged. An invalid or
    obsolete position group stays in the original Profile for historical
    display, but is not passed to executable parameter discovery. This is
    descriptor validation, not a replay of native evidence or API admission.
    """
    signature = copy.deepcopy(profile.get('signature') or {})
    audit = {'geometry_rule_version': GEOMETRY_RULE_VERSION, 'groups': [],
             'blocked_count': 0, 'source_profile_modified': False,
             'solver_executed': False, 'online_admission_performed': False}
    controls = signature.get('native_controls', {})
    if not isinstance(controls, dict):
        signature['native_controls'] = {}
        audit['blocked_count'] = 1
        audit['groups'].append({'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
                               'descriptor_available': False, 'solver_executed': False,
                               'reason': 'Native controls container is not a mapping'})
        return signature, audit
    groups = controls.get('position_groups', [])
    if not isinstance(groups, list):
        controls['position_groups'] = []
        audit['blocked_count'] = 1
        audit['groups'].append({'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
                               'descriptor_available': False, 'solver_executed': False,
                               'reason': 'Position groups container is not a list'})
        return signature, audit
    current = []
    for ordinal, group in enumerate(groups):
        row = {'ordinal': ordinal, 'status': 'INVALID_OR_UNVERIFIED_NONEXECUTABLE',
               'descriptor_available': False, 'solver_executed': False}
        if isinstance(group, dict):
            qualification = group.get('qualification')
            row.update(adapter_sha256=group.get('adapter_sha256'),
                       source_task_id=group.get('task_id'),
                       case_sha256=group.get('case_sha256'),
                       geometry_rule_version=(qualification.get('geometry_rule_version')
                                              if isinstance(qualification, dict) else None))
        try:
            checked = validate_adapter(group)
            if (checked['case_sha256'] != profile.get('case_sha256')
                    or checked['model_state'] != controls.get('perforated_wall')):
                raise ValueError('Position descriptor Case/native baseline mismatch')
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, OverflowError) as exc:
            row['reason'] = str(exc)
            if str(exc) == 'Position geometry policy changed; requires new native qualification and approval':
                row['status'] = 'LEGACY_POLICY_NONEXECUTABLE'
            audit['blocked_count'] += 1
        else:
            current.append(checked)
            row.update(status='CURRENT_POLICY_DESCRIPTOR_VALID', descriptor_available=True,
                       reason='Strict descriptor validation only; Task admission and execution configuration validation still required')
        audit['groups'].append(row)
    if 'position_groups' in controls:
        controls['position_groups'] = current
    return signature, audit


def admit(directory, *, allowed_root, profile, task_id, trusted_native_receipts=None):
    for candidate in (Path(allowed_root).absolute(),Path(directory).absolute()):
        for cursor in (candidate,*candidate.parents):
            if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(),'st_file_attributes',0)&0x400):
                raise ValueError('Reparse point in position qualification path')
    root=Path(allowed_root).resolve(); folder=Path(directory).resolve()
    if folder==root or not folder.is_relative_to(root) or folder.is_symlink():
        raise ValueError('Position qualification must be inside an explicit run directory')
    adapter_path=folder/'qualified_position_adapter.json'
    if adapter_path.is_symlink() or not adapter_path.is_file() or getattr(adapter_path.lstat(),'st_file_attributes',0)&0x400 or adapter_path.stat().st_size>64*1024*1024:
        raise ValueError('Missing/invalid position qualification artifact')
    descriptor=json.loads(adapter_path.read_bytes())
    native_rule=(descriptor.get('qualification') or {}).get('geometry_rule_version') in NATIVE_RULES
    names=('qualification_summary.json','qualified_position_adapter.json','native_import_readback.json',
           'geometry_mapping_validation.json','source_restore.json',
           'native_tagging.json' if native_rule else 'native_meshes.json')
    documents={}; hashes={}
    for name in names:
        path=folder/name
        if path.is_symlink() or not path.is_file() or getattr(path.lstat(),'st_file_attributes',0)&0x400 or path.stat().st_size>64*1024*1024:
            raise ValueError('Missing/invalid position qualification artifact')
        raw=path.read_bytes(); documents[name]=json.loads(raw); hashes[name]=hashlib.sha256(raw).hexdigest()
    if native_rule:
        # Hashes supplied by the trusted server registry, not by the Agent or
        # the artifact itself. Old archives cannot gain current Task authority.
        expected=trusted_native_receipts
        if (not isinstance(expected,dict) or set(expected)!=set(names)
                or any(expected[n]!=hashes[n] for n in names)):
            raise ValueError('Server-owned native qualification receipts required')
    summary=documents[names[0]]; adapter=validate_adapter(documents[names[1]])
    receipt=documents[names[2]]; geometry=documents[names[3]]; restored=documents[names[4]]; meshes=documents[names[5]]
    if (summary.get('status')!='QUALIFIED_NONZERO_AND_RESTORE' or summary.get('solver_iterations')!=0
            or summary.get('initialization_executed') is not False or summary.get('optuna_executed') is not False
            or summary.get('solver_executed') is not False or summary.get('source_case_unchanged') is not True
            or summary.get('source_input_unchanged') is not True or summary.get('zero_definition_exact') is not True
            or adapter['task_id']!=task_id or summary.get('task_id')!=task_id
            or adapter['case_sha256']!=profile['case_sha256'] or summary.get('source_case_sha256')!=profile['case_sha256']
            or adapter['source_input_sha256']!=summary.get('source_input_sha256')
            or adapter['model_state']!=profile['signature']['native_controls']['perforated_wall']):
        raise ValueError('Position qualification task/Case/native baseline/scope mismatch')
    if Path(adapter.get('artifact_directory','')).resolve()!=folder/'candidates':
        raise ValueError('Candidate directory is not qualification-bound')
    values=adapter['qualification']['probe_parameter_vector']; holes=transform(adapter,values)
    expected_changed=changed_position_identities(holes,adapter['state']['holes_setup']['injection_hole'])
    actual=receipt['native_readback']['model_setup']['injection'][adapter['index']]['holes_setup']['injection_hole']
    if (not position_readback_matches(actual,holes) or receipt.get('task_id')!=task_id or receipt.get('case_sha256')!=adapter['case_sha256']
            or not expected_changed or receipt.get('parameter_vector')!=values or receipt.get('changed_identities')!=expected_changed
            or receipt.get('native_model_valid') is not True or receipt.get('passed') is not True
            or receipt.get('protected_state_unchanged') is not True or not protected_model(receipt['native_readback'],adapter)
            or adapter['qualification']['readback_sha256']!=digest(receipt)):
        raise ValueError('Nonzero native readback/protection evidence invalid')
    if geometry_gate(adapter,holes,meshes)!=geometry or receipt.get('geometry_mapping')!=geometry:
        raise ValueError('Position geometry evidence mismatch')
    if not native_rule and {side:digest(mesh) for side,mesh in meshes.items()}!=adapter['mesh_sha256']:
        raise ValueError('Position native mesh identity invalid')
    if native_rule and (restored.get('binding')!=adapter['native_evidence_binding']
                        or restored.get('native_tagging_verified') is not True
                        or restored.get('source_case_sha256')!=adapter['case_sha256']):
        raise ValueError('Native tagging source recovery identity/marking missing')
    if restored.get('passed') is not True or restored.get('native_readback')!=adapter['model_state']:
        raise ValueError('Position source recovery missing')
    candidate=Path(receipt['candidate_file']).resolve()
    if not candidate.is_relative_to(folder/'candidates') or candidate.is_symlink():
        raise ValueError('Candidate artifact outside qualification')
    if hashlib.sha256(candidate.read_bytes()).hexdigest()!=receipt.get('candidate_sha256') or candidate.read_bytes()!=render_candidate(adapter,holes).encode():
        raise ValueError('Position candidate identity invalid')
    if case_sha256(profile['case_file'])!=adapter['case_sha256']:
        raise ValueError('Selected source Case changed')
    return {'adapter':adapter,'evidence_directory':str(folder),'artifact_sha256':hashes,
            'solver_executed_by_qualification':False,'search_domain_verified':False}
