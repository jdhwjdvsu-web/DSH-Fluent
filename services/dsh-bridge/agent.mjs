/** Persistent full DSH Session bridge. SDK owns exactly this task's runtime. */
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, resolve, sep } from 'node:path';
import { isDeepStrictEqual } from 'node:util';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';
import { ROOT, selectRuntime, isolatedEnvironment } from './runtime.mjs';
import { applyNetworkSettings } from './network.mjs';

export function buildProfile(taskRoot, input, runtime) {
  const env = applyNetworkSettings(isolatedEnvironment(join(taskRoot, 'runtime')));
  delete env.DSH_FLUENT_POC_KEY;
  env.DSH_FLUENT_API_KEY = process.env.DSH_FLUENT_API_KEY;
  env.SIMULATION_TOOL_TOKEN = process.env.SIMULATION_TOOL_TOKEN;
  if (!env.DSH_FLUENT_API_KEY) throw new Error('MODEL_CREDENTIAL_MISSING');
  const profileFiles = { 'simulation-agent': 'profile.json', 'simulation-agent-p2': 'p2-profile.json' };
  const selected = input.profile ?? 'simulation-agent';
  if (!Object.hasOwn(profileFiles, selected)) throw new Error('PROFILE_NOT_ALLOWED');
  const spec = JSON.parse(readFileSync(join(ROOT, 'plugins/simulation-agent', profileFiles[selected]), 'utf8'));
  const plugin = join(ROOT, 'plugins/simulation-agent/plugin.mjs');
  const c = input.connection;
  const connectionHash = createHash('sha256').update(JSON.stringify(c)).digest('hex');
  let contextRelease, contextPatch, effectiveName = spec.name;
  if (input.context_release !== undefined) {
    const requested = input.context_release;
    if (requested.id !== 'native-context-1.0.0') throw new Error('CONTEXT_RELEASE_NOT_ALLOWED');
    const raw = readFileSync(join(ROOT, 'config/dsh/releases', requested.id, 'release.json'));
    const release = JSON.parse(raw);
    if (release.id !== requested.id || release.dsh_commit !== runtime.manifest.commit || !release.profiles[selected]) {
      throw new Error('CONTEXT_RELEASE_VERSION_MISMATCH');
    }
    for (const [relative, expected] of Object.entries(release.files)) {
      const target = resolve(ROOT, relative);
      if (!target.startsWith(ROOT + sep) || createHash('sha256').update(readFileSync(target)).digest('hex') !== expected) {
        throw new Error('CONTEXT_RELEASE_FILE_CHANGED');
      }
    }
    if (!isDeepStrictEqual(c, JSON.parse(readFileSync(join(ROOT, release.connection_file), 'utf8')))) {
      throw new Error('CONTEXT_RELEASE_ROUTE_CHANGED');
    }
    effectiveName = release.profiles[selected];
    contextRelease = { id: release.id, manifest_sha256: createHash('sha256').update(raw).digest('hex'),
      patch_sha256: release.files[release.context_patch], effective_profile: effectiveName };
    if (!isDeepStrictEqual(contextRelease, requested)) throw new Error('CONTEXT_RELEASE_CHANGED');
    contextPatch = readFileSync(join(ROOT, release.context_patch));
    const homePatch = join(env.DSH_HOME, 'cordis.patch.yml');
    if (existsSync(homePatch) && !readFileSync(homePatch).equals(contextPatch)) throw new Error('CONTEXT_PATCH_DRIFT');
  }
  const pluginHash = createHash('sha256').update(readFileSync(plugin)).update(JSON.stringify(spec)).digest('hex');
  const identity = { commit: runtime.manifest.commit,
    runtime_source_sha256: runtime.manifest.source_manifest_sha256, profile: effectiveName,
    dependency_security_id: runtime.manifest.security_id,
    dependency_security_sha256: runtime.manifest.security_manifest_sha256,
    connection_sha256: connectionHash, plugin_sha256: pluginHash,
    bridge_sha256: createHash('sha256').update(readFileSync(new URL(import.meta.url))).digest('hex'),
    tools_sha256: createHash('sha256').update(JSON.stringify(input.tools)).digest('hex') };
  if (input.dependency_security_sha256 !== undefined && input.dependency_security_sha256 !== runtime.manifest.security_manifest_sha256) {
    throw new Error('SESSION_DEPENDENCY_SECURITY_CHANGED');
  }
  if (contextRelease) identity.context_release = contextRelease;
  const identityFile = join(taskRoot, 'profile-identity.json');
  if (existsSync(identityFile) && JSON.stringify(JSON.parse(readFileSync(identityFile, 'utf8'))) !== JSON.stringify(identity)) {
    throw new Error('SESSION_PROFILE_OR_ROUTE_CHANGED');
  }
  for (const path of [env.HOME, env.APPDATA, env.LOCALAPPDATA, env.TEMP, env.DSH_HOME, env.DSH_AGENTS_HOME,
    join(taskRoot, 'invocation'), join(taskRoot, 'workspace')]) mkdirSync(path, { recursive: true });
  writeFileSync(identityFile, JSON.stringify(identity));
  if (contextPatch) writeFileSync(join(env.DSH_HOME, 'cordis.patch.yml'), contextPatch);
  const profile = join(env.DSH_HOME, 'profiles', effectiveName);
  mkdirSync(profile, { recursive: true });
  writeFileSync(join(profile, 'package.json'), JSON.stringify({ private: true,
    dsh: { profile: { bundles: [spec.bundle] } } }));
  const retryPolicy = { mode: 'normal', maxRetries: 0 };
  const provider = c.protocol === 'deepseek-messages'
    ? [{ id: 'llm-deepseek', config: { baseURL: c.base_url, apiKeyEnv: 'DSH_FLUENT_API_KEY',
      reasoningEffort: c.reasoning_effort, maxTokens: c.max_tokens,
      streamIdleTimeoutMs: c.timeout_seconds * 1000, retryPolicy,
      models: [{ id: c.model, contextWindow: c.context_window, inputModalities: ['text'] }] } }]
    : [{ id: 'llm-deepseek', disabled: true }, { insert: [{ id: 'llm-simulation-gateway',
      name: '@deepseek-ai/dsh-llm-pi-ai', config: { providers: { [c.provider]: {
        apiKeyEnv: 'DSH_FLUENT_API_KEY', api: c.protocol, baseURL: c.base_url, compat: c.compat,
        models: [{ id: c.model, contextWindow: c.context_window, maxTokens: c.max_tokens,
          input: ['text'], reasoningEfforts: c.reasoning_levels }],
        timeoutMs: c.timeout_seconds * 1000, streamIdleTimeoutMs: c.timeout_seconds * 1000, retryPolicy,
      } } } }] }];
  writeFileSync(join(profile, 'cordis.patch.yml'), JSON.stringify([
    ...spec.disabled.map(id => ({ id, disabled: true })), ...provider,
    { id: 'system-prompt', config: { includeHarnessIdentity: false, includeRuntimeContext: false,
      personaPrefix: spec.persona } },
    { insert: [{ id: 'simulation-agent-tools', name: plugin, config: {
      endpoint: input.tool_endpoint, tools: input.tools, timeoutMs: input.tool_timeout_ms ?? 5000 } }] },
  ], null, 2));
  return { env, identity, name: effectiveName };
}

