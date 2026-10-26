/** Project-owned proxy settings for Node; loopback SDK/plugin traffic stays local. */
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import { isAbsolute, join, relative, resolve, sep } from 'node:path';
import { createHash } from 'node:crypto';
import { ROOT } from './runtime.mjs';

// This descriptor is supplied by the trusted launcher, outside Agent source.
// Candidate launch already carries runtime-assets.json unchanged to its child.
export function selectNetworkSettings(assets, root = ROOT) {
  const descriptor = assets.trusted_network;
  if (descriptor === undefined) {
    const path = join(root, 'config/dsh/network.json');
    return { root, sha256: existsSync(path) ? hash(readFileSync(path)) : null };
  }
  if (!descriptor || typeof descriptor !== 'object'
      || Object.keys(descriptor).sort().join(',') !== 'root,sha256'
      || typeof descriptor.root !== 'string' || !isAbsolute(descriptor.root)
      || typeof descriptor.sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(descriptor.sha256)) {
    throw new Error('TRUSTED_NETWORK_DESCRIPTOR_INVALID');
  }
  const trustedRoot = resolve(descriptor.root);
  const inside = parent => {
    const path = relative(resolve(parent), trustedRoot);
    return path === '' || (path !== '..' && !path.startsWith('..'+sep) && !isAbsolute(path));
  };
  if (inside(root) || inside(resolve(root, '../dev'))) {
    throw new Error('TRUSTED_NETWORK_MUST_BE_OUTSIDE_AGENT_SOURCE');
  }
  const path = join(trustedRoot, 'config/dsh/network.json');
  if (!existsSync(path)) throw new Error('TRUSTED_NETWORK_SETTINGS_MISSING');
  const canonical = value => process.platform === 'win32' ? value.toLowerCase() : value;
  if (canonical(realpathSync(path)) !== canonical(resolve(path))) {
    throw new Error('TRUSTED_NETWORK_REPARSE_FORBIDDEN');
  }
  return { root: trustedRoot, sha256: descriptor.sha256 };
}

const hash = bytes => createHash('sha256').update(bytes).digest('hex');

export function applyNetworkSettings(environment, root = ROOT, expectedSha256 = null) {
  const path = join(root, 'config/dsh/network.json');
  if (!existsSync(path)) {
    if (expectedSha256) throw new Error('TRUSTED_NETWORK_SETTINGS_MISSING');
    return environment;
  }
  const bytes = readFileSync(path);
  if (expectedSha256 && hash(bytes) !== expectedSha256) throw new Error('TRUSTED_NETWORK_IDENTITY_CHANGED');
  const settings = JSON.parse(bytes.toString('utf8'));
  if (!settings || typeof settings !== 'object' || Object.keys(settings).some(key => key !== 'proxy_url')) {
    throw new Error('Invalid project network settings');
  }
  const proxy = new URL(settings.proxy_url);
  if (!['http:', 'https:'].includes(proxy.protocol) || !proxy.hostname || proxy.username || proxy.password
    || proxy.search || proxy.hash || proxy.pathname !== '/') throw new Error('Invalid project proxy URL');
  return { ...environment, HTTP_PROXY: proxy.href, HTTPS_PROXY: proxy.href,
    NO_PROXY: 'localhost,127.0.0.1,::1', NODE_USE_ENV_PROXY: '1' };
}
