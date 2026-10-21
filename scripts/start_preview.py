"""Run only this source-preview instance; no solver and no implicit saved credentials."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import webbrowser
import socket
import threading
import time
from contextlib import ExitStack

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
import uvicorn
from dsh_simulation_agent.ui_v05.app import create_app
from dsh_simulation_agent.lease import WorkspaceLease


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8798)
    parser.add_argument('--workspace', type=Path, default=ROOT / 'workspace/ui-v05/preview-v050')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        raise SystemExit('INVALID_PORT')
    evidence = ROOT / 'evidence/ui-v05/preview' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S-%fZ')
    with ExitStack() as resources:
        listener = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        try:
            listener.bind(('127.0.0.1', args.port))
        except OSError:
            raise SystemExit('PREVIEW_PORT_BUSY_NO_EXISTING_PROCESS_WAS_CHANGED') from None
        workspace = args.workspace.resolve()
        allowed = (ROOT / 'workspace/ui-v05').resolve()
        if not workspace.is_relative_to(allowed) or workspace == allowed:
            raise SystemExit('PREVIEW_WORKSPACE_OUTSIDE_ISOLATED_ROOT')
        workspace.mkdir(parents=True, exist_ok=True)
        lease = WorkspaceLease(workspace)
        lease.acquire()
        resources.callback(lease.release)
        app = create_app(ROOT, workspace, evidence, args.port)
        server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=args.port, access_log=False,
                                              timeout_graceful_shutdown=5))
        app.state.preview_exit_requested = lambda: server.should_exit
        app.state.request_shutdown = lambda: setattr(server, 'should_exit', True)
        if not args.no_browser:
            ticket = app.state.security.issue()
            def open_when_ready():
                for _ in range(100):
                    try:
                        with socket.create_connection(('127.0.0.1', args.port), timeout=.1):
                            webbrowser.open(f'http://127.0.0.1:{args.port}/#access={ticket}')
                            return
                    except OSError:
                        time.sleep(.1)
            threading.Thread(target=open_when_ready, daemon=True).start()
        print(f'Preview only: http://127.0.0.1:{args.port}/ | solver disabled | Ctrl+C to exit', flush=True)
        server.run(sockets=[listener])


if __name__ == '__main__':
    main()
