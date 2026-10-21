"""P5 research broker; reuses P3 ledger and P4 attested native read proxy.

No solver, write, approval, optimizer, Agent loop or context management here.
Sealing a proposal is deliberately distinct from PriorFreezeStore approval.
"""
import asyncio
import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4
from jsonschema import Draft202012Validator

from ..p3.tools import P3Tools, save_new
from ..p4.native import NativeGateway, READ_TOOLS, call, sha
from ..tools import obj

S = {'type': 'string', 'minLength': 1, 'maxLength': 6000}
O = {'type': 'object', 'additionalProperties': True}
PROPOSAL = obj({
    'case_id': {'enum': ['100w', 'mixing_elbow']},
    'question': S, 'candidate_comparison': {'type': 'array', 'minItems': 2, 'items': O},
    'variables': {'type': 'array', 'minItems': 1, 'items': O},
    'objective': O, 'constraints': O, 'qualification': O,
    'hypothesis': obj({'physical_assumptions': S, 'mechanism': S, 'sources': {'type': 'array', 'items': S, 'minItems': 1},
                       'expected_trend': S, 'applicability': S, 'evidence_quality': S, 'uncertainty': S, 'falsification': S},
                      ['physical_assumptions', 'mechanism', 'sources', 'expected_trend', 'applicability', 'evidence_quality', 'uncertainty', 'falsification']),
    'prior_mode': {'enum': ['NONE', 'WARM_START', 'RESTRICTED_RANGE']},
    'prior_rationale': S, 'comparison_design': O,
    'evidence_ids': {'type': 'array', 'items': S, 'minItems': 2,
                     'description': 'Exact evidence_id strings returned by research_read and fluent_research. Include at least one native receipt for the selected Case; mentioning it only in prose or nested constraints is insufficient.'},
    'missing_evidence': {'type': 'array', 'items': S},
}, ['case_id', 'question', 'candidate_comparison', 'variables', 'objective', 'constraints', 'qualification', 'hypothesis',
    'prior_mode', 'prior_rationale', 'comparison_design', 'evidence_ids', 'missing_evidence'])


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode('utf-8')


class ResearchGateway(NativeGateway):
    @staticmethod
    def check_path(path):
        if not isinstance(path, str) or len(path) > 360 or '__' in path or '..' in path or not re.fullmatch(r'[A-Za-z0-9_./\[\]"\-\' ]+', path):
            raise PermissionError('NATIVE_PATH_NOT_ALLOWED')
        if not path.startswith(('setup.boundary_conditions', 'setup.general', 'setup.models', 'setup.materials',
                                'setup.cell_zone_conditions', 'setup.operating_conditions',
                                'solution.report_definitions', 'solution.methods', 'solution.initialization', 'solution.monitor.residual',
                                'setup/boundary-conditions', 'setup/general', 'solution/report-definitions')):
            raise PermissionError('NATIVE_READ_SCOPE_NOT_ALLOWED')


