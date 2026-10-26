"""Small source handoff on the native checkout and existing human approval ledger.

No editing/shell tools, model loop, or Fluent execution lives here. A submission
is frozen before qualification. Only a human receipt may start an owned child.
"""
import asyncio
import difflib
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import threading
import time
from uuid import uuid4
import xml.etree.ElementTree as ET

import httpx
from fastapi import Request
from pydantic import BaseModel, ConfigDict

from .domain import fingerprint, sha, read
from .security import protect_directory
from ..p3.sandbox import contained, create_work, execute, no_reparse_tree

SKIP = {'.git', '__pycache__', 'node_modules', 'dist', '.pytest_cache'}
FOLDERS = ('src', 'plugins', 'services', 'scripts', 'tests', 'apps/web', 'config')
# These define the trusted computing base. Changing them needs a separately
# qualified platform release, never ordinary self-service source approval.
PROTECTED = ('src/dsh_simulation_agent/ui_v05/', 'src/dsh_simulation_agent/p3/',
 'src/dsh_simulation_agent/p4/', 'src/dsh_simulation_agent/credentials.py',
 'src/dsh_simulation_agent/native_standard.py', 'src/dsh_simulation_agent/api.py',
 'src/dsh_simulation_agent/bridge.py', 'src/dsh_simulation_agent/capability_unlock/approvals.py',
 'src/dsh_simulation_agent/capability_unlock/authorization.py',
 'src/dsh_simulation_agent/capability_unlock/execution.py',
 'src/dsh_simulation_agent/capability_unlock/app.py',
 'src/dsh_fluent/runner', 'src/dsh_fluent/worker', 'src/dsh_fluent/validity',
 'src/dsh_fluent/gate', 'src/dsh_fluent/approval')


def files(root):
    result = {}
    for folder in FOLDERS:
        directory = root / folder
        if not directory.exists():
            continue
        for current, dirs, names in os.walk(directory, followlinks=False):
            dirs[:] = [d for d in dirs if d not in SKIP]
            for name in names:
                p = Path(current) / name
                if p.suffix == '.pyc' or p.name == 'network.json':
                    continue
                contained(root, p.relative_to(root), exists=True)
                result[p.relative_to(root).as_posix()] = sha(p)
            for d in dirs:
                contained(root, (Path(current)/d).relative_to(root), exists=True)
    for name in ('pyproject.toml', 'AGENTS.md', 'README.md'):
        if (root/name).is_file():
            result[name] = sha(contained(root, name, exists=True))
    return result


def copy_source(source, destination):
    destination.mkdir(parents=True, exist_ok=False)
    for name in FOLDERS:
        if (source/name).exists():
            shutil.copytree(source/name, destination/name,
                ignore=shutil.ignore_patterns(*SKIP, '*.pyc', 'network.json'))
    for name in ('pyproject.toml', 'AGENTS.md', 'README.md'):
        if (source/name).is_file():
            shutil.copy2(source/name, destination/name)


def classify(paths):
    for path in paths:
        ordinary=path.startswith(('tests/','src/dsh_fluent/analysis/','src/dsh_fluent/adapters/',
                                  'src/dsh_simulation_agent/analysis/'))
        if (not ordinary or not path.endswith('.py')
                or path.endswith('/__init__.py') or path.startswith(PROTECTED)
                or any(x in Path(path).parts for x in ('conftest.py', 'sitecustomize.py', 'usercustomize.py'))):
            raise ValueError('PRIVILEGED_CHANGE_REQUIRES_INDEPENDENT_RELEASE_QUALIFICATION:' + path)


def tool_failed(result):
    return bool((result.get('message') or {}).get('isError')) or (result.get('meta') or {}).get('exitCode',0)!=0


def trusted_child_environment():
    """Only the trusted Host may supply an installed Fluent 26.1 location.

    This environment is for the platform child, never the Agent shell runner.
    Missing/invalid installation identity fails before launching that child.
    """
    environment = {k: v for k, v in os.environ.items()
                   if k.lower() in {'systemroot', 'windir', 'comspec', 'pathext', 'path', 'temp', 'tmp'}}
    raw = os.environ.get('AWP_ROOT261', '')
    root = Path(raw)
    if not raw or not root.is_absolute() or root.drive.startswith('\\\\'):
        raise ValueError('TRUSTED_AWP_ROOT261_REQUIRED')
    try:
        root = root.resolve(strict=True)
        executable = root / 'fluent/ntbin/win64/fluent.exe'
        if not executable.is_file():
            raise ValueError('TRUSTED_AWP_ROOT261_EXECUTABLE_MISSING')
        for path in (Path(raw), *Path(raw).parents, executable, *executable.parents):
            info = path.lstat()
            if path.is_symlink() or getattr(info, 'st_file_attributes', 0) & 0x400:
                raise ValueError('TRUSTED_AWP_ROOT261_REPARSE_FORBIDDEN')
    except OSError as error:
        raise ValueError('TRUSTED_AWP_ROOT261_INVALID') from error
    environment['AWP_ROOT261'] = str(root)
    return environment


