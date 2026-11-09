"""Native report-file adapter; no solver launch and no iteration management.

SDK shape and fake-object tests are not native Fluent scientific qualification.
"""
import hashlib
import ast
import json
import math
import re
from pathlib import Path

MARKER='VEGAPUNK_DIAGNOSTIC_CAPTURE='
NATIVE_METRICS={'outlet_directional_mass_flow','outlet_stored_static_enthalpy_flux',
                'heater_single_side_heat_flux','heater_cell_hotspot'}


def validate_contract(spec):
    config=(spec.execution_contract or {}).get('diagnostic_capture')
    if not config:return None
    names=list(config['reports'])
    allowed={r.name for r in spec.reports}
    if spec.solver.thermal_guard:
        g=spec.solver.thermal_guard
        allowed.update([g['heat_net_report'],g['mass_in_report'],g['mass_out_report'],*g['temperature_reports']])
    if not names or len(set(names))!=len(names) or not set(names)<=allowed:raise ValueError('QUALIFIED_NATIVE_REPORTS_REQUIRED')
    fields=config.get('native_fields')
    if fields:
        if (fields['case_sha256']!=spec.connection.baseline_sha256 or not spec.solver.thermal_guard
                or fields['data_sha256']!=spec.solver.thermal_guard['data_sha256']):
            raise ValueError('NATIVE_CAPTURE_INPUT_IDENTITY_MISMATCH')
        # A stored static-enthalpy product is deliberately NOT a qualified
        # solver advective-energy flux. Missing requested evidence stays blocked.
        qualified=set(fields['provides_metrics'])
        if not qualified<=NATIVE_METRICS:raise ValueError('UNQUALIFIED_NATIVE_FIELD_METRICS')
    else:qualified=set()
    if not set(config['required_metrics'])<=set(names)|qualified:raise ValueError('CAPTURE_REQUIREMENTS_NOT_QUALIFIED')
    return config


