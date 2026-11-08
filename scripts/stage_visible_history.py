"""Add only browser-visible assistant text to an owned read-only archive."""
import json
import shutil
import sqlite3
from pathlib import Path


def stage(source,folder):
    folder=Path(folder);index=folder/'index.json';value=json.loads(index.read_text(encoding='utf8'))
    if value.get('visible_messages_version')==1:return
    with sqlite3.connect((Path(source)/'agent/simulation_agent.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        db.execute('BEGIN')
        for record in value['records']:
            if not db.execute('SELECT 1 FROM ui_task_owners WHERE task_id=? AND owner_id=?',(record['task_id'],value['owner_id'])).fetchone():raise ValueError('ARCHIVE_OWNER_CHANGED')
            replies=[]
            for event_id,payload,created_at in db.execute("SELECT id,payload,created_at FROM events WHERE task_id=? AND kind='session.event' ORDER BY id",(record['task_id'],)):
                payload=json.loads(payload)
                if payload.get('type')!='assistant/message':continue
                blocks=payload.get('data',{}).get('message',{}).get('content',[])
                text='\n'.join(b.get('text','') for b in blocks if b.get('type')=='text')
                if text:replies.append({'event_id':event_id,'created_at':created_at,'text':text})
            record['assistant_messages']=replies
            # Raw model replay/result envelopes are not visible conversation.
            for message in record['messages']:message.pop('result',None)
    value['visible_messages_version']=1
    backup=folder/'index-before-visible-messages.json'
    if not backup.exists():shutil.copy2(index,backup)
    temporary=folder/'index.pending.json';temporary.write_text(json.dumps(value,ensure_ascii=False),encoding='utf8');temporary.replace(index)
