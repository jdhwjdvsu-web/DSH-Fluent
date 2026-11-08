"""Owned isolated desktop entry. Each invocation opens a new blank UI Session.

No Worker, Fluent, Job, approval, primary pointer or production database writes.
"""
import argparse,json,os,shutil,socket,subprocess,sys,time
from pathlib import Path
from uuid import uuid4
import httpx,psutil

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.insert(1,str(ROOT/'scripts'))
from dsh_simulation_agent.lease import WorkspaceLease
from dsh_simulation_agent.ui_v05.source_changes import trusted_child_environment
from dsh_simulation_agent.ui_v05.history_archive import capture


def occupied(port):
    with socket.socket() as sock:return sock.connect_ex(('127.0.0.1',port))==0


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port',type=int,default=18848)
    parser.add_argument('--debug-port',type=int,default=18849)
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    protected={18811,18812,18813,18838,18839}
    if (args.port in protected or args.debug_port in protected or args.debug_port==args.port
            or not 1024<=args.port<=65535 or not 1024<=args.debug_port<=65535):raise ValueError('PROTECTED_OR_DUPLICATE_PORT')
    workspace=ROOT/'workspace/ui-v05'/('desktop-'+str(args.port))
    workspace.mkdir(parents=True,exist_ok=True)
    lock=WorkspaceLease(workspace);lock.path=workspace/'desktop-launch.lock'
    for attempt in range(400):
        try:lock.acquire();break
        except RuntimeError as error:
            if str(error)!='P1_WORKSPACE_ALREADY_OWNED' or attempt==399:raise
            time.sleep(.1)
    try:
        assets=json.loads((ROOT.parent/'runtime-assets.json').read_text(encoding='utf8'))
        configuration=ROOT/'config/dsh/model.json'
        if not configuration.exists():shutil.copy2(Path(assets['primary_source'])/'config/dsh/model.json',configuration)
        if not (workspace/'history-archive/index.json').exists():
            owner=capture(assets['primary_workspace'],assets['primary_jobs_root'],workspace/'history-archive')
        else:owner=json.loads((workspace/'history-archive/index.json').read_text(encoding='utf8'))['owner_id']
        from stage_visible_history import stage
        stage(assets['primary_workspace'],workspace/'history-archive')
        command=[assets['platform_python'],'-I','-B','-X','utf8',str(ROOT/'scripts/start_native_standard.py'),'--port',str(args.port),'--workspace',str(workspace),'--online','--isolated']
        runtime=workspace/'desktop-runtime.json'
        if occupied(args.port):
            record=json.loads(runtime.read_text());process=psutil.Process(record['pid'])
            if record['command']!=command or abs(process.create_time()-record['create_time'])>.01 or process.cmdline()!=command:raise ValueError('PORT_OWNED_BY_ANOTHER_PROCESS')
        else:
            # Listening may stop before graceful SSE/Agent shutdown releases
            # the workspace lease. Wait for our exact old web process to exit;
            # never race a new server against it or terminate an unknown PID.
            if runtime.exists():
                previous=json.loads(runtime.read_text())
                try:
                    old=psutil.Process(previous['pid'])
                    if (previous['command']==command and abs(old.create_time()-previous['create_time'])<.01
                            and old.cmdline()==command):old.wait(timeout=35)
                except psutil.NoSuchProcess:pass
            environment=trusted_child_environment();environment['PYTHONDONTWRITEBYTECODE']='1'
            with (workspace/'web.stdout.log').open('ab') as out,(workspace/'web.stderr.log').open('ab') as err:
                child=subprocess.Popen(command,cwd=ROOT,env=environment,stdout=out,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
            process=psutil.Process(child.pid)
            record={'pid':child.pid,'create_time':process.create_time(),'command':command,'port':args.port,'source':str(ROOT),'workspace':str(workspace)}
            runtime.write_text(json.dumps(record,indent=2),encoding='utf8')
            for _ in range(300):
                if child.poll() is not None:raise RuntimeError('ISOLATED_START_FAILED_SEE_OWNED_LOG')
                if occupied(args.port):break
                time.sleep(.2)
            else:raise RuntimeError('ISOLATED_START_TIMEOUT_PROCESS_PRESERVED')
        base=f'http://127.0.0.1:{args.port}'
        with httpx.Client(base_url=base,trust_env=False,timeout=10,headers={'Origin':base}) as client:
            client.get('/').raise_for_status()
            if not args.no_browser:
                private=json.loads((workspace/'.local-launch.json').read_text())
                response=client.post('/internal/ui-ticket',headers={'Authorization':'Bearer '+private['admin']},json={'owner':owner,'new_window':True});response.raise_for_status()
                launch=uuid4().hex;url=base+'/?fresh=1&launch='+launch+'#access='+response.json()['ticket']
                candidates=[Path(os.environ.get('PROGRAMFILES','C:/Program Files'))/'Google/Chrome/Application/chrome.exe',Path(os.environ.get('LOCALAPPDATA',''))/'Google/Chrome/Application/chrome.exe']
                chrome=next((p for p in candidates if p.is_file()),None)
                if not chrome:raise RuntimeError('CHROME_REQUIRED_FOR_INDEPENDENT_WINDOWS')
                # Dedicated persistent browser profile preserves authentication,
                # while --new-window plus unique launch keeps workspaces separate.
                profile=workspace/'browser-profile'
                subprocess.Popen([str(chrome),'--user-data-dir='+str(profile),'--remote-debugging-port='+str(args.debug_port),'--remote-debugging-address=127.0.0.1','--no-first-run','--no-default-browser-check','--new-window',url],creationflags=subprocess.CREATE_NO_WINDOW)
                (workspace/'last-launch.json').write_text(json.dumps({'launch_id':launch,'url':base+'/?launch='+launch,'debug_port':args.debug_port,'opened_at':time.time()}),encoding='utf8')
        print(json.dumps({'url':base+'/?fresh=1','port':args.port,'workspace':str(workspace),'source':str(ROOT),'solver_started':False,'production_changed':False}))
    finally:lock.release()


if __name__=='__main__':
    try:main()
    except Exception as error:
        folder=ROOT/'evidence/desktop-start';folder.mkdir(parents=True,exist_ok=True)
        (folder/'last-error.txt').write_text(type(error).__name__+': '+str(error),encoding='utf8')
        raise
