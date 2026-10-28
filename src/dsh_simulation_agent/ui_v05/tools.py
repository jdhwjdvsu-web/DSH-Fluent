"""Task-scoped adapters to existing engineering tools and advisory UI projections."""
import json
from jsonschema import Draft202012Validator, ValidationError
from ..tools import obj, STRING, OPEN_OBJECT, Tools
from .domain import fingerprint, historical_jobs


CONTENT = obj({
    'summary': STRING, 'mode': {'enum': ['NONE', 'WARM_START', 'RESTRICTED_RANGE']},
    'physical_facts': {'type': 'array', 'items': STRING}, 'mechanism': STRING,
    'evidence': {'type': 'array', 'items': STRING},
    'scope': STRING, 'constraints': {'type': 'array', 'items': STRING},
    'uncertainties': {'type': 'array', 'items': STRING}, 'blockers': {'type': 'array', 'items': STRING},
    'variables': {'type': 'array', 'items': obj({
        'name': STRING, 'meaning': STRING, 'unit': STRING, 'range': STRING,
        'object': STRING, 'native_path': STRING, 'case_binding': STRING,
        'software_support': STRING, 'verification': STRING},
        ('name', 'meaning', 'unit', 'range', 'object', 'native_path', 'case_binding', 'software_support', 'verification'))},
    'objective': obj({'report': STRING, 'direction': STRING, 'unit': STRING, 'definition': STRING},
                     ('report', 'direction', 'unit', 'definition')),
    'budget': STRING, 'gate': STRING, 'verification_strategy': STRING,
    'execution_parameters': {'type': 'object', 'additionalProperties': {'type': 'number'}},
    'plan_object': OPEN_OBJECT, 'native_snapshot_id': STRING, 'plan_id': STRING,
    'native_verification': OPEN_OBJECT,
}, ('summary', 'evidence', 'uncertainties', 'blockers'))

EXTRA = [
    ('workbench_context', 'Read this Task model/goal, current reviews, permissions and recent real tool evidence IDs. No Fluent calls.', obj()),
    ('workbench_publish', 'Publish the current scientific stage and STOP for human UI review. Exactly three reviews: prior, mapping, execution. Prior requires mode, physical_facts, mechanism, scope, constraints. Mapping requires variables, objective, constraints plus native_snapshot_id and structured plan_object (see capability_operations schemas); server verifies the native mapping. After mapping approval call simulation_prepare; it publishes the canonical execution review automatically. Third human UI approval automatically submits the prepared plan. No decision tool exists. Evidence IDs must be successful tool.result IDs from workbench_context.',
     obj({'stage': {'enum': ['prior', 'mapping', 'execution']}, 'content': CONTENT,
          'evidence_event_ids': {'type': 'array', 'description': 'Task-scoped integer IDs of successful tool.result ledger events returned by workbench_context.data.tool_evidence[].event_id. These are NOT citation numbers, tool call IDs, timestamps or sequence numbers. Query current context when IDs are unknown; never guess.', 'items': {'type': 'integer', 'minimum': 1}, 'minItems': 1, 'maxItems': 30}},
         ('stage', 'content', 'evidence_event_ids'))),
    ('simulation_history', 'Read available local historical projections; the source preview ships no private Job data. Empty history is not a new computation or live Fluent.', obj()),
]


