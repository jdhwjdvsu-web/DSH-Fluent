"""Durable operation reservations and compute accounting for experiment tasks."""
from contextlib import contextmanager
from pathlib import Path
import json
import sqlite3
import threading
from .resources import canonical, digest, BeforeMutationError

class Operations:
    def __init__(self, workspace):
        self.path=Path(workspace)/'operations.sqlite'
        self.lock=threading.RLock()
        self.task_locks={}
        with self.db() as db:
            db.execute('CREATE TABLE IF NOT EXISTS operations(task TEXT,key TEXT,request TEXT,operation TEXT,iterations INTEGER,state TEXT,result TEXT,PRIMARY KEY(task,key))')

    @contextmanager
    def db(self):
        with sqlite3.connect(self.path,timeout=30) as db:
            db.row_factory=sqlite3.Row
            yield db

    def reconcile_prestart_rejection(self, task, plan_id, plan_sha, iterations, evidence):
        """Retire an unresolved reservation after its durable Worker admission was verified."""
        operation='campaign:'+plan_id
        key='campaign-'+plan_id
        request=digest([{'plan':plan_sha},operation,iterations])
        with self.lock,self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT * FROM operations WHERE task=? AND key=?',(task,key)).fetchone()
            if (not old or old['operation']!=operation or old['request']!=request
                    or old['iterations']!=iterations or old['state'] not in {'UNCERTAIN','FAILED_CONFIRMED'}):
                raise ValueError('EXACT_PRESTART_OPERATION_RESERVATION_REQUIRED')
            if old['state']=='FAILED_CONFIRMED':
                return False
            db.execute("UPDATE operations SET state='FAILED_CONFIRMED',result=? WHERE task=? AND key=?",
                       (canonical(evidence),task,key))
            return True

    def execute(self,task,key,operation,request,action,*,iterations=0,iteration_limit=100000,parent_key=None,resume_campaign=False):
        if type(iterations) is not int or iterations<0 or iterations>iteration_limit:
            raise ValueError('EXECUTION_BUDGET_EXHAUSTED')
        request_sha=digest([request,operation,iterations])
        with self.lock:
            task_lock=self.task_locks.setdefault(task,threading.RLock())
        with task_lock:
            with self.db() as db:
                db.execute('BEGIN IMMEDIATE')
                old=db.execute('SELECT * FROM operations WHERE task=? AND key=?',(task,key)).fetchone()
                if old:
                    if old['request']!=request_sha:raise ValueError('IDEMPOTENCY_CONFLICT')
                    if not resume_campaign:
                        if old['state']!='COMPLETED':raise ValueError('OPERATION_UNCERTAIN_NO_REPLAY')
                        return json.loads(old['result'])
                if resume_campaign and (not old or old['state']!='UNCERTAIN' or not operation.startswith('campaign:')):
                    raise ValueError('EXISTING_UNCERTAIN_CAMPAIGN_RESERVATION_REQUIRED')
                active=db.execute("SELECT key,operation FROM operations WHERE task=? AND state IN ('RUNNING','UNCERTAIN')",(task,)).fetchall()
                if parent_key is not None and not any(r['key']==parent_key and r['operation']=='adapter_test' for r in active):
                    raise ValueError('ADAPTER_PARENT_RESERVATION_REQUIRED')
                if any((r['key']!=parent_key or r['operation']!='adapter_test')
                       and not (resume_campaign and r['key']==key) for r in active):
                    raise ValueError('PREVIOUS_OPERATION_UNCERTAIN_STOP')
                if operation.startswith('campaign:'):
                    used=db.execute('SELECT COALESCE(SUM(iterations),0) FROM operations WHERE task=? AND operation=?',(task,operation)).fetchone()[0]
                else:
                    used=db.execute('SELECT COALESCE(SUM(iterations),0) FROM operations WHERE task=?',(task,)).fetchone()[0]
                if used+(0 if resume_campaign else iterations)>iteration_limit:raise ValueError('EXECUTION_BUDGET_EXHAUSTED')
                if resume_campaign:
                    db.execute("UPDATE operations SET state='RUNNING' WHERE task=? AND key=?",(task,key))
                else:
                    db.execute("INSERT INTO operations VALUES(?,?,?,?,?,'RUNNING',NULL)",(task,key,request_sha,operation,iterations))
            try:
                result=action();encoded=canonical(result)
            except BaseException as exc:
                state='REJECTED_SAFE' if isinstance(exc,BeforeMutationError) else 'FAILED_READ' if operation in {'research','inspect','development'} else 'UNCERTAIN'
                if operation.startswith('campaign:') and getattr(exc,'termination_confirmed',False) is True:
                    state='FAILED_CONFIRMED'
                with self.db() as db:db.execute('UPDATE operations SET state=? WHERE task=? AND key=?',(state,task,key))
                raise
            with self.db() as db:db.execute("UPDATE operations SET state='COMPLETED',result=? WHERE task=? AND key=?",(encoded,task,key))
            return result
