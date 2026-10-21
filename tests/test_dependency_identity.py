"""Offline sacrificial checkout tests; no model, network fetch or Fluent."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
SHA = '687f282e8625c6b8d11ff58211a90524be2e4317'


@pytest.fixture(scope='module')
def checkout(tmp_path_factory):
    upstream = ROOT / 'vendor/deepseek-harness'
    root = tmp_path_factory.mktemp('sacrificial-checkout')
    target = root / 'vendor/deepseek-harness'
    source = json.loads((ROOT/'config/dsh/runtime-source.json').read_text(encoding='utf-8'))
    for name in source['files']:
        out=target/name
        out.parent.mkdir(parents=True,exist_ok=True)
        out.write_bytes((upstream/name).read_bytes())
    (root/'config/dsh').mkdir(parents=True)
    shutil.copy2(ROOT/'config/dsh/runtime-source.json',root/'config/dsh/runtime-source.json')
    shutil.copytree(ROOT / 'config/dsh/security', root / 'config/dsh/security')
    (root / 'scripts').mkdir()
    shutil.copy2(ROOT / 'scripts/bootstrap_dsh.py', root / 'scripts/bootstrap_dsh.py')
    shutil.copytree(ROOT / 'services/dsh-bridge', root / 'services/dsh-bridge')
    return root


def node(root, method='verifyCheckout'):
    return subprocess.run(['node', '--input-type=module', '-e',
        f"const m=await import('./services/dsh-bridge/runtime.mjs');m.{method}();"],
        cwd=root, capture_output=True, text=True)


def test_clean_fixed_checkout_accepts_exact_overlay(checkout):
    import sys
    result = subprocess.run([sys.executable, str(checkout / 'scripts/bootstrap_dsh.py')], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert node(checkout).returncode == 0


def test_bundled_manifest_tamper_is_rejected(checkout):
    path = checkout / 'config/dsh/runtime-source.json'
    before = path.read_bytes()
    try:
        path.write_bytes(before + b'\n')
        result = node(checkout)
        assert result.returncode != 0
        assert 'maintained source manifest changed' in result.stderr
    finally:
        path.write_bytes(before)


def test_source_baseline_change_cannot_resume_task(tmp_path):
    import os
    script = """
import {buildProfile} from './services/dsh-bridge/agent.mjs';
const task=process.argv[1];
const input={profile:'simulation-agent',connection:{provider:'offline',protocol:'openai-completions',model:'offline',base_url:'http://127.0.0.1:1/v1',max_tokens:100,context_window:8192,timeout_seconds:5},tools:[],tool_endpoint:'http://127.0.0.1:1/never-called'};
const runtime={manifest:{commit:'687f282e8625c6b8d11ff58211a90524be2e4317',security_id:'release-01b-security-1',security_manifest_sha256:'same',source_manifest_sha256:'source-a'}};
buildProfile(task,input,runtime);
runtime.manifest.source_manifest_sha256='source-b';
try{buildProfile(task,input,runtime);process.exit(2)}catch(e){if(e.message!=='SESSION_PROFILE_OR_ROUTE_CHANGED')throw e}
"""
    result = subprocess.run(['node', '--input-type=module', '-e', script, str(tmp_path)], cwd=ROOT,
        env={**os.environ, 'DSH_FLUENT_API_KEY': 'explicit-offline-fixture-only'}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr



def test_changed_lock_or_native_source_is_rejected(checkout):
    for relative in ('pnpm-lock.yaml', 'README.md'):
        path = checkout / 'vendor/deepseek-harness' / relative
        before = path.read_bytes()
        try:
            path.write_bytes(before + b'\nOFFLINE_TAMPER_FIXTURE\n')
            result = node(checkout)
            assert result.returncode != 0
            assert 'overlay changed' in result.stderr or 'DSH_SECURITY_PAYLOAD_CHANGED' in result.stderr or 'native source modification' in result.stderr
        finally:
            path.write_bytes(before)


def test_old_build_receipt_cannot_authorize_new_dependency_identity(checkout):
    file = checkout / 'config/dsh/build-manifest.json'
    file.write_text(json.dumps({'commit': SHA, 'version': '0.2.1-rc.2', 'security_id': 'old-build'}), encoding='utf-8')
    result = node(checkout, 'selectRuntime')
    assert result.returncode != 0
    assert 'build security identity mismatch' in result.stderr


def test_changed_overlay_payload_is_rejected_before_application(checkout):
    import sys
    path = checkout / 'config/dsh/security/release-01b/pnpm-workspace.yaml'
    before = path.read_bytes()
    try:
        path.write_bytes(before + b'\nOFFLINE_TAMPER_FIXTURE\n')
        result = subprocess.run([sys.executable, str(checkout / 'scripts/bootstrap_dsh.py')], capture_output=True, text=True)
        assert result.returncode != 0
        assert 'overlay changed' in result.stderr or 'DSH_SECURITY_PAYLOAD_CHANGED' in result.stderr
    finally:
        path.write_bytes(before)


def test_session_identity_rejects_changed_dependency_fingerprint(tmp_path):
    import os
    script = """
import {buildProfile} from './services/dsh-bridge/agent.mjs';
const task=process.argv[1];
const input={profile:'simulation-agent',connection:{provider:'offline',protocol:'openai-completions',model:'offline',base_url:'http://127.0.0.1:1/v1',max_tokens:100,context_window:8192,timeout_seconds:5},tools:[],tool_endpoint:'http://127.0.0.1:1/never-called'};
const runtime={manifest:{commit:'687f282e8625c6b8d11ff58211a90524be2e4317',security_id:'release-01b-security-1',security_manifest_sha256:'first'}};
buildProfile(task,input,runtime);
runtime.manifest.security_manifest_sha256='changed';
try{buildProfile(task,input,runtime);process.exit(2)}catch(e){if(e.message!=='SESSION_PROFILE_OR_ROUTE_CHANGED')throw e}
input.dependency_security_sha256='first';
try{buildProfile(task,input,runtime);process.exit(3)}catch(e){if(e.message!=='SESSION_DEPENDENCY_SECURITY_CHANGED')throw e}
"""
    result = subprocess.run(['node', '--input-type=module', '-e', script, str(tmp_path)], cwd=ROOT,
        env={**os.environ, 'DSH_FLUENT_API_KEY': 'explicit-offline-fixture-only'}, capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
