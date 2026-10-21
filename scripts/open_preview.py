"""Issue a one-time launch ticket using the current user's private instance file."""
import argparse
import json
from pathlib import Path
import urllib.request
import webbrowser

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--workspace', type=Path, default=ROOT / 'workspace/ui-v05/preview-v050')
args = parser.parse_args()
config = json.loads((args.workspace / '.local-launch.json').read_text(encoding='utf-8'))
base = f"http://127.0.0.1:{config['port']}"
request = urllib.request.Request(base + '/internal/ui-ticket', method='POST',
    headers={'authorization': 'Bearer ' + config['admin']})
with urllib.request.urlopen(request, timeout=5) as response:
    ticket = json.load(response)['ticket']
webbrowser.open(base + '/#access=' + ticket)
print('Opened an authenticated local preview. No model API key was read.')
