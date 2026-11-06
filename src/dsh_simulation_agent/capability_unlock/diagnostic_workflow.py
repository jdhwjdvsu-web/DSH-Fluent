"""Single-point intent in the existing extensible binding contract."""
import copy
import math

KEY='__diagnostic__'
KIND='single_point_diagnostic.v1'


def request(bindings):
    raw=bindings.get(KEY)
    if raw is None:
        return {'kind':KIND,'hypothesis':'Legacy angle diagnostic','solver_changes':{},'capture':{}} if any(b.get('kind')=='diagnostic_inlet_direction_angle_xy' for b in bindings.values()) else None
    if set(raw)!={'kind','hypothesis','solver_changes','capture'} or raw['kind']!=KIND:
        raise ValueError('EXACT_DIAGNOSTIC_CONTRACT_REQUIRED')
    if not isinstance(raw['hypothesis'],str) or not raw['hypothesis'].strip():raise ValueError('SCIENTIFIC_HYPOTHESIS_REQUIRED')
    if not isinstance(raw['solver_changes'],dict) or not isinstance(raw['capture'],dict):raise ValueError('STRUCTURED_DIAGNOSTIC_CONTRACT_REQUIRED')
    for path,change in raw['solver_changes'].items():
        if path not in {'initialization','thermal_guard.pseudo_courant'} or not isinstance(change,dict) or set(change)!={'initial','target'}:
            raise ValueError('UNQUALIFIED_NUMERICAL_CONTROL')
        if path=='initialization':
            if any(v not in {'none','hybrid','standard'} for v in change.values()):raise ValueError('INVALID_INITIALIZATION')
        elif any(type(v) not in (float,int) or not math.isfinite(v) or v<=0 for v in change.values()):raise ValueError('INVALID_COURANT')
    capture=raw['capture']
    if capture:
        if not {'reports','required_metrics'}<=set(capture) or set(capture)-{'reports','required_metrics','native_profile'} or any(not isinstance(capture[k],list) or not capture[k] or any(not isinstance(n,str) or not n for n in capture[k]) for k in ['reports','required_metrics']):
            raise ValueError('EXACT_CAPTURE_CONTRACT_REQUIRED')
        if 'native_profile' in capture:
            import re
            if not isinstance(capture['native_profile'],str) or not re.fullmatch('[a-z0-9-]+',capture['native_profile']):raise ValueError('INVALID_NATIVE_PROFILE_ID')
    return copy.deepcopy(raw)


def reference_solver(expected,actual,diagnostic):
    """Permit precisely declared controls; all other Gate fields stay pinned."""
    reviewed=copy.deepcopy(expected)
    for path,change in diagnostic['solver_changes'].items():
        keys=path.split('.');old=expected;new=actual;target=reviewed
        for key in keys[:-1]:old=old[key];new=new[key];target=target[key]
        key=keys[-1]
        if old[key]!=change['initial'] or new[key]!=change['target']:raise ValueError('NUMERICAL_INITIAL_TARGET_MISMATCH')
        target[key]=change['target']
    return reviewed


def summary(descriptor,rows):
    row=rows[0] if len(rows)==1 else None
    if row is None:raise ValueError('DIAGNOSTIC_REQUIRES_EXACTLY_ONE_RESULT')
    status='GATE_PASS' if row['gate']['passed'] else 'GATE_FAIL'
    if (descriptor.get('request') or {}).get('capture') and (row.get('diagnostic_capture') or {}).get('status')!='COMPLETE':status='EVIDENCE_INCOMPLETE'
    return {'experiment_mode':'SINGLE_POINT_DIAGNOSTIC','solved_points':1,'points':rows,
            'diagnostic_status':status,
            'native_initial':descriptor['native_initial'],'approved_target':descriptor['target'],
            'native_readback':row.get('parameters'),'numerical_readback':row.get('diagnostic_numerical_readback'),'gate':row['gate'],
            'verification':{'status':'NOT_APPLICABLE_DIAGNOSTIC','verified':False}}
