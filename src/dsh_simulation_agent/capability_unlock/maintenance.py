"""Reviewable platform source candidates; generated code runs only in P3.

Never copies a candidate back into the server, runtime, plugins or production.
"""
import difflib
import json
from pathlib import Path
import shutil
from uuid import uuid4
from .authorization import digest, sha, safe_path
from ..tools import obj, STRING
from ..p3.sandbox import create_work, execute, no_reparse_tree

P={'project':{'type':'string','pattern':'^dev-[a-f0-9]{32}$'}}
DEFINITIONS=[
 ('development_source_catalog','List eligible platform source paths for isolated maintenance; no Fluent or resource grant needed.',obj()),
 ('development_source_read','Read an eligible current source or this project candidate, with SHA and revisions.',obj({**P,'path':STRING},['project','path'])),
 ('development_source_edit','Edit only an isolated candidate with compare-and-swap SHA. Preserve live service and original source.',obj({**P,'path':STRING,'expected_sha256':STRING,'content':{'type':'string','maxLength':48000}},['project','path','expected_sha256','content'])),
 ('development_source_test','Run candidate syntax/tests or React typecheck/build in existing zero-network P3 AppContainer (30 s, 512 MiB). No host fallback.',obj({**P,'suite':{'enum':['python','web','scripts']}},['project','suite'])),
 ('development_source_diff','Export reviewable candidate patch and original/source hashes; never deploy.',obj(P,['project'])),
 ('development_source_rollback','Restore a candidate file to its recorded pre-edit version; never modifies running source.',obj({**P,'path':STRING,'revision':{'type':'integer','minimum':1}},['project','path','revision'])),
]


def allowed(rel):
    p=Path(rel)
    if p.is_absolute() or p.drive or '..' in p.parts or ':' in rel or '\\' in rel:
        return False
    return ((rel.startswith(('src/dsh_simulation_agent/ui_v05/','src/dsh_simulation_agent/capability_unlock/','src/dsh_simulation_agent/p4/','src/dsh_fluent/','tests/')) and p.suffix=='.py')
        or rel=='src/dsh_simulation_agent/api.py'
        or (rel.startswith(('apps/web/src/','apps/web/tests/')) and p.suffix in {'.ts','.tsx','.css'})
        or rel in {'services/dsh-bridge/network.mjs','scripts/start_user_development.ps1','scripts/start_development.py','scripts/start_p2_observer.py'})


