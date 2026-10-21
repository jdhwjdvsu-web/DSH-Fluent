"""Validate an opt-in deployment manifest, not a context/compression engine."""
import hashlib
import json
from pathlib import Path

RELEASE_ID = 'native-context-1.0.0'

def validate_release(root, release_id, connection=None, profile='simulation-agent'):
    root=Path(root).resolve()
    if release_id!=RELEASE_ID:
        raise RuntimeError('CONTEXT_RELEASE_NOT_ALLOWED')
    path=root/'config/dsh/releases'/release_id/'release.json'
    raw=path.read_bytes();manifest=json.loads(raw)
    if manifest['id']!=release_id or manifest['dsh_commit']!='687f282e8625c6b8d11ff58211a90524be2e4317':
        raise RuntimeError('CONTEXT_RELEASE_VERSION_MISMATCH')
    if profile not in manifest['profiles']:
        raise RuntimeError('CONTEXT_RELEASE_PROFILE_NOT_ALLOWED')
    for relative,expected in manifest['files'].items():
        target=(root/relative).resolve()
        if root not in target.parents or hashlib.sha256(target.read_bytes()).hexdigest()!=expected:
            raise RuntimeError('CONTEXT_RELEASE_FILE_CHANGED')
    expected_connection=json.loads((root/manifest['connection_file']).read_text(encoding='utf-8'))
    if connection is not None and connection!=expected_connection:
        raise RuntimeError('CONTEXT_RELEASE_ROUTE_CHANGED')
    identity={'id':release_id,'manifest_sha256':hashlib.sha256(raw).hexdigest(),
              'patch_sha256':manifest['files'][manifest['context_patch']],
              'effective_profile':manifest['profiles'][profile]}
    return manifest,identity
