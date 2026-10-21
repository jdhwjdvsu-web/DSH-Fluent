"""Ask only this private preview instance to exit through its own lifespan."""
import argparse
import json
from pathlib import Path
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--workspace', type=Path, default=ROOT / 'workspace/ui-v05/preview-v050')
args = parser.parse_args()
config = json.loads((args.workspace / '.local-launch.json').read_text(encoding='utf-8'))
request = urllib.request.Request(f"http://127.0.0.1:{config['port']}/internal/ui-shutdown", method='POST',
    headers={'authorization': 'Bearer ' + config['admin']})
with urllib.request.urlopen(request, timeout=5) as response:
    result = json.load(response)
if not result.get('owned_server_exit_requested'):
    raise SystemExit('OWNED_SERVER_SHUTDOWN_NOT_ACKNOWLEDGED')
print('Owned preview exit requested. This does not stop any Fluent Job or other service.')
