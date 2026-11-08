"""Local preview access, separate from DSH Sessions and engineering approvals."""
import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import time
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse


def protect_directory(path):
    if os.name != 'nt':
        path.chmod(0o700)
        return
    import win32api
    import win32con
    import win32security
    import ntsecuritycon
    handle = win32security.OpenProcessToken(win32api.GetCurrentProcess(), win32con.TOKEN_QUERY)
    user = win32security.GetTokenInformation(handle, win32security.TokenUser)[0]
    system = win32security.CreateWellKnownSid(win32security.WinLocalSystemSid, None)
    acl = win32security.ACL()
    inheritance = win32con.OBJECT_INHERIT_ACE | win32con.CONTAINER_INHERIT_ACE
    for sid in (user, system):
        acl.AddAccessAllowedAceEx(win32security.ACL_REVISION, inheritance, ntsecuritycon.FILE_ALL_ACCESS, sid)
    win32security.SetNamedSecurityInfo(str(path), win32security.SE_FILE_OBJECT,
        win32security.DACL_SECURITY_INFORMATION | win32security.PROTECTED_DACL_SECURITY_INFORMATION,
        None, None, acl, None)


class LocalAccess:
    ttl = 8 * 3600

    def __init__(self, workspace, store, port):
        self.workspace, self.store, self.port = Path(workspace), store, port
        protect_directory(self.workspace)
        keyfile = self.workspace / '.local-auth-key'
        if not keyfile.exists():
            with keyfile.open('xb') as stream:
                stream.write(secrets.token_bytes(32))
        self.key = keyfile.read_bytes()
        if len(self.key) != 32:
            raise RuntimeError('LOCAL_AUTH_KEY_INVALID')
        self.epoch = secrets.token_hex(16)
        self.admin = secrets.token_urlsafe(32)
        self.tickets = {}
        self.ticket_owners = {}
        self.ticket_preserve = {}
        self.cookie = 'dsh_preview_' + str(port)
        self.device_cookie = self.cookie + '_identity'
        self.active_owners = {}
        self.origins = {f'http://127.0.0.1:{port}', f'http://localhost:{port}'}
        self.hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
        with store.db() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS ui_task_owners(task_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS ui_model_owners(model_id TEXT NOT NULL, owner_id TEXT NOT NULL,
                PRIMARY KEY(model_id,owner_id));
            ''')
        (self.workspace / '.local-launch.json').write_text(json.dumps({'port': port, 'admin': self.admin}), encoding='utf-8')

    def issue(self, *, owner=None, preserve_current=False):
        self.tickets = {k: v for k, v in self.tickets.items() if v > time.time()}
        ticket = secrets.token_urlsafe(32)
        self.tickets[hashlib.sha256(ticket.encode()).hexdigest()] = time.time() + 120
        self.ticket_owners = {k:v for k,v in self.ticket_owners.items() if k in self.tickets}
        self.ticket_preserve = {k:v for k,v in self.ticket_preserve.items() if k in self.tickets}
        if preserve_current:self.ticket_preserve[hashlib.sha256(ticket.encode()).hexdigest()]=True
        if owner is not None:
            self.ticket_owners[hashlib.sha256(ticket.encode()).hexdigest()]=owner
        return ticket

    def sign(self, owner, *, identity=False):
        body = base64.urlsafe_b64encode(json.dumps({'owner': owner, 'epoch': 'identity' if identity else self.epoch,
            'expires': int(time.time()) + (30 * 86400 if identity else self.ttl),
            'nonce': secrets.token_hex(16)}, separators=(',', ':')).encode()).decode().rstrip('=')
        return body + '.' + hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()

    def decode(self, value, *, current=True):
        try:
            body, sig = value.split('.')
            if not hmac.compare_digest(sig, hmac.new(self.key, body.encode(), hashlib.sha256).hexdigest()):
                raise ValueError()
            obj = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
            if obj['expires'] < time.time() or (current and obj['epoch'] != self.epoch):
                raise ValueError()
            if not isinstance(obj['owner'], str) or len(obj['owner']) != 32:
                raise ValueError()
            return obj
        except (ValueError, KeyError, TypeError):
            raise HTTPException(403, 'LOCAL_AUTH_REQUIRED') from None

    def authorize(self, request, ticket):
        preserve_current=self.ticket_preserve.pop(hashlib.sha256(ticket.encode()).hexdigest(),False)
        bound_owner = self.ticket_owners.pop(hashlib.sha256(ticket.encode()).hexdigest(),None)
        expires = self.tickets.pop(hashlib.sha256(ticket.encode()).hexdigest(), 0)
        if expires < time.time():
            raise HTTPException(403, 'LAUNCH_TICKET_INVALID_OR_EXPIRED')
        try:
            owner = self.decode(request.cookies.get(self.device_cookie, ''), current=False)['owner']
        except HTTPException:
            owner = uuid4().hex
        if bound_owner is not None:
            owner=bound_owner
        # A second window must not revoke the first window's still-valid cookie
        # and CSRF. Consume the one-time ticket as before; reuse only an already
        # authenticated token for the same owner in this process epoch.
        token = request.cookies.get(self.cookie, '') if preserve_current else ''
        try:
            if self.decode(token)['owner']!=owner or not hmac.compare_digest(
                    self.active_owners.get(owner,''),hashlib.sha256(token.encode()).hexdigest()):
                token=''
        except HTTPException:token=''
        if not token:token = self.sign(owner)
        self.active_owners[owner] = hashlib.sha256(token.encode()).hexdigest()
        response = JSONResponse({'authorized': True, 'expires_in_seconds': self.ttl})
        response.set_cookie(self.cookie, token, httponly=True, samesite='strict',
                            secure=False, max_age=self.ttl, path='/')
        response.set_cookie(self.device_cookie, self.sign(owner, identity=True), httponly=True,
                            samesite='strict', secure=False, max_age=30 * 86400, path='/')
        return response

    def owner(self, request):
        value = request.cookies.get(self.cookie, '')
        owner = self.decode(value)['owner']
        if not hmac.compare_digest(self.active_owners.get(owner, ''), hashlib.sha256(value.encode()).hexdigest()):
            raise HTTPException(403, 'LOCAL_AUTH_REQUIRED')
        return owner

    def csrf(self, request):
        self.owner(request)
        return hmac.new(self.key, ('csrf:' + request.cookies[self.cookie]).encode(), hashlib.sha256).hexdigest()

    def owns(self, owner, task_id):
        with self.store.db() as db:
            row = db.execute('SELECT owner_id FROM ui_task_owners WHERE task_id=?', (task_id,)).fetchone()
        if row is None or row[0] != owner:
            raise HTTPException(404, 'TASK_NOT_FOUND_OR_NOT_OWNED')

    def owns_model(self, owner, model_id):
        with self.store.db() as db:
            row = db.execute('SELECT 1 FROM ui_model_owners WHERE owner_id=? AND model_id=?', (owner, model_id)).fetchone()
        if row is None:
            raise HTTPException(404, 'MODEL_NOT_FOUND_OR_NOT_OWNED')

    def install(self, app):
        @app.middleware('http')
        async def local_boundary(request, call_next):
            try:
                if len(request.headers.getlist('host')) != 1 or request.headers['host'] not in self.hosts:
                    raise HTTPException(403, 'HOST_REJECTED')
                if request.client and request.client.host not in {'127.0.0.1', '::1', 'testclient'}:
                    raise HTTPException(403, 'LOOPBACK_CLIENT_REQUIRED')
                origins = request.headers.getlist('origin')
                if len(origins) > 1 or (origins and origins[0] not in self.origins):
                    raise HTTPException(403, 'ORIGIN_REJECTED')
                # A top-level navigation may come from the local launcher/browser
                # extension. Only the public static shell is allowed; API, assets,
                # tickets, CSRF and authenticated data retain the same boundary.
                public_navigation = (request.method=='GET' and request.url.path=='/'
                    and request.headers.get('sec-fetch-mode')=='navigate'
                    and request.headers.get('sec-fetch-dest')=='document')
                if request.headers.get('sec-fetch-site') == 'cross-site' and not public_navigation:
                    raise HTTPException(403, 'CROSS_SITE_REJECTED')
                path = request.url.path
                if path.startswith('/internal/'):
                    bearer = request.headers.get('authorization', '')
                    if path == '/internal/tools':
                        accepted = any(hmac.compare_digest(bearer, 'Bearer ' + b.token)
                                       for b in list(app.state.bridges.values()))
                    else:
                        accepted = path in {'/internal/ui-ticket', '/internal/ui-shutdown', '/internal/diagnostic-delegations'} and hmac.compare_digest(bearer, 'Bearer ' + self.admin)
                    if not accepted:
                        raise HTTPException(403, 'INTERNAL_AUTH_REQUIRED')
                    if request.method not in {'GET', 'HEAD'}:
                        try:
                            length = int(request.headers.get('content-length', '0'))
                        except ValueError:
                            raise HTTPException(400, 'INVALID_CONTENT_LENGTH') from None
                        if length < 0 or length > 65536:
                            raise HTTPException(413, 'REQUEST_TOO_LARGE')
                        chunks, count = [], 0
                        async for chunk in request.stream():
                            count += len(chunk)
                            if count > 65536:
                                raise HTTPException(413, 'REQUEST_TOO_LARGE')
                            chunks.append(chunk)
                        request._body = b''.join(chunks)
                if path.startswith('/api/'):
                    if request.method not in {'GET', 'HEAD'} and (not origins or origins[0] not in self.origins):
                        raise HTTPException(403, 'SAME_ORIGIN_REQUIRED')
                    if path != '/api/ui/authorize':
                        owner = self.owner(request)
                        request.state.ui_owner = owner
                        if request.method not in {'GET', 'HEAD'} and not hmac.compare_digest(
                                request.headers.get('x-ui-human-control', ''), self.csrf(request)):
                            raise HTTPException(403, 'HUMAN_CONTROL_REQUIRED')
                        parts = path.split('/')
                        if 'tasks' in parts and parts[-1] != 'tasks':
                            index = parts.index('tasks') + 1
                            if index < len(parts):
                                self.owns(owner, parts[index])
                    if request.method not in {'GET', 'HEAD'}:
                        limit = 512 * 1024 * 1024 if path == '/api/ui/import' else 65536
                        try:
                            length = int(request.headers.get('content-length', '0'))
                        except ValueError:
                            raise HTTPException(400, 'INVALID_CONTENT_LENGTH') from None
                        if length < 0 or length > limit:
                            raise HTTPException(413, 'REQUEST_TOO_LARGE')
                        if path != '/api/ui/import':
                            chunks, count = [], 0
                            async for chunk in request.stream():
                                count += len(chunk)
                                if count > limit:
                                    raise HTTPException(413, 'REQUEST_TOO_LARGE')
                                chunks.append(chunk)
                            request._body = b''.join(chunks)
                response = await call_next(request)
            except HTTPException as exc:
                response = JSONResponse({'code': exc.detail}, status_code=exc.status_code)
            response.headers.update({'cache-control': 'no-store', 'x-content-type-options': 'nosniff',
                'referrer-policy': 'no-referrer', 'x-frame-options': 'DENY',
                'content-security-policy': "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; object-src 'none'; form-action 'self'"})
            return response
