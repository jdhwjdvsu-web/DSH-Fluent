"""Build the bundled, hash-verified maintained source. Never fetch upstream Git."""
import argparse
import os
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--build',action='store_true')
parser.add_argument('--offline',action='store_true',help='Require a previously populated package cache')
parser.add_argument('--store-dir',type=Path)
args=parser.parse_args()

# Git may normalize native text via its own .gitattributes. Restore only
# canonical-equivalent reviewed dependency metadata; never overwrite edits.
import hashlib
import json
security=ROOT/'config/dsh/security/release-01b'
if hashlib.sha256((security/'manifest.json').read_bytes()).hexdigest()!='3105d9ae1e983b59105b95c21179bb1b452fe57a72d7620f75d9300266166631':
    raise SystemExit('DSH_SECURITY_DESCRIPTOR_CHANGED')
if hashlib.sha256((ROOT/'config/dsh/runtime-source.json').read_bytes()).hexdigest()!='104ee2ff7f6c503202ca4a57465b76b339352adc1add74dcd010965dac134173':
    raise SystemExit('DSH_SOURCE_DESCRIPTOR_CHANGED')
descriptor=json.loads((security/'manifest.json').read_text(encoding='utf-8'))
source=json.loads((ROOT/'config/dsh/runtime-source.json').read_text(encoding='utf-8'))
for name in ('pnpm-lock.yaml','pnpm-workspace.yaml'):
    payload=(security/name).read_bytes()
    if hashlib.sha256(payload).hexdigest()!=descriptor['files'][name] or source['files'][name]!=descriptor['files'][name]:
        raise SystemExit('DSH_SECURITY_PAYLOAD_CHANGED')
    target=ROOT/'vendor/deepseek-harness'/name
    if target.resolve()!=target.absolute() or target.is_symlink():
        raise SystemExit('DSH_REDIRECTED_METADATA')
    current=target.read_bytes()
    if current!=payload:
        if current.replace(b'\r\n',b'\n')!=payload.replace(b'\r\n',b'\n'):
            raise SystemExit('DSH_SECURITY_METADATA_EDITED_NOT_NORMALIZATION')
        target.write_bytes(payload)

def run(*cmd,cwd=ROOT,env=None):
    subprocess.run([str(x) for x in cmd],cwd=cwd,env=env,check=True)
run('node','--input-type=module','-e',"import {verifyCheckout} from './services/dsh-bridge/runtime.mjs';verifyCheckout();console.log('MAINTAINED_SOURCE_VERIFIED')")
if args.build:
    assert subprocess.check_output(['node','--version'],text=True).strip()=='v24.16.0','NODE_VERSION_MISMATCH'
    pnpm=ROOT/'tools/node_modules/pnpm/bin/pnpm.cjs'
    if not pnpm.is_file():raise SystemExit('RUN_NPM_CI_IN_TOOLS_FIRST')
    assert subprocess.check_output(['node',str(pnpm),'--version'],text=True).strip()=='11.28.5','PNPM_VERSION_MISMATCH'
    env={**os.environ,'ELECTRON_SKIP_BINARY_DOWNLOAD':'1','DSH_CLIENT_COMMIT_HASH':'687f282e8625c6b8d11ff58211a90524be2e4317'}
    command=['node',pnpm,'install','--frozen-lockfile']
    if args.offline:command+=['--offline']
    if args.store_dir:command+=['--store-dir',args.store_dir,'--package-import-method=copy']
    run(*command,cwd=ROOT/'vendor/deepseek-harness',env=env)
    run('node',pnpm,'run','build',cwd=ROOT/'vendor/deepseek-harness',env=env)
    run('node',ROOT/'services/dsh-bridge/record-build.mjs')