class ResearchTools(P3Tools):
    def __init__(self, root, workspace, evidence, *, security_receipt, endpoint, ownership, documents, cases):
        super().__init__(root, workspace, evidence, security_receipt=security_receipt, namespace='p5')
        self.endpoint, self.ownership, self.documents, self.cases = endpoint, ownership, documents, cases
        self.gateway, self.active_case, self.loads, self.native_calls = None, None, 0, 0
        self.db.execute('CREATE TABLE IF NOT EXISTS research_sessions(task TEXT PRIMARY KEY, session TEXT)')
        self.db.commit()
        self.references = {}

    def call(self, name, arguments, *, task_id, session_id, call_id, stopped=False):
        with self.lock:
            row = self.db.execute('SELECT session FROM research_sessions WHERE task=?', (task_id,)).fetchone()
            if row is None or row[0] != session_id:
                return self.error(name, 'RESEARCH_TASK_SESSION_MISMATCH')
        result = super().call(name, arguments, task_id=task_id, session_id=session_id, call_id=call_id, stopped=stopped)
        if not result.get('ok'):
            result['proxy_policy'] = self.policy()
            if result.get('error', {}).get('code') == 'ValidationError':
                schema = next((s['parameters'] for s in self.schemas() if s['name'] == name), None)
                if schema is not None:
                    result['input_validation_errors'] = [
                        {'path': list(error.absolute_path), 'validator': error.validator, 'message': error.message[:1200]}
                        for error in list(Draft202012Validator(schema).iter_errors(arguments))[:5]]
            if result.get('error', {}).get('code') == 'SELECTED_CASE_LIVE_EVIDENCE_REQUIRED':
                result['available_owned_native_evidence_ids'] = [k for k, r in self.references.items()
                    if k.startswith('native-') and r['task'] == task_id]
                result['hint'] = 'Put the exact selected-Case fluent_research evidence_id in proposal.evidence_ids. Nested prose citations are not that array.'
        return result

    @staticmethod
    def policy():
        return {'max_case_loads': 8, 'max_native_queries': 120, 'get_state_max_paths': 2,
                'get_state_requires_nonempty_paths': True,
                'allowed_path_prefixes': ['setup.boundary_conditions', 'setup.general', 'setup.models', 'setup.materials',
                    'setup.cell_zone_conditions', 'setup.operating_conditions', 'solution.report_definitions',
                    'solution.methods', 'solution.initialization', 'solution.monitor.residual'],
                'read_only': True, 'writes_or_solves': 'DENIED', 'schema_and_path_rejections_do_not_consume_case_loads': True}

    def assign_research(self, task):
        self.assign(task['id'], 'A')
        self.db.execute('INSERT INTO research_sessions VALUES(?,?)', (task['id'], task['session_id'])); self.db.commit()

    def schemas(self):
        return [
            {'name': 'research_read', 'description': 'Read actual research evidence and contracts. document=index lists available documents. Returns evidence id, SHA and bounded text. No arbitrary file or network access.',
             'parameters': obj({'document': S, 'offset': {'type': 'integer', 'minimum': 0}}, ['document'])},
            {'name': 'fluent_tools', 'description': 'Inspect the installed official read-only MCP schemas. No Fluent launch required.', 'parameters': obj()},
            {'name': 'fluent_research', 'description': 'Read-only actual Fluent API research on an attested isolated candidate Case copy. Native errors are retained. No writes, report computation or solves. A bounded owned connection is opened as needed.',
             'parameters': obj({'case_id': {'enum': ['100w', 'mixing_elbow']}, 'operation': S, 'arguments': O}, ['case_id', 'operation', 'arguments'])},
            {'name': 'research_seal_proposal', 'description': 'Seal YOUR research question, qualification, falsifiable prior and fair comparison design. Immutable content hash, NOT execution approval. Existing PriorFusion policy still controls actionable priors. Cannot submit a Job.',
             'parameters': obj({'proposal': PROPOSAL}, ['proposal'])},
        ]

    def binding(self):
        return {**super().binding(), 'scope': 'P5_READ_ONLY_RESEARCH', 'live_case': self.active_case,
                'writes_authorized': False, 'solve_authorized': False, 'new_solver_trials': 0}

    def execute(self, name, args, task):
        session = self.db.execute('SELECT session FROM research_sessions WHERE task=?', (task['task'],)).fetchone()
        if session is None: raise ValueError('RESEARCH_TASK_NOT_OWNED')
        if name == 'research_read':
            document = args['document']
            if document == 'index':
                return {'documents': list(self.documents), 'cases': list(self.cases), 'execution_authority': 'NONE',
                        'native_limits': self.policy(), 'tool_order': 'AGENT_CHOICE'}
            if document not in self.documents: raise ValueError('DOCUMENT_NOT_AVAILABLE')
            path = Path(self.documents[document]); text = path.read_text(encoding='utf-8')
            offset = args.get('offset', 0)
            rid = 'document:' + document + ':' + sha(path)
            self.references[rid] = {'task': task['task'], 'path': str(path), 'sha256': sha(path)}
            return {'evidence_id': rid, 'path': str(path), 'sha256': sha(path), 'text': text[offset:offset+22000],
                    'offset': offset, 'next_offset': offset+22000 if len(text) > offset+22000 else None,
                    'scope': 'READ_ONLY_EVIDENCE_NOT_LIVE_UNLESS_LABELLED'}
        if name == 'fluent_tools':
            from fastmcp import Client
            async def discover():
                async with Client(self.endpoint) as client:
                    return {t.name: json.loads(t.model_dump_json()) for t in await client.list_tools() if t.name in READ_TOOLS}
            return {'installed_tools': asyncio.run(discover()), 'proxy_policy': self.policy(),
                    'not_exposed': ['set_state', 'run_code', 'solve', 'connect', 'approval']}
        if name == 'fluent_research':
            if self.native_calls >= 120: raise ValueError('NATIVE_REQUEST_BUDGET_EXHAUSTED')
            if args['operation'] not in READ_TOOLS: raise ValueError('READ_ONLY_NATIVE_OPERATION_REQUIRED')
            native_args = args['arguments']
            # Reject before connecting or switching Case. The first independent
            # run exposed wasted loads on rejected queries; retain its evidence.
            try:
                for path in native_args.get('paths') or []: ResearchGateway.check_path(path)
                if 'path' in native_args: ResearchGateway.check_path(native_args['path'])
                if args['operation'] == 'get_state' and (not native_args.get('paths') or len(native_args['paths']) > 2):
                    raise PermissionError('BOUNDED_PATHS_REQUIRED')
            except PermissionError as error:
                raise ValueError(str(error)) from error
            # Obtain installed schemas without starting Fluent, then validate.
            if self.gateway is None:
                discovered = self.execute('fluent_tools', {}, task)['installed_tools']
            else: discovered = self.gateway.schemas
            Draft202012Validator(discovered[args['operation']]['inputSchema']).validate(native_args)
            if args['case_id'] != self.active_case:
                if self.loads >= 8: raise ValueError('NATIVE_CASE_LOAD_BUDGET_EXHAUSTED')
                if self.gateway is not None:
                    result = asyncio.run(call(self.endpoint, 'disconnect', {}, timeout=60))
                    save_new(self.evidence / ('disconnect-' + uuid4().hex + '.json'), result)
                    if result.get('status') != 'ok': raise ValueError('OWNED_DISCONNECT_NOT_CONFIRMED')
                folder = self.evidence / ('live-' + args['case_id'] + '-' + uuid4().hex[:8]); folder.mkdir()
                gateway = ResearchGateway(self.endpoint, self.cases[args['case_id']], folder, self.ownership)
                asyncio.run(gateway.initialize())
                self.gateway, self.active_case = gateway, args['case_id']; self.loads += 1
            self.native_calls += 1
            result = self.gateway.research(args['operation'], args['arguments'], task=task['task'], session=session[0], code_sha256=sha(__file__))
            self.references[result['native_receipt']] = {'task': task['task'], 'case': self.active_case,
                                                        'path': result['raw_path'], 'sha256': result['raw_sha256']}
            result['evidence_id'] = result['native_receipt']
            return result
        if name == 'research_seal_proposal':
            proposal = args['proposal']
            canonical(proposal)  # reject NaN/infinity before persisting
            for rid in proposal['evidence_ids']:
                ref = self.references.get(rid)
                if ref is None or ref['task'] != task['task']: raise ValueError('RESEARCH_EVIDENCE_NOT_OWNED')
                if sha(ref['path']) != ref['sha256']: raise ValueError('RESEARCH_EVIDENCE_CHANGED')
            native = [self.references[r] for r in proposal['evidence_ids'] if r.startswith('native-')]
            if not any(r.get('case') == proposal['case_id'] for r in native): raise ValueError('SELECTED_CASE_LIVE_EVIDENCE_REQUIRED')
            record = {'version': 'p5-proposal-' + uuid4().hex, 'task': task['task'], 'session': session[0],
                      'proposal': proposal, 'case_sha256': sha(self.cases[proposal['case_id']]),
                      'references': {r: self.references[r] for r in proposal['evidence_ids']},
                      'state': 'CONTENT_SEALED_NOT_EXECUTION_APPROVED', 'new_trial_count': 0,
                      'prior_fusion_execution_authority': 'NONE_UNTIL_ORIGINAL_POLICY_AND_FREEZE_VALIDATION',
                      'V4': 'NOT_VERIFIED'}
            record['payload_sha256'] = hashlib.sha256(canonical(record)).hexdigest()
            path = self.evidence / 'proposals' / (record['version'] + '.json'); save_new(path, record)
            return {'version': record['version'], 'payload_sha256': record['payload_sha256'], 'file_sha256': sha(path),
                    'path': str(path), 'state': record['state'], 'execution_authorized': False,
                    'next_gate': 'Independent qualification, original PriorFusion/PriorFreezeStore, concrete human execution approval'}
        raise ValueError('P5_TOOL_NOT_ALLOWED')
