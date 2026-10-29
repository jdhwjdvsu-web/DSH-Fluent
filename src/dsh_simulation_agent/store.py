"""Small isolated SQLite ledger: engineering identity and replayable events."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from uuid import uuid4


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, workspace):
        self.root = Path(workspace).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "simulation_agent.sqlite3"
        with self.db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS tasks (
                    id TEXT PRIMARY KEY, session_id TEXT UNIQUE NOT NULL,
                    route TEXT NOT NULL, created_at TEXT NOT NULL, stopped INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, task_id TEXT NOT NULL,
                    event_key TEXT NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
                    created_at TEXT NOT NULL, UNIQUE(task_id,event_key));
                CREATE TABLE IF NOT EXISTS messages (
                    id TEXT PRIMARY KEY, task_id TEXT NOT NULL, text TEXT NOT NULL,
                    status TEXT NOT NULL, receipt TEXT, result TEXT);
                CREATE TABLE IF NOT EXISTS tool_receipts (
                    task_id TEXT NOT NULL, call_id TEXT NOT NULL, name TEXT NOT NULL,
                    request_sha TEXT NOT NULL, state TEXT NOT NULL, result TEXT,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                    PRIMARY KEY(task_id,call_id));
            ''')

    @contextmanager
    def db(self):
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def create(self, route):
        task_id = "p1-task-" + uuid4().hex
        with self.db() as db:
            db.execute("INSERT INTO tasks VALUES (?,?,?,?,0)",
                       (task_id, "simulation-" + uuid4().hex, json.dumps(route, sort_keys=True), now()))
        self.event(task_id, "task.created", {"mode": route.get("profile", "simulation-agent"),
                   "read_only": route.get("profile", "simulation-agent") == "simulation-agent"})
        return self.task(task_id)

    def task(self, task_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
        if row is None:
            raise KeyError("TASK_NOT_FOUND")
        result = dict(row)
        result["route"] = json.loads(result["route"])
        result["mode"] = "simulation-agent"
        return result

    def event(self, task_id, kind, payload, key=None):
        self.task(task_id)
        with self.db() as db:
            db.execute("INSERT OR IGNORE INTO events(task_id,event_key,kind,payload,created_at) VALUES (?,?,?,?,?)",
                       (task_id, key or uuid4().hex, kind, json.dumps(payload, ensure_ascii=False, allow_nan=False), now()))

    def events(self, task_id, after=0, limit=500):
        self.task(task_id)
        with self.db() as db:
            rows = db.execute("SELECT * FROM events WHERE task_id=? AND id>? ORDER BY id LIMIT ?",
                              (task_id, after, limit)).fetchall()
        return [{**dict(row), "payload": json.loads(row["payload"])} for row in rows]

    def stop(self, task_id):
        self.task(task_id)
        with self.db() as db:
            db.execute("UPDATE tasks SET stopped=1 WHERE id=?", (task_id,))
        self.event(task_id, "STOP_REQUESTED", {"future_tools_blocked": True,
                   "model_interrupted": False, "solver_stopped": False})

    def message(self, task_id, message_id, text, *, source='human'):
        self.task(task_id)
        with self.db() as db:
            existing = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
            if existing:
                if existing["task_id"] != task_id or existing["text"] != text:
                    raise ValueError("IDEMPOTENCY_CONFLICT")
                return dict(existing), False
            db.execute("INSERT INTO messages VALUES (?,?,?,'queued',NULL,NULL)", (message_id, task_id, text))
        self.event(task_id, "user.message" if source=='human' else 'ui.system_notification',
                   {"message_id": message_id, "text": text, "source": source})
        return self.get_message(message_id), True

    def get_message(self, message_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        if row is None:
            raise KeyError("MESSAGE_NOT_FOUND")
        return dict(row)

    def set_message(self, message_id, status, *, receipt=None, result=None):
        with self.db() as db:
            db.execute("UPDATE messages SET status=?,receipt=COALESCE(?,receipt),result=COALESCE(?,result) WHERE id=?",
                       (status, json.dumps(receipt) if receipt is not None else None,
                        json.dumps(result, ensure_ascii=False) if result is not None else None, message_id))

    def recover_interrupted(self):
        with self.db() as db:
            rows = db.execute("SELECT id,task_id FROM messages WHERE status IN ('queued','running','enqueued')").fetchall()
            db.execute("UPDATE tool_receipts SET state='UNKNOWN',updated_at=? WHERE state='RUNNING'",(now(),))
        for row in rows:
            outcome=self.native_outcome(row['task_id'],row['id'])
            if outcome:
                error=outcome.get('error')
                self.set_message(row['id'],'failed' if error else 'agent_idle',result=outcome)
                self.event(row['task_id'],'ui.message.reconciled',{'message_id':row['id'],**outcome})
            else:
                self.set_message(row['id'],'RUNTIME_LOST')
                self.event(row["task_id"], "RUNTIME_LOST", {"message_id": row["id"], "replayed": False})

    def native_outcome(self,task_id,message_id):
        # Native SessionController correlates durable user messages by rpcId.
        # Only a terminal event following that exact source can settle a receipt.
        with self.db() as db:
            rows=db.execute("SELECT payload FROM events WHERE task_id=? AND kind='session.event' ORDER BY id",(task_id,)).fetchall()
        admitted=False
        for row in rows:
            event=json.loads(row['payload'])
            if event.get('type')=='user/message':
                source=event.get('data',{}).get('source',{})
                if source.get('rpcId')==message_id:admitted=True
                elif admitted:return None
            if admitted and event.get('type')=='turn/end':
                reason=event.get('data',{}).get('reason',{})
                return {'source':'NATIVE_PERSISTED_TURN_END','native_seq':event['seq'],'replayed':False,
                        **({'error':reason.get('error',{}).get('code','AGENT_TURN_FAILED')} if reason.get('kind')=='error' else {})}
        return None

    def reserve_tool(self, task_id, call_id, name, arguments):
        import hashlib
        signature = hashlib.sha256(json.dumps([name,arguments],sort_keys=True,allow_nan=False).encode()).hexdigest()
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT * FROM tool_receipts WHERE task_id=? AND call_id=?',(task_id,call_id)).fetchone()
            if old:
                if old['request_sha']!=signature:raise ValueError('IDEMPOTENCY_CONFLICT')
                return self._tool_row(old),False
            timestamp=now()
            db.execute("INSERT INTO tool_receipts VALUES(?,?,?,?,'RUNNING',NULL,?,?)",
                       (task_id,call_id,name,signature,timestamp,timestamp))
        return self.tool_receipt(task_id,call_id),True

    @staticmethod
    def _tool_row(row):
        value=dict(row)
        value.pop('request_sha',None)
        value['result']=json.loads(value['result']) if value['result'] else None
        return value

    def tool_receipt(self,task_id,call_id):
        with self.db() as db:
            row=db.execute('SELECT * FROM tool_receipts WHERE task_id=? AND call_id=?',(task_id,call_id)).fetchone()
        if row is None:raise KeyError('OPERATION_NOT_FOUND')
        return self._tool_row(row)

    def tool_receipts(self,task_id):
        with self.db() as db:
            rows=db.execute('SELECT * FROM tool_receipts WHERE task_id=? ORDER BY rowid',(task_id,)).fetchall()
        return [self._tool_row(r) for r in rows]

    def complete_tool(self,task_id,call_id,result):
        with self.db() as db:
            db.execute("UPDATE tool_receipts SET state='COMPLETED',result=?,updated_at=? WHERE task_id=? AND call_id=?",
                       (json.dumps(result,ensure_ascii=False,allow_nan=False),now(),task_id,call_id))
