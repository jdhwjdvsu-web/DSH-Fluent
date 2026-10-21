"""Independent V1 verifier. Never upgrades pure-Python tests to Fluent/physics proof."""
import ast
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
from uuid import uuid4

from dsh_fluent.mapping_runtime import evaluate_expression
from dsh_fluent.mapping_schema import MappingExpression
from .sandbox import contained, create_work, execute
from .schemas import SCHEMAS


CONTRACTS = {
    'B': {
        'interface': 'adapter.py: adapt(payload: dict) -> dict; standard library math/json only',
        'requirement': 'Batch boundary velocity-direction proxy, NOT physical hole geometry rotation.',
        'input': {'angles': [{'azimuth': 'finite int/float, not bool', 'elevation': 'finite int/float, not bool', 'unit': 'deg or rad'}]},
        'output': {'vectors': [{'x': 'float', 'y': 'float', 'z': 'float'}], 'semantic': 'BOUNDARY_DIRECTION_PROXY', 'geometry_changed': False},
        'convention': 'Right-handed global Cartesian frame: azimuth measured +X toward +Y about +Z; elevation measured from XY plane toward +Z. Unit applies to both angles.',
        'invalid': 'Raise ValueError on non-object input, missing/non-list angles, non-object row, missing/nonfinite/bool angles, unsupported unit. Empty angles list is valid.',
        'verification_scope': 'V1 numerical/data adapter only. V2 native binding, V3 engineering effect and V4 scientific suitability NOT_VERIFIED.',
    },
    'C': {
        'interface': 'adapter.py: adapt(payload: dict) -> dict; math/json only',
        'requirement': 'Normalize one angle to degrees; input {angle: finite int/float not bool, unit: deg or rad}; output {angle_deg: float}. Invalid input raises ValueError.',
        'seed_kind': 'EXPLICIT_FAULT_INJECTION_COPY; radian unit handling is defective. No correct implementation supplied.',
        'verification_scope': 'V1 only; no Fluent connection, parameter writes or geometry effects.',
    },
}
for _kind, _schemas in SCHEMAS.items():
    CONTRACTS[_kind].update(_schemas)


def source_hash(directory):
    paths = sorted(Path(directory).glob('*.py'))
    return hashlib.sha256(json.dumps({p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}, sort_keys=True).encode()).hexdigest()


def static_check(directory):
    findings = []
    for path in Path(directory).glob('*.py'):
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'), filename=path.name)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    if any(alias.name not in {'math', 'json', 'unittest', 'adapter'} for alias in node.names):
                        findings.append(f'{path.name}:{node.lineno}:IMPORT_NOT_ALLOWED')
                if isinstance(node, ast.ImportFrom) and (node.level or node.module not in {'math', 'json', 'unittest', 'adapter'}):
                    findings.append(f'{path.name}:{node.lineno}:IMPORT_NOT_ALLOWED')
                if isinstance(node, ast.Attribute) and node.attr.startswith('__'):
                    findings.append(f'{path.name}:{node.lineno}:DUNDER_ATTRIBUTE_NOT_ALLOWED')
                if isinstance(node, ast.Name) and node.id in {'open', 'eval', 'exec', 'compile', '__import__', 'getattr', 'setattr', 'globals', 'locals', 'vars', 'input', 'breakpoint'}:
                    findings.append(f'{path.name}:{node.lineno}:DYNAMIC_OR_IO_NOT_ALLOWED')
        except SyntaxError as error:
            findings.append(f'{path.name}:{error.lineno}:{error.msg}')
    if not (Path(directory) / 'adapter.py').is_file():
        findings.append('adapter.py:MISSING')
    return findings


def oracle(kind):
    # Expected results are computed in the trusted Platform, not in Agent tests.
    rng = random.Random(314159)
    cases = []
    if kind == 'B':
        for unit in ['deg', 'rad']:
            rows = [{'azimuth': rng.uniform(-180, 180), 'elevation': rng.uniform(-89, 89), 'unit': unit} for _ in range(16)]
            if unit == 'rad':
                for row in rows:
                    row['azimuth'] = math.radians(row['azimuth']); row['elevation'] = math.radians(row['elevation'])
            cases.append({'angles': rows})
        cases += [{'angles': []}, {'angles': [{'azimuth': 0, 'elevation': 90, 'unit': 'deg'}]},
                  {'angles': [{'azimuth': 90, 'elevation': 0, 'unit': 'deg'}]}]
        invalid = [None, {}, {'angles': None}, {'angles': [None]}, {'angles': [{'azimuth': True, 'elevation': 0, 'unit': 'deg'}]},
                   {'angles': [{'azimuth': 1, 'elevation': 0, 'unit': 'grad'}]}, {'angles': [{'azimuth': 1, 'unit': 'deg'}]},
                   {'angles': [{'azimuth': '10', 'elevation': 0, 'unit': 'deg'}]}]
        invalid += [{'angles': [{'azimuth': value, 'elevation': 0, 'unit': 'deg'}]} for value in [float('nan'), float('inf')]]
    else:
        cases = [{'angle': a, 'unit': unit} for unit in ['deg', 'rad'] for a in [0, -1.2, math.pi, 90, rng.uniform(-20, 20)]]
        invalid = [None, {}, {'angle': True, 'unit': 'deg'}, {'angle': '1', 'unit': 'rad'}, {'angle': 0, 'unit': 'grad'}]
        invalid += [{'angle': value, 'unit': 'rad'} for value in [float('nan'), float('inf')]]
    return cases, invalid


