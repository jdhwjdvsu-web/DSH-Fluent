"""Current-user Windows Credential Manager for this platform's selected route.

Keys never enter model configuration, receipts or command-line arguments.
"""
import json
import os
from pathlib import Path

TARGET = 'DSH-Fluent/cloudyz/https://ai.cloudyz.top/v1'

def save_key(key, *, target=TARGET):
    if not key or any(ord(c)<33 or ord(c)>126 for c in key):
        raise ValueError('INVALID_MODEL_KEY')
    import win32cred
    win32cred.CredWrite({'Type':win32cred.CRED_TYPE_GENERIC, 'TargetName':target,
        'UserName':'DSH-Fluent Cloudyz', 'CredentialBlob':key,
        'Persist':win32cred.CRED_PERSIST_LOCAL_MACHINE, 'Comment':'DSH-Fluent model API credential'},0)

def read_key(*, target=TARGET):
    import win32cred
    try:
        record=win32cred.CredRead(target,win32cred.CRED_TYPE_GENERIC,0)
    except Exception as error:
        if getattr(error,'winerror',None)==1168: return None
        raise RuntimeError('MODEL_CREDENTIAL_STORE_UNAVAILABLE') from None
    value=record['CredentialBlob']
    return value.decode('utf-16-le') if isinstance(value,bytes) else value

def load_into_environment(connection_file):
    if os.environ.get('DSH_FLUENT_API_KEY','').strip(): return True
    connection=json.loads(Path(connection_file).read_text(encoding='utf-8'))
    # Do not send a saved key to a different route if configuration changes.
    if connection.get('provider')!='cloudyz' or connection.get('base_url','').rstrip('/')!='https://ai.cloudyz.top/v1':
        return False
    key=read_key()
    if key: os.environ['DSH_FLUENT_API_KEY']=key
    return bool(key)
