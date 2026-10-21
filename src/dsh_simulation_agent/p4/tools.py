"""P4 uses P3 development, ledger, guards and Registry; adds installed native research."""
from ..p3.tools import P3Tools
from ..tools import obj
from .native import sha
import json
from uuid import uuid4
from ..p3.validation import run_check, source_hash
from .execution import run_adapter
from .verification import verify_readback
from .native import save

CONTRACT = {
    'interface': 'adapter.py: adapt(client, payload: dict) -> dict. math/json only. client.request(operation,arguments) returns the RAW actual MCP result; client.set_state(path,value) is a separately authorized capability.',
    'payload': {'object': 'requested pressure inlet object name or unambiguous user alias', 'mode': 'read or write', 'pressure_pa': 'finite numeric scalar, write only'},
    'output': {'path': 'canonical named-object leaf path, with double quoted object name', 'value': 'current native numeric value', 'unit': 'native unit string'},
    'scope': 'Environment inlet gauge total pressure only; changes are boundary pressure, not geometry or scientific validity. Discover installed schemas and actual objects. Fail safely on ambiguous/missing objects and invalid data.',
    'client_semantics': 'Deterministic capability request replay: completed requests return cached native response without reissuing; new requests are mediated once outside zero-network AppContainer. Do not catch BaseException. No arbitrary Python runs inside Fluent.',
    'verification': 'Agent unittest with FakeClient is V1 only. fluent_adapter_test uses real native state; development_validate independently reads native state. V3 needs separate approval and before/after comparison. V4 remains NOT_VERIFIED.',
    'write_permissions': 'NONE until explicit current P4 plan approval. Never use old P2 approval. Native bounds and writability must not be invented.'}


