# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Identity and bounded lifecycle of the Web app, independent of Fluent/MCP."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import urllib.request
import uuid
from importlib.metadata import PackageNotFoundError, version

from .history import atomic_json, utc_now
from .task_registry import error, read

try:
    APPLICATION_VERSION = version('dsh-fluent')
except PackageNotFoundError:
    APPLICATION_VERSION = '0.1.0'
MANIFEST_VERSION = 1


def seal(value):
    value = {key: item for key, item in value.items() if key != 'manifest_digest'}
    return {**value, 'manifest_digest': hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()).hexdigest()}


def valid_manifest(value):
    return bool(value and value.get('manifest_version') == MANIFEST_VERSION and seal(value) == value)


def workspace_identity(path):
    return 'workspace-' + hashlib.sha256(os.path.normcase(str(Path(path).resolve())).encode()).hexdigest()[:24]


def get_json(url):
    with urllib.request.urlopen(url, timeout=2) as response:
        return json.load(response)


class RuntimeConflict(RuntimeError):
    def __init__(self, code, message):
        self.error = error(code, message, '检查 runtime manifest 与实例归属；使用正式 graceful stop，不结束任意进程。')
        super().__init__(message)


class RuntimeLock:
    """OS-owned nonblocking lock, released on process exit; no PID deletion."""
    def __init__(self, path):
        self.path = Path(path)
        self.stream = None

    def __enter__(self):
        self.stream = self.path.open('a+b')
        self.stream.seek(0, 2)
        if self.stream.tell() == 0:
            self.stream.write(b'\0'); self.stream.flush()
        self.stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(self.stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self.stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            self.stream.close()
            raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', '同 workspace 的 launcher 正在运行。') from exc
        return self

    def __exit__(self, *args):
        self.stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(self.stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(self.stream.fileno(), fcntl.LOCK_UN)
        self.stream.close()


def discover(manifest_path, workspace, probe=get_json):
    manifest = read(manifest_path)
    if not manifest:
        return None
    if not valid_manifest(manifest) or manifest.get('workspace_id') != workspace_identity(workspace):
        raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', 'Runtime manifest 身份或摘要不匹配。')
    if manifest.get('runtime_state') == 'STOPPED':
        return None
    try:
        state = probe(manifest['backend_url'] + '/api/runtime')
    except Exception as exc:
        raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', '同 workspace 的旧实例不可达；需诊断，禁止自动清理。') from exc
    if (state.get('runtime_instance_id') != manifest['runtime_instance_id']
            or state.get('workspace_id') != manifest['workspace_id'] or state.get('health') != 'HEALTHY'):
        raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', '现有 endpoint 的身份或健康状态与 manifest 不符。')
    return state


def reserve_socket(host, port):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if os.name == 'nt':
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        sock.bind((host, port))
        sock.listen(128)
    except OSError as exc:
        sock.close()
        raise RuntimeConflict('BACKEND_PORT_OCCUPIED', f'{host}:{port} 已占用；未结束任何进程。') from exc
    sock.setblocking(False)
    return sock


@dataclass
class ApplicationRuntime:
    workspace_path: Path
    listen_host: str = '127.0.0.1'
    listen_port: int = 0
    runtime_instance_id: str = field(default_factory=lambda: 'web-' + uuid.uuid4().hex)
    started_at: str = field(default_factory=utc_now)
    pid: int = field(default_factory=os.getpid)
    runtime_state: str = 'STARTING'
    git_commit: str | None = None
    working_tree_dirty: bool | None = None
    active_requests: int = 0
    active_mutations: int = 0

    def __post_init__(self):
        self.workspace_path = Path(self.workspace_path).resolve()
        # Installed distributions do not discover or refresh a source checkout.
        # Source provenance is recorded separately by the migration manifest.

    @property
    def manifest_path(self):
        return self.workspace_path / 'runtime_manifest.json'

    def document(self, *, task_count=0, mcp_summary=None):
        return seal(dict(manifest_version=MANIFEST_VERSION, runtime_instance_id=self.runtime_instance_id,
            workspace_id=workspace_identity(self.workspace_path), application_version=APPLICATION_VERSION,
            started_at=self.started_at, pid=self.pid, listen_host=self.listen_host, listen_port=self.listen_port,
            workspace_path=str(self.workspace_path), backend_url=f'http://{self.listen_host}:{self.listen_port}',
            git_commit=self.git_commit, working_tree_dirty=self.working_tree_dirty, runtime_state=self.runtime_state,
            health='HEALTHY' if self.runtime_state == 'RUNNING' else self.runtime_state,
            current_task_count=task_count, mcp_configuration_summary=mcp_summary or {}))

    def persist(self, **kwargs):
        value = self.document(**kwargs)
        atomic_json(self.manifest_path, value)
        return value

    def allow_stop(self, *, campaign, busy):
        # The shutdown HTTP request itself is the sole admitted request.
        if self.active_requests > 1 or self.active_mutations > 1 or campaign or busy:
            raise RuntimeConflict('ACTIVE_CAMPAIGN_EXISTS', '存在请求、任务修改或 Campaign ownership；拒绝停止。')


def request_stop(manifest, probe=get_json):
    current = probe(manifest['backend_url'] + '/api/runtime')
    if current.get('runtime_instance_id') != manifest['runtime_instance_id']:
        raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', '停止前 runtime identity 已变化。')
    data = json.dumps(dict(runtime_instance_id=manifest['runtime_instance_id'])).encode()
    request = urllib.request.Request(manifest['backend_url'] + '/api/runtime/stop', data=data,
        headers={'Content-Type':'application/json', 'Origin':manifest['backend_url']}, method='POST')
    with urllib.request.urlopen(request, timeout=3) as response:
        return json.load(response)


def process_exists(pid):
    """Read-only process existence; never os.kill on Windows."""
    if type(pid) is not int or pid <= 0:
        raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', 'Invalid runtime process identity')
    if os.name == 'nt':
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            if ctypes.get_last_error() == 87:  # Invalid PID, not access denied.
                return False
            raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', 'Runtime PID existence unknown')
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def recover_dead_runtime(workspace, expected_runtime_id, *, process_probe=process_exists):
    """Explicit bounded recovery of Web metadata only, never a solver recovery.

Unknown/live PIDs, occupied endpoints, active Campaigns and nonterminal Jobs
block recovery. Normal discover() remains fail-closed and never invokes this.
"""
    workspace = Path(workspace).resolve()
    with RuntimeLock(workspace / 'application_runtime.lock'):
        path = workspace / 'runtime_manifest.json'
        manifest = read(path)
        if (not valid_manifest(manifest) or manifest.get('workspace_id') != workspace_identity(workspace)
                or manifest.get('runtime_instance_id') != expected_runtime_id
                or manifest.get('listen_host') not in {'127.0.0.1', 'localhost'}):
            raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', 'Explicit recovery identity mismatch')
        if process_probe(manifest['pid']):
            raise RuntimeConflict('BACKEND_INSTANCE_CONFLICT', 'Runtime PID is live; use graceful stop')
        from .task_registry import PersistentTaskRegistry
        registry = PersistentTaskRegistry(workspace)
        if registry.active_campaign():
            raise RuntimeConflict('ACTIVE_CAMPAIGN_EXISTS', 'Campaign ownership prevents Web metadata recovery')
        for job_path in (workspace / 'jobs/jobs').glob('*/job.json'):
            job = read(job_path)
            if not job or job.get('state') not in {'SUCCEEDED', 'FAILED', 'CANCELLED'}:
                raise RuntimeConflict('ACTIVE_CAMPAIGN_EXISTS', 'Nonterminal/unknown Job prevents Web recovery')
        sock = reserve_socket(manifest['listen_host'], manifest['listen_port'])
        try:
            receipt = dict(previous_manifest=manifest, recovered_at=utc_now(),
                scope='dead_idle_web_metadata_only_no_solver_or_campaign_recovery',
                pid_dead=True, endpoint_unoccupied=True, campaign_owner_absent=True)
            atomic_json(workspace / 'runtime_recovery' / (uuid.uuid4().hex + '.json'), receipt)
            atomic_json(path, seal({**manifest, 'runtime_state': 'STOPPED', 'health': 'STOPPED'}))
            return receipt
        finally:
            sock.close()
