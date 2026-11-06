"""Native report-file adapter; no solver launch and no iteration management.

SDK shape and fake-object tests are not native Fluent scientific qualification.
"""
import hashlib
import json
import math
import re
from pathlib import Path

MARKER='VEGAPUNK_DIAGNOSTIC_CAPTURE='


def validate_contract(spec):
    config=(spec.execution_contract or {}).get('diagnostic_capture')
    if not config:return None
    names=list(config['reports'])
    allowed={r.name for r in spec.reports}
    if spec.solver.thermal_guard:
        g=spec.solver.thermal_guard
        allowed.update([g['heat_net_report'],g['mass_in_report'],g['mass_out_report'],*g['temperature_reports']])
    if not names or len(set(names))!=len(names) or not set(names)<=allowed:raise ValueError('QUALIFIED_NATIVE_REPORTS_REQUIRED')
    if not set(config['required_metrics'])<=set(names):raise ValueError('CAPTURE_REQUIREMENTS_NOT_QUALIFIED')
    return config


def setup_lines(spec,directory,*,continuation=False):
    config=validate_contract(spec)
    if not config:return []
    if directory is None:raise ValueError('JOB_OWNED_CAPTURE_DIRECTORY_REQUIRED')
    names=config['reports']
    file=str(Path(directory)/'iterations.out')
    state={'report_defs':names,'file_name':file,'frequency_of':'iteration','frequency':1,
           'active':True,'print':False,'write_instantaneous_values':True}
    lines=['__vp_diag_files = solver.settings.solution.monitor.report_files']
    if continuation:
        lines += ["__vp_diag_state = __vp_diag_files['vp-diagnostic'].get_state()",
                  f"if any(__vp_diag_state.get(k)!=v for k,v in {state!r}.items()):",
                  "    raise ValueError('DIAGNOSTIC_CAPTURE_DEFINITION_CHANGED')"]
    else:
        lines += ["if 'vp-diagnostic' in __vp_diag_files.get_object_names():",
                  "    raise ValueError('DIAGNOSTIC_OUTPUT_ALREADY_EXISTS')",
                  f"__vp_diag_files['vp-diagnostic'] = {state!r}"]
    return lines


def save_code(directory):
    base=str(Path(directory)/'final.cas.h5')
    return ("solver.settings.solution.monitor.report_files['vp-diagnostic'].active = False\n"
            f"solver.settings.file.write_case_data(file_name={base!r})\n"
            f"print({MARKER!r}+repr({{'save_acknowledged':True}}))\n")


def read_report(path,*,native_start,actual_added,names):
    """Parse documented Report File numeric rows. Headers and gaps stay explicit."""
    rows={};header=None
    for line in Path(path).read_text(encoding='utf8').splitlines():
        labels=re.findall(r'"([^\"]+)"',line)
        if labels and labels[0].lower() in {'iteration','timestep'}:header=labels[1:]
        words=line.split()
        if not words or not words[0].isdigit():continue
        if header!=names:raise ValueError('REPORT_HEADER_OR_ORDER_MISMATCH')
        if len(words)!=len(names)+1:raise ValueError('INCOMPLETE_NATIVE_ROW')
        n=int(words[0]);values=list(map(float,words[1:]))
        if not all(math.isfinite(v) for v in values):raise ValueError('NONFINITE_NATIVE_ROW')
        if not native_start<n<=native_start+actual_added:continue
        row={'native_iteration':n,'added_iteration':n-native_start,'reports':dict(zip(names,values))}
        if n in rows and rows[n]!=row:raise ValueError('CONFLICTING_NATIVE_ROW')
        rows[n]=row
    return {'records':[rows[n] for n in sorted(rows)],'complete':len(rows)==actual_added,
            'missing_count':actual_added-len(rows),'source_sha256':hashlib.sha256(Path(path).read_bytes()).hexdigest()}


def archive(directory,*,native_start,actual_added,names,required_metrics):
    folder=Path(directory);report_files=sorted(folder.glob('iterations*.out'))
    # Fluent may add an iteration/run suffix; ambiguous files fail closed.
    result={'status':'INCOMPLETE','required_metrics':required_metrics,'available_metrics':[],
            'files':{},'missing_metrics':list(required_metrics)}
    for p in folder.glob('final.*.h5'):
        result['files'][p.name]={'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'bytes':p.stat().st_size}
    if len(report_files)==1:
        try:
            result['history']=read_report(report_files[0],native_start=native_start,actual_added=actual_added,names=names)
            result['available_metrics']=list(names)
            result['missing_metrics']=[m for m in required_metrics if m not in names]
            if result['history']['complete'] and not result['missing_metrics'] and {'final.cas.h5','final.dat.h5'}<=set(result['files']):result['status']='COMPLETE'
        except (ValueError,OSError) as error:
            result['reason']=str(error)
    (folder/'capture-manifest.json').write_text(json.dumps(result,indent=2),encoding='utf8')
    return result


def numerical_readback_lines(spec):
    request=(spec.execution_contract or {}).get('diagnostic_request')
    if not request:return []
    lines=["__vp_diagnostic_numerics = {'initialization_operation': "+repr(spec.solver.initialization)+"}"]
    if spec.solver.thermal_guard:
        target=spec.solver.thermal_guard['pseudo_courant']
        lines += ["__vp_diag_courant = float(solver.settings.solution.controls.pseudo_time_method_local_time_step.pseudo_time_courant_number.get_state())",
                  f"if abs(__vp_diag_courant-{target!r})>1e-12: raise ValueError('DIAGNOSTIC_NUMERICAL_READBACK_MISMATCH')",
                  "__vp_diagnostic_numerics['pseudo_courant'] = __vp_diag_courant"]
    return lines
