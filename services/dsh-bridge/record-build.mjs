/** Record hashes only after a successful local upstream build. */
import { execFileSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { ROOT, UPSTREAM, ARTIFACTS, digest, verifyCheckout } from './runtime.mjs';

const checkout = join(ROOT, 'vendor/deepseek-harness');
const commit = execFileSync('git', ['rev-parse', 'HEAD'], { cwd: checkout, encoding: 'utf8' }).trim();
if (commit !== UPSTREAM) throw new Error('Upstream checkout moved; review the pinned version first');
const version = JSON.parse(readFileSync(join(checkout, 'package.json'), 'utf8')).version;
const verified = verifyCheckout();
const manifest = { commit, version, node: process.version, createdAt: new Date().toISOString(),
  security_id: verified.descriptor.id, security_manifest_sha256: verified.security_manifest_sha256,
  sha256: Object.fromEntries(ARTIFACTS.map(path => [path, digest(join(checkout, path))])) };
mkdirSync(join(ROOT, 'config/dsh'), { recursive: true });
writeFileSync(join(ROOT, 'config/dsh/build-manifest.json'), JSON.stringify(manifest, null, 2) + '\n');
console.log(JSON.stringify({ commit, version, artifacts: ARTIFACTS.length }));
