"""Independent native Standard + existing v0.5 UI. Offline is the default."""
import argparse,json,os,sys
from pathlib import Path
from uuid import uuid4
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
os.environ['PYTHONDONTWRITEBYTECODE']='1'
from dsh_simulation_agent.ui_v05.app import create_app
import uvicorn

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--port',type=int,default=18815)
    parser.add_argument('--qualified-child',action='store_true',help=argparse.SUPPRESS)
    parser.add_argument('--workspace',type=Path)
    parser.add_argument('--resume-current',action='store_true',help='Reuse this candidate own workspace; never an external or 18811 workspace.')
    parser.add_argument('--open',action='store_true',help='Open the owned authenticated local page after startup.')
    parser.add_argument('--online',action='store_true',help='Explicit real-provider mode; requires a legal API key already configured in this owned process.')
    parser.add_argument('--isolated',action='store_true',help='Keep runtime pointers inside this workspace; never change primary instance pointers.')
    args=parser.parse_args()
    if args.isolated and args.port in {18838,18839}:raise SystemExit('PRIMARY_PORTS_PROTECTED')
    if args.port in {18811,18812,18813}:raise SystemExit('EXISTING_18811_18812_18813_ARE_PROTECTED')
    import socket
    with socket.socket() as probe:
        try:probe.bind(('127.0.0.1',args.port))
        except OSError:raise SystemExit('PORT_ALREADY_OWNED_NO_RESTART')
    if args.qualified_child:
        candidate=json.loads((ROOT.parent/'candidate.json').read_text(encoding='utf-8'))
        if candidate['status']!='BUILDING' or not candidate.get('owner') or candidate['tests']['status']!='PASS':
            raise SystemExit('QUALIFIED_FROZEN_CANDIDATE_REQUIRED')
    if args.online:
        assets=json.loads((ROOT.parent/'runtime-assets.json').read_text(encoding='utf-8'))
        import hashlib
        qualification=json.loads(Path(assets['qualification']).read_text(encoding='utf-8'))
        def qualified_file(path):
            p=Path(path)
            return ROOT/Path(*p.parts[1:]) if not p.is_absolute() and p.parts[0]=='source' else ROOT.parent/p
        if qualification.get('status')!='PASS' or any(hashlib.sha256(qualified_file(path).read_bytes()).hexdigest()!=h for path,h in qualification['files'].items()):raise SystemExit('NATIVE_EXECUTION_SECURITY_QUALIFICATION_REQUIRED')
        from dsh_simulation_agent.credentials import load_into_environment
        load_into_environment(ROOT/'config/dsh/model.json')
    if args.online and not os.environ.get('DSH_FLUENT_API_KEY'):raise SystemExit('MODEL_CREDENTIAL_MISSING; use an owned local hidden credential launcher, never paste a key into chat.')
    if args.resume_current:
        if args.workspace:raise SystemExit('CHOOSE_WORKSPACE_OR_RESUME_CURRENT')
        retained_pointer=ROOT.parent/'instances'/(str(args.port)+'.json')
        previous=json.loads((retained_pointer if retained_pointer.exists() else ROOT.parent/'instance.json').read_text(encoding='utf-8'))
        retained=Path(previous['workspace']).resolve(strict=True)
        if previous['port'] in {18811,18812,18813} or not retained.is_relative_to((ROOT/'workspace/ui-v05').resolve()):raise SystemExit('INSTANCE_WORKSPACE_NOT_OWNED')
        if previous['fixture']!=(not args.online):raise SystemExit('PROFILE_MODE_CHANGED_NEW_WORKSPACE_REQUIRED')
        args.workspace=retained
    run=uuid4().hex[:10]
    workspace=args.workspace or ROOT/'workspace/ui-v05'/('native-'+run)
    evidence=ROOT/'evidence/ui-v05'/('native-'+run)
    app=create_app(ROOT,workspace,evidence,args.port,development=True,native_standard=True,offline_fixture=not args.online)
    # Native tools replace the custom P3 coding surface. Existing engineering
    # Tool implementations and scientific validation remain in the plugin.
    ticket=app.state.security.issue()
    receipt={'url':f'http://127.0.0.1:{args.port}/#access={ticket}','workspace':str(workspace),'port':args.port,'pid':os.getpid(),'fixture':not args.online,'profile':'simulation-agent-native-standard-v1'}
    (workspace/'launcher.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
    identity={'workspace':str(workspace),'source':str(ROOT),'code':app.state.route['ui_code_sha256'],'port':args.port,'pid':os.getpid(),'fixture':not args.online}
    if args.isolated:
        (workspace/'instance.json').write_text(json.dumps(identity,indent=2),encoding='utf8')
    else:
        (ROOT.parent/'instance.json').write_text(json.dumps(identity,indent=2),encoding='utf-8')
        (ROOT.parent/'instances').mkdir(exist_ok=True)
        (ROOT.parent/'instances'/(str(args.port)+'.json')).write_text(json.dumps(identity,indent=2),encoding='utf-8')
    server=uvicorn.Server(uvicorn.Config(app,host='127.0.0.1',port=args.port,access_log=False,timeout_graceful_shutdown=10))
    app.state.request_shutdown=lambda:setattr(server,'should_exit',True)
    print(json.dumps({'status':'NATIVE_STANDARD_READY','port':args.port,'workspace':str(workspace),'fixture':not args.online}),flush=True)
    if args.open:
        import threading,time,webbrowser,httpx
        def open_ready():
            for _ in range(30):
                try:
                    if httpx.get(f'http://127.0.0.1:{args.port}/',timeout=1,trust_env=False).status_code==200:
                        webbrowser.open(receipt['url']);return
                except httpx.HTTPError:pass
                time.sleep(.2)
        threading.Thread(target=open_ready,daemon=True).start()
    server.run()
if __name__=='__main__':main()
