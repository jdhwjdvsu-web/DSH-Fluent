"""Model identity, immutable review projections and bounded historical evidence."""
import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4

from dsh_fluent.profile_store import ProfileStore
from dsh_fluent.spec import ExperimentSpec
from dsh_fluent.validity import evaluate_result_gate
from ..store import now
from ..tools import Tools


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


class Catalog:
    def __init__(self, root, workspace):
        self.root, self.workspace = Path(root), Path(workspace)
        self.profiles = ProfileStore(self.workspace / 'catalog')
        self.scans = {}

    def add(self, case, data=None, name=None, kind='imported', snapshot=None, scope='local', *, input_file=None, resource_names=None, combustion_table=None):
        identity = {'case_sha256': sha(case), 'data_sha256': sha(data) if data else None}
        if input_file:
            identity['input_sha256'] = sha(input_file)
        if combustion_table:
            from ..capability_unlock.combustion_resources import validate_bundle
            table_identity = validate_bundle(case, combustion_table)
            identity['combustion_table_sha256'] = table_identity['sha256']
        mid = 'model-' + fingerprint({**identity, 'scope': scope})[:24]
        existing = self.profiles.get(mid)
        model = {**identity, 'model_id': mid, 'name': name or Path(case).name, 'kind': kind,
                 'case_file': str(Path(case).resolve()), 'data_file': str(Path(data).resolve()) if data else None,
                 'input_file': str(Path(input_file).resolve()) if input_file else None,
                 'input_sha256': identity.get('input_sha256'),
                 'combustion_table_file': str(Path(combustion_table).resolve()) if combustion_table else None,
                 'combustion_table_sha256': identity.get('combustion_table_sha256'),
                 'resource_names': resource_names or {},
                 'snapshot': str(snapshot) if snapshot else None, 'updated_at': now(),
                 'connection': 'NOT_CONNECTED', 'loaded': False,
                 'native_evidence': 'RECORDED_NATIVE_SCAN' if snapshot else 'NO_NATIVE_SCAN',
                 'physical_validity': 'NOT_VERIFIED', 'execution_ready': False}
        if snapshot:
            profile = read(snapshot).get('profile', read(snapshot))
            if profile.get('case_sha256') != identity['case_sha256']:
                raise ValueError('SNAPSHOT_CASE_IDENTITY_MISMATCH')
            model['snapshot_sha256'] = sha(snapshot)
            model['parameter_count'] = len(profile.get('parameter_candidates', []))
        if not existing:
            self.profiles.save(model)
        elif snapshot and existing.get('snapshot_sha256') != model['snapshot_sha256']:
            raise ValueError('CATALOG_EVIDENCE_CHANGED')
        return existing or model

    def get(self, mid, verify=True):
        model = self.profiles.get(mid)
        if not model:
            raise ValueError('MODEL_NOT_FOUND')
        if verify and (sha(model['case_file']) != model['case_sha256'] or
                       (model.get('data_file') and sha(model['data_file']) != model['data_sha256'])):
            raise ValueError('MODEL_IDENTITY_CHANGED_NEW_TASK_REQUIRED')
        if verify and model.get('snapshot') and sha(model['snapshot']) != model['snapshot_sha256']:
            raise ValueError('MODEL_SNAPSHOT_CHANGED')
        if verify and model.get('input_file') and sha(model['input_file']) != model.get('input_sha256'):
            raise ValueError('MODEL_INPUT_IDENTITY_CHANGED_NEW_TASK_REQUIRED')
        if verify and model.get('combustion_table_file'):
            from ..capability_unlock.combustion_resources import validate_bundle
            if validate_bundle(model['case_file'], model['combustion_table_file'])['sha256'] != model.get('combustion_table_sha256'):
                raise ValueError('MODEL_TABLE_IDENTITY_CHANGED_NEW_TASK_REQUIRED')
        return model

    def public(self, model):
        result = {k: v for k, v in model.items() if k not in {'snapshot'}}
        result['resources'] = {}
        for kind in ('case', 'data', 'input', 'combustion_table'):
            path = model.get(kind+'_file')
            if path:
                result['resources'][kind] = {'path':path, 'sha256':model[kind+'_sha256'],
                    'name':model.get('resource_names',{}).get(kind) or (model['name'] if kind=='case' else Path(path).name),
                    'size_bytes':Path(path).stat().st_size if Path(path).is_file() else None,
                    'status':'COPIED_NOT_NATIVE_VERIFIED'}
        result['association_status'] = 'FILES_ASSOCIATED_COMPATIBILITY_NOT_VERIFIED'
        return result

    def list(self):
        result = []
        for model in self.profiles.list():
            try:
                self.get(model['model_id'])
                status = 'HASH_VERIFIED'
            except (ValueError, OSError):
                status = 'IDENTITY_UNVERIFIED'
            result.append({**self.public(model), 'identity_status': status})
        return result


