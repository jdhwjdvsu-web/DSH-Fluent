"""A single scoped native-parameter transaction, not a solver or Agent workflow.

Uses existing approval canonicalization and settings code generator. Approval is
host-only, absent from Agent schemas. Uncertain mutations are never retried.
"""
import asyncio
import json
import math
from pathlib import Path
import sqlite3
import time

from dsh_fluent.codegen import _settings_expression
from dsh_fluent.execution_approval import canonical_json, digest
from dsh_fluent.spec import ParameterSpec
from .native import call, save, sha, NativeGateway
from .verification import TARGET, OBJECTS, differences, scalar


class ControlledCopy:
    def __init__(self, gateway, directory, plan):
        self.gateway, self.directory = gateway, Path(directory).resolve(strict=True)
        self.plan = json.loads(canonical_json(plan))
        self.fingerprint = digest(self.plan)
        if self.plan.get('schema') != 'P4_NATIVE_COPY_1': raise PermissionError('P4_PLAN_SCHEMA_REQUIRED')
        if Path(self.plan['case']).resolve(strict=True) != gateway.case or self.plan['case_sha256'] != gateway.case_sha:
            raise PermissionError('P4_PLAN_CASE_MISMATCH')
        output = Path(self.plan['output_case'])
        if output.parent.resolve(strict=True) != gateway.case.parent or output.exists(): raise PermissionError('FRESH_SIBLING_OUTPUT_REQUIRED')
        if self.plan['path'] != TARGET or self.plan['value_pa'] != 5 or self.plan['max_writes'] != 1 or self.plan['solver_iterations'] != 0:
            raise PermissionError('P4_NATIVE_SCOPE_NOT_SUPPORTED')
        self.db = sqlite3.connect(self.directory / 'native-operations.sqlite', check_same_thread=False)
        self.db.executescript('CREATE TABLE IF NOT EXISTS approval(fingerprint TEXT PRIMARY KEY,receipt TEXT); CREATE TABLE IF NOT EXISTS operations(key TEXT PRIMARY KEY,state TEXT,result TEXT);')
        self.changed_context = None

    def approve(self, fingerprint, *, human_evidence):
        """Trusted operator ONLY, following the user's explicit concrete approval."""
        if fingerprint != self.fingerprint or not human_evidence: raise PermissionError('P4_APPROVAL_MISMATCH')
        receipt = {'fingerprint': fingerprint, 'human_evidence': human_evidence, 'approved_at': time.time(), 'scope': self.plan}
        self.db.execute('INSERT INTO approval VALUES(?,?)', (fingerprint, canonical_json(receipt))); self.db.commit()
        save(self.directory / 'approval.json', receipt)

    def authorize(self, *, task, session, adapter_sha256, path, value):
        approval = self.db.execute('SELECT receipt FROM approval WHERE fingerprint=?', (self.fingerprint,)).fetchone()
        if approval is None: raise PermissionError('P4_NATIVE_WRITE_APPROVAL_REQUIRED')
        receipt = json.loads(approval[0])
        if digest(self.plan) != self.fingerprint or receipt['scope'] != self.plan: raise PermissionError('P4_PLAN_CHANGED')
        if time.time() - receipt['approved_at'] > 600: raise PermissionError('P4_APPROVAL_BUDGET_EXPIRED')
        if (task != self.plan['task'] or session != self.plan['session'] or adapter_sha256 != self.plan['adapter_sha256'] or path != self.plan['path'] or
                type(value) not in (int, float) or not math.isfinite(value) or value != self.plan['value_pa']):
            raise PermissionError('P4_APPROVAL_SCOPE_MISMATCH')
        if sha(self.gateway.case) != self.plan['case_sha256']: raise PermissionError('P4_CASE_CHANGED')
        if not self.plan.get('platform_files') or any(sha(path) != expected for path, expected in self.plan['platform_files'].items()):
            raise PermissionError('P4_EXECUTION_VERSION_CHANGED')
        return receipt

    def set_state(self, path, value, *, task, session, adapter_sha256):
        with self.gateway.lock:
            self.authorize(task=task, session=session, adapter_sha256=adapter_sha256, path=path, value=value)
            key = digest({'fingerprint': self.fingerprint, 'task': task, 'session': session, 'adapter': adapter_sha256, 'path': path, 'value': value})
            old = self.db.execute('SELECT state,result FROM operations WHERE key=?', (key,)).fetchone()
            if old:
                if old[0] != 'COMPLETED': raise PermissionError('NATIVE_OPERATION_UNCERTAIN_NO_REPLAY')
                return json.loads(old[1])
            if self.db.execute('SELECT COUNT(*) FROM operations').fetchone()[0] >= 1: raise PermissionError('P4_WRITE_BUDGET_EXHAUSTED')
            status = asyncio.run(call(self.gateway.endpoint, 'session_status', {})); self.gateway.check_identity(status)
            # This constructs one fixed scalar assignment. Generated adapter code
            # and path text are never interpolated into Fluent Python.
            parameter = ParameterSpec(name='p4_gauge_total_pressure', collection_path='setup.boundary_conditions.pressure_inlet',
                                      object_name='ambient_inlet_plus', property_path='momentum.gauge_total_pressure.value', unit='Pa')
            code = _settings_expression(parameter) + ' = ' + repr(float(value)) + '\n'
            self.db.execute('INSERT INTO operations VALUES(?,?,NULL)', (key, 'RUNNING')); self.db.commit()
            result = asyncio.run(call(self.gateway.endpoint, 'run_code', {'code': code}))
            save(self.directory / ('native-write-' + key + '.json'), {'request_key': key, 'plan': self.fingerprint, 'adapter_sha256': adapter_sha256,
                 'task': task, 'session': session, 'code': code, 'result': result, 'before_identity': status})
            if result.get('status') != 'ok': raise RuntimeError('NATIVE_WRITE_FAILED_STATE_UNCERTAIN')
            after = asyncio.run(call(self.gateway.endpoint, 'session_status', {}))
            expected = (status['mcp_server_epoch_id'], status['connection_generation'], status['case_load_generation'])
            if expected != (after['mcp_server_epoch_id'], after['connection_generation'], after['case_load_generation']) or after['context_generation'] != status['context_generation'] + 1:
                raise PermissionError('NATIVE_CONTEXT_CHANGED_UNEXPECTEDLY')
            self.changed_context = after['context_generation']
            self.gateway.authorized_mutation = {'plan_fingerprint': self.fingerprint, 'request_key': key,
                'generation': [*expected, self.changed_context], 'scope': 'Only the approved host-generated scalar assignment; no-mutation attestation is invalidated'}
            response = {'status': 'ok', 'path': path, 'value': value, 'plan_fingerprint': self.fingerprint}
            self.db.execute('UPDATE operations SET state=?,result=? WHERE key=?', ('COMPLETED', canonical_json(response), key)); self.db.commit()
            return response

    def snapshot(self):
        """Host-only direct read, bounded to approved before/after audit objects."""
        self.check_continuity()
        return self.snapshot_with(self.gateway)

    @staticmethod
    def snapshot_with(gateway):
        result = {}
        groups = [[OBJECTS, 'setup.general.operating_conditions'],
                  ['setup.boundary_conditions.pressure_outlet', 'setup.boundary_conditions.fan'],
                  ['setup.models', 'solution.methods']]
        for paths in groups:
            if gateway.requests >= 100: raise PermissionError('NATIVE_REQUEST_BUDGET_EXHAUSTED')
            gateway.requests += 1
            row = asyncio.run(call(gateway.endpoint, 'get_state', {'paths': paths}))
            if (not isinstance(row, dict) or len(row) != 2 or
                any(not isinstance(v, dict) or 'error' in v for v in row.values()) or 'large_state_omitted' in json.dumps(row)):
                raise PermissionError('NATIVE_COMPARISON_SNAPSHOT_INCOMPLETE')
            result.update(row)
        return result

    def verify_change(self, before, after):
        changes = differences(before, after)
        allowed = (OBJECTS, 'ambient_inlet_plus', 'momentum', 'gauge_total_pressure', 'value')
        passed = changes == [allowed] and after[OBJECTS]['ambient_inlet_plus']['momentum']['gauge_total_pressure']['value'] == self.plan['value_pa']
        return {'status': 'PASS' if passed else 'FAIL', 'changes': [list(p) for p in changes], 'only_allowed': list(allowed),
                'coverage': 'All pressure inlets/outlets, fans, operating conditions, models and solution methods. Full geometry/mesh/wall-state audit NOT_VERIFIED; host code exposes no mutation of these objects.',
                'V4': 'NOT_VERIFIED'}

    def check_continuity(self):
        status = asyncio.run(call(self.gateway.endpoint, 'session_status', {}))
        if self.changed_context is None: self.gateway.check_identity(status)
        elif ((status['mcp_server_epoch_id'], status['connection_generation'], status['case_load_generation']) != self.gateway.generation or
              status['context_generation'] != self.changed_context or sha(self.gateway.case) != self.plan['case_sha256']):
            raise PermissionError('APPROVED_COPY_CONTINUITY_LOST')
        return status

    def research(self, name, arguments, *, task, session, adapter_sha256):
        # Reuse the same installed-tool schema/scope checks and archival path.
        # A write invalidates the observer's no-mutation attestation; its absence
        # is retained, and an exact owned mutation generation is used instead.
        with self.gateway.lock:
            self.check_continuity()
            return self.gateway.research(name, arguments, task=task, session=session, code_sha256=adapter_sha256)

    def save_reload_verify(self, before, *, task, session, adapter_sha256):
        with self.gateway.lock:
            self.authorize(task=task, session=session, adapter_sha256=adapter_sha256, path=TARGET, value=self.plan['value_pa'])
            after = self.snapshot()
            comparison = self.verify_change(before, after)
            if comparison['status'] != 'PASS':
                save(self.directory / 'failed-native-change.json', {'before': before, 'after': after, 'comparison': comparison})
                raise PermissionError('NATIVE_CHANGE_COMPARISON_FAILED')
            output = Path(self.plan['output_case'])
            key = 'SAVE_RELOAD'
            if self.db.execute('SELECT state FROM operations WHERE key=?', (key,)).fetchone(): raise PermissionError('SAVE_RELOAD_ALREADY_ATTEMPTED_NO_REPLAY')
            if output.exists(): raise PermissionError('OUTPUT_CASE_ALREADY_EXISTS')
            self.db.execute('INSERT INTO operations VALUES(?,?,NULL)', (key, 'RUNNING')); self.db.commit()
            status = self.check_continuity()
            code = 'solver.settings.file.write_case(file_name=' + repr(str(output)) + ')\n'
            result = asyncio.run(call(self.gateway.endpoint, 'run_code', {'code': code}, timeout=120))
            save(self.directory / 'native-save.json', {'code': code, 'result': result, 'before': status})
            if result.get('status') != 'ok' or not output.is_file() or output.lstat().st_file_attributes & 0x400:
                raise PermissionError('SAVED_CASE_NOT_VERIFIED')
            saved_sha = sha(output)
            disconnect = asyncio.run(call(self.gateway.endpoint, 'disconnect', {}, timeout=60))
            if disconnect.get('status') != 'ok': raise PermissionError('OWNED_DISCONNECT_FAILED')
            reload_out = self.directory / 'independent-reload'; reload_out.mkdir()
            reloaded = NativeGateway(self.gateway.endpoint, output, reload_out, self.gateway.ownership)
            identity = asyncio.run(reloaded.initialize())
            native = reloaded.research('get_state', {'paths': [TARGET]}, task=task, session=session, code_sha256='TRUSTED_RELOAD_VERIFIER')
            reloaded_state = self.snapshot_with(reloaded)
            passed = scalar(native['result']) == self.plan['value_pa'] and not differences(after, reloaded_state) and sha(self.gateway.case) == self.plan['case_sha256']
            report = {'status': 'PASS' if passed else 'FAIL', 'V2': 'PASS', 'V3': 'PASS' if passed else 'FAIL', 'V4': 'NOT_VERIFIED',
                      'before': before, 'after': after, 'comparison': comparison, 'reload_state': reloaded_state,
                      'saved_case': str(output), 'saved_sha256': saved_sha, 'reloaded_identity': identity, 'readback': native,
                      'source_case_unchanged': sha(self.gateway.case) == self.plan['case_sha256'], 'solver_iterations_requested': 0}
            save(self.directory / 'independent-native-verification.json', report)
            self.db.execute('UPDATE operations SET state=?,result=? WHERE key=?', ('COMPLETED', canonical_json(report), key)); self.db.commit()
            return report
