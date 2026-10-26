"""Persistent, task-bound resource grants; never exposed as an Agent approval tool."""
from contextlib import contextmanager
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import threading
import time
import getpass
from uuid import uuid4


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def safe_path(root, path, *, exists=False):
    root = Path(root).absolute()
    path = Path(path).absolute()
    if '..' in path.parts:
        raise ValueError('PATH_OUTSIDE_GRANT')
    if path == root or not path.is_relative_to(root):
        raise ValueError('PATH_OUTSIDE_GRANT')
    cursor = path
    while True:
        if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('REPARSE_POINT_REJECTED')
        if cursor == root:
            break
        cursor = cursor.parent
    if exists and not path.is_file():
        raise ValueError('GRANT_FILE_MISSING')
    resolved = path.resolve(strict=exists)
    if not resolved.is_relative_to(root.resolve()) or resolved == root.resolve():
        raise ValueError('PATH_OUTSIDE_GRANT')
    return resolved


OPERATIONS = {
    'R': {'connect', 'research', 'inspect', 'disconnect'},
    'D': {'development', 'adapter_test', 'position_apply', 'hole_axis_apply', 'objective_create', 'save_reload', 'initialization_probe'},
    'E': {'trial', 'verification'},
}
OPERATIONS['RD'] = OPERATIONS['R'] | (OPERATIONS['D'] - {'position_apply','initialization_probe'})


def validate_initialization_contract(level, operations, budget, domain, contract):
    if 'initialization_probe' not in operations:return
    spec=(contract or {}).get('initialization_probe',{})
    keys={'method','max_internal_iterations','source_receipt_sha256','generation',
          'holes_sha256','protected_state_sha256','initialization_state_sha256'}
    hashes=('source_receipt_sha256','holes_sha256','protected_state_sha256','initialization_state_sha256')
    if (level!='D' or set(operations)!={'initialization_probe'} or domain
            or budget['operations']!=1 or budget['iterations']!=0 or budget['seconds']>600
            or set(contract or {})!={'initialization_probe','operation_limits'}
            or contract.get('operation_limits')!={'initialization_probe':1}
            or not isinstance(spec,dict) or set(spec)!=keys or spec.get('method') not in {'standard','hybrid'}
            or type(spec.get('max_internal_iterations')) is not int
            or not 0<=spec['max_internal_iterations']<=20
            or (spec['method']=='standard' and spec['max_internal_iterations']!=0)
            or any(not isinstance(spec.get(k),str) or len(spec[k])!=64
                   or any(c not in '0123456789abcdef' for c in spec[k]) for k in hashes)
            or not isinstance(spec.get('generation'),list) or len(spec['generation'])!=3
            or not isinstance(spec['generation'][0],str)
            or any(type(x) is not int or x<1 for x in spec['generation'][1:])):
        raise ValueError('INITIALIZATION_PROBE_EXPLICIT_SINGLE_D_CONTRACT_REQUIRED')


class BeforeMutationError(ValueError):
    """Trusted preflight rejected the candidate before any native write."""


