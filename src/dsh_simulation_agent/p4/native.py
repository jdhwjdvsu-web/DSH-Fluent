"""Owned official MCP access. No generated Python is executed inside Fluent."""
import asyncio
import hashlib
import json
from pathlib import Path
import re
import threading
from uuid import uuid4

from fastmcp import Client
from jsonschema import Draft202012Validator
from dsh_fluent.controlled_load_attestation import AttestationValidator

READ_TOOLS = {'find_api', 'get_help', 'get_state', 'list_named_objects', 'find_named_object',
              'get_active_status', 'get_allowed_values', 'describe_path', 'probe_path', 'validate_code'}


def sha(path):
    with Path(path).open('rb') as stream: return hashlib.file_digest(stream, 'sha256').hexdigest()


def save(path, data):
    path = Path(path); path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf-8') as stream: json.dump(data, stream, ensure_ascii=False, indent=2)


def decode(result):
    blocks = [json.loads(item.text) for item in result.content if getattr(item, 'text', None)]
    if not blocks: return {'error': 'EMPTY_NATIVE_RESPONSE'}
    return blocks[0] if len(blocks) == 1 else blocks


async def call(endpoint, name, arguments, timeout=30):
    async with Client(endpoint, timeout=timeout) as client:
        return decode(await client.call_tool(name, arguments, timeout=timeout, raise_on_error=False))


class NativeGateway:
    def __init__(self, endpoint, case, evidence, ownership):
        self.endpoint, self.case, self.evidence = endpoint, Path(case).resolve(strict=True), Path(evidence)
        self.case_sha = sha(self.case)
        self.ownership = ownership
        self.schemas = {}
        self.lock = threading.RLock()
        self.requests = 0
        self.generation = None
        self.authorized_mutation = None

    async def initialize(self):
        async with Client(self.endpoint, timeout=30) as client:
            self.schemas = {tool.name: json.loads(tool.model_dump_json()) for tool in await client.list_tools()}
        save(self.evidence / 'live-mcp-schema.json', self.schemas)
        status = await call(self.endpoint, 'session_status', {})
        if status.get('connected') is not False: raise PermissionError('OWNED_MCP_ALREADY_CONNECTED')
        kwargs = {'precision': 'double', 'processor_count': 2, 'dimension': 3, 'ui_mode': 'no_gui',
                  'product_version': '26.1', 'cleanup_on_exit': True, 'start_timeout': 180, 'case_file_name': str(self.case)}
        result = await call(self.endpoint, 'connect', {'connect_kwargs': kwargs}, timeout=300)
        # Connect result may contain transport credentials; never archive its raw body.
        if result.get('status') != 'ok': raise RuntimeError('OWNED_CONTROLLED_CONNECT_FAILED')
        status = await call(self.endpoint, 'session_status', {})
        self.check_identity(status)
        self.generation = (status['mcp_server_epoch_id'], status['connection_generation'], status['case_load_generation'])
        save(self.evidence / 'initial-live-identity.json', {'status': status, 'case': str(self.case), 'case_sha256': self.case_sha,
             'ownership': self.ownership, 'solver_iterations_requested': 0, 'case_write_requested': False})
        return status

    def check_identity(self, status):
        if sha(self.case) != self.case_sha: raise PermissionError('SOURCE_COPY_HASH_CHANGED')
        if self.authorized_mutation is not None:
            expected = self.authorized_mutation
            current = (status.get('mcp_server_epoch_id'), status.get('connection_generation'), status.get('case_load_generation'), status.get('context_generation'))
            if current != tuple(expected['generation']): raise PermissionError('APPROVED_NATIVE_CONTINUITY_LOST')
            return
        if not AttestationValidator.valid(status.get('controlled_load_attestation'), status,
                target_case_path=str(self.case), target_case_sha256=self.case_sha, mcp_endpoint=self.endpoint):
            raise PermissionError('LIVE_CASE_IDENTITY_UNKNOWN')
        if self.generation is not None and self.generation != (status['mcp_server_epoch_id'], status['connection_generation'], status['case_load_generation']):
            raise PermissionError('LIVE_SESSION_GENERATION_CHANGED')

    @staticmethod
    def check_path(path):
        if not isinstance(path, str) or len(path) > 360 or '__' in path or not re.fullmatch(r'[A-Za-z0-9_./\[\]"\-\' ]+', path):
            raise PermissionError('NATIVE_PATH_NOT_ALLOWED')
        if not path.startswith(('setup.boundary_conditions', 'setup.general', 'solution.report_definitions', 'setup/boundary-conditions', 'setup/general', 'solution/report-definitions')):
            raise PermissionError('NATIVE_READ_SCOPE_NOT_ALLOWED')

    def research(self, name, arguments, *, task, session, code_sha256=None):
        with self.lock:
            if name not in READ_TOOLS or name not in self.schemas: raise PermissionError('NATIVE_TOOL_NOT_ALLOWED')
            if self.requests >= 100: raise PermissionError('NATIVE_REQUEST_BUDGET_EXHAUSTED')
            Draft202012Validator(self.schemas[name]['inputSchema']).validate(arguments)
            if len(json.dumps(arguments)) > 24000: raise PermissionError('NATIVE_INPUT_LIMIT')
            for path in arguments.get('paths') or []: self.check_path(path)
            if 'path' in arguments: self.check_path(arguments['path'])
            if name == 'get_state' and (not arguments.get('paths') or len(arguments['paths']) > 2):
                raise PermissionError('BOUNDED_PATHS_REQUIRED')
            if name == 'find_api' and arguments.get('top_k', 10) > 10: raise PermissionError('CATALOG_LIMIT')
            if name == 'list_named_objects': arguments = {**arguments, 'limit': min(arguments.get('limit') or 5, 10)}
            status = asyncio.run(call(self.endpoint, 'session_status', {}))
            self.check_identity(status)
            self.requests += 1
            result = asyncio.run(call(self.endpoint, name, arguments))
            receipt = {'id': 'native-' + uuid4().hex, 'task': task, 'session': session, 'code_sha256': code_sha256,
                       'operation': name, 'arguments': arguments, 'result': result,
                       'case_sha256': self.case_sha, 'mcp_endpoint': self.endpoint,
                       'identity_generation': self.generation, 'kind': 'REAL_FLUENT_READ_ONLY', 'write': False}
            receipt['identity_assurance'] = 'AUTHORIZED_COPY_CONTINUITY' if self.authorized_mutation else 'CONTROLLED_ATTESTED'
            receipt['authorized_mutation'] = self.authorized_mutation
            path = self.evidence / 'native-records' / (receipt['id'] + '.json'); save(path, receipt)
            encoded = json.dumps(result, ensure_ascii=False)
            data = result if len(encoded) <= 28000 else {'projection': encoded[:20000], 'truncated': True, 'raw_sha256': sha(path)}
            return {'native_receipt': receipt['id'], 'raw_path': str(path), 'raw_sha256': sha(path), 'result': data,
                    'live_case_identity': receipt['identity_assurance'], 'live_solver_contacted': True,
                    'Fluent_Session_ID': status.get('fluent_session_id'), 'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED'}
