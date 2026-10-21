/** Explicit source-built DSH selection and isolated child environment. */
import { createHash } from 'node:crypto';
import { existsSync, readFileSync, realpathSync, lstatSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

export const ROOT = resolve(dirname(fileURLToPath(import.meta.url)), '../..');
export const UPSTREAM = '687f282e8625c6b8d11ff58211a90524be2e4317';
export const ARTIFACTS = [
  'apps/cli/lib/bin.js', 'packages/sdk/client/lib/index.js',
  'packages/sdk/server/lib/index.js', 'packages/mcp/mcp-client/lib/index.js',
  'pnpm-lock.yaml',
  'pnpm-workspace.yaml',
];
export const digest = path => createHash('sha256').update(readFileSync(path)).digest('hex');

/** Verify the reviewed dependency overlay and reject changes to native DSH source. */
export function verifyCheckout(root = ROOT) {
  const checkout = join(root, 'vendor/deepseek-harness');
  const sourceManifestPath = join(root, 'config/dsh/runtime-source.json');
  if (digest(sourceManifestPath) !== '104ee2ff7f6c503202ca4a57465b76b339352adc1add74dcd010965dac134173') throw new Error('DSH maintained source manifest changed');
  const source = JSON.parse(readFileSync(sourceManifestPath, 'utf8'));
  if (source.upstream_sha !== UPSTREAM || source.upstream_tree !== 'f127f0f96a815eac4dea336a2ae0d9cd0f2aa82d' || source.schema !== 1) throw new Error('DSH source identity mismatch');
  for (const [relative, expected] of Object.entries(source.files)) {
    if (!relative || relative.includes('\\\\') || relative.split('/').some(p => !p || p === '.' || p === '..') || relative.includes(':')) throw new Error('Unsafe native source path');
    const path = join(checkout, relative);
    if (lstatSync(path).isSymbolicLink() || resolve(realpathSync(path)).toLowerCase() !== resolve(path).toLowerCase() || digest(path) !== expected) throw new Error('Unexpected DSH native source modification: ' + relative);
  }
  const directory = join(root, 'config/dsh/security/release-01b');
  const descriptor = JSON.parse(readFileSync(join(directory, 'manifest.json'), 'utf8'));
  if (descriptor.upstream !== UPSTREAM || descriptor.id !== 'release-01b-security-1') throw new Error('DSH security overlay identity mismatch');
  const allowed = ['pnpm-lock.yaml', 'pnpm-workspace.yaml'];
  if (JSON.stringify(Object.keys(descriptor.files).sort()) !== JSON.stringify(allowed)) throw new Error('Unexpected security overlay files');
  for (const name of allowed) {
    if (digest(join(directory, name)) !== descriptor.files[name] || digest(join(checkout, name)) !== descriptor.files[name]) {
      throw new Error('DSH security overlay changed: ' + name);
    }
  }
  return {checkout, descriptor, source_manifest_sha256:digest(sourceManifestPath),
    security_manifest_sha256:digest(join(directory, 'manifest.json'))};
}

/** Reject missing, redirected, version-mismatched, or changed local artifacts. */
export function selectRuntime(root = ROOT) {
  const { checkout, descriptor, security_manifest_sha256, source_manifest_sha256 } = verifyCheckout(root);
  const manifest = JSON.parse(readFileSync(join(root, 'config/dsh/build-manifest.json'), 'utf8'));
  if (process.version !== 'v24.16.0') throw new Error('Pinned Node 24.16.0 required');
  if (manifest.commit !== UPSTREAM) throw new Error('Unexpected upstream commit in build manifest');
  if (manifest.security_id !== descriptor.id || manifest.security_manifest_sha256 !== security_manifest_sha256) throw new Error('DSH build security identity mismatch');
  if (manifest.source_manifest_sha256 !== source_manifest_sha256) throw new Error('DSH build source identity mismatch');
  for (const relative of ARTIFACTS) {
    const path = join(checkout, relative);
    if (!existsSync(path)) throw new Error(`Required local DSH artifact is missing: ${relative}; no fallback`);
    const actual = realpathSync(path);
    if (resolve(actual).toLowerCase() !== resolve(path).toLowerCase()) {
      throw new Error(`DSH artifact redirected outside its expected path: ${relative}`);
    }
    if (digest(path) !== manifest.sha256[relative]) throw new Error(`DSH artifact changed: ${relative}; rebuild manifest`);
  }
  for (const relative of ['package.json', 'apps/cli/package.json', 'packages/sdk/client/package.json']) {
    const version = JSON.parse(readFileSync(join(checkout, relative), 'utf8')).version;
    if (version !== manifest.version) throw new Error(`DSH version mismatch: ${relative}`);
  }
  return { checkout, manifest, cli: join(checkout, ARTIFACTS[0]), sdk: join(checkout, ARTIFACTS[1]) };
}

/** Allow only OS startup variables; all DSH, Python and model configuration is explicit. */
export function isolatedEnvironment(runRoot, parent = process.env) {
  const env = {};
  for (const key of ['SystemRoot', 'WINDIR', 'COMSPEC', 'PATHEXT']) {
    const hit = Object.keys(parent).find(item => item.toLowerCase() === key.toLowerCase());
    if (hit) env[key] = parent[hit];
  }
  return {
    ...env,
    PATH: [dirname(process.execPath), join(env.SystemRoot ?? 'C:/Windows', 'System32')].join(';'),
    HOME: join(runRoot, 'user'), USERPROFILE: join(runRoot, 'user'),
    APPDATA: join(runRoot, 'user/AppData/Roaming'), LOCALAPPDATA: join(runRoot, 'user/AppData/Local'),
    TEMP: join(runRoot, 'tmp'), TMP: join(runRoot, 'tmp'),
    DSH_HOME: join(runRoot, 'dsh-home'), DSH_AGENTS_HOME: join(runRoot, 'agents-home'),
    PYTHONUTF8: '1', PYTHONDONTWRITEBYTECODE: '1',
    DSH_FLUENT_POC_KEY: 'offline-fixture-only',
  };
}
