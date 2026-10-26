"""Typed streaming uploads into immutable, owner-scoped model resource versions."""
import hashlib
import shutil
from pathlib import Path
from uuid import uuid4

from fastapi import HTTPException
from ..capability_unlock.authorization import safe_path
from ..capability_unlock.combustion_resources import KINDS, TABLE_LIMIT, APPROVED_TABLES, validate_table

HDF_LIMIT = 512 * 1024 * 1024
INPUT_LIMIT = 8 * 1024 * 1024


async def import_resource(request, *, filename, model_id, kind, catalog, security, store, workspace, development):
    if (not filename or Path(filename).name != filename or any(c in filename for c in '/\\:')
            or any(ord(c)<32 for c in filename) or len(filename)>150 or filename.endswith((' ','.'))):
        raise HTTPException(422,'INVALID_FILENAME')
    suffix = filename.lower()
    inferred = 'case' if suffix.endswith('.cas.h5') else 'data' if suffix.endswith('.dat.h5') else None
    kind = kind or inferred
    if kind == 'input':
        if not development or not suffix.endswith('.txt'):
            raise HTTPException(422,'PERFORATED_INPUT_TXT_REQUIRED')
    elif kind == 'combustion_table':
        if not development or filename != 'combustor_effusion.pdf':
            raise HTTPException(422,'FLUENT_COMBUSTION_TABLE_ENTRY_REQUIRED')
    elif kind not in ('case','data') or kind != inferred:
        raise HTTPException(422,'FILE_TYPE_DOES_NOT_MATCH_IMPORT_ENTRY')
    if kind != 'case' and not model_id:
        raise HTTPException(422,'SELECT_CASE_BEFORE_ATTACHING_RESOURCE')
    if kind == 'case' and model_id:
        raise HTTPException(422,'CASE_IMPORT_CREATES_NEW_MODEL')
    owner = security.owner(request)
    if model_id:security.owns_model(owner,model_id)
    bound = catalog.get(model_id) if model_id else None
    if kind=='combustion_table' and bound['case_sha256'] not in APPROVED_TABLES:
        raise HTTPException(422,'TABLE_CASE_BINDING_NOT_APPROVED')
    limit = INPUT_LIMIT if kind=='input' else TABLE_LIMIT if kind=='combustion_table' else HDF_LIMIT
    limit_error = 'INPUT_SIZE_LIMIT_8_MIB' if kind=='input' else 'TABLE_SIZE_LIMIT_128_MIB' if kind=='combustion_table' else 'IMPORT_SIZE_LIMIT_512_MIB'
    if int(request.headers.get('content-length','0')) > limit:
        raise HTTPException(413,limit_error)
    folder = safe_path(workspace,workspace/'imports'/uuid4().hex)
    folder.mkdir(parents=True,exist_ok=False)
    target = safe_path(workspace,folder/{'case':'model.cas.h5','data':'model.dat.h5','input':'input.txt','combustion_table':'combustor_effusion.pdf'}[kind])
    bundled_case = None
    length, digest, head = 0, hashlib.sha256(), b''
    try:
        with target.open('xb') as stream:
            async for chunk in request.stream():
                length += len(chunk)
                if length > limit:
                    raise HTTPException(413,limit_error)
                if len(head)<8:head += chunk[:8-len(head)]
                digest.update(chunk);stream.write(chunk)
        if kind in ('case','data') and head != b'\x89HDF\r\n\x1a\n':
            raise HTTPException(422,'HDF5_SIGNATURE_REQUIRED')
        if kind == 'input':
            try:text = target.read_bytes().decode('utf-8-sig')
            except UnicodeDecodeError:raise HTTPException(422,'INPUT_TEXT_ENCODING_UTF8_OR_ASCII_REQUIRED') from None
            if not text.strip() or any(ord(c)<32 and c not in '\t\r\n' for c in text):
                raise HTTPException(422,'INPUT_MUST_BE_NONEMPTY_PLAIN_TEXT')
            # Import is not syntax/physics qualification and never invokes Fluent.
        if kind=='combustion_table':
            try:validate_table(target,bound['case_sha256'])
            except ValueError as exc:raise HTTPException(422,str(exc)) from exc
        resources = {k:bound.get(k+'_file') if bound else None for k in KINDS}
        resources[kind] = str(target)
        if kind=='combustion_table':
            # A new immutable Case copy and the approved table share one bundle.
            # Existing models/Tasks and original files remain untouched.
            bundled_case=safe_path(workspace,folder/'model.cas.h5')
            shutil.copy2(safe_path(workspace,resources['case'],exists=True),bundled_case)
            resources['case']=str(bundled_case)
        for path in resources.values():
            if path:safe_path(workspace,path,exists=True)
        names = dict(bound.get('resource_names',{}) if bound else {})
        names[kind] = filename
        model = catalog.add(resources['case'],resources['data'],bound['name'] if bound else filename,
                            scope=owner,input_file=resources['input'],combustion_table=resources['combustion_table'],resource_names=names)
        with store.db() as db:
            db.execute('INSERT OR IGNORE INTO ui_model_owners VALUES(?,?)',(model['model_id'],owner))
        if str(target) not in (model.get(k+'_file') for k in KINDS):
            target.unlink()  # Same bytes already imported by this owner; keep original immutable copy.
            if bundled_case:bundled_case.unlink()
        return {'model':catalog.public(model),'uploaded_sha256':digest.hexdigest(),'uploaded_bytes':length,
                'resource_kind':kind,'previous_model_id':model_id,
                'status':'FILE_IMPORTED_NOT_FLUENT_LOADED','native_scan':'NOT_RUN',
                'association_status':'FILES_ASSOCIATED_COMPATIBILITY_NOT_VERIFIED'}
    except OSError as exc:
        target.unlink(missing_ok=True)
        if bundled_case:bundled_case.unlink(missing_ok=True)
        raise HTTPException(507 if exc.errno==28 or getattr(exc,'winerror',None)==112 else 500,
                            'UPLOAD_STORAGE_FULL' if exc.errno==28 or getattr(exc,'winerror',None)==112 else 'UPLOAD_STORAGE_WRITE_FAILED') from exc
    except BaseException:
        target.unlink(missing_ok=True)
        if bundled_case:bundled_case.unlink(missing_ok=True)
        raise
