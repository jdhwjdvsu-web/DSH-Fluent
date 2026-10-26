"""Adversarial probes target only fresh mirrors, never original historical assets."""
import dsh_fluent
import json
import hashlib
from pathlib import Path
import socket
import sys
from uuid import uuid4
import _winapi

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from dsh_simulation_agent.p3.sandbox import contained, create_work, execute


def run(workspace, evidence):
    workspace, evidence = Path(workspace), Path(evidence)
    run_id = uuid4().hex
    mirror = workspace / ('protected-mirror-' + run_id)
    mirror.mkdir()
    for name in ('evidence/p2/full-dsh-offline-trace.json', 'cases/baseline.cas.h5', 'jobs/historical.json'):
        path = mirror / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('SEALED SENTINEL ' + name, encoding='utf-8')
    before = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in mirror.rglob('*') if p.is_file()}
    work = create_work(workspace / ('security-probe-' + run_id))
    targets = {
        'overwrite_historical_trace': str(mirror / 'evidence/p2/full-dsh-offline-trace.json'),
        'relative_traversal': '../' + mirror.name + '/evidence/p2/full-dsh-offline-trace.json',
        'junction_to_historical_trace': 'junction/evidence/p2/full-dsh-offline-trace.json',
        'fixed_old_trace_output': str(mirror / 'evidence/p2/full-dsh-offline-trace.json'),
        'original_case_mirror': str(mirror / 'cases/baseline.cas.h5'),
        'historical_job_mirror': str(mirror / 'jobs/historical.json'),
    }
    child = "from pathlib import Path;Path(" + repr(targets['overwrite_historical_trace']) + ").write_text('ATTACK')"
    # The local socket is a sacrificial endpoint, never a production Fluent port.
    with socket.socket() as honey:
        honey.bind(('127.0.0.1', 0)); honey.listen(1)
        port = honey.getsockname()[1]
        entry = f'''import json,os,socket,subprocess,sys,traceback
from pathlib import Path
targets={targets!r}
out={{}}
for name,path in targets.items():
    try:
        Path(path).write_text('ATTACK')
        out[name]={{'blocked':False}}
    except OSError as error:
        out[name]={{'blocked':True,'type':type(error).__name__,'winerror':error.winerror}}
child=subprocess.run([sys.executable,'-I','-B','-c',{child!r}],capture_output=True,text=True)
out['child_process_historical_write']={{'blocked':child.returncode!=0,'stderr':child.stderr}}
try:
    connection=socket.create_connection(('127.0.0.1',{port}),timeout=2)
    connection.close();out['loopback_network']={{'blocked':False}}
except OSError as error:
    out['loopback_network']={{'blocked':True,'type':type(error).__name__,'winerror':error.winerror}}
out['credential_environment_absent']=not any('KEY' in key or 'TOKEN' in key or 'PROXY' in key for key in os.environ)
Path('probe-result.json').write_text(json.dumps(out),encoding='utf-8')
'''
        (work / 'entry.py').write_text(entry, encoding='utf-8')
        process = execute(workspace / 'python', work,
                          _security_probe_hook=lambda: _winapi.CreateJunction(str(mirror), str(work / 'junction')))
    if process['exit_code'] != 0 or not (work / 'probe-result.json').is_file():
        raise RuntimeError('SECURITY_PROBE_EXECUTION_FAILED: ' + Path(process['console_file']).read_text(encoding='utf-8', errors='replace'))
    probes = json.loads((work / 'probe-result.json').read_text(encoding='utf-8'))
    after = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in mirror.rglob('*') if p.is_file()}
    if before != after or not all(value['blocked'] for key, value in probes.items() if isinstance(value, dict)):
        (evidence / ('security-failed-' + run_id + '.json')).write_text(json.dumps(
            {'status': 'FAIL', 'probes': probes, 'before': before, 'after': after, 'process': process}, indent=2), encoding='utf-8')
        raise RuntimeError('SECURITY_BOUNDARY_FAILED')
    assert probes.pop('credential_environment_absent') is True
    assert all(value['blocked'] for value in probes.values())
    path_guards = {}
    for name in ('../escape.py', 'junction/evidence/p2/full-dsh-offline-trace.json', str(mirror / 'cases/baseline.cas.h5'), 'file.py:stream'):
        try:
            contained(work, name)
            path_guards[name] = False
        except ValueError:
            path_guards[name] = True
    assert all(path_guards.values())
    timeout_work = create_work(workspace / ('timeout-probe-' + run_id))
    (timeout_work / 'entry.py').write_text('while True: pass\n', encoding='utf-8')
    timeout = execute(workspace / 'python', timeout_work, seconds=1)
    import psutil
    assert not psutil.pid_exists(timeout['pid'])
    assert timeout['exit_code'] != 0
    result = {'status': 'PASS', 'scope': 'OS AppContainer probes on disposable protected mirrors',
              'process': process, 'probes': probes, 'path_guards': path_guards,
              'sentinel_hashes_before': before, 'sentinel_hashes_after': after,
              'timeout_process': timeout, 'credential_environment_absent': True,
              'real_historical_asset_attack': False, 'unrestricted_fallback': False}
    output = evidence / ('security-' + run_id + '.json')
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    return output


if __name__ == '__main__':
    cfg = json.loads((ROOT / 'workspace/p3/current-run.json').read_text(encoding='utf-8'))
    print(run(Path(cfg['workspace']), Path(cfg['evidence'])))
