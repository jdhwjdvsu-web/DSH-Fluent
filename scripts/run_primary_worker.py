"""Existing persistent Worker for the primary instance; no solver is launched."""
import os
import json
from pathlib import Path
import runpy
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
# Resource ceiling; each compiled campaign carries its own smaller compute budget.
os.environ['DSH_FLUENT_TRIAL_BUDGET'] = '101'
os.environ['DSH_FLUENT_TRIAL_TIMEOUT_SECONDS'] = '7200'
os.environ['DSH_FLUENT_CAMPAIGN_TIMEOUT_SECONDS'] = '21600'
assets_path=ROOT.parent/'runtime-assets.json'
assets=json.loads(assets_path.read_text(encoding='utf-8')) if assets_path.is_file() else {}
sys.argv = ['dsh_fluent_worker.mcp_server', '--host', '127.0.0.1', '--port', '18839',
            '--jobs-root', str(assets.get('primary_jobs_root',ROOT.parent/'jobs-autonomous'))]
runpy.run_module('dsh_fluent_worker.mcp_server', run_name='__main__')
