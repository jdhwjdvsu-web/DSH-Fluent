"""Replay a capability client in the existing zero-network AppContainer.

Each suspended request is mediated outside the sandbox. The generated adapter
never receives MCP credentials or an unrestricted Fluent run_code capability.
Cached calls are replayed locally; they are never reissued to Fluent.
"""
import json
from pathlib import Path
import shutil
from uuid import uuid4

from ..p3.sandbox import contained, create_work, execute
from ..p3.validation import source_hash, static_check
from .native import save, sha


DRIVER = '''import json,sys,traceback
from pathlib import Path
config=json.loads(Path('inputs.json').read_text(encoding='utf-8'))
sys.path.insert(0,config['source'])
import adapter
class Suspend(BaseException): pass
class Client:
    def __init__(self): self.index=0
    def request(self,operation,arguments):
        request={'operation':operation,'arguments':arguments}
        if self.index==len(config['transcript']):
            Path('request.json').write_text(json.dumps(request,allow_nan=False),encoding='utf-8')
            raise Suspend()
        old=config['transcript'][self.index]; self.index+=1
        if old['request']!=request: raise RuntimeError('NONDETERMINISTIC_REQUEST_REPLAY')
        if old.get('error'): raise RuntimeError(old['error'])
        return old['response']
    def set_state(self,path,value): return self.request('set_state',{'path':path,'value':value})
try:
    value=adapter.adapt(Client(),config['payload'])
    Path('result.json').write_text(json.dumps({'ok':True,'value':value},allow_nan=False),encoding='utf-8')
except Suspend: pass
except BaseException as error:
    Path('result.json').write_text(json.dumps({'ok':False,'type':type(error).__name__,'error':str(error),'traceback':traceback.format_exc()}),encoding='utf-8')
'''


def bounded_json(work, name):
    path = contained(work, name, exists=True)
    if path.stat().st_size > 100000: raise ValueError('NATIVE_EXECUTION_OUTPUT_LIMIT')
    return json.loads(path.read_text(encoding='utf-8'))


def run_adapter(runtime, workspace, evidence, source, payload, mediate):
    problems = static_check(source)
    if problems: return {'status': 'FAIL', 'phase': 'STATIC', 'diagnostic': problems}
    identity = source_hash(source)
    # Code is outside the writable AppContainer work tree. The existing runtime
    # ACL grants this unique package SID RX only, including this immutable copy.
    frozen = Path(runtime) / ('native-source-' + uuid4().hex)
    frozen.mkdir()
    for path in Path(source).glob('*.py'): shutil.copy2(path, frozen / path.name)
    assert source_hash(frozen) == identity
    transcript, processes = [], []
    run_id = 'native-exec-' + uuid4().hex
    result = {'id': run_id, 'source_hash': identity, 'adapter_sha256': sha(frozen / 'adapter.py'),
              'payload': payload, 'status': 'FAIL', 'transcript': transcript, 'processes': processes,
              'generated_code_sent_to_fluent': False, 'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED'}
    try:
        for _ in range(9):
            work = create_work(Path(workspace) / ('native-step-' + uuid4().hex))
            (work / 'entry.py').write_text(DRIVER, encoding='utf-8')
            (work / 'inputs.json').write_text(json.dumps({'source': str(frozen), 'payload': payload, 'transcript': transcript}), encoding='utf-8')
            process = execute(runtime, work, seconds=20)
            processes.append(process)
            if source_hash(frozen) != identity: raise PermissionError('EXECUTED_SOURCE_CHANGED')
            if process['exit_code'] or process['timeout']: raise RuntimeError('NATIVE_ADAPTER_PROCESS_FAILED')
            if (work / 'result.json').exists():
                result['adapter_result'] = bounded_json(work, 'result.json')
                result['status'] = 'PASS' if result['adapter_result'].get('ok') is True else 'FAIL'
                break
            request = bounded_json(work, 'request.json')
            if set(request) != {'operation', 'arguments'}: raise PermissionError('INVALID_NATIVE_REQUEST')
            if len(transcript) >= 8: raise ValueError('NATIVE_ADAPTER_CALL_BUDGET')
            record = {'request': request}
            try: record['response'] = mediate(request, result['adapter_sha256'])
            except Exception as error: record['error'] = type(error).__name__ + ':' + str(error)
            transcript.append(record)
        else: raise ValueError('NATIVE_ADAPTER_STEP_BUDGET')
    except Exception as error:
        result['diagnostic'] = type(error).__name__ + ':' + str(error)
    save(Path(evidence) / 'native-executions' / (run_id + '.json'), result)
    return result
