"""Read-only environment check. Never opens Fluent or sends a model request."""
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
def version(command):
    try:
        return subprocess.check_output(command,text=True,stderr=subprocess.DEVNULL,timeout=10).strip()
    except (OSError,subprocess.SubprocessError):
        return None
def package(name):
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return None

if __name__=='__main__':
    checks={'python':'.'.join(map(str,sys.version_info[:3])),
            'node':version(['node','--version']),
            'model_key_present':bool(os.environ.get('DSH_FLUENT_API_KEY')),
            'model_route_present':(ROOT/'config/dsh/model.json').is_file(),
            'web_build_present':(ROOT/'apps/web/dist/index.html').is_file(),
            'dsh_build_receipt_present':(ROOT/'config/dsh/build-manifest.json').is_file(),
            'fluent_command_on_path':bool(shutil.which('fluent')),
            'pyfluent_version':package('ansys-fluent-core'),
            'fastmcp_version':package('fastmcp'),
            'fluent_connection':'NOT_PROBED',
            'execution_enabled':False}
    checks['required_toolchain_match']=checks['python']=='3.13.13' and checks['node']=='v24.16.0'
    print(json.dumps(checks,indent=2))
    raise SystemExit(0 if checks['required_toolchain_match'] else 1)

