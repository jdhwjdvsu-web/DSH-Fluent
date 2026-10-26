"""Stage the existing Bridge unchanged-loop into an independent experiment root."""
import hashlib
import hmac
import json
from pathlib import Path

from fastapi import HTTPException, Request
from ..api import create_app


def staged_runtime(root, workspace, profile_directory='simulation-agent-p3'):
    root, workspace = Path(root), Path(workspace)
    if profile_directory not in {'simulation-agent-p3', 'simulation-agent-p4', 'simulation-agent-p5', 'simulation-agent-ui-v05', 'simulation-agent-development'}:
        raise ValueError('PROFILE_DIRECTORY_NOT_ALLOWED')
    directory = workspace / 'runtime-source'
    target = directory / 'services/dsh-bridge'
    target.mkdir(parents=True, exist_ok=False)
    original = (root / 'services/dsh-bridge/agent.mjs').read_text(encoding='utf-8')
    source = original.replace("from './runtime.mjs'", f"from '{(root / 'services/dsh-bridge/runtime.mjs').as_uri()}'")
    source = source.replace("from './network.mjs'", f"from '{(root / 'services/dsh-bridge/network.mjs').as_uri()}'")
    source = source.replace("join(ROOT, 'plugins/simulation-agent', profileFiles[selected])", "join(ROOT, 'plugins/simulation-agent-p3/profile.json')")
    source = source.replace("join(ROOT, 'plugins/simulation-agent/plugin.mjs')", "join(ROOT, 'plugins/simulation-agent-p3/plugin.mjs')")
    source = source.replace('let contextRelease, contextPatch, effectiveName = spec.name;', "let contextRelease, contextPatch = readFileSync(join(ROOT, 'plugins/simulation-agent/p25-context.patch.yml')), effectiveName = spec.name;")
    source = source.replace('if (contextRelease) identity.context_release = contextRelease;',
                            "identity.p3_native_patch_sha256 = createHash('sha256').update(contextPatch).digest('hex');\n  if (contextRelease) identity.context_release = contextRelease;")
    if profile_directory != 'simulation-agent-p3':
        source = source.replace('plugins/simulation-agent-p3/', 'plugins/' + profile_directory + '/')
    if profile_directory in {'simulation-agent-p5', 'simulation-agent-ui-v05', 'simulation-agent-development'}:
        # Official home patches replace plugin config. Preserve ALL accepted
        # native settings while supplying the P5 persona in that same layer.
        # No changes to native compaction, the original patch, or old profiles.
        import yaml
        patch = yaml.safe_load((root / 'plugins/simulation-agent/p25-context.patch.yml').read_text(encoding='utf-8'))
        spec = json.loads((root / 'plugins' / profile_directory / 'profile.json').read_text(encoding='utf-8'))
        next(item for item in patch if item.get('id') == 'system-prompt')['config'].update(
            personaPrefix=spec['persona'], includeHarnessIdentity=False, includeRuntimeContext=False)
        effective = directory / 'p5-native-context.patch.json'
        effective.write_text(json.dumps(patch, ensure_ascii=False, indent=2), encoding='utf-8')
        source = source.replace("readFileSync(join(ROOT, 'plugins/simulation-agent/p25-context.patch.yml'))",
                                'readFileSync(' + json.dumps(str(effective)) + ')')
    assert source[source.index('async function main()'):] == original[original.index('async function main()'):]
    (target / 'agent.mjs').write_text(source, encoding='utf-8')
    return directory


def p3_app(root, workspace, evidence, tools, port, *, namespace='p3', profile_directory='simulation-agent-p3', tool_timeout=45):
    root, workspace = Path(root).resolve(), Path(workspace).resolve()
    if namespace not in {'p3', 'p4', 'p5'} or not workspace.is_relative_to(root / 'workspace' / namespace):
        raise ValueError('P3_WORKSPACE_REQUIRED')
    runtime_root = staged_runtime(root, workspace, profile_directory)
    app = create_app(root=runtime_root, workspace=workspace / 'agent', snapshot=tools.base.path,
                     connection_file=root / 'config/dsh/model.json', port=port, tool_timeout=tool_timeout,
                     snapshot_kind='P3_RECORDED_SCAN_AND_ISOLATED_DEVELOPMENT', tool_set=tools)
    hashes = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for folder in
              ('src/dsh_simulation_agent/p3', 'src/dsh_simulation_agent/p4', *(['src/dsh_simulation_agent/p5'] if namespace == 'p5' else []), 'plugins/' + profile_directory) for p in (root / folder).rglob('*')
              if p.is_file() and '__pycache__' not in p.parts}
    hashes['staged-agent.mjs'] = hashlib.sha256((runtime_root / 'services/dsh-bridge/agent.mjs').read_bytes()).hexdigest()
    code = hashlib.sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()
    app.state.route.update(effective_profile=profile_directory, p3_code_sha256=code,
                           permissions='TASK_OWNED_DEVELOPMENT_ONLY', P26='NOT_RELEASED_EVIDENCE_EXCEPTION')
    (Path(evidence) / 'code-manifest.json').write_text(json.dumps({'files': hashes, 'code_sha256': code,
        'effective_native_patch_sha256': hashlib.sha256((runtime_root / 'p5-native-context.patch.json').read_bytes()).hexdigest() if namespace == 'p5' else None,
        'native_agent_loop_unchanged': True, 'native_patch_sha256': hashlib.sha256((root / 'plugins/simulation-agent/p25-context.patch.yml').read_bytes()).hexdigest()}, indent=2), encoding='utf-8')
    # The reused P1 compatibility selector must not mislabel the P3 filesystem tools read-only.
    app.router.routes[:] = [route for route in app.router.routes if getattr(route, 'path', None) != '/api/agent-v1/runtime']

    @app.get('/api/agent-v1/runtime')
    async def runtime():
        return {'enabled': True, 'read_only': False, 'route': app.state.route,
                'development_execution': 'APPCONTAINER_TEST_ONLY', 'production_write': False,
                'solver_contacted': getattr(tools, 'gateway', None) is not None,
                'production_enabled': False, 'binding': tools.binding()}

    @app.post('/internal/p3/model-budget')
    async def budget(request: Request):
        owner = next((bridge for bridge in app.state.bridges.values() if hmac.compare_digest(
            request.headers.get('authorization', ''), 'Bearer ' + bridge.token)), None)
        if owner is None: raise HTTPException(403, 'MODEL_BUDGET_IDENTITY_REJECTED')
        task = owner.task['id']
        receipt = tools.model_budget(task, bool(app.state.store.task(task)['stopped']))
        app.state.store.event(task, 'p3.model_budget', receipt)
        return receipt

    return app