class Decision(BaseModel):
    model_config = ConfigDict(extra='forbid')
    fingerprint: str
    decision: str = 'accept'


class Changes:
    def __init__(self, app, root, workspace, port):
        self.app, self.root, self.workspace, self.port = app, root, workspace, port
        self.home = workspace / 'source-changes'
        self.home.mkdir(exist_ok=True)
        protect_directory(self.home)
        self.lock = threading.RLock()
        self.children = {}
        self.assets = read(root.parent/'runtime-assets.json')
        self.base = files(root)
        self.base_sha = fingerprint(self.base)
        # A service restart must not replay a possibly completed deployment.
        for p in self.home.glob('change-*/candidate.json'):
            value = read(p)
            if value['status'] in {'APPROVED', 'BUILDING'}:
                value.update(status='RECOVERY_REQUIRED', error='RESTART_DURING_APPLY_QUERY_OWNED_CHILD_FIRST')
                self.save(value)

    @staticmethod
    def schemas():
        return [dict(name='development_submit', description=
            'Submit modifications already made with native Standard file/shell tools in this Task checkout. '
            'Freezes exact source and diff, independently reruns tests in the existing Windows AppContainer. '
            'test_paths must name real test_*.py files under tests/; zero/all-skipped/failing tests are rejected. '
            'Human approves via Web or exact chat phrase 批准应用当前修改. This tool NEVER approves, deploys, or connects Fluent. '
            'Ordinary changes are Python analysis/adapters under src/dsh_fluent/{analysis,adapters}/ or '
            'src/dsh_simulation_agent/analysis/, plus tests. Framework/engineering gateway/authorization/runtime/launcher/UI/Gate '
            'changes require an independent platform release qualification and are refused here.',
            parameters={'type':'object','additionalProperties':False,'required':['summary','test_paths'],
              'properties':{'summary':{'type':'string','minLength':1,'maxLength':2000},
                'test_paths':{'type':'array','minItems':1,'maxItems':8,'uniqueItems':True,
                  'items':{'type':'string','pattern':r'^tests/(?:[a-zA-Z0-9_-]+/)*test_[a-zA-Z0-9_-]+\.py$'}}}}),
            dict(name='development_changes_status', description='Read this Task frozen source change, diff, qualification, approval and independent instance status. No application or Fluent permission.',
              parameters={'type':'object','properties':{},'additionalProperties':False})]

    def directory(self, identifier):
        if not __import__('re').fullmatch(r'change-[a-f0-9]{32}', identifier):
            raise ValueError('INVALID_CHANGE_ID')
        return contained(self.home, identifier, exists=True)

    def save(self, value):
        path = self.directory(value['id'])/'candidate.json'
        temporary = path.with_suffix('.tmp')
        temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(temporary, path)

    def get(self, task, identifier=None):
        if identifier:
            value = read(self.directory(identifier)/'candidate.json')
            if value['task_id'] != task:
                raise ValueError('CHANGE_TASK_MISMATCH')
            return value
        rows = [read(p) for p in self.home.glob('change-*/candidate.json')]
        return max((v for v in rows if v['task_id']==task), key=lambda v:v['created'], default=None)

    def public(self, value):
        if not value:
            return None
        return {k:v for k,v in value.items() if k not in {'owner', 'child_admin', 'handover'}}

    def event(self, value):
        self.app.state.store.event(value['task_id'], 'ui.source_change',
            {'id':value['id'],'status':value['status'],'fingerprint':value['fingerprint'],
             'error':value.get('error'), 'solver_started':False})

    def qualify(self, frozen, test_paths, directory):
        work = directory/'qualification'
        create_work(work)
        copy_source(frozen, work/'source')
        shutil.copy2(frozen/'pyproject.toml',work/'pyproject.toml')
        # Test unchanged trusted approval code separately. It needs Windows final
        # path resolution which the zero-capability package cannot perform. No
        # candidate code is imported into this trusted process.
        trusted=directory/'independent-grants';trusted.mkdir()
        for package in ('dsh_simulation_agent','dsh_simulation_agent/capability_unlock'):
            (trusted/'src'/package).mkdir(parents=True,exist_ok=True)
            (trusted/'src'/package/'__init__.py').write_text('',encoding='utf-8')
        module='src/dsh_simulation_agent/capability_unlock/authorization.py'
        if sha(frozen/module)!=self.base[module]:raise ValueError('TRUSTED_AUTHORIZATION_CHANGED')
        shutil.copy2(self.root/module,trusted/module)
        shutil.copy2(self.root/'tests/test_capability_unlock.py',trusted/'test_grants.py')
        (trusted/'pyproject.toml').write_text('[tool.pytest.ini_options]\n',encoding='utf-8')
        (trusted/'entry.py').write_text("import sys\nfrom pathlib import Path\nsys.path.insert(0,str(Path(__file__).parent/'src'))\nimport pytest\nraise SystemExit(pytest.main(['-q','-c','pyproject.toml','-p','no:cacheprovider','--junitxml=results.xml','test_grants.py']))\n",encoding='utf-8')
        environment={k:v for k,v in os.environ.items() if k.lower() in {'systemroot','windir','path','temp','tmp'}}
        environment.update(PYTEST_DISABLE_PLUGIN_AUTOLOAD='1',PYTHONDONTWRITEBYTECODE='1')
        regression=subprocess.run([self.assets['platform_python'],'-I','-B',str(trusted/'entry.py')],
            cwd=trusted,env=environment,capture_output=True,timeout=30,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        trusted_counts={k:0 for k in ('tests','failures','errors','skipped')}
        if (trusted/'results.xml').is_file():
            for suite in ET.parse(trusted/'results.xml').getroot().iter('testsuite'):
                for k in trusted_counts:trusted_counts[k]+=int(suite.get(k,0))
        independent={'counts':trusted_counts,'exit_code':regression.returncode,
            'console':(regression.stdout+regression.stderr).decode('utf-8',errors='replace')[-15000:],
            'scope':'FROZEN_BASELINE_AUTHORIZATION_ONLY_NO_CANDIDATE_IMPORT',
            'module_sha256':sha(trusted/module),'test_sha256':sha(trusted/'test_grants.py')}
        entry = work/'entry.py'
        entry.write_text('import os,sys,compileall\nfrom pathlib import Path\n'
            "os.chdir(Path(__file__).parent/'source')\nsys.path.insert(0,str(Path.cwd()/'src'))\n"
            "assert compileall.compile_dir('src',quiet=2,force=True)\n"
            'import pytest\nfrom uuid import uuid4\n'
            # Python 3.13 mkdir(0700) replaces Windows inherited package ACLs.
            # Keep inherited AppContainer ACL on sacrificial test temp dirs;
            # no filesystem permission outside this work directory is granted.
            'import json\nclass TemporaryPaths:\n'
            " def __init__(self): self.counts=dict(tests=0,failures=0,errors=0,skipped=0,requested_effective=0)\n"
            " def pytest_collection_finish(self,session): self.counts['tests']=len(session.items)\n"
            " def pytest_runtest_logreport(self,report):\n"
            "  if report.failed:\n   self.counts['failures' if report.when=='call' else 'errors']+=1; print(str(report.longrepr))\n"
            "  if report.skipped: self.counts['skipped']+=1\n"
            "  if report.when=='call' and report.passed and '_trusted_source_change' not in report.nodeid: self.counts['requested_effective']+=1\n"
            " def pytest_sessionfinish(self,session,exitstatus): Path('results.json').write_text(json.dumps(self.counts),encoding='utf-8')\n"
            ' @pytest.fixture\n def tmp_path(self):\n'
            "  p=Path.cwd()/'_test_tmp'/uuid4().hex; p.mkdir(parents=True); return p\n"
            'raise SystemExit(pytest.main('+repr(['-q','-p','no:cacheprovider','-p','no:tmpdir','-c','pyproject.toml',
              '--confcutdir=tests','--rootdir=.',
              *test_paths])+',plugins=[TemporaryPaths()]))\n', encoding='utf-8')
        before = files(work/'source')
        runtime=Path(self.assets['execution_runtime'])
        command="New-PSDrive -Name DSH -PSProvider FileSystem -Root '"+str(work).replace("'","''")+"' -ErrorAction Stop | Out-Null; Set-Location DSH:\\; python -B entry.py; exit $LASTEXITCODE"
        receipt = execute(runtime, work, seconds=30, memory_mb=512,
            _native_argv=[str(runtime/'pwsh/pwsh.exe'),'-NoLogo','-NoProfile','-NonInteractive','-Command',command])
        log = Path(receipt['console_file']).read_text(encoding='utf-8', errors='replace')[-30000:]
        report = work/'source/results.json'
        if files(work/'source') != before:
            raise ValueError('QUALIFICATION_SOURCE_MUTATED')
        counts = {'tests':0,'failures':0,'errors':0,'skipped':0}
        requested_effective = 0
        if report.is_file():
            result=read(report)
            counts={key:int(result[key]) for key in counts}
            requested_effective=int(result['requested_effective'])
        passed = counts['tests']-counts['skipped']
        status = 'PASS' if (receipt['exit_code']==0 and not receipt['timeout'] and not receipt['io_budget_exceeded']
             and requested_effective>0 and counts['failures']==counts['errors']==counts['skipped']==0
             and regression.returncode==0 and trusted_counts['tests']>0
             and trusted_counts['failures']==trusted_counts['errors']==trusted_counts['skipped']==0) else 'FAIL'
        combined={k:counts[k]+trusted_counts[k] for k in counts}
        return {'status':status,'counts':combined,'candidate_counts':counts,'effective_tests':passed+trusted_counts['tests'],
            'requested_effective_tests':requested_effective,'console':log,'independent_regression':independent,
            'sandbox':receipt,'scope':'OFFLINE_PYTHON_AND_FROZEN_GRANT_REGRESSION_NOT_FLUENT',
            'server_regression_sha256':sha(trusted/'test_grants.py')}

    def submit(self, task, arguments):
        with self.lock:
            current = self.app.state.store.task(task)
            if current['route'] != self.app.state.route or current['stopped']:
                raise ValueError('CURRENT_TASK_REQUIRED')
            checkout = contained(self.root.parent/'dev', task, exists=True)
            baseline = read(self.workspace/'agent/tasks'/task/'isolated-workspace-manifest.json')
            if baseline['task'] != task or Path(baseline['cwd']).resolve()!=checkout:
                raise ValueError('CHECKOUT_IDENTITY_MISMATCH')
            actual = files(checkout)
            paths = sorted(k for k in self.base.keys()|actual.keys() if self.base.get(k)!=actual.get(k))
            if not paths:
                raise ValueError('NO_SOURCE_CHANGES')
            if len(paths)>30:
                raise ValueError('CHANGE_LIMIT_30_FILES')
            classify(paths)
            tests = arguments['test_paths']
            for test in tests:
                if not __import__('re').fullmatch(r'tests/(?:[\w-]+/)*test_[\w-]+\.py',test) or test not in actual:
                    raise ValueError('EXISTING_TEST_FILE_REQUIRED')
            identity = {'task_id':task,'session_id':current['session_id'],'base_sha256':self.base_sha,
                'source_sha256':fingerprint(actual),'changes':{k:actual.get(k) for k in paths},'test_paths':tests}
            expected = fingerprint(identity)
            old = self.get(task)
            if old and old.get('submission_sha256')==expected and old['status'] in {'AWAITING_APPROVAL','APPROVED','BUILDING','APPLIED','QUALIFYING'}:
                return self.public(old)
            if old and old['status'] in {'APPROVED','BUILDING'}:
                raise ValueError('APPLICATION_IN_PROGRESS')
            directory = self.home/('change-'+uuid4().hex)
            directory.mkdir()
            frozen = directory/'source'
            copy_source(self.root, frozen)
            diff = []
            for path in paths:
                before = (self.root/path).read_text(encoding='utf-8') if path in self.base else ''
                after = (checkout/path).read_text(encoding='utf-8') if path in actual else ''
                if max(len(before),len(after))>256000:
                    raise ValueError('SOURCE_FILE_SIZE_LIMIT')
                diff.extend(difflib.unified_diff(before.splitlines(True),after.splitlines(True),'a/'+path,'b/'+path))
                target = frozen/path
                if path in actual:
                    target.parent.mkdir(parents=True,exist_ok=True)
                    shutil.copy2(checkout/path,target)
                else:
                    target.unlink()
            if fingerprint(files(frozen)) != identity['source_sha256'] or files(checkout)!=actual:
                raise ValueError('CHECKOUT_CHANGED_DURING_FREEZE')
            patch = ''.join(diff)
            if len(patch)>256000:
                raise ValueError('DIFF_SIZE_LIMIT')
            value = dict(id=directory.name,**identity,fingerprint=expected,submission_sha256=expected,created=time.time(),
                summary=arguments['summary'],diff=patch,status='QUALIFYING',
                instance_directory=str(Path(self.assets['deployment_root'])/('i-'+directory.name[7:19])),
                approval_scope='NEW_INDEPENDENT_DEVELOPMENT_INSTANCE_ONLY; NO_FLUENT_GRANTS; OLD_SERVICE_RETAINED')
            self.save(value)
            try:
                value['tests'] = self.qualify(frozen,tests,directory)
                value['status'] = 'AWAITING_APPROVAL' if value['tests']['status']=='PASS' else 'TESTS_FAILED'
            except Exception as exc:
                value.update(status='TESTS_FAILED',error=type(exc).__name__+':'+str(exc)[:200])
            value['qualification_sha256']=fingerprint(value.get('tests',{'error':value.get('error')}))
            value['fingerprint']=fingerprint([expected,value['qualification_sha256'],value['approval_scope'],value['instance_directory']])
            if old and old['status']=='AWAITING_APPROVAL':
                old['status']='SUPERSEDED';self.save(old)
            self.save(value);self.event(value)
            return self.public(value)

    def approve(self, task, actor, identifier, expected, decision):
        with self.lock:
            value=self.get(task,identifier)
            if self.get(task)['id']!=identifier or expected!=value['fingerprint']:
                raise ValueError('CURRENT_CHANGE_FINGERPRINT_REQUIRED')
            if (value.get('qualification_sha256')!=fingerprint(value.get('tests')) or
                value['fingerprint']!=fingerprint([value['submission_sha256'],value['qualification_sha256'],value['approval_scope'],value['instance_directory']])):
                raise ValueError('QUALIFICATION_IDENTITY_CHANGED')
            if files(self.root)!=self.base or fingerprint(files(self.directory(identifier)/'source'))!=value['source_sha256']:
                raise ValueError('APPROVED_SOURCE_IDENTITY_CHANGED')
            if value['session_id']!=self.app.state.store.task(task)['session_id']:
                raise ValueError('CHANGE_SESSION_MISMATCH')
            if value['status'] in {'APPROVED','BUILDING','APPLIED'} and decision=='accept' and value.get('owner')==actor:
                return self.public(value)
            if value['status']!='AWAITING_APPROVAL' or value['tests']['status']!='PASS':
                raise ValueError('QUALIFIED_PENDING_CHANGE_REQUIRED')
            value.update(status='APPROVED' if decision=='accept' else 'REJECTED',owner=actor)
            self.save(value);self.event(value)
            return self.public(value)

    async def launch_after_approval(self, task, outcome):
        receipt=outcome.get('approval',{})
        if receipt.get('category')!='code' or receipt.get('decision')!='accept':
            return
        identifier=receipt['target_id']
        with self.lock:
            value=self.get(task,identifier)
            if value['status']!='APPROVED':return
            value['status']='BUILDING';self.save(value);self.event(value)
        asyncio.create_task(asyncio.to_thread(self.deploy,task,identifier))

    def deploy(self, task, identifier):
        value=self.get(task,identifier);process=None
        snapshot=self.directory(identifier)
        try:
            if files(self.root)!=self.base or fingerprint(files(snapshot/'source'))!=value['source_sha256']:
                raise ValueError('BUILD_SOURCE_IDENTITY_CHANGED')
            directory=contained(Path(self.assets['deployment_root']),Path(value['instance_directory']).name)
            if str(directory)!=value['instance_directory']:raise ValueError('DEPLOYMENT_DIRECTORY_IDENTITY_CHANGED')
            directory.mkdir(exist_ok=False);protect_directory(directory)
            source=directory/'source'
            copy_source(snapshot/'source',source)
            (directory/'candidate.json').write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8')
            # No DSH-authored package scripts, dependencies or build hooks allowed.
            # Frontend is byte-identical to the qualified running build.
            shutil.copytree(self.root/'apps/web/dist',source/'apps/web/dist')
            shutil.copytree(self.root/'apps/web/node_modules',source/'apps/web/node_modules')
            (directory/'dev').mkdir()
            (directory/'evidence').mkdir()
            qualification=Path(self.assets['qualification'])
            if qualification.is_file():shutil.copy2(qualification,directory/'evidence/native-security-qualified.json')
            (directory/'runtime-assets.json').write_text(json.dumps(self.assets),encoding='utf-8')
            # Parent freezes only research data, never approvals, credentials or a
            # native Session directory. Child creates a new task and session.
            binding=self.app.state.reviews.binding(task)
            research={'origin_task':task,'origin_session':value['session_id'],
                'origin_url':f'http://127.0.0.1:{self.port}/?task={task}',
                'origin_code':self.app.state.route['ui_code_sha256'],
                'goal':binding['goal'],'binding':binding,'reviews':self.app.state.reviews.current(task),
                'messages':self.app.state.reviews.current(task)['messages'],
                'policy':'REFERENCE_ONLY_NO_SESSION_RESUME_NO_APPROVAL_REUSE'}
            # Keep records private; omit any transport/provider payloads.
            (directory/'research.json').write_text(json.dumps(research,ensure_ascii=False),encoding='utf-8')
            value['research_sha256']=sha(directory/'research.json')
            with socket.socket() as s:
                s.bind(('127.0.0.1',0));port=s.getsockname()[1]
            if port in {18811,18812,18813}:raise ValueError('PROTECTED_PORT')
            log=(directory/'startup.log').open('wb')
            environment=trusted_child_environment()
            environment.update(PYTHONDONTWRITEBYTECODE='1',DSH_SOURCE_CHANGE_HANDOVER=str(directory/'research.json'))
            # Key is passed only to an explicitly online child after approval;
            # the untrusted execution subprocess still strips it in P3.
            fixture=bool(self.app.state.route.get('offline_fixture'))
            if not fixture:environment['DSH_FLUENT_API_KEY']=os.environ.get('DSH_FLUENT_API_KEY','')
            command=[self.assets['platform_python'],'-B',str(source/'scripts/start_native_standard.py'),'--port',str(port),'--approved-child']
            if not fixture:command.append('--online')
            process=subprocess.Popen(command,cwd=source,env=environment,stdout=log,stderr=log,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            log.close();self.children[identifier]=process
            until=time.monotonic()+45
            value['verification_phase']='child_start'
            with httpx.Client(base_url=f'http://127.0.0.1:{port}',headers={'Origin':f'http://127.0.0.1:{port}'},trust_env=False,timeout=3) as client:
                while time.monotonic()<until:
                    if process.poll() is not None:raise ValueError('CHILD_START_FAILED')
                    try:
                        pointer=read(directory/'instance.json');work=Path(pointer['workspace'])
                        admin=read(work/'.local-launch.json')['admin']
                        if client.get('/').status_code==200:break
                    except (OSError,ValueError,httpx.HTTPError):pass
                    time.sleep(.2)
                else:raise ValueError('CHILD_READY_TIMEOUT')
                ticket=client.post('/internal/ui-ticket',headers={'authorization':'Bearer '+admin}).json()['ticket']
                value['verification_phase']='child_local_authorization'
                authorized=client.post('/api/ui/authorize',json={'ticket':ticket})
                if authorized.status_code!=200:raise ValueError('CHILD_AUTH_HTTP_'+str(authorized.status_code))
                boot=client.get('/api/ui/bootstrap').json()
                if boot['route']['ui_code_sha256']==self.app.state.route['ui_code_sha256']:
                    raise ValueError('CHILD_CODE_IDENTITY_NOT_CHANGED')
                for key in ('commit','provider','model','protocol','connection_sha256','dependency_security_sha256','offline_fixture'):
                    if boot['route'].get(key)!=self.app.state.route.get(key):raise ValueError('CHILD_ROUTE_CHANGED:'+key)
                client.headers['x-ui-human-control']=boot['human_control']
                value['verification_phase']='research_handover'
                result=client.post('/api/ui/source-change-claim',json={'owner':value['owner'],'research_sha256':value['research_sha256']},timeout=90)
                result.raise_for_status();new=result.json()
                if new['task']['id']==task or new['task']['session_id']==value['session_id']:
                    raise ValueError('NEW_SESSION_REQUIRED')
                ticket=client.post('/internal/ui-ticket',headers={'authorization':'Bearer '+admin},json={'owner':value['owner']}).json()['ticket']
                client.post('/api/ui/authorize',json={'ticket':ticket}).raise_for_status()
                boot=client.get('/api/ui/bootstrap').json();client.headers['x-ui-human-control']=boot['human_control']
                projection=client.get('/api/ui/tasks/'+new['task']['id']).json()
                if projection['capability']['grants'] or projection['capability'].get('connection')=='CONNECTED':
                    raise ValueError('CHILD_MUST_HAVE_NO_ENGINEERING_GRANTS')
                # Negative checks against this owned child, never old services.
                value['verification_phase']='negative_api_checks'
                if client.get('/api/ui/bootstrap',headers={'Origin':'https://untrusted.invalid'}).status_code!=403:
                    raise ValueError('CHILD_ORIGIN_CHECK_FAILED')
                if client.post('/api/ui/tasks/'+new['task']['id']+'/execute').status_code!=409:
                    raise ValueError('CHILD_EXECUTION_GATE_CHECK_FAILED')
                if client.post('/internal/tools',json={}).status_code!=403:
                    raise ValueError('CHILD_AGENT_AUTH_CHECK_FAILED')
                value['verification_phase']='native_host_registration'
                native=client.post('/api/ui/tasks/'+new['task']['id']+'/source-runtime-check',timeout=120)
                native.raise_for_status();native=native.json()
                if not {'read','write','edit','pwsh','fluent_tools','development_submit','development_changes_status'}<=set(native['tool_names']):
                    raise ValueError('NATIVE_AND_FLUENT_REGISTRATION_REQUIRED')
                smoke='NOT_RUN_ONLINE_PROVIDER_NO_EXTRA_MODEL_CALL'
                if fixture:
                    value['verification_phase']='offline_native_turn'
                    mid='p1-message-'+uuid4().hex
                    response=client.post('/api/agent-v1/tasks/'+new['task']['id']+'/messages',json={
                        'message_id':mid,'text':'离线验证：候选继续。读取已批准源码，运行原指定测试并查询研究来源。仅机械接线验证。'})
                    response.raise_for_status()
                    deadline=time.monotonic()+60
                    while time.monotonic()<deadline:
                        message=client.get('/api/agent-v1/tasks/'+new['task']['id']+'/messages/'+mid).json()
                        if message['status'] in {'failed','RUNTIME_LOST'}:raise ValueError('OFFLINE_CANDIDATE_NATIVE_TURN_FAILED')
                        if message['status']=='agent_idle':break
                        time.sleep(.2)
                    else:raise ValueError('OFFLINE_CANDIDATE_NATIVE_TURN_TIMEOUT')
                    events=client.get('/api/agent-v1/tasks/'+new['task']['id']+'/events').json()['events']
                    results=[e['payload']['data'] for e in events if e['kind']=='session.event' and e['payload'].get('type')=='tool/result']
                    if not results or any(tool_failed(r) for r in results):
                        raise ValueError('OFFLINE_CANDIDATE_NATIVE_TOOL_FAILED')
                    contexts=[e['payload'] for e in events if e['kind']=='tool.result' and e['payload'].get('tool')=='workbench_context']
                    if not contexts or contexts[-1].get('data',{}).get('research_reference',{}).get('origin_task')!=task:
                        raise ValueError('RESEARCH_REFERENCE_NOT_AVAILABLE_TO_AGENT')
                    (directory/'offline-native-verification.json').write_text(json.dumps(events,ensure_ascii=False),encoding='utf-8')
                    smoke='PASS_OFFLINE_FIXTURE_NATIVE_READ_PYTEST_AND_RESEARCH_REFERENCE'
                expected=fingerprint(files(source))
                if expected!=value['source_sha256']:raise ValueError('CHILD_SOURCE_CHANGED')
                value.update(status='APPLIED',child={'port':port,'pid':process.pid,'workspace':str(work),
                    'task':new['task']['id'],'session':new['task']['session_id'],'code':boot['route']['ui_code_sha256']},
                    verification={'source_sha256':expected,'http_and_authorization':'PASS',
                        'new_task_session':'PASS','native_host_and_plugin_registration':'PASS','tool_names':native['tool_names'],
                        'native_agent_execution':smoke,
                        'real_model':'NOT_VERIFIED','fluent':'NOT_RUN'})
                value['verification_phase']='verified'
            # Atomic pointer is changed only after verification. Old service stays.
            pointer=self.workspace/'active-development-instance.json'
            temp=pointer.with_suffix('.tmp');temp.write_text(json.dumps(value['child']),encoding='utf-8');os.replace(temp,pointer)
        except Exception as exc:
            # Ask the owned launcher to close SDK children before fallback kill.
            if process is not None and process.poll() is None and 'admin' in locals():
                try:
                    httpx.post(f'http://127.0.0.1:{port}/internal/ui-shutdown',
                        headers={'authorization':'Bearer '+admin},timeout=3,trust_env=False)
                    process.wait(15)
                except (httpx.HTTPError,subprocess.TimeoutExpired):pass
            if process is not None and process.poll() is None:
                import psutil
                try:
                    for child_process in reversed(psutil.Process(process.pid).children(recursive=True)):
                        child_process.terminate()
                except psutil.Error:pass
                process.terminate()
                try:process.wait(10)
                except subprocess.TimeoutExpired:process.kill()
            value.update(status='ROLLED_BACK',error=type(exc).__name__+':'+str(exc)[:180],
                rollback={'old_instance':f'http://127.0.0.1:{self.port}/?task={task}',
                    'old_service_stopped':False,'old_session_modified':False})
        self.save(value);self.event(value)


def install(app, root, workspace, port, control, owned):
    service=Changes(app,root,workspace,port)
    app.state.source_changes=service
    app.state.tools.source_changes=service
    original=app.state.continue_approval
    async def continue_approval(task,outcome):
        if outcome.get('approval',{}).get('category')=='code':
            await service.launch_after_approval(task,outcome)
        else:await original(task,outcome)
    app.state.continue_approval=continue_approval

    @app.get('/api/ui/tasks/{task}/source-changes')
    async def state(task:str):
        owned(task)
        return {'candidate':service.public(service.get(task))}

    @app.post('/api/ui/tasks/{task}/source-runtime-check')
    async def runtime_check(task:str,request:Request):
        control(request);value=owned(task)
        bridge=await app.state.ensure_bridge(value)
        return {'tool_names':bridge.native_ready.get('tool_names',[]),'native_ready':bool(bridge.native_ready),
            'model_called':False,'solver_contacted':False,'session':value['session_id']}

    @app.post('/api/ui/tasks/{task}/source-changes/{identifier}/decision')
    async def decide(task:str,identifier:str,body:Decision,request:Request):
        control(request);owned(task)
        result=app.state.human_approvals.apply(task,app.state.security.owner(request),
            category='code',target=identifier,fingerprint=body.fingerprint,decision=body.decision)
        await app.state.continue_approval(task,result)
        return result

    @app.post('/api/ui/tasks/{task}/source-changes/{identifier}/open')
    async def open_child(task:str,identifier:str,request:Request):
        control(request);owned(task)
        value=service.get(task,identifier)
        if value['status']!='APPLIED':raise ValueError('VERIFIED_CHILD_REQUIRED')
        child=value['child'];work=Path(child['workspace'])
        admin=read(work/'.local-launch.json')['admin']
        with httpx.Client(base_url=f"http://127.0.0.1:{child['port']}",trust_env=False,timeout=3) as client:
            response=client.post('/internal/ui-ticket',headers={'authorization':'Bearer '+admin},json={'owner':app.state.security.owner(request)})
            response.raise_for_status();ticket=response.json()['ticket']
        return {'url':f"http://127.0.0.1:{child['port']}/?task={child['task']}#access={ticket}"}

    @app.post('/api/ui/source-change-claim')
    async def claim(request:Request):
        control(request)
        path=os.environ.get('DSH_SOURCE_CHANGE_HANDOVER')
        if not path or Path(path).resolve()!=root.parent/'research.json':raise ValueError('OWNED_HANDOVER_REQUIRED')
        body=await request.json()
        if set(body)!={'owner','research_sha256'} or body['research_sha256']!=sha(Path(path)):
            raise ValueError('HANDOVER_IDENTITY_MISMATCH')
        # Endpoint needs a fresh one-time launcher claim, never an Agent token.
        marker=workspace/'handover-claimed.json'
        if marker.exists():raise ValueError('HANDOVER_ALREADY_CLAIMED')
        research=read(Path(path));model=research['binding']['model']
        resources=workspace/'handover-resources';resources.mkdir()
        copies={}
        for kind in ('case','data','input','combustion_table'):
            if model.get(kind+'_file'):
                original_file=Path(model[kind+'_file'])
                if sha(original_file)!=model[kind+'_sha256']:raise ValueError('RESEARCH_RESOURCE_CHANGED')
                target=resources/({'case':'case.cas.h5','data':'data.dat.h5','input':'input.txt','combustion_table':'combustor_effusion.pdf'}[kind])
                shutil.copy2(original_file,target);copies[kind]=target
        imported=app.state.catalog.add(copies['case'],copies.get('data'),model['name'],input_file=copies.get('input'),combustion_table=copies.get('combustion_table'),scope='source-change-'+uuid4().hex)
        owner=body['owner']
        if not __import__('re').fullmatch('[a-f0-9]{32}',owner):raise ValueError('INVALID_OWNER')
        with app.state.store.db() as db:
            db.execute('INSERT INTO ui_model_owners VALUES(?,?)',(imported['model_id'],owner))
        task,_=app.state.reviews.create(app.state.route,uuid4().hex,imported['model_id'],research['goal'])
        with app.state.store.db() as db:db.execute('INSERT INTO ui_task_owners VALUES(?,?)',(task['id'],owner))
        context={**research,'research_sha256':body['research_sha256']}
        (workspace/'research-reference.json').write_text(json.dumps(context,ensure_ascii=False),encoding='utf-8')
        app.state.store.event(task['id'],'ui.research_reference',context)
        marker.write_text(json.dumps({'task':task['id']}),encoding='utf-8')
        return {'task':task}