class Maintenance:
    def __init__(self, development):
        self.d=development
        self.d.db.execute('CREATE TABLE IF NOT EXISTS maintenance_revisions(id INTEGER PRIMARY KEY, project TEXT, path TEXT, before_sha TEXT, after_sha TEXT, before_text TEXT, after_text TEXT)')
        self.d.db.commit()

    def paths(self):
        result=[]
        for folder in ('src','apps/web/src','apps/web/tests','tests','services/dsh-bridge','scripts'):
            for p in (self.d.root/folder).rglob('*'):
                rel=p.relative_to(self.d.root).as_posix()
                if p.is_file() and allowed(rel):
                    safe_path(self.d.root,p,exists=True)
                    result.append(rel)
        return sorted(result)

    def source(self, rel):
        if not allowed(rel):raise ValueError('MAINTENANCE_SOURCE_NOT_ALLOWED')
        return safe_path(self.d.root,self.d.root/rel)

    def call(self,name,args,task):
        if name=='development_source_catalog':
            return {'paths':self.paths(),'scope':'CANDIDATES_ONLY_NO_AUTOMATIC_DEPLOYMENT',
                    'suites':{'python':'AST compilation and candidate unittest test_*.py in AppContainer',
                              'web':'Existing React snapshot plus candidate overlay; tsc and vite in AppContainer',
                              'scripts':'PowerShell parser only, inside AppContainer'},
                    'limits':{'calls_per_hour':90,'test_seconds':30,'memory_mib':512}}
        _,folder,_=self.d.project(task,args['project'])
        root=folder/'maintenance';root.mkdir(exist_ok=True)
        project=args['project']
        if 'path' in args:
            original=self.source(args['path'])
            path=safe_path(root,root/args['path'])
            current=path if path.exists() else original
            before=current.read_text(encoding='utf-8') if current.exists() else ''
            before_sha=sha(current) if current.exists() else ''
        if name=='development_source_read':
            return {'path':args['path'],'sha256':before_sha,'text':before,'candidate':path.exists(),
                'revisions':[dict(r) for r in self.d.db.execute('SELECT id,path,before_sha,after_sha FROM maintenance_revisions WHERE project=? AND path=?',(project,args['path']))]}
        if name in {'development_source_edit','development_source_rollback'}:
            if task['edits']>=18:raise ValueError('EDIT_BUDGET_EXHAUSTED')
            if name.endswith('rollback'):
                row=self.d.db.execute('SELECT * FROM maintenance_revisions WHERE id=? AND project=? AND path=?',(args['revision'],project,args['path'])).fetchone()
                if row is None:raise ValueError('REVISION_NOT_OWNED')
                content=row['before_text']
            else:
                if before_sha!=args['expected_sha256']:raise ValueError('SOURCE_CAS_CONFLICT')
                content=args['content']
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text(content,encoding='utf-8')
            self.d.db.execute('INSERT INTO maintenance_revisions(project,path,before_sha,after_sha,before_text,after_text) VALUES(?,?,?,?,?,?)',
                (project,args['path'],before_sha,sha(path),before,content))
            self.d.db.execute('UPDATE tasks SET edits=edits+1 WHERE task=?',(task['task'],));self.d.db.commit()
            return {'candidate':str(path),'sha256':sha(path),'running_source_changed':False,'status':'UNTESTED_CANDIDATE'}
        files={p.relative_to(root).as_posix():sha(p) for p in root.rglob('*') if p.is_file()}
        identity=digest(files)
        if name=='development_source_diff':
            patch=[]
            for rel in sorted(files):
                first=self.d.db.execute('SELECT before_text FROM maintenance_revisions WHERE project=? AND path=? ORDER BY id LIMIT 1',(project,rel)).fetchone()
                patch.extend(difflib.unified_diff(first[0].splitlines(True),(root/rel).read_text(encoding='utf-8').splitlines(True),fromfile='a/'+rel,tofile='b/'+rel))
            out=folder/('candidate-'+identity+'.patch')
            if not out.exists():out.write_text(''.join(patch),encoding='utf-8')
            return {'patch':str(out),'diff':''.join(patch),'source_sha256':identity,'files':files,
                    'tests':[dict(r) for r in self.d.db.execute("SELECT id,status,result FROM tests WHERE project=? AND source_hash=? AND kind LIKE 'maintenance_%'",(project,identity))],
                    'deployment':'NOT_DEPLOYED_USER_REVIEW_REQUIRED'}
        if name!='development_source_test':raise ValueError('MAINTENANCE_TOOL_UNKNOWN')
        if not files:raise ValueError('MAINTENANCE_CANDIDATE_REQUIRED')
        if task['tests']>=12:raise ValueError('TEST_BUDGET_EXHAUSTED')
        self.d.db.execute('UPDATE tasks SET tests=tests+1 WHERE task=?',(task['task'],));self.d.db.commit()
        work=create_work(self.d.workspace/('maintenance-test-'+uuid4().hex))
        no_reparse_tree(root)
        shutil.copytree(root,work/'candidate')
        suite=args['suite']
        if suite=='python':
            entry="""import ast,json,pathlib,sys,unittest
root=pathlib.Path('candidate'); paths=list(root.rglob('*.py'))
if not paths: raise RuntimeError('NO_PYTHON_CANDIDATE')
for path in paths: ast.parse(path.read_text(encoding='utf-8'),filename=str(path))
sys.path[:0]=[str(root.resolve()),str((root/'src').resolve())]
tests=unittest.TestSuite()
for path in root.rglob('test_*.py'):
    import importlib.util
    spec=importlib.util.spec_from_file_location('candidate_test_'+path.stem,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    tests.addTests(unittest.defaultTestLoader.loadTestsFromModule(module))
count=tests.countTestCases();result=unittest.TextTestRunner(verbosity=2).run(tests)
print(json.dumps({'compiled':len(paths),'tests':count,'scope':'CANDIDATE_SYNTAX_AND_SELF_TESTS_ONLY'}))
sys.exit(0 if result.wasSuccessful() else 1)
"""
        elif suite=='web':
            web=self.d.root/'apps/web'
            no_reparse_tree(web/'node_modules')
            no_reparse_tree(web/'src')
            shutil.copytree(web/'node_modules',work/'web/node_modules')
            shutil.copytree(web/'src',work/'web/src')
            for p in web.iterdir():
                if p.is_file() and (p.suffix in {'.json','.html','.ts','.js'}):shutil.copy2(p,work/'web'/p.name)
            overlay=work/'candidate/apps/web'
            if overlay.exists():shutil.copytree(overlay,work/'web',dirs_exist_ok=True)
            node=shutil.which('node')
            if not node:raise ValueError('NODE_RUNTIME_NOT_INSTALLED')
            shutil.copy2(node,work/'node.exe')
            entry="""import pathlib,subprocess,sys
node=str(pathlib.Path('node.exe').resolve())
for args in [['node_modules/typescript/bin/tsc','--noEmit'],['node_modules/vite/bin/vite.js','build']]:
    print('START_PHASE '+args[0],flush=True)
    r=subprocess.run([node,'--preserve-symlinks','--preserve-symlinks-main',*args],cwd='web',timeout=25)
    print('END_PHASE '+args[0]+' exit='+str(r.returncode),flush=True)
    if r.returncode: sys.exit(r.returncode)
"""
        else:
            # Parse untrusted script as data, never execute its statements.
            entry=r"""import pathlib,subprocess,os,sys
files=list(pathlib.Path('candidate').rglob('*.ps1'))
if not files: raise RuntimeError('NO_POWERSHELL_CANDIDATE')
parser=pathlib.Path('parse.ps1')
parser.write_text("param([string]$Source)\n$t=$null;$e=$null;[void][System.Management.Automation.Language.Parser]::ParseFile($Source,[ref]$t,[ref]$e);$e|ForEach-Object {Write-Output $_.Message};if($e.Count){exit 1}")
exe=os.path.join(os.environ['SystemRoot'],'System32','WindowsPowerShell','v1.0','powershell.exe')
for file in files:
    r=subprocess.run([exe,'-NoProfile','-NonInteractive','-File',str(parser.resolve()),str(file.resolve())],timeout=15)
    if r.returncode: sys.exit(r.returncode)
"""
        (work/'entry.py').write_text(entry,encoding='utf-8')
        result=execute(self.d.workspace/'python',work,seconds=30,memory_mb=512)
        # The trusted executor exit status is authoritative, never a candidate's PASS string.
        passed=result.get('exit_code')==0 and not result.get('timeout') and not result.get('io_budget_exceeded')
        result={**result,'status':'PASS' if passed else 'FAIL',
                'diagnostic':Path(result['console_file']).read_text(encoding='utf-8',errors='replace')[-24000:],
                'source_sha256':identity,'suite':suite,'scope':'OFFLINE_CANDIDATE_ONLY',
                'native_fluent':'NOT_TESTED','deployment':'NOT_DEPLOYED'}
        identifier='maintenance-'+uuid4().hex
        self.d.db.execute('INSERT INTO tests VALUES(?,?,?,?,?,?)',(identifier,project,identity,'maintenance_'+suite,
            result['status'],json.dumps(result)))
        self.d.db.commit()
        return {'id':identifier,**result}