class Grants:
    def __init__(self, workspace, current_code, resource_context=None):
        self.workspace = Path(workspace).resolve()
        self.current_code = current_code
        self.resource_context = resource_context
        self.lock = threading.RLock()
        self.path = self.workspace / 'grants.sqlite'
        with self.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS grants(id TEXT PRIMARY KEY, task TEXT, session TEXT,
              fingerprint TEXT, payload TEXT, approved REAL, actor TEXT, revoked INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS operations(grant_id TEXT, key TEXT, request TEXT,
              operation TEXT, cost INTEGER, state TEXT, result TEXT, PRIMARY KEY(grant_id,key));
            ''')
            if 'seconds' not in {r[1] for r in db.execute('PRAGMA table_info(operations)')}:
                db.execute('ALTER TABLE operations ADD COLUMN seconds INTEGER NOT NULL DEFAULT 0')

    def prepare_trusted(self, task, session, files, operations, budget, *, domain, contract, days=30):
        if self.resource_context is None or not 1 <= days <= 30:
            raise ValueError('TRUSTED_RESOURCE_CONTEXT_REQUIRED')
        context = self.resource_context(task, session)
        if context['files'] != files:
            raise ValueError('TRUSTED_RESOURCE_IDENTITY_MISMATCH')
        trust = {'version': 1, 'owner': context['owner'], 'expires_at': time.time() + days * 86400,
                 'local_user':getpass.getuser(), 'workspace': str(self.workspace), 'duration_policy': 'RESERVED_CONNECTION_SECONDS_NO_AUTO_RENEWAL'}
        return self.prepare(task, session, 'RD', files, operations, budget, domain=domain,
                            contract=contract, _trust=trust)

    @contextmanager
    def db(self):
        with sqlite3.connect(self.path, timeout=30) as db:
            db.row_factory = sqlite3.Row
            yield db

    def prepare(self, task, session, level, files, operations, budget, *, domain=None, contract=None, _trust=None):
        if level not in OPERATIONS or not set(operations) <= OPERATIONS[level] or not operations:
            raise ValueError('GRANT_OPERATION_SCOPE_INVALID')
        if set(budget) != {'operations', 'seconds', 'iterations'} or any(type(v) is not int for v in budget.values()):
            raise ValueError('EXPLICIT_INTEGER_BUDGET_REQUIRED')
        if not 1 <= budget['operations'] <= 1000 or not 1 <= budget['seconds'] <= 14400 or not 0 <= budget['iterations'] <= 100000:
            raise ValueError('GRANT_BUDGET_INVALID')
        if level != 'E' and budget['iterations']:
            raise ValueError('COPY_PERMISSION_IS_NOT_SOLVER_PERMISSION')
        domain = domain or {}
        validate_initialization_contract(level,operations,budget,domain,contract)
        for bounds in domain.values():
            if (not isinstance(bounds, list) or len(bounds) != 2 or
                any(type(v) not in (int, float) or not math.isfinite(v) for v in bounds) or bounds[0] > bounds[1]):
                raise ValueError('FINITE_PARAMETER_DOMAIN_REQUIRED')
        for path, expected in files.items():
            safe_path(self.workspace, path, exists=True)
            if sha(path) != expected:
                raise ValueError('GRANT_FILE_IDENTITY_CHANGED')
        if not files:
            raise ValueError('COPY_IDENTITIES_REQUIRED')
        if level == 'E' and not {'case', 'data', 'mapping', 'objective', 'gate', 'solver', 'reviews', 'verification'} <= set(contract or {}):
            raise ValueError('COMPLETE_EXECUTION_CONTRACT_REQUIRED')
        payload = dict(schema='CAPABILITY_UNLOCK_V2', task=task, session=session, level=level,
                       files=files, operations=sorted(operations), budget=budget, domain=domain,
                       contract=contract or {}, code=self.current_code(), workspace=str(self.workspace))
        if _trust is not None:
            payload['trust'] = _trust
        identifier = 'grant-' + uuid4().hex
        fingerprint = digest(payload)
        with self.db() as db:
            db.execute('INSERT INTO grants(id,task,session,fingerprint,payload) VALUES(?,?,?,?,?)',
                       (identifier, task, session, fingerprint, canonical(payload)))
        return self.get(identifier)

    def get(self, identifier):
        with self.db() as db:
            row = db.execute('SELECT * FROM grants WHERE id=?', (identifier,)).fetchone()
            if row is None:
                raise ValueError('GRANT_NOT_FOUND')
            operations = [dict(r) for r in db.execute('SELECT key,operation,cost,state,seconds FROM operations WHERE grant_id=?', (identifier,))]
        payload = json.loads(row['payload'])
        expires = payload.get('trust', {}).get('expires_at', (row['approved'] or 0) + payload['budget']['seconds'])
        status = ('REVOKED' if row['revoked'] else 'AWAITING_APPROVAL' if not row['approved'] else
                  'EXPIRED' if time.time() > expires else
                  'STOPPED_UNCERTAIN' if any(o['state']=='UNCERTAIN' for o in operations) else
                  'EXHAUSTED' if len(operations)>=payload['budget']['operations'] else 'APPROVED')
        return {**dict(row), 'payload': payload, 'operations_used': operations, 'status': status}

    def applicable(self, grant, task, session):
        trust = grant['payload'].get('trust')
        if not trust:
            return grant['task'] == task and grant['session'] == session
        if not self.resource_context:
            return False
        context = self.resource_context(task, session)
        return (context['owner'] == trust['owner'] and context['files'] == grant['payload']['files']
                and trust['workspace'] == str(self.workspace) and trust['local_user']==getpass.getuser())

    def approve(self, identifier, fingerprint, *, task, session, actor):
        with self.lock:
            grant = self.get(identifier)
            if not self.applicable(grant, task, session) or fingerprint != grant['fingerprint'] or not actor:
                raise ValueError('APPROVAL_IDENTITY_MISMATCH')
            if grant['payload'].get('trust', {}).get('owner', actor) != actor:
                raise ValueError('APPROVAL_OWNER_MISMATCH')
            if grant['revoked'] or grant['approved']:
                raise ValueError('OLD_APPROVAL_CANNOT_BE_REISSUED')
            self._identity(grant)
            with self.db() as db:
                db.execute('UPDATE grants SET approved=?,actor=? WHERE id=?', (time.time(), actor, identifier))
        return self.get(identifier)

    def revoke(self, identifier, task, session=None):
        g = self.get(identifier)
        if not self.applicable(g, task, session or g['session']):
            raise ValueError('GRANT_TASK_MISMATCH')
        with self.db() as db:
            db.execute('UPDATE grants SET revoked=1 WHERE id=?', (identifier,))

    def _identity(self, grant):
        p = grant['payload']
        if digest(p) != grant['fingerprint'] or p['code'] != self.current_code():
            raise ValueError('CODE_OR_PLAN_CHANGED_NEW_APPROVAL_REQUIRED')
        for path, expected in p['files'].items():
            safe_path(self.workspace, path, exists=True)
            if sha(path) != expected:
                raise ValueError('CASE_DATA_OR_INPUT_CHANGED_NEW_APPROVAL_REQUIRED')

    def check(self, identifier, task, session, operation, values=None):
        grant = self.get(identifier)
        if not self.applicable(grant, task, session):
            raise ValueError('GRANT_TASK_SESSION_MISMATCH')
        if grant['revoked'] or not grant['approved']:
            raise ValueError('CURRENT_APPROVAL_REQUIRED')
        self._identity(grant)
        p = grant['payload']
        if time.time() > p.get('trust', {}).get('expires_at', grant['approved'] + p['budget']['seconds']):
            raise ValueError('GRANT_TIME_BUDGET_EXHAUSTED')
        if operation not in p['operations']:
            raise ValueError('OPERATION_NOT_APPROVED')
        if values is not None:
            if set(values) != set(p['domain']):
                raise ValueError('PARAMETER_SET_CHANGED')
            for k, v in values.items():
                lo, hi = p['domain'][k]
                if type(v) not in (int, float) or not math.isfinite(v) or not lo <= v <= hi:
                    raise ValueError('PARAMETER_OUTSIDE_APPROVED_DOMAIN')
        return grant

    def execute(self, identifier, task, session, operation, key, request, action, *, values=None, iterations=0, parent_key=None, runtime_seconds=0):
        # Hold one broker lock through dispatch. Persist reservation BEFORE side effects.
        with self.lock:
            grant = self.check(identifier, task, session, operation, values)
            if type(iterations) is not int or iterations < 0:
                raise ValueError('INVALID_ITERATION_COST')
            if type(runtime_seconds) is not int or runtime_seconds < 0:
                raise ValueError('INVALID_RUNTIME_COST')
            if grant['payload'].get('trust') and operation == 'connect' and runtime_seconds < 1:
                raise ValueError('CONNECTION_TIME_RESERVATION_REQUIRED')
            request_sha = digest([request, values, iterations, operation, task, session, runtime_seconds])
            with self.db() as db:
                db.execute('BEGIN IMMEDIATE')
                old = db.execute('SELECT * FROM operations WHERE grant_id=? AND key=?', (identifier, key)).fetchone()
                if old:
                    if old['request'] != request_sha:
                        raise ValueError('IDEMPOTENCY_CONFLICT')
                    if old['state'] != 'COMPLETED':
                        raise ValueError('OPERATION_UNCERTAIN_NO_REPLAY')
                    return json.loads(old['result'])
                active = db.execute("SELECT key,operation,state FROM operations WHERE grant_id=? AND state IN ('RUNNING','UNCERTAIN')", (identifier,)).fetchall()
                # Only trusted P4 replay may nest a mediated native call under its own reservation.
                if parent_key is not None and not any(r['key']==parent_key and r['operation']=='adapter_test' and r['state']=='RUNNING' for r in active):
                    raise ValueError('ADAPTER_PARENT_RESERVATION_REQUIRED')
                if any(not (r['key']==parent_key and r['operation']=='adapter_test' and r['state']=='RUNNING') for r in active):
                    raise ValueError('PREVIOUS_OPERATION_UNCERTAIN_STOP')
                limit = grant['payload']['contract'].get('operation_limits', {}).get(operation)
                if limit is not None and db.execute("SELECT COUNT(*) FROM operations WHERE grant_id=? AND operation=? AND state NOT IN ('REJECTED_SAFE','FAILED_READ')", (identifier,operation)).fetchone()[0] >= limit:
                    raise ValueError('OPERATION_LIMIT_EXHAUSTED')
                used, cost = db.execute('SELECT COUNT(*),COALESCE(SUM(cost),0) FROM operations WHERE grant_id=?', (identifier,)).fetchone()
                if used >= grant['payload']['budget']['operations'] or cost + iterations > grant['payload']['budget']['iterations']:
                    raise ValueError('EXECUTION_BUDGET_EXHAUSTED')
                reserved = db.execute('SELECT COALESCE(SUM(seconds),0) FROM operations WHERE grant_id=?', (identifier,)).fetchone()[0]
                if reserved + runtime_seconds > grant['payload']['budget']['seconds']:
                    raise ValueError('CONNECTION_TIME_BUDGET_EXHAUSTED')
                db.execute('INSERT INTO operations(grant_id,key,request,operation,cost,state,result,seconds) VALUES(?,?,?,?,?,?,NULL,?)', (identifier,key,request_sha,operation,iterations,'RUNNING',runtime_seconds))
            try:
                result = action()
                encoded = canonical(result)
            except BaseException as exc:
                with self.db() as db:
                    state = ('REJECTED_SAFE' if isinstance(exc,BeforeMutationError) else
                             'FAILED_READ' if operation in {'research','inspect','development'} else 'UNCERTAIN')
                    db.execute('UPDATE operations SET state=? WHERE grant_id=? AND key=?', (state,identifier,key))
                raise
            with self.db() as db:
                db.execute("UPDATE operations SET state='COMPLETED',result=? WHERE grant_id=? AND key=?", (encoded,identifier,key))
            return result
