"""Native DSH security stays intact; custom Fluent permissions are absent."""
from pathlib import Path

def test_native_security_policy_and_autonomous_fluent_prompt():
 root=Path(__file__).resolve().parents[2]
 bridge=(root/'services/dsh-bridge/native-standard.mjs').read_text(encoding='utf-8')
 assert "{id:'approval',config:{policy:'ask'}}" in bridge
 assert "mode:'workspace-write'" in bridge
 assert 'retain separate R/D/E gates' not in bridge
 assert 'compute budgets and real-result checks' in bridge
 assert not (root/'src/dsh_simulation_agent/capability_unlock/authorization.py').exists()
