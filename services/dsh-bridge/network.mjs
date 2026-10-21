/** Project-owned proxy settings for Node; loopback SDK/plugin traffic stays local. */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { ROOT } from './runtime.mjs';

export function applyNetworkSettings(environment, root = ROOT) {
  const path = join(root, 'config/dsh/network.json');
  if (!existsSync(path)) return environment;
  const settings = JSON.parse(readFileSync(path, 'utf8'));
  if (!settings || typeof settings !== 'object' || Object.keys(settings).some(key => key !== 'proxy_url')) {
    throw new Error('Invalid project network settings');
  }
  const proxy = new URL(settings.proxy_url);
  if (!['http:', 'https:'].includes(proxy.protocol) || !proxy.hostname || proxy.username || proxy.password
    || proxy.search || proxy.hash || proxy.pathname !== '/') throw new Error('Invalid project proxy URL');
  return { ...environment, HTTP_PROXY: proxy.href, HTTPS_PROXY: proxy.href,
    NO_PROXY: 'localhost,127.0.0.1,::1', NODE_USE_ENV_PROXY: '1' };
}