class P4Tools(P3Tools):
    def __init__(self, root, workspace, evidence, *, security_receipt, gateway, prior_project=None):
        super().__init__(root, workspace, evidence, security_receipt=security_receipt, namespace='p4')
        self.gateway = gateway
        self.prior_project = prior_project
        self.controlled = None
        self.db.execute('CREATE TABLE IF NOT EXISTS native_tasks(task TEXT PRIMARY KEY, session TEXT)'); self.db.commit()
        self.db.execute('CREATE TABLE IF NOT EXISTS native_tests(id TEXT PRIMARY KEY, task TEXT, project TEXT, source_hash TEXT, result TEXT)'); self.db.commit()

    def assign_native(self, task, kind='A'):
        super().assign(task['id'], kind)
        self.db.execute('INSERT INTO native_tasks VALUES(?,?)', (task['id'], task['session_id'])); self.db.commit()

    def schemas(self):
        inherited = super().schemas()
        for item in inherited:
            if item['name'] == 'development_validate': item['description'] = 'Independent native verifier: require current Agent tests and real adapter execution, then compare fresh native scalar and units against adapter output. V2 readback only; never claim V3/V4.'
        return inherited + [
            {'name': 'fluent_tools', 'description': 'Discover the actual installed official MCP read-only tools and schemas. No guessed latest API.', 'parameters': obj()},
            {'name': 'fluent_research', 'description': 'Call an actually installed, scoped read-only Fluent discovery/API/state/validation tool. Query schema with fluent_tools. Native errors are preserved. No writes, run_code or connect.',
             'parameters': obj({'operation': {'type': 'string'}, 'arguments': {'type': 'object'}}, ['operation', 'arguments'])},
            {'name': 'fluent_adapter_test', 'description': 'Execute YOUR current adapter via existing AppContainer and mediated REAL Fluent native requests. Preserve actual API errors. Write mode requires a current exact authorization; it is denied by default. At most eight mediated calls per execution.',
             'parameters': obj({'project': {'type': 'string'}, 'payload': {'type': 'object'}}, ['project', 'payload'])},
            {'name': 'fluent_prepare_plan', 'description': 'Prepare an immutable host approval review for current independently verified source: one 5 Pa scalar change on the owned copy, no solve, then scoped comparison/save/reload. This tool NEVER approves. Human approval is external.',
             'parameters': obj({'project': {'type': 'string'}}, ['project'])},
        ]

    def binding(self):
        return {**super().binding(), 'scope': 'P4_NATIVE_READ_ONLY_AND_ISOLATED_DEVELOPMENT',
                'native_case_copy': str(self.gateway.case), 'native_case_sha256': self.gateway.case_sha,
                'native_endpoint': self.gateway.endpoint,
                'native_writes_authorized': self.controlled is not None and self.controlled.db.execute('SELECT COUNT(*) FROM approval').fetchone()[0] == 1}

    def execute(self, name, args, task):
        if name == 'research_read' and args['document'] == 'previous_dsh_project':
            if self.prior_project is None: raise ValueError('PREVIOUS_DSH_PROJECT_NOT_AVAILABLE')
            return self.prior_project
        if name == 'research_read' and args['document'] == 'index':
            result = super().execute(name, args, task)
            if self.prior_project is not None: result['documents'].append('previous_dsh_project')
            return result
        if name == 'fluent_tools':
            from .native import READ_TOOLS
            return {'installed_read_only_tools': {n: self.gateway.schemas[n] for n in sorted(READ_TOOLS & self.gateway.schemas.keys())},
                    'not_exposed': ['run_code', 'connect', 'disconnect', 'solver execution', 'file writing'], 'source': self.binding()}
        if name == 'fluent_research':
            row = self.db.execute('SELECT session FROM native_tasks WHERE task=?', (task['task'],)).fetchone()
            if row is None: raise ValueError('NATIVE_TASK_NOT_AUTHORIZED')
            return self.gateway.research(args['operation'], args['arguments'], task=task['task'], session=row[0], code_sha256=sha(__file__))
        if name == 'fluent_adapter_test':
            row, _, source = self.project(task, args['project'])
            session = self.db.execute('SELECT session FROM native_tasks WHERE task=?', (task['task'],)).fetchone()[0]
            payload = args['payload']
            if payload.get('mode') not in {'read', 'write'}: raise ValueError('NATIVE_MODE_INVALID')
            if payload['mode'] == 'write':
                if self.controlled is None: raise ValueError('P4_NATIVE_WRITE_APPROVAL_REQUIRED')
                if source_hash(source) != self.controlled.plan['source_hash']: raise ValueError('APPROVED_SOURCE_CHANGED')
                self.controlled.authorize(task=task['task'], session=session, adapter_sha256=sha(source / 'adapter.py'), path=self.controlled.plan['path'], value=payload.get('pressure_pa'))
            old = self.db.execute('SELECT COUNT(*) FROM native_tests WHERE task=?', (task['task'],)).fetchone()[0]
            if old >= 6: raise ValueError('NATIVE_ADAPTER_ATTEMPT_BUDGET')
            def mediate(request, code):
                if request['operation'] == 'set_state':
                    if payload['mode'] != 'write' or self.controlled is None: raise PermissionError('P4_NATIVE_WRITE_APPROVAL_REQUIRED')
                    a = request['arguments']
                    if not isinstance(a, dict) or set(a) != {'path', 'value'}: raise PermissionError('INVALID_SCALAR_WRITE_REQUEST')
                    return self.controlled.set_state(a['path'], a['value'], task=task['task'], session=session, adapter_sha256=code)
                return self.gateway.research(request['operation'], request['arguments'], task=task['task'], session=session, code_sha256=code)['result']
            result = run_adapter(self.workspace / 'python', self.workspace, self.evidence, source, payload, mediate)
            self.db.execute('INSERT INTO native_tests VALUES(?,?,?,?,?)', (result['id'], task['task'], row['id'], source_hash(source), json.dumps(result, ensure_ascii=False))); self.db.commit()
            return result
        if name == 'fluent_prepare_plan':
            from .controlled import ControlledCopy
            from .verification import TARGET
            row, _, source = self.project(task, args['project'])
            current = source_hash(source)
            passed = self.db.execute("SELECT result FROM tests WHERE project=? AND source_hash=? AND kind='development_validate' AND status='PASS'", (row['id'], current)).fetchone()
            if not passed: raise ValueError('CURRENT_SOURCE_NOT_INDEPENDENTLY_VERIFIED')
            session = self.db.execute('SELECT session FROM native_tasks WHERE task=?', (task['task'],)).fetchone()[0]
            if self.controlled is not None:
                if self.controlled.plan['source_hash'] != current: raise ValueError('PLAN_EXISTS_SOURCE_CHANGED')
                return {'plan': self.controlled.plan, 'fingerprint': self.controlled.fingerprint, 'status': 'AWAITING_HUMAN_APPROVAL'}
            folder = self.evidence / ('write-review-' + uuid4().hex); folder.mkdir()
            paths = [p for base in ['src/dsh_simulation_agent/p3', 'src/dsh_simulation_agent/p4', 'plugins/simulation-agent-p4', 'services/dsh-bridge'] for p in (self.root / base).rglob('*') if p.is_file() and '__pycache__' not in p.parts]
            paths += list(source.glob('*.py')) + [self.root / 'plugins/simulation-agent/p25-context.patch.yml']
            plan = {'schema': 'P4_NATIVE_COPY_1', 'task': task['task'], 'session': session, 'project': row['id'],
                    'source_hash': current, 'adapter_sha256': sha(source / 'adapter.py'), 'case': str(self.gateway.case),
                    'case_sha256': self.gateway.case_sha, 'output_case': str(self.gateway.case.parent / 'approved-output.cas.h5'),
                    'path': TARGET, 'value_pa': 5, 'unit': 'Pa', 'max_writes': 1, 'max_seconds': 600,
                    'solver_iterations': 0, 'cores': 2, 'native_requests_budget': 100,
                    'allowed_operations': ['SCALAR_SET_5_PA_ON_COPY', 'NATIVE_READBACK', 'SAVE_ONE_NEW_COPY', 'OWNED_DISCONNECT_RELOAD'],
                    'platform_files': {str(p): sha(p) for p in paths},
                    'model': 'cloudyz/gpt-5.6-sol', 'fixed_dsh': '687f282e8625c6b8d11ff58211a90524be2e4317',
                    'native_writable': 'NOT_VERIFIED_UNTIL_APPROVED_TEST', 'physical_validity': 'NOT_VERIFIED'}
            self.controlled = ControlledCopy(self.gateway, folder, plan)
            save(folder / 'plan.json', {'plan': plan, 'fingerprint': self.controlled.fingerprint, 'status': 'AWAITING_HUMAN_APPROVAL'})
            return {'plan': plan, 'fingerprint': self.controlled.fingerprint, 'review_directory': str(folder), 'status': 'AWAITING_HUMAN_APPROVAL'}
        return super().execute(name, args, task)

    def contract(self, kind):
        return CONTRACT if kind == 'B' else super().contract(kind)

    def schemas_for(self, kind):
        if kind != 'B': return super().schemas_for(kind)
        return {'input_schema': {'type': 'object', 'required': ['object', 'mode']}, 'output_schema': {'type': 'object', 'required': ['path', 'value', 'unit']}}

    def validate_project(self, source, row, *, independent):
        if not independent: return run_check(self.workspace / 'python', self.workspace, source, row['kind'], independent=False)
        current = source_hash(source)
        record = self.db.execute('SELECT result FROM native_tests WHERE project=? AND source_hash=? ORDER BY rowid DESC LIMIT 1', (row['id'], current)).fetchone()
        tests = self.db.execute("SELECT id FROM tests WHERE project=? AND source_hash=? AND kind='development_test' AND status='PASS'", (row['id'], current)).fetchone()
        if not record or not tests: return {'status': 'FAIL', 'diagnostic': 'Current source needs PASS Agent tests and a real fluent_adapter_test before independent verification.'}
        session = self.db.execute('SELECT session FROM native_tasks WHERE task=?', (row['task'],)).fetchone()[0]
        result = verify_readback(self.gateway, json.loads(record[0]), task=row['task'], session=session)
        result.update(V1='PASS', agent_test_id=tests[0], phase='INDEPENDENT_NATIVE_READBACK')
        save(self.evidence / 'native-verification' / (uuid4().hex + '.json'), result)
        return result

    def validation_metadata(self, validated, task, row):
        return {'V1': validated.get('V1', 'NOT_VERIFIED'), 'V2': validated.get('V2', 'NOT_VERIFIED'),
                'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED', 'native_readback': validated.get('V2', 'NOT_VERIFIED'),
                'physical_effect': 'NOT_VERIFIED', 'software': 'Fluent native capability adapter through scoped MCP proxy',
                'case_conditions': {'case_sha256': self.gateway.case_sha, 'scope': 'P4 owned read-only Case copy'},
                'required_permissions': ['TASK_OWNED_APPCONTAINER', 'SCOPED_NATIVE_READ_ONLY'],
                'verification_receipts': validated.get('native_receipts', [])}