def resolve_profile(root,config,spec):
    """Resolve trusted, hash-bound qualification data, never Agent code/expressions."""
    if not config or not config.get('native_profile'):return config,None
    name=config['native_profile']
    if not re.fullmatch('[a-z0-9-]+',name):raise ValueError('INVALID_NATIVE_PROFILE_ID')
    path=Path(root)/'config/fluent/diagnostic-capture-profiles'/f'{name}.json'
    profile=json.loads(path.read_text(encoding='utf8'))
    if (profile['case_sha256']!=spec.connection.baseline_sha256 or not spec.solver.thermal_guard
            or profile['data_sha256']!=spec.solver.thermal_guard['data_sha256']):
        raise ValueError('NATIVE_CAPTURE_INPUT_IDENTITY_MISMATCH')
    resolved={**config,'native_fields':profile,'native_profile_sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    return resolved,path


def setup_lines(spec,directory,*,continuation=False):
    config=validate_contract(spec)
    if not config:return []
    if directory is None:raise ValueError('JOB_OWNED_CAPTURE_DIRECTORY_REQUIRED')
    names=config['reports']
    file=(Path(directory)/'iterations.out').as_posix()
    state={'report_defs':names,'file_name':file,'frequency_of':'iteration','frequency':1,
           'active':True,'print':False,'write_instantaneous_values':True}
    lines=["__vp_path = lambda p: '/'.join(x for x in str(p).replace('\\\\', '/').split('/') if x).lower()", '__vp_diag_files = solver.settings.solution.monitor.report_files']
    if continuation:
        lines += ["__vp_diag_state = __vp_diag_files['vp-diagnostic'].get_state()",
                  f"if any((__vp_path(__vp_diag_state.get(k,''))!=__vp_path(v)) if k=='file_name' else __vp_diag_state.get(k)!=v for k,v in {state!r}.items()):",
                  "    raise ValueError('DIAGNOSTIC_CAPTURE_DEFINITION_CHANGED')"]
    else:
        lines += ["if 'vp-diagnostic' in __vp_diag_files.get_object_names():",
                  "    raise ValueError('DIAGNOSTIC_OUTPUT_ALREADY_EXISTS')",
                  f"__vp_diag_files['vp-diagnostic'] = {state!r}"]
    if config.get('native_fields'):
        # Imports of project modules are intentionally unavailable in the native
        # sandbox. Embed only this versioned fixed adapter, not submitted code.
        lines += Path(__file__).with_name('native_diagnostic_fields.py').read_text(encoding='utf8').splitlines()
        lines += [f"__vp_native_profile = {config['native_fields']!r}",
                  f"prepare(solver, __vp_native_profile, continuation={continuation!r})"]
    return lines


def snapshot_lines(spec):
    config=validate_contract(spec)
    if not config or not config.get('native_fields'):return []
    return ["try:","    __vp_payload['native_field_snapshot'] = snapshot(solver, __vp_native_profile)",
            "except Exception as __vp_capture_error:",
            "    __vp_payload['native_field_snapshot'] = {'status':'EVIDENCE_INCOMPLETE','reason':str(__vp_capture_error)}"]


def save_code(directory):
    base=(Path(directory)/'final.cas.h5').as_posix()
    return ("solver.settings.solution.monitor.report_files['vp-diagnostic'].active = False\n"
            f"solver.settings.file.write_case_data(file_name={base!r})\n"
            f"print({MARKER!r}+repr({{'save_acknowledged':True}}))\n")


def has_save_ack(stdout):
    for line in str(stdout).splitlines():
        if line.startswith(MARKER):
            try:
                value=ast.literal_eval(line[len(MARKER):])
                if isinstance(value,dict) and value.get('save_acknowledged') is True:return True
            except (ValueError,SyntaxError):pass
    return False


def read_report(path,*,native_start,actual_added,names,live=False):
    """Parse documented Report File numeric rows. Headers and gaps stay explicit."""
    data=Path(path).read_bytes()
    if live and not data.endswith(b'\n'):data=data.rpartition(b'\n')[0]
    rows={};header=None;first=None
    for line in data.decode('utf8').splitlines():
        labels=re.findall(r'"([^\"]+)"',line)
        if labels and labels[0].lower() in {'iteration','timestep'}:header=labels[1:]
        words=line.split()
        if not words or not words[0].isdigit():continue
        if header!=names:raise ValueError('REPORT_HEADER_OR_ORDER_MISMATCH')
        if len(words)!=len(names)+1:raise ValueError('INCOMPLETE_NATIVE_ROW')
        n=int(words[0]);values=list(map(float,words[1:]))
        if not all(math.isfinite(v) for v in values):raise ValueError('NONFINITE_NATIVE_ROW')
        if first is None:first=n
        if not native_start<n<=native_start+actual_added:continue
        row={'native_iteration':n,'added_iteration':n-native_start,'reports':dict(zip(names,values))}
        if n in rows and rows[n]!=row:raise ValueError('CONFLICTING_NATIVE_ROW')
        rows[n]=row
    if live and (first!=native_start or sorted(rows)!=list(range(native_start+1,native_start+len(rows)+1))):
        raise ValueError('UNVERIFIED_LIVE_REPORT_SEQUENCE')
    return {'records':[rows[n] for n in sorted(rows)],'complete':len(rows)==actual_added,
            'missing_count':actual_added-len(rows),'source_sha256':hashlib.sha256(data).hexdigest()}


def archive(directory,*,native_start,actual_added,names,required_metrics,provenance=None,snapshots=None,qualified_metrics=()):
    folder=Path(directory);report_files=sorted(folder.glob('iterations*.out'))
    # Fluent may add an iteration/run suffix; ambiguous files fail closed.
    result={'status':'INCOMPLETE','required_metrics':required_metrics,'available_metrics':[],
            'files':{},'missing_metrics':list(required_metrics)}
    result['provenance']={**(provenance or {}),'native_start':native_start,'actual_added':actual_added}
    result['field_snapshots']=snapshots or []
    field_complete=bool(snapshots) and all(s.get('native_fields',{}).get('status')=='API_QUALIFIED_SNAPSHOT' for s in snapshots)
    available=set(names)| (set(qualified_metrics) if field_complete else set())
    for p in folder.glob('final.*.h5'):
        result['files'][p.name]={'path':str(p.resolve()),'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size}
    if type(native_start) is not int or type(actual_added) is not int:
        result['reason']='UNVERIFIED_EXECUTED_COUNTERS'
    elif len(report_files)==1:
        try:
            result['history']=read_report(report_files[0],native_start=native_start,actual_added=actual_added,names=names)
            result['available_metrics']=sorted(available)
            result['missing_metrics']=[m for m in required_metrics if m not in available]
            if result['history']['complete'] and not result['missing_metrics'] and {'final.cas.h5','final.dat.h5'}<=set(result['files']):result['status']='COMPLETE'
        except (ValueError,OSError) as error:
            result['reason']=str(error)
    (folder/'capture-manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    return result


def numerical_readback_lines(spec,*,initial=False):
    request=(spec.execution_contract or {}).get('diagnostic_request')
    if not request:return []
    lines=["__vp_diagnostic_numerics = {'initialization_operation': "+repr(spec.solver.initialization)+"}"]
    if spec.solver.thermal_guard:
        target=spec.solver.thermal_guard['pseudo_courant']
        lines += ["__vp_diag_courant = float(solver.settings.solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number.get_state())",
                  f"if not abs(__vp_diag_courant-{target!r})<=1e-12: raise ValueError('DIAGNOSTIC_NUMERICAL_READBACK_MISMATCH')",
                  "__vp_diagnostic_numerics.update(pseudo_courant=__vp_diag_courant, unit='1', path='solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number')"]
        if initial:lines += ["__vp_diagnostic_numerics['initial_courant'] = __vp_diag_initial_courant"]
    return lines


def initial_readback_lines(spec):
    request=(spec.execution_contract or {}).get('diagnostic_request')
    if not request or not spec.solver.thermal_guard:return []
    change=request.get('solver_changes',{}).get('thermal_guard.pseudo_courant')
    expected=change['initial'] if change else spec.solver.thermal_guard['pseudo_courant']
    return ["__vp_diag_initial_courant = float(solver.settings.solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number.get_state())",
            f"if not abs(__vp_diag_initial_courant-{expected!r})<=1e-12: raise ValueError('DIAGNOSTIC_NATIVE_INITIAL_COURANT_MISMATCH')"]