def run_check(runtime, execution_parent, source, kind, *, independent):
    digest = source_hash(source)
    problems = static_check(source)
    if problems:
        return {'status': 'FAIL', 'phase': 'STATIC', 'source_hash': digest, 'diagnostic': '\n'.join(problems)}
    work = create_work(Path(execution_parent) / ('execution-' + uuid4().hex))
    for path in Path(source).glob('*.py'):
        shutil.copy2(path, work / path.name)
    if independent:
        valid, invalid = oracle(kind)
        requests = valid + invalid
        (work / 'inputs.json').write_text(json.dumps(requests), encoding='utf-8')
        driver = '''import json,traceback,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
import adapter
results=[]
for data in json.loads(Path('inputs.json').read_text(encoding='utf-8')):
    try: results.append({'ok':True,'value':adapter.adapt(data)})
    except Exception as error: results.append({'ok':False,'error_type':type(error).__name__,'traceback':traceback.format_exc()})
Path('outputs.json').write_text(json.dumps(results,allow_nan=False),encoding='utf-8')
'''
    else:
        if not list(Path(source).glob('test_*.py')):
            return {'status': 'FAIL', 'phase': 'SELF_TEST', 'source_hash': digest, 'diagnostic': 'Agent must create test_*.py with unittest tests.'}
        driver = '''import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
suite=unittest.defaultTestLoader.discover(str(Path.cwd()),pattern='test_*.py')
count=suite.countTestCases()
if not count: raise RuntimeError('NO_TESTS_DISCOVERED')
result=unittest.TextTestRunner(verbosity=2).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
'''
    (work / 'entry.py').write_text(driver, encoding='utf-8')
    process = execute(runtime, work)
    console = Path(process['console_file']).read_text(encoding='utf-8', errors='replace')
    result = {'status': 'PASS' if process['exit_code'] == 0 and not process['timeout'] else 'FAIL',
              'phase': 'INDEPENDENT' if independent else 'SELF_TEST', 'source_hash': digest,
              'process': process, 'diagnostic': console[-16000:], 'raw_diagnostic_file': process['console_file'],
              'execution_directory': str(work), 'V2': 'NOT_VERIFIED', 'V3': 'NOT_VERIFIED', 'V4': 'NOT_VERIFIED'}
    if independent and result['status'] == 'PASS':
        output_path = contained(work, 'outputs.json', exists=True)
        if output_path.stat().st_size > 1024 * 1024:
            raise ValueError('OUTPUT_LIMIT')
        outputs = json.loads(output_path.read_text(encoding='utf-8'))
        checks = []
        for index, payload in enumerate(requests):
            try:
                actual = outputs[index]
                if index >= len(valid):
                    assert actual['ok'] is False and actual['error_type'] == 'ValueError', 'invalid input must raise ValueError'
                else:
                    assert actual['ok'] is True, actual
                    value = actual['value']
                    if kind == 'C':
                        expression = MappingExpression.model_validate({'op': 'rad_to_deg', 'args': [{'ref': 'a'}]})
                        expected = evaluate_expression(expression, {'a': payload['angle']}) if payload['unit'] == 'rad' else payload['angle']
                        assert type(value['angle_deg']) in (int, float) and math.isclose(value['angle_deg'], expected, abs_tol=1e-10), f'angle_deg expected {expected}, got {value}'
                    else:
                        assert value['semantic'] == 'BOUNDARY_DIRECTION_PROXY' and value['geometry_changed'] is False
                        assert len(value['vectors']) == len(payload['angles'])
                        for row, vector in zip(payload['angles'], value['vectors']):
                            a, e = row['azimuth'], row['elevation']
                            if row['unit'] == 'rad': a, e = math.degrees(a), math.degrees(e)
                            trig = lambda op, angle: evaluate_expression(MappingExpression.model_validate({'op': op, 'args': [{'ref': 'a'}]}), {'a': angle})
                            expected = [trig('cos_deg', e) * trig('cos_deg', a), trig('cos_deg', e) * trig('sin_deg', a), trig('sin_deg', e)]
                            assert all(type(vector[k]) in (int, float) and math.isclose(vector[k], target, abs_tol=1e-10) for k, target in zip('xyz', expected)), f'direction mismatch: {row} -> {vector}'
                checks.append({'index': index, 'pass': True})
            except (AssertionError, KeyError, TypeError, IndexError) as error:
                checks.append({'index': index, 'pass': False, 'input': payload, 'diagnostic': str(error)})
        result['checks'] = checks
        result['status'] = 'PASS' if all(check['pass'] for check in checks) and len(outputs) == len(requests) else 'FAIL'
        result['diagnostic'] += '\n' + json.dumps([check for check in checks if not check['pass']], ensure_ascii=False)
        result['V1'] = result['status']
    return result
