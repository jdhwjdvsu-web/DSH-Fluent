"""Task-owned development broker and candidate ledger, outside untrusted execution."""
import difflib
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import sqlite3
import threading
import time
from uuid import uuid4

from jsonschema import Draft202012Validator
from dsh_fluent.mapping_contract import mapping_dsl_contract
from ..tools import Tools, obj, STRING
from .sandbox import contained
from .validation import CONTRACTS, run_check, source_hash
from .schemas import SCHEMAS


ROUTES = ['DIRECT_NATIVE', 'MAPPED_PROXY', 'ADAPTER_REQUIRED', 'GEOMETRY_REQUIRED', 'UNSUPPORTED', 'UNKNOWN']
O = {'type': 'object', 'additionalProperties': True}
S = {'type': 'string', 'minLength': 1, 'maxLength': 2000}
P = {'project': {'type': 'string', 'pattern': '^dev-[a-f0-9]{32}$'}}
DEFINITIONS = [
    ('research_read', 'Read a named actual API/DSL/reference contract; list with document=index. No arbitrary filesystem or network.', obj({'document': S}, ['document'])),
    ('mapping_analyze', 'Validate and persist your evidence-based MappingProposal. You choose the semantic route; the service enforces binding/geometry limits.',
     obj({'proposal': obj({'goal_variable': S, 'unit': S, 'definition': S, 'route': {'enum': ROUTES},
                          'capability_id': STRING, 'evidence': {'type': 'array', 'items': S, 'minItems': 1},
                          'adapter': STRING, 'verification_method': S, 'scope': S,
                          'uncertainties': {'type': 'array', 'items': S}, 'physical_equivalence': {'enum': ['NOT_VERIFIED', 'NOT_CLAIMED']}},
                         ['goal_variable', 'unit', 'definition', 'route', 'evidence', 'verification_method', 'scope', 'uncertainties', 'physical_equivalence'])}, ['proposal'])),
    ('capabilities_report_gap', 'Record a bounded capability gap linked to evidence; never create a native Fluent parameter.', obj({'goal': S, 'evidence': S, 'reason': S}, ['goal', 'evidence', 'reason'])),
    ('development_create', 'Create/retrieve this Task own development project and authoritative contract. C creates only the explicit defective experiment copy.', obj()),
    ('development_read', 'Read your project files, contract, latest tests and immutable revision history.', obj(P, ['project'])),
    ('development_edit', 'Actually create/replace an allowed project Python source/test. CAS expected_sha256 is empty only for a new file. No shell.',
     obj({**P, 'path': {'type': 'string', 'pattern': '^[a-z][a-z0-9_]{0,60}\\.py$'}, 'content': {'type': 'string', 'maxLength': 48000}, 'expected_sha256': {'type': 'string', 'maxLength': 64}}, ['project', 'path', 'content', 'expected_sha256'])),
    ('development_test', 'Run Agent-authored unittest tests in a fresh Windows AppContainer. Keep real failures and traceback; no production endpoint.', obj(P, ['project'])),
    ('development_inspect_failure', 'Read full latest failure diagnostics and source identity from the trusted ledger.', obj(P, ['project'])),
    ('development_diff', 'Read original-to-current source diff and revision hashes; no writes.', obj(P, ['project'])),
    ('development_validate', 'Independent static/import/numerical verification against Platform oracles reusing Mapping DSL. V1 only, not native Fluent readback.', obj(P, ['project'])),
    ('extension_register_candidate', 'Register only the current independently PASS source in Task-local test Registry. Never production registration.',
     obj({**P, 'proposal_id': {'type': 'string', 'pattern': '^proposal-[a-f0-9]{32}$', 'description': 'Exact id returned by mapping_analyze for this Task. A development_validate test id, project id, source hash or invented value is not a MappingProposal id.'}, 'limitations': {'type': 'array', 'items': S, 'minItems': 1}}, ['project', 'proposal_id', 'limitations'])),
    ('extension_candidates', 'Query immutable candidate versions and active test pointer for your project.', obj(P, ['project'])),
    ('extension_rollback', 'Move only your test-candidate active pointer to an already independently verified version; append audit history.', obj({**P, 'version': S}, ['project', 'version'])),
]