class Reviews:
    """Extra projections in the original task database, never a second task ledger."""
    def __init__(self, store, catalog):
        self.store, self.catalog = store, catalog
        with store.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS ui_bindings(task_id TEXT PRIMARY KEY,request_id TEXT UNIQUE,
                request_sha TEXT NOT NULL,payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ui_drafts(task_id TEXT,stage TEXT,version INTEGER,sha TEXT,
                payload TEXT,created_at TEXT,PRIMARY KEY(task_id,stage,version));
            CREATE TABLE IF NOT EXISTS ui_reviews(id TEXT PRIMARY KEY,task_id TEXT,stage TEXT,draft_sha TEXT,
                dependency_sha TEXT,decision TEXT,feedback TEXT,created_at TEXT);
            ''')

    def create(self, route, request_id, model_id, goal):
        model = self.catalog.get(model_id)
        request_sha = fingerprint([model_id, goal])
        # Serialize idempotent creation; Store.create is still the sole task creator.
        with self.store.db() as db:
            row = db.execute('SELECT * FROM ui_bindings WHERE request_id=?', (request_id,)).fetchone()
        if row:
            if row['request_sha'] != request_sha:
                raise ValueError('IDEMPOTENCY_CONFLICT')
            return self.store.task(row['task_id']), False
        task = self.store.create(route)
        binding = {'task_id': task['id'], 'session_id': task['session_id'],
                   'model': self.catalog.public(model), 'model_id': model_id, 'goal': goal,
                   'binding_sha256': fingerprint([model, goal]), 'created_at': now()}
        with self.store.db() as db:
            db.execute('INSERT INTO ui_bindings VALUES(?,?,?,?)',
                       (task['id'], request_id, request_sha, json.dumps(binding, ensure_ascii=False)))
        self.store.event(task['id'], 'ui.model_bound', binding)
        return task, True

    def binding(self, task_id):
        self.store.task(task_id)
        with self.store.db() as db:
            row = db.execute('SELECT payload FROM ui_bindings WHERE task_id=?', (task_id,)).fetchone()
        if not row:
            raise ValueError('UI_MODEL_BINDING_REQUIRED')
        return json.loads(row[0])

    def current(self, task_id):
        binding = self.binding(task_id)
        try:
            self.catalog.get(binding['model_id'])
            identity = 'HASH_VERIFIED'
        except (ValueError, OSError):
            identity = 'IDENTITY_CHANGED'
        with self.store.db() as db:
            rows = db.execute('SELECT * FROM ui_drafts WHERE task_id=? ORDER BY version', (task_id,)).fetchall()
            reviews = [dict(r) for r in db.execute('SELECT * FROM ui_reviews WHERE task_id=? ORDER BY rowid', (task_id,))]
            messages = [dict(r) for r in db.execute('SELECT id,text,status,result FROM messages WHERE task_id=? ORDER BY rowid', (task_id,))]
        stages, dependency = {}, binding['binding_sha256']
        for stage in ('prior', 'mapping', 'execution'):
            candidates = [dict(r) for r in rows if r['stage'] == stage]
            draft = candidates[-1] if candidates else None
            if draft:
                draft['payload'] = json.loads(draft['payload'])
                valid = draft['payload']['dependency_sha'] == dependency and identity == 'HASH_VERIFIED'
                latest = next((r for r in reversed(reviews) if r['stage'] == stage and r['draft_sha'] == draft['sha'] and r['dependency_sha'] == dependency), None)
                reviewed = valid and latest is not None and latest['decision'] == 'accept'
                stages[stage] = {'draft': draft, 'review': latest, 'status':
                    'STALE' if not valid else 'REVIEWED' if reviewed else 'CHANGES_REQUESTED' if latest and latest['decision'] == 'revise' else 'AWAITING_REVIEW',
                    'formal_frozen_prior': False, 'execution_approved': False}
                dependency = fingerprint([dependency, draft['sha'], latest['id'] if reviewed else None])
            else:
                stages[stage] = {'draft': None, 'review': None, 'status': 'WAITING_FOR_ANALYSIS',
                                 'formal_frozen_prior': False, 'execution_approved': False}
                dependency = fingerprint([dependency, None])
        return {'binding': binding, 'identity_status': identity, 'stages': stages,
                'reviews': reviews, 'messages': messages, 'review_chain_sha256': dependency,
                'current_jobs': [], 'execution_enabled': False, 'approval': 'NOT_APPROVED',
                'blockers': ['本阶段未授权真实写入或求解', '执行前必须重新进行实时身份/Worker预检'],
                'P26': 'NOT_RELEASED_EVIDENCE_EXCEPTION', 'P5': 'NOT_VERIFIED'}

    def dependency(self, state, stage):
        value = state['binding']['binding_sha256']
        for name in ('prior', 'mapping', 'execution'):
            if name == stage:
                return value
            item = state['stages'][name]
            if item['status'] != 'REVIEWED':
                raise ValueError('PREVIOUS_STAGE_REVIEW_REQUIRED')
            value = fingerprint([value, item['draft']['sha'], item['review']['id']])
        raise ValueError('INVALID_STAGE')

    def publish(self, task_id, stage, content, evidence_event_ids):
        state = self.current(task_id)
        self.catalog.get(state['binding']['model_id'])
        dependency = self.dependency(state, stage)
        if not evidence_event_ids:
            raise ValueError('TOOL_EVIDENCE_REQUIRED')
        with self.store.db() as db:
            for eid in evidence_event_ids:
                row = db.execute('SELECT kind,payload FROM events WHERE id=? AND task_id=?', (eid, task_id)).fetchone()
                if not row or row['kind'] != 'tool.result' or not json.loads(row['payload']).get('ok'):
                    raise ValueError('INVALID_TOOL_EVIDENCE_REFERENCE')
            version = db.execute('SELECT COALESCE(MAX(version),0)+1 FROM ui_drafts WHERE task_id=? AND stage=?', (task_id, stage)).fetchone()[0]
            payload = {'content': content, 'evidence_event_ids': evidence_event_ids,
                       'dependency_sha': dependency, 'model_binding_sha': state['binding']['binding_sha256'],
                       'trust': 'DSH_PROPOSED_NOT_INDEPENDENTLY_VALIDATED', 'formal_frozen_prior': False,
                       'native_readback': 'NOT_VERIFIED', 'physical_validity': 'NOT_VERIFIED'}
            h = fingerprint(payload)
            latest = db.execute('SELECT sha FROM ui_drafts WHERE task_id=? AND stage=? ORDER BY version DESC LIMIT 1', (task_id, stage)).fetchone()
            if latest and latest[0] == h:
                return {'stage': stage, 'sha': h, 'version': version - 1, 'duplicate': True}
            db.execute('INSERT INTO ui_drafts VALUES(?,?,?,?,?,?)', (task_id, stage, version, h, json.dumps(payload, ensure_ascii=False), now()))
        result = {'stage': stage, 'version': version, 'sha': h, 'status': 'AWAITING_HUMAN_REVIEW'}
        self.store.event(task_id, 'ui.draft_published', result)
        return result

    def review(self, task_id, rid, stage, draft_sha, decision, feedback):
        state = self.current(task_id)
        self.catalog.get(state['binding']['model_id'])
        if stage not in ('prior', 'mapping'):
            raise ValueError('USE_PLAN_HUMAN_APPROVAL_API')
        item = state['stages'][stage]
        if not item['draft'] or item['draft']['sha'] != draft_sha or item['status'] == 'STALE':
            raise ValueError('DRAFT_CHANGED_REVIEW_AGAIN')
        dependency = self.dependency(state, stage)
        values = (rid, task_id, stage, draft_sha, dependency, decision, feedback)
        with self.store.db() as db:
            previous = db.execute('SELECT * FROM ui_reviews WHERE id=?', (rid,)).fetchone()
            if previous:
                if tuple(previous)[:7] != values:
                    raise ValueError('IDEMPOTENCY_CONFLICT')
                return dict(previous)
            if stage == 'prior' and item['draft']['payload']['content'].get('mode') != 'NONE' and not item['draft']['payload']['content'].get('evidence'):
                raise ValueError('PRIOR_EVIDENCE_REQUIRED')
            db.execute('INSERT INTO ui_reviews VALUES(?,?,?,?,?,?,?,?)', (*values, now()))
        result = {'id': rid, 'stage': stage, 'draft_sha': draft_sha, 'decision': decision, 'feedback': feedback,
                  'execution_approved': False, 'formal_frozen_prior': False}
        self.store.event(task_id, 'ui.human_review', result, 'ui-review:' + rid)
        return result


def historical_jobs(root):
    # Private research records are deliberately not part of a source preview.
    return {'jobs': [], 'source': 'NO_LOCAL_HISTORY', 'current_task_jobs': 0,
            'comparison': {'absolute_difference': None, 'unit': None, 'BEST_OBSERVED': None,
                           'BEST_VERIFIED': None, 'verification_receipt_applicable': False,
                           'V4': 'NOT_VERIFIED', 'improvement': 'NOT_ASSESSED'}}
