"""File identity and independent-copy path validation."""
import hashlib
import json
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def safe_path(root, path, *, exists=False):
    root = Path(root).absolute()
    path = Path(path).absolute()
    if '..' in path.parts:
        raise ValueError('PATH_OUTSIDE_WORKSPACE')
    if path == root or not path.is_relative_to(root):
        raise ValueError('PATH_OUTSIDE_WORKSPACE')
    cursor = path
    while True:
        if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('REPARSE_POINT_REJECTED')
        if cursor == root:
            break
        cursor = cursor.parent
    if exists and not path.is_file():
        raise ValueError('INPUT_FILE_MISSING')
    resolved = path.resolve(strict=exists)
    if not resolved.is_relative_to(root.resolve()) or resolved == root.resolve():
        raise ValueError('PATH_OUTSIDE_WORKSPACE')
    return resolved



class BeforeMutationError(ValueError):
    """A scientific preflight rejected an operation before native writes."""


class NativeResourceConflict(BeforeMutationError):
    code = 'NATIVE_SESSION_OWNED_BY_OTHER_RESOURCE'

    def __init__(self, *, owner, requested):
        self.resource_conflict = {'owner': owner, 'requested': requested}
        super().__init__(self.code)
