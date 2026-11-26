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
        for model in self.profiles.list():
            path=model.get('snapshot')
            if path and Path(path).is_file() and sha(path)==model.get('snapshot_sha256'):
                self.scans[model['model_id']]=Tools(path)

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
            CREATE TABLE IF NOT EXISTS ui_reviews(id TEXT PRIMARY KEY,task_id TEXT NOT NULL,
                stage TEXT NOT NULL,draft_sha TEXT NOT NULL,dependency_sha TEXT NOT NULL,
                decision TEXT NOT NULL,feedback TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ui_review_authorities(review_id TEXT PRIMARY KEY,payload TEXT NOT NULL);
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

    def set_goal(self, task_id, goal):
        """The model-load Task becomes the research Task, before analysis starts."""
        goal = goal.strip()
        if not goal or len(goal) > 6000: raise ValueError('GOAL_REQUIRED')
        with self.store.db() as db:
            if (db.execute('SELECT 1 FROM ui_drafts WHERE task_id=?', (task_id,)).fetchone()
                    or db.execute('SELECT 1 FROM messages WHERE task_id=?', (task_id,)).fetchone()):
                raise ValueError('RESEARCH_ALREADY_STARTED_NEW_TASK_REQUIRED')
            binding = self.binding(task_id)
            binding.update(goal=goal, binding_sha256=fingerprint([binding['model'], goal]))
            db.execute('UPDATE ui_bindings SET payload=? WHERE task_id=?', (json.dumps(binding, ensure_ascii=False), task_id))
        self.store.event(task_id, 'ui.goal_set', {'goal': goal})
        return binding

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
            for review in reviews:
                authority = db.execute('SELECT payload FROM ui_review_authorities WHERE review_id=?', (review['id'],)).fetchone()
                if authority: review['authority'] = json.loads(authority[0])
            messages = [dict(r) for r in db.execute('SELECT id,text,status,result FROM messages WHERE task_id=? ORDER BY rowid', (task_id,))]
        stages, dependency = {}, binding['binding_sha256']
        for stage in ('prior', 'mapping', 'execution'):
            candidates = [dict(r) for r in rows if r['stage'] == stage]
            draft = candidates[-1] if candidates else None
            if draft:
                draft['payload'] = json.loads(draft['payload'])
                valid = draft['payload']['dependency_sha'] == dependency and identity == 'HASH_VERIFIED'
                decisions = [r for r in reviews if r['stage']==stage and r['draft_sha']==draft['sha'] and r['dependency_sha']==dependency]
                review = decisions[-1] if decisions else None
                status = ('REVIEWED' if review and review['decision']=='accept' else
                          'CHANGES_REQUESTED' if review else 'AWAITING_REVIEW') if valid else 'STALE'
                stages[stage]={'draft':draft,'review':review,'status':status,'formal_frozen_prior':False}
                dependency=fingerprint([dependency,draft['sha'],review['id'] if status=='REVIEWED' else None])
            else:
                stages[stage] = {'draft': None, 'status': 'WAITING_FOR_ANALYSIS',
                                 'formal_frozen_prior': False}
                dependency = fingerprint([dependency, None])
        return {'binding': binding, 'identity_status': identity, 'stages': stages,
                'messages': messages, 'review_chain_sha256': dependency,
                'current_jobs': [], 'execution_enabled': all(s['status']=='REVIEWED' for s in stages.values()),
                'blockers': [name.upper()+'_REVIEW_REQUIRED' for name,s in stages.items() if s['status']!='REVIEWED'],
                'P26': 'NOT_RELEASED_EVIDENCE_EXCEPTION', 'P5': 'NOT_VERIFIED'}

    def dependency(self, state, stage):
        value = state['binding']['binding_sha256']
        for name in ('prior', 'mapping', 'execution'):
            if name == stage:
                return value
            item = state['stages'][name]
            if item['status']!='REVIEWED': raise ValueError(name.upper()+'_REVIEW_REQUIRED')
            value = fingerprint([value,item['draft']['sha'],item['review']['id']])
        raise ValueError('INVALID_STAGE')

    def require(self, task_id, stage):
        state = self.current(task_id)
        for name in ('prior','mapping','execution'):
            if state['stages'][name]['status']!='REVIEWED': raise ValueError(name.upper()+'_REVIEW_REQUIRED')
            if name==stage: return state['stages'][name]
        raise ValueError('INVALID_STAGE')

    def review(self, task_id, stage, draft_sha, decision, feedback, request_id, authority=None):
        if stage not in ('prior','mapping','execution') or decision not in ('accept','revise'):
            raise ValueError('INVALID_REVIEW')
        state=self.current(task_id); item=state['stages'][stage]
        dependency=self.dependency(state,stage)
        if not item['draft'] or item['draft']['sha']!=draft_sha or item['status']=='STALE':
            raise ValueError('REVIEW_DRAFT_CHANGED_REFRESH_REQUIRED')
        # Original review route, with explicit scoped authority when delegated.
        with self.store.db() as db:
            old=db.execute('SELECT * FROM ui_reviews WHERE id=?',(request_id,)).fetchone()
            if old:
                if (old['task_id'],old['stage'],old['draft_sha'],old['decision'],old['feedback'])!=(task_id,stage,draft_sha,decision,feedback):
                    raise ValueError('IDEMPOTENCY_CONFLICT')
                saved=db.execute('SELECT payload FROM ui_review_authorities WHERE review_id=?',(request_id,)).fetchone()
                if (json.loads(saved[0]) if saved else None)!=authority:raise ValueError('REVIEW_AUTHORITY_CONFLICT')
                return {**dict(old),**({'authority':authority} if authority else {})}
            if item.get('review') and item['review']['decision']==decision:
                if item['review'].get('authority') != authority: raise ValueError('REVIEW_AUTHORITY_CONFLICT')
                return item['review']
            row=dict(id=request_id,task_id=task_id,stage=stage,draft_sha=draft_sha,
                     dependency_sha=dependency,decision=decision,feedback=feedback,created_at=now())
            db.execute('INSERT INTO ui_reviews VALUES(?,?,?,?,?,?,?,?)',tuple(row.values()))
            if authority:
                db.execute('INSERT INTO ui_review_authorities VALUES(?,?)', (request_id, json.dumps(authority, ensure_ascii=False)))
                row['authority'] = authority
        self.store.event(task_id,'ui.scientific_review',row)
        return row

    def publish(self, task_id, stage, content, evidence_event_ids):
        state = self.current(task_id)
        self.catalog.get(state['binding']['model_id'])
        dependency = self.dependency(state, stage)
        if not evidence_event_ids:
            raise ValueError('TOOL_EVIDENCE_REQUIRED')
        from ..capability_unlock import material_study_review
        material_study = material_study_review.from_content(content)
        material_facts = (material_study_review.checks(self, task_id, content, evidence_event_ids)
                          if stage=='prior' and material_study is not None else None)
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
            # Fresh scan receipts do not change the scientific content version.
            if stage=='prior':
                material={k:content.get(k) for k in ('mode','physical_facts','mechanism','scope','constraints','uncertainties','blockers')}
                if material_facts is not None:
                    material.update(material_study=material_study, source_receipts=material_facts['sources'],
                                    native_baseline=material_facts['baseline'])
            elif stage=='mapping':
                from ..capability_unlock.model_execution import mapping_contract
                if material_study is not None:
                    material = {'material_study':material_study,'native_verification':content['native_verification']}
                else:
                    material=mapping_contract(content['plan_object']) if 'plan_object' in content else content
            else:
                material={k:content.get(k) for k in ('plan_object','compiled_contract')}
                if content.get('execution_version_id'):material['execution_version_id']=content['execution_version_id']

            material_sha = fingerprint([state['binding']['binding_sha256'],stage,dependency,material])
            payload['material_sha256'] = material_sha
            h = material_sha
            latest = db.execute('SELECT sha,payload FROM ui_drafts WHERE task_id=? AND stage=? ORDER BY version DESC LIMIT 1', (task_id, stage)).fetchone()
            same_material = latest and json.loads(latest['payload']).get('material_sha256',latest['sha']) == material_sha
            if (stage=='execution' and latest and not same_material and not content.get('execution_version_id')
                    and db.execute("SELECT 1 FROM events WHERE task_id=? AND kind='ui.execution.submitted'",(task_id,)).fetchone()):
                raise ValueError('EXECUTION_VERSION_REQUIRED')
            rejected = state['stages'][stage].get('status') == 'CHANGES_REQUESTED'
            if same_material and not rejected:
                # Refresh technical handles/evidence without invalidating human decisions.
                db.execute('UPDATE ui_drafts SET payload=? WHERE task_id=? AND stage=? AND sha=?',
                           (json.dumps(payload,ensure_ascii=False),task_id,stage,latest['sha']))
                return {'stage': stage, 'sha': latest['sha'], 'version': version - 1, 'duplicate': True}
            if rejected:
                # A requested revision must be reviewable again, even when the
                # author resubmits unchanged scientific content. Bind the new
                # submission to that rejection; never erase or reuse its decision.
                h = fingerprint([material_sha,state['stages'][stage]['review']['id']])
            db.execute('INSERT INTO ui_drafts VALUES(?,?,?,?,?,?)', (task_id, stage, version, h, json.dumps(payload, ensure_ascii=False), now()))
        result = {'stage': stage, 'version': version, 'sha': h, 'status': 'AWAITING_REVIEW'}
        self.store.event(task_id, 'ui.draft_published', result)
        return result



def historical_jobs(root):
    # Private research records are deliberately not part of a source preview.
    return {'jobs': [], 'source': 'NO_LOCAL_HISTORY', 'current_task_jobs': 0,
            'comparison': {'absolute_difference': None, 'unit': None, 'BEST_OBSERVED': None,
                           'BEST_VERIFIED': None, 'verification_receipt_applicable': False,
                           'V4': 'NOT_VERIFIED', 'improvement': 'NOT_ASSESSED'}}