class WorkbenchTools:
    def __init__(self, catalog):
        self.catalog = catalog
        empty = catalog.workspace / 'empty-native-catalog.json'
        if not empty.exists():
            empty.write_text(json.dumps({'profile': {}, 'status': 'NO_NATIVE_SCAN'}), encoding='utf-8')
        self.base = next(iter(catalog.scans.values()), None) or Tools(empty)
        self.path = self.base.path
        self.digest = fingerprint({k: v.digest for k, v in sorted(catalog.scans.items())})
        self.reviews = None
        self.definitions = {n: s for n, _, s in EXTRA}

    def binding(self):
        return 'PER_TASK_MODEL_BINDING_RECORDED_SCAN_NOT_LIVE'

    def schemas(self):
        return self.base.schemas() + [{'name': n, 'canonical_name': n, 'description': d, 'parameters': s} for n, d, s in EXTRA]

    def call(self, name, arguments, *, task_id, session_id, call_id, stopped=False):
        result = {'ok': False, 'tool': name, 'task_id': task_id, 'session_id': session_id,
                  'call_id': call_id, 'read_only': name != 'workbench_publish',
                  'source': {'kind': 'UI_ADVISORY_PROJECTION', 'live_solver_contacted': False,
                             'physical_validity': 'NOT_VERIFIED'}}
        try:
            task = self.reviews.store.task(task_id)
            if task['session_id'] != session_id or stopped or task['stopped']:
                raise ValueError('TASK_SESSION_PERMISSION_REJECTED')
            state = self.reviews.current(task_id)
            model = self.catalog.get(state['binding']['model_id'])
            if name not in self.definitions:
                base = self.catalog.scans.get(model['model_id'])
                if not base:
                    raise ValueError('NO_NATIVE_SCAN_MODEL_NOT_LOADED')
                return base.call(name, arguments, task_id=task_id, session_id=session_id,
                                 call_id=call_id, stopped=stopped)
            Draft202012Validator(self.definitions[name]).validate(arguments)
            if len(json.dumps(arguments, ensure_ascii=False)) > 24000:
                raise ValueError('INPUT_TOO_LARGE')
            if name == 'workbench_context':
                with self.reviews.store.db() as db:
                    recent = db.execute("SELECT id,payload FROM events WHERE task_id=? AND kind='tool.result' ORDER BY id DESC LIMIT 24", (task_id,)).fetchall()
                result['data'] = {k: v for k, v in state.items() if k != 'messages'}
                result['data']['tool_evidence'] = [{'event_id': r[0], 'tool': json.loads(r[1]).get('tool'),
                    'ok': json.loads(r[1]).get('ok'), 'source': json.loads(r[1]).get('source')} for r in reversed(recent)]
                result['data']['execution_scope'] = 'The shared Runner supports current native scan parameters, registered XY inlet-angle mappings, fixed-point comparisons and bounded optimization with Gate and independent verification. Use simulation_scan, then a structured plan_object and simulation_prepare after mapping review. No historical optimum is a prior.'
                result['data']['runtime_budget_contract'] = 'Native connection resource_seconds is an inspection reservation, not the campaign maximum. fluent_connect accepts optional seconds (1..14400). plan_object.seconds and proposal.termination.max_wall_time_seconds specify the finite campaign budget, displayed at the existing execution review; the Runner reserves this budget on dispatch. Never silently increase an approved campaign.'
            elif name == 'simulation_history':
                result['data'] = historical_jobs(self.catalog.root)
            else:
                content, stage = arguments['content'], arguments['stage']
                required = {'prior': ['mode', 'physical_facts', 'mechanism', 'scope', 'constraints'],
                            'mapping': ['variables', 'objective', 'constraints'],
                            'execution': ['variables', 'objective', 'budget', 'gate', 'verification_strategy']}[stage]
                missing = [f for f in required if f not in content]
                if missing:
                    raise ValueError('MISSING_STAGE_FIELDS:' + ','.join(missing))
                result['data'] = self.reviews.publish(task_id, stage, content, arguments['evidence_event_ids'])
            result.update(ok=True, error=None)
        except Exception as exc:
            code = str(exc) if isinstance(exc, ValueError) and type(exc).__name__ != 'ValidationError' else 'INVALID_TOOL_INPUT'
            result['error'] = {'code': code[:180], 'recoverable': True}
            if isinstance(exc, ValidationError):
                result['error']['input_path'] = list(exc.absolute_path)
                result['error']['schema_rule'] = exc.validator
                if exc.validator == 'required':
                    result['error']['required_fields'] = exc.validator_value
            if code == 'INVALID_TOOL_EVIDENCE_REFERENCE':
                with self.reviews.store.db() as db:
                    rows = db.execute("SELECT id,payload FROM events WHERE task_id=? AND kind='tool.result' ORDER BY id DESC LIMIT 24", (task_id,)).fetchall()
                result['error']['recovery'] = {
                    'meaning': 'Evidence must reference successful tool.result ledger IDs from this Task, not citation or call numbers.',
                    'evidence_query_tool': 'workbench_context',
                    'eligible_recent_events': [{'event_id': row[0], 'tool': json.loads(row[1]).get('tool')}
                        for row in reversed(rows) if json.loads(row[1]).get('ok')],
                    'instruction': 'Inspect the evidence and choose only events that support your claims; no draft or scientific conclusion is supplied.'}
            elif code == 'REGISTERED_MODEL_ADAPTER_REQUIRED':
                result['error']['recovery'] = {'instruction':'Query capability_operations and correct plan_object.bindings. For each independent inlet-angle variable use kind=inlet_direction_angle_xy and the exact scanned object_name. Direct scalar variables require kind=direct and parameter_id. Preserve fixed physical conditions; do not invent a heat-source variable or a DSL mapping kind.'}
            elif code.startswith('MISSING_STAGE_FIELDS:'):
                result['error']['required_fields'] = code.split(':', 1)[1].split(',')
        return result
