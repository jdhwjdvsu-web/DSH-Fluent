"""Start or reuse the one selected DSH-Fluent web instance and its Worker.

No model message, Fluent connection, initialization or solve is sent here.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from uuid import uuid4

import httpx
import psutil

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT.parent
ASSETS = json.loads((RUN/'runtime-assets.json').read_text(encoding='utf-8'))
WORK = Path(ASSETS.get('primary_workspace',ROOT/'workspace/ui-v05/primary-isolated-20261027'))
PORT = 18838
EVIDENCE = RUN / 'evidence/primary'
EVIDENCE.mkdir(parents=True,exist_ok=True)
sys.path.insert(0, str(ROOT / 'src'))
from dsh_simulation_agent.lease import WorkspaceLease
from dsh_simulation_agent.ui_v05.source_changes import trusted_child_environment


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def occupied(port):
    with socket.socket() as sock:
        return sock.connect_ex(('127.0.0.1', port)) == 0


def identity(process, command):
    observed = psutil.Process(process.pid)
    return {'pid': process.pid, 'create_time': observed.create_time(), 'command': command}


def matches(record):
    try:
        process = psutil.Process(record['pid'])
        return process.create_time() == record['create_time'] and process.cmdline() == record['command']
    except (psutil.Error, KeyError):
        return False


def spawn(command, label, environment):
    suffix = str(time.time_ns())
    with (EVIDENCE / (label + '-' + suffix + '.stdout.log')).open('xb') as out, \
         (EVIDENCE / (label + '-' + suffix + '.stderr.log')).open('xb') as err:
        return subprocess.Popen(command, cwd=ROOT, env=environment, stdout=out, stderr=err,
                                creationflags=subprocess.CREATE_NO_WINDOW)


def wait_ready(process, port):
    for _ in range(160):
        if process.poll() is not None:
            raise RuntimeError('PRIMARY_START_FAILED: inspect ' + str(EVIDENCE))
        if occupied(port):
            return
        time.sleep(.1)
    raise RuntimeError('PRIMARY_START_TIMEOUT: process preserved for diagnosis')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--resume-task', help='Reauthorize and restore this owned Task without resubmitting operations')
    parser.add_argument('--reauthorize', action='store_true',help='Restore the browser reauthorization intent; never resubmit a Job')
    args = parser.parse_args()
    lock = WorkspaceLease(RUN)
    lock.path = RUN / 'primary-launch.lock'
    lock.acquire()
    try:
        assets = read(RUN / 'runtime-assets.json')
        from dsh_simulation_agent.ui_v05.source_changes import files,fingerprint
        source_files=files(ROOT)
        qualification=read(RUN/'primary-release.json')
        if qualification.get('status')!='PASS' or qualification.get('source_sha256')!=fingerprint(source_files):
            raise RuntimeError('INDEPENDENT_PLATFORM_RELEASE_QUALIFICATION_REQUIRED')
        python = assets['platform_python']
        environment = trusted_child_environment()
        environment['PYTHONDONTWRITEBYTECODE'] = '1'
        worker_file = RUN / 'worker-runtime.json'
        worker_command = [python, '-I', '-B', str(ROOT / 'scripts/run_primary_worker.py')]
        if occupied(18839):
            worker = read(worker_file)
            if worker['command'] != worker_command or not matches(worker):
                raise RuntimeError('WORKER_PORT_OWNED_BY_OTHER_INSTANCE; process preserved')
        else:
            process = spawn(worker_command, 'worker', environment)
            wait_ready(process, 18839)
            worker = {**identity(process, worker_command), 'python': python, 'source': str(ROOT),
                      'jobs_root': str(Path(assets.get('primary_jobs_root',RUN/'jobs-autonomous'))), 'endpoint': 'http://127.0.0.1:18839/mcp',
                      'port': 18839, 'source_files': {str(p.relative_to(ROOT)): sha(p)
                          for p in (ROOT / 'src').rglob('*.py') if '__pycache__' not in p.parts}}
            worker_file.write_text(json.dumps(worker, indent=2), encoding='utf-8')
        if any(sha(ROOT/rel)!=expected for rel,expected in worker['source_files'].items()):
            raise RuntimeError('LIVE_WORKER_SOURCE_CHANGED_RELEASE_REQUIRED')
        command = [python, '-I', '-B', '-X', 'utf8', str(ROOT / 'scripts/start_native_standard.py'),
                   '--port', str(PORT), '--workspace', str(WORK), '--online']
        manifest = RUN / 'primary-runtime.json'
        if occupied(PORT):
            record = read(manifest)
            if record['web']['command'] != command or not matches(record['web']):
                raise RuntimeError('PRIMARY_PORT_OWNED_BY_OTHER_INSTANCE; process preserved')
        else:
            process = spawn(command, 'web', environment)
            wait_ready(process, PORT)
            record = {'source': str(ROOT), 'workspace': str(WORK), 'port': PORT,
                      'source_files':source_files,
                      'web': identity(process, command)}
            manifest.write_text(json.dumps(record, indent=2), encoding='utf-8')
        if record.get('source_files')!=source_files or Path(record['source']).resolve()!=ROOT:
            raise RuntimeError('LIVE_WEB_SOURCE_CHANGED_RELEASE_REQUIRED')
        private = read(WORK / '.local-launch.json')
        if private['port'] != PORT:
            raise RuntimeError('PRIMARY_WORKSPACE_PORT_CHANGED')
        with httpx.Client(trust_env=False, timeout=5, headers={'Origin':f'http://127.0.0.1:{PORT}'}) as client:
            response = client.get(f'http://127.0.0.1:{PORT}/')
            response.raise_for_status()
            from fastmcp import Client
            import asyncio
            async def worker_health():
                async with Client(worker['endpoint'],timeout=10) as remote:
                    value=await remote.call_tool('worker_health',{})
                    return json.loads(next(item.text for item in value.content if hasattr(item,'text')))
            health=asyncio.run(worker_health())
            if not health.get('healthy'):raise RuntimeError('WORKER_NOT_HEALTHY')
            retained=read(WORK/'migration.json') if (WORK/'migration.json').exists() else {}
            ticket=client.post(f'http://127.0.0.1:{PORT}/internal/ui-ticket',
                headers={'authorization':'Bearer '+private['admin']},json={'new_window':True})
            ticket.raise_for_status()
            client.post(f'http://127.0.0.1:{PORT}/api/ui/authorize',json={'ticket':ticket.json()['ticket']}).raise_for_status()
            bootstrap=client.get(f'http://127.0.0.1:{PORT}/api/ui/bootstrap')
            bootstrap.raise_for_status()
            if bootstrap.json().get('api_contract_version')!=1:
                raise RuntimeError('PRIMARY_API_VERSION_MISMATCH_RELEASE_REQUIRED')
            if args.resume_task:
                import re
                if not re.fullmatch(r'p1-task-[a-f0-9]{32}',args.resume_task):raise RuntimeError('INVALID_RESUME_TASK')
                import sqlite3
                with sqlite3.connect((WORK/'agent/simulation_agent.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
                    if not db.execute('SELECT 1 FROM ui_task_owners WHERE task_id=? AND owner_id=?',(args.resume_task,retained.get('owner'))).fetchone():raise RuntimeError('RESUME_TASK_NOT_OWNED')
            live_code=read(WORK/'runtime-identity.json')['code_sha256']
            if bootstrap.json()['route'].get('ui_code_sha256')!=live_code:
                raise RuntimeError('PRIMARY_LIVE_BUILD_MISMATCH_RELEASE_REQUIRED')
            if not args.no_browser:
                # The launch ticket is local and short lived; it is never logged.
                retained = read(WORK / 'migration.json') if (WORK / 'migration.json').exists() else {}
                ticket = client.post(f'http://127.0.0.1:{PORT}/internal/ui-ticket',
                                    headers={'authorization': 'Bearer ' + private['admin']},
                                    json={'owner': retained.get('owner'),'new_window':True})
                ticket.raise_for_status()
                query=('task='+args.resume_task if args.resume_task else 'reauthorize=1' if args.reauthorize else 'fresh=1')
                profile=RUN/'browser-profile-primary'
                chrome=Path(os.environ.get('PROGRAMFILES','C:/Program Files'))/'Google/Chrome/Application/chrome.exe'
                if not chrome.is_file():chrome=Path(os.environ['LOCALAPPDATA'])/'Google/Chrome/Application/chrome.exe'
                if not chrome.is_file():raise RuntimeError('CHROME_REQUIRED_FOR_INDEPENDENT_WINDOWS')
                subprocess.Popen([str(chrome),'--user-data-dir='+str(profile),'--remote-debugging-port=18840',
                    '--remote-debugging-address=127.0.0.1','--no-first-run','--no-default-browser-check','--new-window',
                    f'http://127.0.0.1:{PORT}/?'+query+'&launch='+uuid4().hex+'#access='+ticket.json()['ticket']],
                    creationflags=subprocess.CREATE_NO_WINDOW)
        print(json.dumps({'url': f'http://127.0.0.1:{PORT}/', 'web_pid': record['web']['pid'],
                          'worker_pid': worker['pid'], 'source': str(ROOT),
                          'solver_started': False, 'model_called': False}))
    finally:
        lock.release()


if __name__ == '__main__':
    main()