async function main() {
  const taskRoot = process.argv[2];
  const input = JSON.parse(readFileSync(join(taskRoot, 'bridge-input.json'), 'utf8'));
  const runtime = selectRuntime();
  const { DeepSeekHarness } = await import(pathToFileURL(runtime.sdk).href);
  const { env, identity, name } = buildProfile(taskRoot, input, runtime);
  const send = value => process.stdout.write(JSON.stringify(value) + '\n');
  const harness = new DeepSeekHarness({ dshBin: runtime.cli, profile: name, env, dshHome: env.DSH_HOME,
    processCwd: join(taskRoot, 'invocation'), cwd: join(taskRoot, 'workspace'),
    provider: input.connection.provider, model: input.connection.model,
    maxTokens: input.connection.max_tokens, requestTimeoutMs: 600000,
    initializeTimeoutMs: 25000, shutdownTimeoutMs: 4000 });
  let subscription, lines, closing = false;
  // session/wait orders wire notifications before its response, but the SDK
  // subscription's async consumer can lag behind the response promise.
  let terminalGeneration = 0;
  const terminalWaiters = new Set();
  const waitForTerminal = generation => {
    if (terminalGeneration > generation) return Promise.resolve();
    return new Promise((resolve, reject) => {
      const done = () => { clearTimeout(timer); terminalWaiters.delete(done); resolve(); };
      const timer = setTimeout(() => {
        terminalWaiters.delete(done);
        const error = new Error('Native turn terminal notification was not forwarded');
        error.name = 'SESSION_TERMINAL_EVENT_MISSING'; reject(error);
      }, 10000);
      terminalWaiters.add(done);
    });
  };
  try {
    await harness.start(); // SDK checks the exact provider/model route before accepting prompts.
    subscription = harness.client.subscribe(n => n.params.sessionId === input.session_id);
    const pump = (async () => {
      try {
        for await (const notification of subscription) {
          send({ kind: 'notification', notification });
          if (notification.method === 'session.event' && notification.params.event.type === 'turn/end') {
            terminalGeneration += 1;
            for (const done of [...terminalWaiters]) done();
          }
        }
      } catch (error) {
        if (!closing) {
          send({ kind: 'runtime_error', code: error.name ?? 'TRANSPORT_CLOSED' });
          closing = true;
          lines?.close();
          await harness.close();
          process.stdin.destroy();
        }
      }
    })();
    const marker = join(taskRoot, 'session-created.json');
    if (existsSync(marker)) {
      await harness.resumeSession(input.session_id);
      send({ kind: 'resumed', session_id: input.session_id });
    } else {
      // Explicitly create the durable session without a model request.
      await harness.client.getWorkingDirectory(input.session_id);
      writeFileSync(marker, JSON.stringify({ session_id: input.session_id }));
    }
    send({ kind: 'ready', identity, session_id: input.session_id, node_pid: process.pid });
    lines = createInterface({ input: process.stdin, crlfDelay: Infinity });
    for await (const line of lines) {
      let command;
      try {
        command = JSON.parse(line);
        if (command.method === 'shutdown') break;
        if (command.method !== 'prompt' || typeof command.text !== 'string') throw new Error('INVALID_COMMAND');
        const beforeTerminal = terminalGeneration;
        const receipt = await harness.client.prompt(input.session_id,
          [{ type: 'text', text: command.text }]);
        send({ kind: 'receipt', id: command.id, receipt });
        await harness.client.request('session/wait', { sessionId: input.session_id });
        await waitForTerminal(beforeTerminal);
        send({ kind: 'idle', id: command.id, agent_idle: true, solver_completed: false });
      } catch (error) {
        send({ kind: 'error', id: command?.id, code: error.name ?? 'BRIDGE_ERROR' });
      }
    }
    closing = true;
    await harness.close();
    subscription.close();
    await pump;
  } finally {
    closing = true;
    subscription?.close();
    await harness.close();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(error => { process.stderr.write(JSON.stringify({ code: /^[A-Z_]+$/.test(error.message)
    ? error.message : error.name ?? 'BRIDGE_FAILED' }) + '\n'); process.exitCode = 1; });
}
