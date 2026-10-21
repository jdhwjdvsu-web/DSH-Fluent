"""Verify the explicit source manifest; never glob-export private state."""
import hashlib
import json
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]
def audit():
    m=json.loads((ROOT/'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))
    errors=[]
    for name,h in m['files'].items():
        p=ROOT/name
        if not p.resolve().is_relative_to(ROOT.resolve()) or p.is_symlink() or not p.is_file():
            errors.append({'file':name,'reason':'MISSING_OR_REDIRECTED'})
        elif hashlib.sha256(p.read_bytes()).hexdigest() not in [h,*m.get('git_normalization_variants',{}).get(name,[])]:
            errors.append({'file':name,'reason':'CONTENT_CHANGED'})
    if (ROOT/'.git').is_dir():
        tracked=subprocess.check_output(['git','ls-files','-z'],cwd=ROOT).decode().strip(chr(0)).split(chr(0))
        errors += [{'file':x,'reason':'TRACKED_OUTSIDE_MANIFEST'} for x in set(tracked)-set(m['files'])-{'SOURCE_MANIFEST.json'} if x]
    return {'status':'FAIL' if errors else 'PASS','files':len(m['files']),'errors':errors,'note':'Integrity check is not a secret scanner; run independent secret audit before publishing.'}
if __name__=='__main__':
    result=audit();print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(result['status']!='PASS')