def save_new(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream:
        stream.write(json.dumps(value, ensure_ascii=False, indent=2))


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class P3Tools:
    def __init__(self, root, workspace, evidence, *, security_receipt, namespace='p3', snapshot=None):
        self.root, self.workspace, self.evidence = map(lambda p: Path(p).resolve(strict=True), (root, workspace, evidence))
        if namespace not in {'p3', 'p4', 'p5'} or not self.workspace.is_relative_to(self.root / 'workspace' / namespace) or not self.evidence.is_relative_to(self.root / 'evidence' / namespace):
            raise ValueError('P3_EXPERIMENT_WORKSPACE_REQUIRED')
        self.security_receipt = Path(security_receipt)
        if json.loads(self.security_receipt.read_text(encoding='utf-8'))['status'] != 'PASS':
            raise ValueError('SECURITY_NOT_VERIFIED')
        self.base = Tools(snapshot or self.root / 'evidence/p2/preflight-initial/model-snapshot.json')
        self.digest = hashlib.sha256((self.base.digest + digest(self.security_receipt) + digest(__file__)).encode()).hexdigest()
        self.directory = self.workspace / 'development'; self.directory.mkdir(exist_ok=True)
        self.db = sqlite3.connect(self.workspace / 'development.sqlite', check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS tasks(task TEXT PRIMARY KEY, kind TEXT, started REAL, calls INTEGER DEFAULT 0, tests INTEGER DEFAULT 0, edits INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, task TEXT UNIQUE, kind TEXT);
            CREATE TABLE IF NOT EXISTS operations(task TEXT, call_id TEXT, request TEXT, state TEXT, result TEXT, PRIMARY KEY(task,call_id));
            CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY, project TEXT, path TEXT, before_hash TEXT, after_hash TEXT, before_text TEXT, after_text TEXT);
            CREATE TABLE IF NOT EXISTS tests(id TEXT PRIMARY KEY, project TEXT, source_hash TEXT, kind TEXT, status TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, task TEXT, result TEXT);
            CREATE TABLE IF NOT EXISTS candidates(version TEXT PRIMARY KEY, project TEXT, source_hash TEXT, record TEXT);
            CREATE TABLE IF NOT EXISTS active(project TEXT PRIMARY KEY, version TEXT);
            CREATE TABLE IF NOT EXISTS switches(id INTEGER PRIMARY KEY, project TEXT, old_version TEXT, new_version TEXT, reason TEXT);
            CREATE TABLE IF NOT EXISTS model_budget(task TEXT PRIMARY KEY, calls INTEGER DEFAULT 0);
        ''')
        self.schemas_by_name = {n: s for n, _, s in DEFINITIONS}

    def assign(self, task, kind):
        if kind not in {'A', 'B', 'C'}: raise ValueError('EXPERIMENT_NOT_ALLOWED')
        with self.lock:
            self.db.execute('INSERT INTO tasks(task,kind,started) VALUES(?,?,?)', (task, kind, time.time())); self.db.commit()

    def model_budget(self, task_id, stopped=False):
        with self.lock:
            task = self.db.execute('SELECT * FROM tasks WHERE task=?', (task_id,)).fetchone()
            old = self.db.execute('SELECT calls FROM model_budget WHERE task=?', (task_id,)).fetchone()
            count = old[0] if old else 0
            allowed = task is not None and not stopped and count < 60 and time.time() - task['started'] <= 1800
            if allowed:
                count += 1
                self.db.execute('INSERT OR REPLACE INTO model_budget VALUES(?,?)', (task_id, count)); self.db.commit()
            return {'ok': allowed, 'calls_used': count, 'max_model_requests': 60, 'max_task_seconds': 1800}

    def schemas(self):
        base = self.base.schemas()
        for item in base:
            if item['name'] == 'capabilities_search':
                item['parameters'] = obj({'query': STRING, 'zone': STRING, 'scope': {'enum': ['software', 'case', 'both']}})
                item['description'] += ' scope software/case/both distinguishes theoretical support from recorded Case facts.'
        return base + [{'name': n, 'description': d, 'parameters': s} for n, d, s in DEFINITIONS]

    def binding(self):
        return {'scope': 'P3_EXPERIMENT_ONLY', 'case_binding': self.base.binding(), 'snapshot_sha256': self.base.digest,
                'security_receipt_sha256': digest(self.security_receipt), 'production_enabled': False,
                'P26': 'NOT_RELEASED_EVIDENCE_EXCEPTION'}

    def call(self, name, arguments, *, task_id, session_id, call_id, stopped=False):
        with self.lock:
            request = json.dumps([name, arguments, session_id], sort_keys=True, ensure_ascii=False)
            old = self.db.execute('SELECT * FROM operations WHERE task=? AND call_id=?', (task_id, call_id)).fetchone()
            if old:
                if old['request'] != request:
                    return self.error(name, 'IDEMPOTENCY_CONFLICT')
                if old['state'] != 'COMPLETED':
                    return self.error(name, 'OPERATION_STATE_UNCERTAIN_NO_REPLAY')
                return json.loads(old['result'])
            self.db.execute('INSERT INTO operations VALUES(?,?,?,?,NULL)', (task_id, call_id, request, 'RUNNING')); self.db.commit()
            try:
                if stopped: raise ValueError('FUTURE_OPERATIONS_BLOCKED')
                task = self.db.execute('SELECT * FROM tasks WHERE task=?', (task_id,)).fetchone()
                if task is None: raise ValueError('EXPERIMENT_TASK_NOT_AUTHORIZED')
                self.check_budget(task)
                task = self.db.execute('SELECT * FROM tasks WHERE task=?', (task_id,)).fetchone()
                self.db.execute('UPDATE tasks SET calls=calls+1 WHERE task=?', (task_id,)); self.db.commit()
                if len(json.dumps(arguments)) > 56000: raise ValueError('INPUT_LIMIT')
                schema = next((s['parameters'] for s in self.schemas() if s['name'] == name), None)
                if schema is None: raise ValueError('P3_TOOL_NOT_ALLOWED')
                Draft202012Validator(schema).validate(arguments)
                if name in self.base.definitions:
                    base_args = {k: v for k, v in arguments.items() if k != 'scope'}
                    value = self.base.call(name, base_args, task_id=task_id, session_id=session_id, call_id=call_id)
                    if name == 'capabilities_search' and value['ok']:
                        scope = arguments.get('scope', 'both')
                        value['data']['case_capabilities'] = value['data'].pop('capabilities') if scope != 'software' else []
                        value['data']['software_capabilities'] = self.software() if scope != 'case' else []
                        value['data']['scope_warning'] = 'Software support is not a qualified Case binding. All Case facts here are recorded scans, not live readback.'
                    if name == 'model_inspect' and value['ok'] and value.get('data', {}).get('status') != 'UNKNOWN':
                        value['data']['geometry'] = {
                            'case_geometry_binding': 'UNKNOWN',
                            'geometry_operations_available_in_this_toolset': False,
                            'native_geometry_change_evidence': 'NOT_VERIFIED',
                            'note': 'The recorded scan enumerates boundary/report controls, not complete CAD/meshing assets. Missing binding is UNKNOWN, not proof that the software or Case can never support geometry. Velocity direction does not rotate physical holes. Potential geometry/remeshing routes require separate qualification.'}
                    result = value
                else:
                    data = self.execute(name, arguments, task)
                    result = {'ok': True, 'tool': name, 'data': data, 'error': None,
                              'task_id': task_id, 'session_id': session_id, 'call_id': call_id,
                              'source': self.binding(), 'production_write': False}
            except Exception as error:
                code = str(error) if isinstance(error, ValueError) and re.fullmatch('[A-Z_0-9]+', str(error)) else type(error).__name__
                result = self.error(name, code)
                if name == 'extension_register_candidate' and code in {'PROPOSAL_NOT_OWNED', 'ValidationError'}:
                    result['error']['expected_id_namespace'] = 'proposal-<32 hex>, returned by mapping_analyze in this Task'
                    result['error']['not_equivalent_to'] = ['test id', 'project id', 'source hash']
            self.db.execute('UPDATE operations SET state=?, result=? WHERE task=? AND call_id=?',
                            ('COMPLETED', json.dumps(result, ensure_ascii=False), task_id, call_id)); self.db.commit()
            save_new(self.evidence / 'tool-operations' / (uuid4().hex + '.json'), {'task': task_id, 'call_id': call_id, 'name': name, 'arguments': arguments, 'result': result})
            return result

    def check_budget(self, task):
        if task['calls'] >= 90 or time.time() - task['started'] > 1800:
            raise ValueError('TASK_BUDGET_EXHAUSTED')

    @staticmethod
    def error(name, code):
        return {'ok': False, 'tool': name, 'error': {'code': code, 'recoverable': code not in {'TASK_BUDGET_EXHAUSTED', 'P3_TOOL_NOT_ALLOWED'}}, 'automatic_retry': False, 'production_write': False}

    @staticmethod
    def software():
        return [
            {'id': 'software.fluent.boundary-settings', 'scope': 'SOFTWARE_THEORETICAL', 'description': 'PyFluent settings supports named boundary settings; this does not establish current Case paths/units or writability.', 'source': 'https://fluent.docs.pyansys.com/version/stable/user_guide/solver_settings/set_up/boundary_conditions.html', 'case_binding': 'UNKNOWN'},
            {'id': 'software.mapping.dsl', 'scope': 'SOFTWARE_CONTRACT', 'description': 'Existing Mapping DSL offers bounded scalar trigonometric/unit expressions. Batch/schema validation can need a Python data adapter.', 'source': 'src/dsh_fluent/mapping_contract.py', 'case_binding': 'UNKNOWN'},
            {'id': 'software.geometry.pipeline', 'scope': 'NOT_QUALIFIED', 'description': 'Physical geometry changes require geometry/meshing assets and separately qualified controls; none inferred from velocity components.', 'case_binding': 'UNKNOWN'},
        ]

    def project(self, task, project):
        row = self.db.execute('SELECT * FROM projects WHERE id=? AND task=?', (project, task['task'])).fetchone()
        if row is None: raise ValueError('PROJECT_NOT_OWNED')
        directory = contained(self.directory, project, exists=True)
        return row, directory, directory / 'source'

    def execute(self, name, args, task):
        if name == 'research_read':
            document = args['document']
            sources = {'dsl': 'src/dsh_fluent/mapping_contract.py', 'mapping_runtime': 'src/dsh_fluent/mapping_runtime.py', 'registry': 'src/dsh_fluent/capability_registry.py'}
            if document == 'index': return {'documents': ['dsl', 'mapping_runtime', 'registry', 'python_math', 'development_contract'], 'scope': self.binding()}
            if document == 'development_contract': return self.contract(task['kind'])
            if document == 'python_math':
                return {'source': 'Installed CPython math builtin docs', 'functions': {n: getattr(math, n).__doc__ for n in ['sin', 'cos', 'radians', 'degrees', 'isfinite']}}
            if document not in sources: raise ValueError('DOCUMENT_NOT_AVAILABLE')
            path = self.root / sources[document]
            text = path.read_text(encoding='utf-8')
            return {'source': sources[document], 'sha256': digest(path), 'text': text[:30000], 'truncated': len(text) > 30000, 'dsl_contract': mapping_dsl_contract() if document == 'dsl' else None}
        if name == 'mapping_analyze':
            proposal = args['proposal']
            cap = proposal.get('capability_id')
            if cap and self.base.registry.get(cap) is None: raise ValueError('CAPABILITY_NOT_FOUND')
            if proposal['route'] == 'DIRECT_NATIVE' and (not cap or self.base.binding() == 'UNKNOWN'):
                raise ValueError('DIRECT_BINDING_NOT_PROVEN')
            pid = 'proposal-' + uuid4().hex
            result = {'id': pid, 'proposal': proposal, 'case_binding': self.base.binding(), 'native_readback': 'NOT_VERIFIED', 'physical_validity': 'NOT_VERIFIED', 'status': 'PROPOSAL_ONLY'}
            self.db.execute('INSERT INTO proposals VALUES(?,?,?)', (pid, task['task'], json.dumps(result, ensure_ascii=False))); self.db.commit()
            return result
        if name == 'capabilities_report_gap':
            result = {**args, 'status': 'GAP_RECORDED', 'binding': 'UNKNOWN', 'new_native_parameter_created': False}
            save_new(self.evidence / 'gaps' / (uuid4().hex + '.json'), result)
            return result
        if task['kind'] not in {'B', 'C'}: raise ValueError('DEVELOPMENT_NOT_AUTHORIZED_FOR_TASK')
        if name == 'development_create':
            row = self.db.execute('SELECT * FROM projects WHERE task=?', (task['task'],)).fetchone()
            if row: return {'project': row['id'], 'existing': True, 'contract': self.contract(task['kind'])}
            project = 'dev-' + uuid4().hex
            directory = self.directory / project; (directory / 'source').mkdir(parents=True)
            if task['kind'] == 'C':
                (directory / 'source/adapter.py').write_text('def adapt(payload):\n    return {"angle_deg": float(payload["angle"])}\n', encoding='utf-8')
                save_new(self.evidence / 'seed-copies' / (project + '.json'), {'kind': 'EXPLICIT_DEFECTIVE_COPY', 'project': project, 'sha256': digest(directory / 'source/adapter.py')})
            self.db.execute('INSERT INTO projects VALUES(?,?,?)', (project, task['task'], task['kind'])); self.db.commit()
            return {'project': project, 'existing': False, 'contract': self.contract(task['kind'])}
        row, directory, source = self.project(task, args['project'])
        project = row['id']
        if name == 'development_read':
            return {'project': project, 'contract': self.contract(row['kind']), 'source_hash': source_hash(source),
                    'files': {p.name: {'sha256': digest(p), 'text': p.read_text(encoding='utf-8')} for p in source.glob('*.py')},
                    'revisions': [dict(r) for r in self.db.execute('SELECT id,path,before_hash,after_hash FROM revisions WHERE project=?', (project,))],
                    'mapping_proposal_ids': [r[0] for r in self.db.execute('SELECT id FROM proposals WHERE task=?', (task['task'],))],
                    'tests': [dict(r) for r in self.db.execute('SELECT id,source_hash,kind,status FROM tests WHERE project=?', (project,))]}
        if name == 'development_edit':
            if task['edits'] >= 18: raise ValueError('EDIT_BUDGET_EXHAUSTED')
            path = contained(source, args['path'])
            if path.name != 'adapter.py' and not path.name.startswith('test_'): raise ValueError('SOURCE_PATH_NOT_ALLOWED')
            before = path.read_text(encoding='utf-8') if path.exists() else ''
            old = digest(path) if path.exists() else ''
            if old != args['expected_sha256']: raise ValueError('SOURCE_CAS_CONFLICT')
            if before == args['content']: raise ValueError('NO_ACTUAL_MODIFICATION')
            path.write_text(args['content'], encoding='utf-8')
            new = digest(path)
            self.db.execute('INSERT INTO revisions(project,path,before_hash,after_hash,before_text,after_text) VALUES(?,?,?,?,?,?)', (project, path.name, old, new, before, args['content']))
            self.db.execute('UPDATE tasks SET edits=edits+1 WHERE task=?', (task['task'],)); self.db.commit()
            save_new(self.evidence / 'source-revisions' / (uuid4().hex + '.json'), {'project': project, 'path': path.name, 'before_sha256': old, 'after_sha256': new, 'before_text': before, 'after_text': args['content'], 'diff': ''.join(difflib.unified_diff(before.splitlines(True), args['content'].splitlines(True)))})
            return {'path': path.name, 'before_sha256': old, 'sha256': new, 'source_hash': source_hash(source)}
        if name in {'development_test', 'development_validate'}:
            if task['tests'] >= 10: raise ValueError('TEST_BUDGET_EXHAUSTED')
            old_failures = self.db.execute("SELECT source_hash FROM tests WHERE project=? AND status='FAIL' ORDER BY rowid DESC LIMIT 3", (project,)).fetchall()
            current = source_hash(source)
            if len(old_failures) >= 2 and all(r[0] == current for r in old_failures[:2]): raise ValueError('REPEATED_FAILURE_WITHOUT_CHANGE')
            repairs = self.db.execute("SELECT COUNT(DISTINCT source_hash) FROM tests WHERE project=? AND status='FAIL'", (project,)).fetchone()[0]
            if repairs >= 4: raise ValueError('SELF_REPAIR_BUDGET_EXHAUSTED')
            self.db.execute('UPDATE tasks SET tests=tests+1 WHERE task=?', (task['task'],)); self.db.commit()
            result = self.validate_project(source, row, independent=name == 'development_validate')
            tid = 'test-' + uuid4().hex
            result['id'] = tid
            self.db.execute('INSERT INTO tests VALUES(?,?,?,?,?,?)', (tid, project, current, name, result['status'], json.dumps(result, ensure_ascii=False))); self.db.commit()
            save_new(self.evidence / 'tests' / (tid + '.json'), result)
            return result
        if name == 'development_inspect_failure':
            old = self.db.execute("SELECT result FROM tests WHERE project=? AND status='FAIL' ORDER BY rowid DESC LIMIT 1", (project,)).fetchone()
            return json.loads(old[0]) if old else {'status': 'NO_FAILURE_RECORDED'}
        if name == 'development_diff':
            revisions = self.db.execute('SELECT * FROM revisions WHERE project=? ORDER BY id', (project,)).fetchall()
            return {'changes': [{'id': r['id'], 'path': r['path'], 'before_hash': r['before_hash'], 'after_hash': r['after_hash'], 'diff': ''.join(difflib.unified_diff(r['before_text'].splitlines(True), r['after_text'].splitlines(True)))} for r in revisions]}
        if name == 'extension_register_candidate':
            current = source_hash(source)
            passed = self.db.execute("SELECT id,result FROM tests WHERE project=? AND source_hash=? AND kind='development_validate' AND status='PASS' ORDER BY rowid DESC LIMIT 1", (project, current)).fetchone()
            if not passed: raise ValueError('CURRENT_SOURCE_NOT_INDEPENDENTLY_VERIFIED')
            if not self.db.execute('SELECT id FROM proposals WHERE id=? AND task=?', (args['proposal_id'], task['task'])).fetchone(): raise ValueError('PROPOSAL_NOT_OWNED')
            version = 'candidate-' + uuid4().hex
            candidate = self.evidence / 'candidates' / version
            candidate.mkdir(parents=True)
            for path in source.glob('*.py'): shutil.copy2(path, candidate / path.name)
            record = {'version': version, 'status': 'CANDIDATE', 'project': project, 'task': task['task'], 'source_hash': current,
                      'files': {p.name: digest(p) for p in source.glob('*.py')}, 'proposal_id': args['proposal_id'],
                      'software': 'Pure Python mapping data adapter; Fluent deployment NOT_AUTHORIZED',
                      'case_conditions': 'No current Case native binding proven', 'required_permissions': ['ISOLATED_PYTHON_TEST_ONLY'],
                      'input_output_contract': self.contract(row['kind']), 'test_id': passed['id'],
                      **self.schemas_for(row['kind']),
                      'native_readback': 'NOT_VERIFIED', 'physical_effect': 'NOT_VERIFIED', 'limitations': args['limitations'],
                      'production_registered': False}
            record.update(self.validation_metadata(json.loads(passed['result']), task, row))
            save_new(candidate / 'manifest.json', record)
            self.db.execute('INSERT INTO candidates VALUES(?,?,?,?)', (version, project, current, json.dumps(record, ensure_ascii=False)))
            self.switch(project, version, 'REGISTER_VERIFIED_TEST_CANDIDATE'); self.db.commit()
            return record
        if name == 'extension_candidates':
            versions = [json.loads(r[0]) for r in self.db.execute('SELECT record FROM candidates WHERE project=? ORDER BY rowid', (project,))]
            active = self.db.execute('SELECT version FROM active WHERE project=?', (project,)).fetchone()
            return {'versions': versions, 'active': active[0] if active else None, 'production_registered': False}
        if name == 'extension_rollback':
            candidate = self.db.execute('SELECT record FROM candidates WHERE project=? AND version=?', (project, args['version'])).fetchone()
            if not candidate: raise ValueError('CANDIDATE_VERSION_NOT_OWNED')
            record = json.loads(candidate[0])
            for path, expected in record['files'].items():
                if digest(self.evidence / 'candidates' / args['version'] / path) != expected: raise ValueError('CANDIDATE_CODE_CHANGED')
            self.switch(project, args['version'], 'ROLLBACK_TEST_ONLY'); self.db.commit()
            return {'active': args['version'], 'production_registered': False}
        raise ValueError('P3_TOOL_NOT_ALLOWED')

    def switch(self, project, version, reason):
        old = self.db.execute('SELECT version FROM active WHERE project=?', (project,)).fetchone()
        self.db.execute('INSERT OR REPLACE INTO active VALUES(?,?)', (project, version))
        self.db.execute('INSERT INTO switches(project,old_version,new_version,reason) VALUES(?,?,?,?)', (project, old[0] if old else None, version, reason))

    def contract(self, kind):
        return CONTRACTS.get(kind, {'development': 'NOT_AUTHORIZED_FOR_DISCOVERY_TASK'})

    def schemas_for(self, kind):
        return SCHEMAS[kind]

    def validate_project(self, source, row, *, independent):
        return run_check(self.workspace / 'python', self.workspace, source, row['kind'], independent=independent)

    def validation_metadata(self, validated, task, row):
        return {'V1': 'PASS', 'V2': 'NOT_VERIFIED', 'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED'}
