"""Apply an independently tested platform build to the existing data directory.

Maintenance CLI only. Native Session/profile identities are never rewritten.
"""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import socket
import sqlite3
import sys
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from dsh_simulation_agent.ui_v05.app import runtime_manifest
from dsh_simulation_agent.ui_v05.source_changes import files,fingerprint


def validate(receipt,root,workspace):
    if receipt.get('status')!='PASS' or receipt.get('source_sha256')!=fingerprint(files(root)):
        raise ValueError('INDEPENDENT_RELEASE_SOURCE_MISMATCH')
    if Path(receipt['workspace']).resolve()!=workspace.resolve():raise ValueError('RELEASE_WORKSPACE_MISMATCH')
    identity=workspace/'runtime-identity.json'
    actual=hashlib.sha256(identity.read_bytes()).hexdigest()
    if actual!=receipt['previous_build_sha256']:raise ValueError('RELEASE_BASE_BUILD_CHANGED')
    for report,expected in receipt['test_reports'].items():
        path=Path(report)
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected:raise ValueError('RELEASE_TEST_REPORT_CHANGED')
        suite=ET.parse(path).getroot()
        rows=[suite] if suite.tag=='testsuite' else list(suite)
        if (not rows or sum(int(x.get('tests',0))-int(x.get('skipped',0)) for x in rows)<=0
                or any(int(x.get('errors',0)) or int(x.get('failures',0)) for x in rows)):
            raise ValueError('RELEASE_TESTS_NOT_PASSING')
    if not receipt['test_reports']:raise ValueError('RELEASE_TEST_REPORT_REQUIRED')
    return actual


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--qualification',type=Path,required=True)
    args=parser.parse_args();receipt=json.loads(args.qualification.read_text(encoding='utf-8'))
    assets=json.loads((ROOT.parent/'runtime-assets.json').read_text(encoding='utf-8'));work=Path(assets['primary_workspace'])
    previous=validate(receipt,ROOT,work)
    for port in (18838,18839):
        with socket.socket() as s:
            if s.connect_ex(('127.0.0.1',port))==0:raise ValueError('RELEASE_REQUIRES_IDLE_SERVICE_SHUTDOWN')
    with sqlite3.connect((work/'agent/simulation_agent.sqlite3').as_uri()+'?mode=ro',uri=True) as db:
        if db.execute("select 1 from messages where status in ('running','queued','enqueued')").fetchone():
            raise ValueError('ACTIVE_TASK_PRESERVED')
    directory=work/'platform-releases'/previous;directory.mkdir(parents=True,exist_ok=False)
    shutil.copy2(work/'runtime-identity.json',directory/'previous-build.json')
    shutil.copy2(args.qualification,directory/'qualification.json')
    manifest=runtime_manifest(ROOT,True,True)
    identity={'files':manifest,'code_sha256':fingerprint(manifest),
        'bridge_sha256':hashlib.sha256((ROOT/'services/dsh-bridge/native-standard.mjs').read_bytes()).hexdigest(),
        'native_patch_sha256':hashlib.sha256((ROOT/'plugins/simulation-agent/p25-context.patch.yml').read_bytes()).hexdigest(),
        'native_loop_unchanged':True,'qualified_platform_release':str(directory)}
    (work/'runtime-identity.json').write_text(json.dumps(identity,indent=2),encoding='utf-8')
    shutil.copy2(args.qualification,ROOT.parent/'primary-release.json')
    print(json.dumps({'platform_build':identity['code_sha256'],'same_workspace':str(work),
        'database_moved_or_copied':False,'native_session_fingerprints_modified':False}))


if __name__=='__main__':main()
