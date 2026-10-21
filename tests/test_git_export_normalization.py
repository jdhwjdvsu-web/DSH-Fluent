"""A clean Git checkout must preserve the audited dependency identity."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]

def test_git_eol_normalization_restores_only_equivalent_metadata(tmp_path):
    root=tmp_path
    for name in ['scripts/bootstrap_dsh.py','config/dsh/runtime-source.json']:
        p=root/name;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(ROOT/name,p)
    shutil.copytree(ROOT/'config/dsh/security',root/'config/dsh/security')
    # Reuse the module-scoped source fixture through explicit known paths only.
    source=json.loads((ROOT/'config/dsh/runtime-source.json').read_text(encoding='utf-8'))
    for name in source['files']:
        p=root/'vendor/deepseek-harness'/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((ROOT/'vendor/deepseek-harness'/name).read_bytes())
    shutil.copytree(ROOT/'services/dsh-bridge',root/'services/dsh-bridge')
    path=root/'vendor/deepseek-harness/pnpm-workspace.yaml'
    expected=(root/'config/dsh/security/release-01b/pnpm-workspace.yaml').read_bytes()
    path.write_bytes(expected.replace(b'\r\n',b'\n'))
    result=subprocess.run([sys.executable,str(root/'scripts/bootstrap_dsh.py')],capture_output=True,text=True)
    assert result.returncode==0,result.stderr
    assert path.read_bytes()==expected
    path.write_bytes(expected+b'\n# UNAPPROVED_METADATA_EDIT\n')
    result=subprocess.run([sys.executable,str(root/'scripts/bootstrap_dsh.py')],capture_output=True,text=True)
    assert result.returncode!=0
    assert 'DSH_SECURITY_METADATA_EDITED_NOT_NORMALIZATION' in result.stderr
    assert path.read_bytes().endswith(b'# UNAPPROVED_METADATA_EDIT\n')

