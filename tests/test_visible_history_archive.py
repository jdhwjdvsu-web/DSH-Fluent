"""Historical visible-text projection only; synthetic privacy boundary fixtures."""
import importlib.util
import json
import sqlite3
from pathlib import Path
import pytest


def test_archive_retains_visible_reply_without_provider_replay_or_reasoning(tmp_path):
    module_path=Path(__file__).parents[1]/'scripts/stage_visible_history.py'
    spec=importlib.util.spec_from_file_location('visible_history_stage',module_path);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    source=tmp_path/'source';(source/'agent').mkdir(parents=True);folder=tmp_path/'archive';folder.mkdir()
    value={'owner_id':'owner','records':[{'task_id':'task','messages':[{'text':'user-visible','result':'PRIVATE_REPLAY'}]}]}
    (folder/'index.json').write_text(json.dumps(value))
    with sqlite3.connect(source/'agent/simulation_agent.sqlite3') as db:
        db.execute('CREATE TABLE ui_task_owners(task_id TEXT,owner_id TEXT)');db.execute("INSERT INTO ui_task_owners VALUES('task','owner')")
        db.execute('CREATE TABLE events(id INTEGER,payload TEXT,created_at TEXT,task_id TEXT,kind TEXT)')
        payload={'type':'assistant/message','data':{'message':{'content':[{'type':'text','text':'actual visible reply'},{'type':'reasoning','text':'PRIVATE_REASONING'}]},'provider_replay':'PRIVATE_REPLAY'}}
        db.execute('INSERT INTO events VALUES(1,?,?,?,?)',(json.dumps(payload),'now','task','session.event'))
    module.stage(source,folder);result=json.loads((folder/'index.json').read_text())
    assert result['records'][0]['assistant_messages'][0]['text']=='actual visible reply'
    assert 'PRIVATE_' not in (folder/'index.json').read_text()
    before=(folder/'index.json').read_bytes();module.stage(source,folder);assert before==(folder/'index.json').read_bytes()
    assert (folder/'index-before-visible-messages.json').exists()
