"""Independent development entry. Preview default and production processes stay unchanged."""
import argparse
import json
import os
from pathlib import Path
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
os.environ['PYTHONDONTWRITEBYTECODE']='1'
from dsh_simulation_agent.credentials import load_into_environment
from dsh_simulation_agent.ui_v05.app import create_app
import uvicorn


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=18807)
    parser.add_argument('--workspace',type=Path)
    parser.add_argument('--evidence',type=Path)
    parser.add_argument('--skip-development',action='store_true')
    args=parser.parse_args()
    run=uuid4().hex[:12]
    workspace=args.workspace or ROOT/'workspace/ui-v05'/('unlock-'+run)
    evidence=args.evidence or ROOT/'evidence/ui-v05'/('unlock-'+run)
    # This explicitly selected private development entry reuses the user's already
    # authorized route-bound Windows credential loader; the preview keeps env-only.
    import importlib.util
    credential_path=Path('D:/dsh-fluent/src/dsh_simulation_agent/credentials.py')
    credential_spec=importlib.util.spec_from_file_location('private_development_credentials',credential_path)
    credentials=importlib.util.module_from_spec(credential_spec);credential_spec.loader.exec_module(credentials)
    credentials.load_into_environment(ROOT/'config/dsh/model.json')
    app=create_app(ROOT,workspace,evidence,args.port,development=True)
    security=app.state.capability.setup_development() if not args.skip_development else None
    ticket=app.state.security.issue()
    # Local launcher receipt is ACL-protected and not part of public evidence.
    receipt={'url':f'http://127.0.0.1:{args.port}/#access={ticket}', 'workspace':str(workspace),
             'evidence':str(evidence),'port':args.port,'security':security,'pid':os.getpid()}
    (workspace/'launcher.json').write_text(json.dumps(receipt,indent=2))
    pointer='latest-development.json' if args.port==18810 else f'latest-development-{args.port}.json'
    (ROOT/'workspace'/pointer).write_text(json.dumps({'workspace':str(workspace),'port':args.port}))
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,access_log=False))
    app.state.request_shutdown=lambda:setattr(server,'should_exit',True)
    print(json.dumps({'status':'DEVELOPMENT_READY','port':args.port,'workspace':str(workspace),'security':security}),flush=True)
    server.run()


if __name__=='__main__':main()
