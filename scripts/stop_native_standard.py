"""Stop only the independently owned native Standard instance."""
from pathlib import Path
import json
import httpx
root=Path(__file__).resolve().parents[2]
instance=json.loads((root/'instance.json').read_text(encoding='utf-8'))
if instance['port'] in {18811,18812}:raise SystemExit('EXISTING_18811_18812_ARE_PROTECTED')
workspace=Path(instance['workspace']).resolve(strict=True)
if not workspace.is_relative_to(root/'source/workspace/ui-v05'):raise SystemExit('INSTANCE_WORKSPACE_NOT_OWNED')
admin=json.loads((workspace/'.local-launch.json').read_text(encoding='utf-8'))
response=httpx.post(f"http://127.0.0.1:{instance['port']}/internal/ui-shutdown",headers={'authorization':'Bearer '+admin['admin']},timeout=5,trust_env=False)
response.raise_for_status()
print('OWNED_NATIVE_STANDARD_SHUTDOWN_REQUESTED; external services untouched')
