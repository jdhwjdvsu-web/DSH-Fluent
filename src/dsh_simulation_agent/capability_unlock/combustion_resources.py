"""Explicit approved combustion-table resource identity; no Fluent execution."""
import hashlib
from pathlib import Path

KINDS = ('case', 'data', 'input', 'combustion_table')
TABLE_LIMIT = 128 * 1024 * 1024
# This maintenance is scoped to the exact resource pair approved by the user.
# Other tables need their own provenance/compatibility review, not a filename match.
APPROVED_TABLES = {
    '9938feb948c6c19e6337b16816c629af30a346a75b9e91f6412cc88c52bdcd2b': {
        'sha256': '9c0d199757dd7b26858e504232ccea7cdb16c02f02e6b0cf8201d002f7aa4546',
        'size_bytes': 89096011,
        'logical_name': 'combustor_effusion.pdf',
    },
}


def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate_table(path, case_sha256):
    expected = APPROVED_TABLES.get(case_sha256)
    if not expected:
        raise ValueError('TABLE_CASE_BINDING_NOT_APPROVED')
    path = Path(path).absolute()
    for cursor in (path, *path.parents):
        if cursor.exists() and (cursor.is_symlink() or getattr(cursor.lstat(), 'st_file_attributes', 0) & 0x400):
            raise ValueError('TABLE_REPARSE_POINT_REJECTED')
    if not path.is_file() or path.stat().st_size != expected['size_bytes']:
        raise ValueError('TABLE_SIZE_OR_FILE_MISMATCH')
    with path.open('rb') as stream:
        head = stream.read(4096)
    if not head.startswith(b'(0 "Fluent') or b'PDF Variables:' not in head:
        raise ValueError('FLUENT_COMBUSTION_TABLE_SIGNATURE_REQUIRED')
    if sha(path) != expected['sha256']:
        raise ValueError('TABLE_SHA256_MISMATCH')
    return dict(expected, path=str(path), kind='fluent_combustion_pdf_table',
                compatibility='NOT_VERIFIED', format_identifier_not_generation_version=True)


def validate_bundle(case, table):
    identity = validate_table(table, sha(case))
    if Path(case).resolve().parent != Path(table).resolve().parent or Path(table).name != identity['logical_name']:
        raise ValueError('TABLE_NOT_IN_BOUND_CASE_BUNDLE')
    return identity


def observe_load(directory):
    """Read only owned startup transcripts; a successful read is not CFD readiness."""
    rows = []
    if directory is None:
        return {'status': 'NOT_VERIFIED', 'transcripts': [], 'model_ready': 'NOT_VERIFIED'}
    for path in sorted(Path(directory).glob('*.trn')):
        if path.is_symlink() or path.stat().st_size > 8 * 1024 * 1024:
            continue
        lines = path.read_text(errors='replace').splitlines()
        missing = [dict(line=i+1, text=s[:1200]) for i,s in enumerate(lines)
                   if 'could not be found/opened' in s or 'Do you want to read another PDF' in s]
        read = [dict(line=i+1, text=s[:1200]) for i,s in enumerate(lines) if 'PDF file successfully read' in s]
        mapping_warnings = [dict(line=i+1, text=s[:1200]) for i,s in enumerate(lines)
                            if 'Will tag the nearest face' in s or 'Could not find intersection' in s]
        rows.append(dict(path=str(path), sha256=sha(path), missing=missing,
                         successful_table_reads=read, native_tagging_warnings=mapping_warnings))
    status = ('EXTERNAL_RESOURCE_MISSING' if any(r['missing'] for r in rows) else
              'NATIVE_TABLE_READ_CONFIRMED' if any(r['successful_table_reads'] for r in rows) else 'NOT_VERIFIED')
    return {'status': status, 'transcripts': rows, 'model_ready': 'NOT_VERIFIED',
            'tagged_face_per_hole': 'UNKNOWN', 'solver_executed_by_this_probe': False}
