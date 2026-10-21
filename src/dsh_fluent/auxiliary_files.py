# Derived from the Apache-2.0 Fluent domain/Worker implementation.
# Copyright 2026 InternAgent Team, Shanghai Artificial Intelligence Laboratory.
# Modified by DSH-Fluent contributors: package namespace and platform integration.
# SPDX-License-Identifier: Apache-2.0
"""Bounded content binding of local scientific companion inputs.

An inventory, not a claim that every file is used or that all possible external
references were discovered. Files are hashed, never parsed or executed.
"""
from pathlib import Path
import hashlib
import re

EXTENSIONS = frozenset({'.dat', '.inp', '.prof', '.csv', '.scm', '.c', '.h'})


def _native_pdf_table(path):
    if path.suffix.lower() != '.pdf':
        return False
    if path.is_symlink():
        raise ValueError('Scientific PDF inventory refuses symlink inputs')
    with path.open('rb') as stream:
        header = stream.read(4096)
    return bool(re.match(rb'\s*\(0 "Fluent[^"\r\n]+"\)', header)
                and b'PDF Variables:' in header)


def companion_inventory(case_file: str, *, version: int = 2) -> dict:
    if version not in (1, 2):
        raise ValueError('Unsupported scientific inventory version')
    root = Path(case_file).resolve().parent
    files = sorted(p for p in root.iterdir() if p.is_file() and
                   (p.suffix.lower() in EXTENSIONS or (version == 2 and _native_pdf_table(p))))
    if len(files) > 128 or sum(p.stat().st_size for p in files) > 512 * 1024 * 1024:
        raise ValueError('Scientific companion inventory exceeds bounded qualification budget')
    entries = []
    for path in files:
        if path.is_symlink():
            raise ValueError('Companion inventory refuses symlink inputs')
        with path.open('rb') as stream:
            sha = hashlib.file_digest(stream, 'sha256').hexdigest()
        entries.append({'path': str(path.resolve()), 'sha256': sha, 'bytes': path.stat().st_size})
    return {'version': version, 'cwd': str(root), 'files': entries,
            'scope': 'bounded_local_scientific_companion_inventory_not_complete_native_dependency_discovery'}


def validate_inventory(raw):
    if raw is None:
        return None
    if not isinstance(raw, dict) or raw.get('version') not in (1, 2) or not isinstance(raw.get('cwd'), str):
        raise ValueError('Invalid scientific companion inventory')
    root = Path(raw['cwd'])
    files = raw.get('files')
    if not root.is_absolute() or not isinstance(files, list) or len(files) > 128:
        raise ValueError('Scientific companions require an absolute bounded local directory')
    seen = set()
    for entry in files:
        if not isinstance(entry, dict):
            raise ValueError('Invalid companion file entry')
        path = Path(entry.get('path', ''))
        if (not path.is_absolute() or path.parent != root or
                (path.suffix.lower() not in EXTENSIONS and not (raw['version'] == 2 and path.suffix.lower() == '.pdf'))
                or str(path) in seen or not isinstance(entry.get('sha256'), str)
                or not re.fullmatch('[0-9a-f]{64}', entry['sha256'])
                or type(entry.get('bytes')) is not int or entry['bytes'] < 0):
            raise ValueError('Invalid bound companion path/content identity')
        seen.add(str(path))
    return raw


def verify_inventory(case_file: str, approved: dict | None):
    if approved is None:
        return
    validate_inventory(approved)
    if companion_inventory(case_file, version=approved['version']) != approved:
        raise ValueError('Scientific companion inventory changed; rescan and reapprove before solve')
