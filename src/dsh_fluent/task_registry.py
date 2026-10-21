# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Persistent metadata and read-only artifact views; never restores solver authority."""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3

from .history import atomic_json, utc_now
from .verification import verification_is_trusted


def read(path):
    try:
        value = json.loads(Path(path).read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def error(code, message, action='查看审计记录并恢复缺失的原始产物。'):
    return dict(code=code, message=message, recoverable=True, suggested_action=action)


class PersistentTaskRegistry:
    def __init__(self, workspace):
        self.root = Path(workspace).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.database = self.root / 'task_registry.sqlite3'
        with self.connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS tasks (task_id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS selection (id INTEGER PRIMARY KEY CHECK(id=1), task_id TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS execution_lease (id INTEGER PRIMARY KEY CHECK(id=1), task_id TEXT, runtime_id TEXT)')

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.database, timeout=15)
        try:
            with db:
                yield db
        finally:
            db.close()

    def get(self, task_id):
        with self.connect() as db:
            row = db.execute('SELECT payload FROM tasks WHERE task_id=?', (task_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list(self, include_archived=True):
        with self.connect() as db:
            values = [json.loads(row[0]) for row in db.execute('SELECT payload FROM tasks')]
        return sorted([x for x in values if include_archived or not x.get('archived')],
                      key=lambda x: x.get('updated_at', ''), reverse=True)

    def put(self, record):
        old = self.get(record['task_id']) or {}
        record = {**old, **record}
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO tasks VALUES (?,?)',
                       (record['task_id'], json.dumps(record, ensure_ascii=False, allow_nan=False)))
        self.export()
        return record

    def export(self):
        atomic_json(self.root / 'task_registry.json', dict(schema_version=1, tasks=self.list()))

    def selected(self):
        with self.connect() as db:
            row = db.execute('SELECT task_id FROM selection WHERE id=1').fetchone()
        return row[0] if row else None

    def select(self, task_id):
        if not self.get(task_id):
            raise KeyError(task_id)
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO selection VALUES (1,?)', (task_id,))

    def archive(self, task_id):
        record = self.get(task_id)
        if not record:
            raise KeyError(task_id)
        return self.put({**record, 'archived': True, 'updated_at': utc_now()})

    def capture(self, state, directory):
        directory = Path(directory).resolve()
        path = directory / 'web_view_state.json'
        atomic_json(path, state)
        lifecycle = state['lifecycle']
        old = self.get(state['task']['id']) or {}
        return self.put(dict(task_id=state['task']['id'], display_name=state['task'].get('label', 'Fluent 任务'),
            created_at=state['task'].get('created_at'), updated_at=lifecycle.get('updated_at') or utc_now(),
            stage=lifecycle['stage'], case_name=(state.get('model', {}).get('profile') or {}).get('name'),
            case_ref=lifecycle.get('case_ref'), objective_summary=(state.get('plan') or {}).get('objective'),
            campaign_state=lifecycle.get('campaign_state'), result_state=lifecycle.get('result_state'),
            best_status=lifecycle.get('result_state'), last_error=lifecycle.get('last_error'),
            artifact_lineage_root=str(directory), snapshot_path=str(path),
            snapshot_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            artifact_hashes=self.artifact_hashes(directory, lifecycle), archived=old.get('archived', False)))

    @staticmethod
    def required_artifacts(directory, lifecycle):
        files = ['task_lifecycle.json']
        for field, name in [('model_profile_id','model_selection.json'), ('conditions_digest','conditions_confirmation.json'),
                            ('prior_version','web_prior.json'), ('approval_id','plan_approval.json'),
                            ('frozen_prior_id','frozen_prior.json'), ('execution_binding_id','execution_binding.json'),
                            ('optimization_task_id','optimization_task.json'), ('campaign_id','campaign.json')]:
            # Unconfirmed conditions have no confirmation receipt yet.
            if lifecycle.get(field) and (field != 'conditions_digest' or lifecycle.get('approval_id')):
                files.append(name)
        if lifecycle.get('best_trial'):
            files += ['demo_summary.json']
            files += [str(p.relative_to(directory)) for p in (directory / 'trial_results').glob('trial-*.json')]
            if not list((directory / 'trial_results').glob('trial-*.json')):
                files.append('trial_results/trial-0000.json')
            files.append('study.sqlite3')
        if lifecycle.get('real_workflow') and lifecycle.get('prior_id'):
            files.append('formal_workflow/planning_audit.json')
        if lifecycle.get('result_state') == 'BEST_VERIFIED':
            files += ['verification/result.json']
        return files

    @classmethod
    def artifact_hashes(cls, directory, lifecycle):
        return {name: hashlib.sha256((directory / name).read_bytes()).hexdigest()
                if (directory / name).is_file() else None
                for name in cls.required_artifacts(directory, lifecycle)}

    def import_workspace(self, source):
        source = Path(source).resolve()
        task_state = read(source / 'web_tasks/task_state.json') or {}
        for task in [task_state.get('current'), *task_state.get('archives', [])]:
            if not task or task.get('id') == 'legacy':
                continue
            directory = Path(task['output_dir']).resolve()
            if source not in directory.parents:
                raise ValueError('历史路径超出导入的 workspace')
            if self.get(task['id']):
                continue
            snapshot = directory / 'web_view_state.json'
            if not snapshot.is_file():
                # Accepted E2E audit is a persisted view, not a reconstructed run.
                snapshot = source / 'ui_completed_live_state.json'
            view = read(snapshot) or {}
            if (view.get('task') or {}).get('id') != task['id']:
                snapshot = directory / 'web_view_state.json'
                view = {}
            lifecycle = read(directory / 'task_lifecycle.json') or view.get('lifecycle') or {}
            self.put(dict(task_id=task['id'], display_name=task.get('label'), created_at=task.get('created_at'),
                updated_at=lifecycle.get('updated_at') or task.get('created_at'), stage=lifecycle.get('stage', 'INCOMPLETE_HISTORY'),
                case_ref=lifecycle.get('case_ref'), case_name=(view.get('model',{}).get('profile') or {}).get('name'),
                objective_summary=(view.get('plan') or {}).get('objective'), campaign_state=lifecycle.get('campaign_state'),
                result_state=lifecycle.get('result_state'), best_status=lifecycle.get('result_state'),
                artifact_lineage_root=str(directory), snapshot_path=str(snapshot),
                snapshot_sha256=hashlib.sha256(snapshot.read_bytes()).hexdigest() if snapshot.is_file() else None,
                artifact_hashes=self.artifact_hashes(directory, lifecycle), last_error=lifecycle.get('last_error'),
                archived=bool(task.get('archived_at'))))

    def recover(self, task_id):
        record = self.get(task_id)
        if not record:
            raise KeyError(task_id)
        directory = Path(record['artifact_lineage_root'])
        view = deepcopy(read(record['snapshot_path']) or {})
        lifecycle = read(directory / 'task_lifecycle.json') or view.get('lifecycle') or {}
        missing = []
        snapshot_path = Path(record['snapshot_path'])
        if (record.get('snapshot_sha256') and snapshot_path.is_file()
                and hashlib.sha256(snapshot_path.read_bytes()).hexdigest() != record['snapshot_sha256']):
            missing.append('task snapshot (changed)')
        if (view.get('task') or {}).get('id') != task_id or lifecycle.get('task_id') != task_id:
            missing.append('task snapshot / lifecycle')
        expected = record.get('artifact_hashes', {})
        for name in self.required_artifacts(directory, lifecycle):
            path = directory / name
            if not path.is_file() or (path.suffix == '.json' and not read(path)):
                missing.append(name)
            elif expected.get(name) and hashlib.sha256(path.read_bytes()).hexdigest() != expected[name]:
                missing.append(name + ' (changed)')
        if not view:
            view = dict(task=dict(id=task_id, label=record.get('display_name')), model=dict(profile=None),
                        agent={}, conditions={}, prior={}, approval={}, trials=[], defaults={}, summary=None)
        view['lifecycle'] = deepcopy(lifecycle)
        view['lifecycle'].update(task_id=task_id, lineage_scope='HISTORICAL_RESULT', execution_authority_available=False)
        actions = {key: False for key in lifecycle.get('available_actions', {})}
        actions.update(new_task=True, verification_automatic=True)
        view['lifecycle']['available_actions'] = actions
        view['server'] = dict(can_control=False, control_mode='历史任务 · 只读查看')
        view['history'] = dict(mode='VIEW', artifact_lineage_root=str(directory), missing_artifacts=missing)
        view['job'] = {**view.get('job', {}), 'status': lifecycle.get('campaign_state', 'idle')}
        view.setdefault('mcp', {}).update(status='not_required', fluent_connected=None, detail='浏览历史无需 Fluent')
        if missing:
            view['lifecycle'].update(stage='INCOMPLETE_HISTORY', result_state='NOT_AVAILABLE',
                                    last_error=error('TASK_ARTIFACT_MISSING', '历史产物缺失或已变化：' + ', '.join(missing)))
            view['summary'] = None
        elif lifecycle.get('result_state') == 'BEST_VERIFIED':
            summary = read(directory / 'demo_summary.json') or {}
            receipt = read(directory / 'verification/result.json') or {}
            if not verification_is_trusted(receipt, summary.get('best_params') or {}, summary.get('best_value')):
                view['lifecycle'].update(stage='INCOMPLETE_HISTORY', result_state='NOT_AVAILABLE',
                                        last_error=error('TASK_HISTORY_INCOMPLETE', '独立验证收据与历史结果不一致。'))
                view['summary'] = None
            else:
                view['summary'] = {**view.get('summary', {}), **summary, 'best_status':'BEST_VERIFIED', 'verification':receipt}
        elif lifecycle.get('stage') in {'CAMPAIGN_STARTING','CAMPAIGN_RUNNING','BEST_VERIFYING'}:
            view['job']['status'] = 'ORPHANED'
            view['lifecycle']['last_error'] = error('JOB_STATE_UNKNOWN', '运行上下文已中断；Job 状态尚未核对。',
                                                   '先执行现有 runtime diagnosis；禁止自动重新提交。')
        projected = dict(stage=view['lifecycle'].get('stage'), result_state=view['lifecycle'].get('result_state'),
                         best_status=view['lifecycle'].get('result_state'), last_error=view['lifecycle'].get('last_error'))
        if any(record.get(key) != value for key, value in projected.items()):
            self.put({**record, **projected})
        return view

    def acquire(self, task_id, runtime_id):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT task_id FROM execution_lease WHERE id=1').fetchone()
            if row:
                raise PermissionError('当前已有运行中的仿真任务。')
            # A process restart cannot turn a persisted running campaign into idle.
            for record in self.list():
                if record.get('stage') in {'CAMPAIGN_STARTING','CAMPAIGN_RUNNING','BEST_VERIFYING'}:
                    raise PermissionError('当前已有运行中的仿真任务。')
            db.execute('INSERT INTO execution_lease VALUES (1,?,?)', (task_id, runtime_id))

    def release(self, task_id, runtime_id):
        with self.connect() as db:
            db.execute('DELETE FROM execution_lease WHERE id=1 AND task_id=? AND runtime_id=?', (task_id, runtime_id))

    def active_campaign(self):
        with self.connect() as db:
            row = db.execute('SELECT task_id,runtime_id FROM execution_lease WHERE id=1').fetchone()
        return dict(task_id=row[0], runtime_id=row[1]) if row else next(
            (dict(task_id=x['task_id'], runtime_id=None) for x in self.list()
             if x.get('stage') in {'CAMPAIGN_STARTING','CAMPAIGN_RUNNING','BEST_VERIFYING'}), None)
