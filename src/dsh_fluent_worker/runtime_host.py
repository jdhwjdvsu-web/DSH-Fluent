# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Own the validation services independently of a transient terminal/controller.

The Windows launcher uses Win32_Process.Create (a local WMI process owner),
not a descendant of the interactive command's Windows Job. This host never
restarts a failed component or cleans up a shared Fluent session implicitly.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import time

from dsh_fluent.history import append_jsonl, atomic_json, utc_now


def in_windows_job():
    if os.name != 'nt':
        return False
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.IsProcessInJob.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_int)]
    inside = ctypes.c_int()
    if not kernel.IsProcessInJob(kernel.GetCurrentProcess(), None, ctypes.byref(inside)):
        raise ctypes.WinError(ctypes.get_last_error())
    return bool(inside.value)


class RuntimeHost:
    def __init__(self, root, *, popen=subprocess.Popen):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.popen = popen
        self.children = {}
        self.failed = False

    def event(self, event, **values):
        append_jsonl(self.root/'runtime_lifetime.jsonl', dict(time=utc_now(), event=event, **values))

    def start(self, name, command, cwd):
        if name not in {'mcp', 'job_service', 'controller'} or name in self.children or self.failed:
            raise RuntimeError('Unknown/duplicate component or failed runtime; no automatic restart')
        # No shell, no global cleanup, and no inherited console handles.
        with (self.root/(name+'.stdout.log')).open('ab', buffering=0) as stdout, \
             (self.root/(name+'.stderr.log')).open('ab', buffering=0) as stderr:
            child = self.popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL,
                stdout=stdout, stderr=stderr, close_fds=True,
                env={**os.environ, 'PYTHONPATH': str(cwd)},
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        self.children[name] = dict(process=child, command=list(command), exit_recorded=False)
        self.event('COMPONENT_STARTED', component=name, pid=child.pid, parent_pid=os.getpid(), command=command)

    def tick(self):
        states = {}
        for name, entry in self.children.items():
            code = entry['process'].poll()
            states[name] = dict(pid=entry['process'].pid, exit_code=code, alive=code is None)
            if code is not None and not entry['exit_recorded']:
                entry['exit_recorded'] = True
                self.event('COMPONENT_EXITED', component=name, pid=entry['process'].pid, exit_code=code)
                if name != 'controller' or code != 0:
                    self.failed = True
        atomic_json(self.root/'runtime_heartbeat.json', dict(time=utc_now(), host_pid=os.getpid(),
            healthy=not self.failed, components=states, automatic_restart=False))
        return states

    def stop_owned(self, name):
        # Only a process handle created by this host is eligible; arbitrary PIDs are not accepted.
        child = self.children[name]['process']
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=20)
            self.event('OWNED_COMPONENT_STOPPED', component=name, pid=child.pid)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--manifest', required=True)
    args = parser.parse_args(argv)
    manifest_path = Path(args.manifest).resolve()
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
    root = manifest_path.parent
    with (root/'runtime_host_started.json').open('x', encoding='utf-8') as stream:
        json.dump(dict(time=utc_now(), host_pid=os.getpid(), parent_pid=os.getppid(), in_windows_job=in_windows_job()), stream)
    if in_windows_job():
        raise RuntimeError('Runtime host is still bound to a Windows Job; refusing validation startup')
    host = RuntimeHost(root)
    try:
        for name in ('mcp', 'job_service'):
            if name in manifest['commands']:
                host.start(name, manifest['commands'][name], manifest['cwd'])
        while True:
            host.tick()
            request = root/'controller_request.json'
            if request.is_file() and 'controller' not in host.children:
                command = json.loads(request.read_text(encoding='utf-8'))['command']
                host.start('controller', command, manifest['cwd'])
            if (root/'stop_runtime_host.request').exists():
                # Stop the monitor only. Shared services/session are not controller cleanup targets.
                host.event('HOST_STOP_REQUESTED', services_left_alive=True)
                return
            time.sleep(2)
    finally:
        host.event('HOST_EXITING', services_left_alive=True, automatic_restart=False)


if __name__ == '__main__':
    main()
