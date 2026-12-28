"""One HTTPS-proxied workbench and one worker sharing a private SQLite volume."""
import asyncio
import fcntl
import hashlib
import json
import hmac
import os
from pathlib import Path
import secrets
import sys
import time
import threading
from urllib.parse import parse_qs

import uvicorn
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse
from starlette.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from aiec.api import create_app
from aiec.cangshan import Config
from aiec.sso_gateway import SsoGateway
from aiec.market_routes import decision
from aiec.store import Failure
from aiec.scenario_receiver import initialize, receiver_server

DATA = Path('/data/workspace')
FONTS = os.environ.get('AIEC_CREATIVE_FONT_ASSETS_DIR')
PREFIX = '/__aiec'
LOGIN = Path('login.html').read_text()
COOKIE = 'aiec_access'
TTL = 12 * 3600
# A no-referrer policy can turn the Origin of a same-site form POST into "null".
PRIVATE = {'Cache-Control': 'no-store', 'X-Frame-Options': 'DENY',
           'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'same-origin'}


class Workbench:
    def __init__(self, receiver_profile=None):
        config = Config.from_env()
        def build(store=None):
            return create_app(DATA, scenario_receiver_profile=receiver_profile,
                              creative_font_assets_dir=FONTS,bootstrap_store=store)
        self.api = build()
        self.sso = SsoGateway(config, self.api.state.store, build, Path('dist/index.html').read_text()) if config else None
        self.static = StaticFiles(directory='dist', html=True)
        self.session_key = secrets.token_bytes(32)
        password = os.environ.pop('AIEC_ACCESS_PASSWORD', '')
        # Source deployments use only runtime credentials. No fallback password is shipped.
        self.expected = None if config else (hashlib.sha256(password.encode()).hexdigest() if password else '')

    def sign(self, expires):
        return hmac.digest(self.session_key, expires.encode(), 'sha256').hex()

    def allowed(self, request):
        expires, _, signature = request.cookies.get(COOKIE, '').partition('.')
        return (len(expires) == 10 and expires.isascii() and expires.isdecimal()
                and int(expires) > time.time() and signature.isascii()
                and hmac.compare_digest(self.sign(expires), signature))

    async def login(self, request):
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 4096:
                return JSONResponse({'detail': '表单过长'}, 413)
            body.extend(chunk)
        form = parse_qs(body.decode('utf-8', errors='replace'))
        value = form.get('password', [''])[0]
        if not hmac.compare_digest(hashlib.sha256(value.encode()).hexdigest(), self.expected):
            await asyncio.sleep(0.5)
            return HTMLResponse(LOGIN.replace('<!--error-->', '访问密码有误，请重试。'), 401,
                                headers=PRIVATE)
        response = RedirectResponse('/#/data/connections?run=local', 303, headers=PRIVATE)
        expires = str(int(time.time()) + TTL)
        tls = (request.headers.get('origin', '').startswith('https://')
               or request.headers.get('x-forwarded-proto') == 'https')
        response.set_cookie(COOKIE, expires + '.' + self.sign(expires), max_age=TTL,
                            httponly=True, samesite='strict', secure=tls)
        return response

    async def market_api(self, request):
        key = os.getenv('AIEC_MARKET_API_TOKEN', '')
        if not key or len(request.headers.getlist('authorization')) != 1 or not hmac.compare_digest(
                request.headers.get('authorization', '').encode(), ('Bearer ' + key).encode()):
            return JSONResponse({'detail':'请核对第三方服务令牌。'}, 401, headers=PRIVATE)
        data = bytearray()
        async for chunk in request.stream():
            if len(data)+len(chunk)>256*1024:
                return JSONResponse({'detail':'请求过大。'}, 413)
            data.extend(chunk)
        try:
            result = await asyncio.to_thread(decision, request.url.path.rsplit('/',1)[1], json.loads(data), None if self.sso else self.api.state.store)
            return JSONResponse(result, headers=PRIVATE)
        except Failure as error:
            return JSONResponse({'detail':error.detail}, error.status, headers=PRIVATE)
        except (ValueError, TypeError, RecursionError, OverflowError):
            return JSONResponse({'detail':'请核对 JSON 格式。'}, 422, headers=PRIVATE)

    async def __call__(self, scope, receive, send):
        path = scope['path']
        # Gateways may forward the public path or remove the route prefix.
        # Only strip the configured mount, once, on a complete path boundary.
        mount = self.sso.mount if self.sso else ''
        if mount and path == mount and scope['method'] in ('GET', 'HEAD'):
            return await RedirectResponse(mount + '/', 308, headers=PRIVATE)(scope, receive, send)
        if mount and path.startswith(mount + '/'):
            raw = scope.get('raw_path') or path.encode()
            if not raw.startswith(mount.encode() + b'/'):
                return await JSONResponse({'detail': '无效的应用路径'}, 400, headers=PRIVATE)(scope, receive, send)
            path = path[len(mount):]
            scope = dict(scope, path=path, raw_path=raw[len(mount):])
        request = Request(scope, receive)
        headers = request.headers
        host = headers.get('host', '').lower()
        origins = headers.getlist('origin')
        if path == '/healthz' and request.method == 'GET':
            ok = self.worker.returncode is None
            response = JSONResponse({'ok': ok}, 200 if ok else 503)
        elif (not host or len(headers.getlist('host')) != 1 or len(origins) > 1
              or origins and origins[0].lower() not in ('https://' + host, 'http://' + host)
              or headers.get('sec-fetch-site') == 'cross-site' and request.method != 'GET'):
            response = JSONResponse({'detail': '请求来源无效'}, 403)
        elif not self.sso and path == '/_login' and request.method == 'POST':
            response = await self.login(request)
        elif path in ('/api/market/budget','/api/market/bid') and request.method == 'POST':
            response = await self.market_api(request)
        elif path=='/care.html' and request.method=='GET':
            response = HTMLResponse(Path('dist/care.html').read_text(), headers=PRIVATE)
        elif self.sso and not (path==PREFIX+'/local/care/visit' and request.method=='POST'):
            response = await self.sso.handle(request)
            if response is None:
                return await self.forward(scope,receive,send,path)
        elif not (path==PREFIX+'/local/care/visit' and request.method=='POST') and not self.allowed(request):
            if path in ('/', '/index.html') and request.method == 'GET':
                response = HTMLResponse(LOGIN, headers=PRIVATE)
            else:
                response = JSONResponse({'detail': '请刷新工作台并输入访问密码。'}, 401, headers=PRIVATE)
        else:
            return await self.forward(scope, receive, send, path)
        await response(scope, receive, send)

    async def forward(self, scope, receive, send, path):
        if path.startswith(PREFIX + '/'):
            # The visitor route authenticates a single chat using a separate expiring token.
            # Preserve its normal X-AIEC-Local, Bearer and workspace checks.
            inner = path[len(PREFIX):]
            upstream = [(k, v) for k, v in scope['headers']
                        if k not in (b'host', b'origin', b'cookie', b'forwarded')
                        and not k.startswith(b'x-forwarded-')]
            upstream.append((b'host', b'127.0.0.1:8787'))
            return await self.api(dict(scope, path=inner, raw_path=inner.encode(),
                                       headers=upstream), receive, send)
        else:
            try:
                response = await self.static.get_response(self.static.get_path(scope), scope)
            except HTTPException as error:
                response = JSONResponse({'detail': '文件不可用'}, error.status_code)
            response.headers.update(PRIVATE)
        await response(scope, receive, send)


async def serve():
    directory = DATA / 'scenario-inbox'
    profile = (directory / 'profile.json') if directory.exists() else initialize(directory, 8941)
    with receiver_server(profile) as inbox:
        thread = threading.Thread(target=inbox.serve_forever, daemon=True)
        thread.start()
        try:
            await serve_workbench(profile)
        finally:
            inbox.shutdown()
            thread.join()


async def serve_workbench(profile):
    app = Workbench(profile)
    app.api.state.launch_care()
    server = uvicorn.Server(uvicorn.Config(app, host='0.0.0.0', port=8080, ws='none',
                            lifespan='off', proxy_headers=False, access_log=False))
    worker = app.worker = await asyncio.create_subprocess_exec(
        sys.executable, '-m', 'aiec', 'worker', '--data-dir', str(DATA),
        '--scenario-receiver-profile', str(profile), '--creative-font-assets-dir', FONTS,
        env={k: v for k, v in os.environ.items() if not k.startswith(('AIEC_GATEWAY_', 'AIEC_SSO_', 'AIEC_MARKET_API_TOKEN'))})
    web = asyncio.create_task(server.serve())
    exited = asyncio.create_task(worker.wait())
    try:
        done, _ = await asyncio.wait([web, exited], return_when=asyncio.FIRST_COMPLETED)
        if exited in done:
            server.should_exit = True
            await web
            raise RuntimeError(f'Worker exited unexpectedly with status {worker.returncode}')
        await web
    finally:
        if worker.returncode is None:
            worker.terminate()
            await worker.wait()


def check_runtime(build=False):
    from aiec.image_runner import ImageRunner
    runner = ImageRunner()
    if not runner.assets or not runner.python or not os.path.samefile(runner.python, sys.executable):
        raise RuntimeError('The container requires its packaged image runtime')
    # Use the same open flags as the actual worker. A read-only model folder is intentional.
    lock = Path(runner.assets) / '.aiec-inference.lock'
    os.close(os.open(lock, os.O_RDWR | os.O_NOFOLLOW))
    if not FONTS:
        raise RuntimeError('Missing font directory')
    if build:
        # Only the build loads native libraries here. create_app checks the model digest at startup.
        import numpy
        import onnx
        import onnxruntime
        from aiec.images import VERSIONS
        from aiec.font_resources import FontResources
        actual = {module.__name__: module.__version__ for module in (onnx, onnxruntime, numpy)}
        if (actual != VERSIONS or 'CPUExecutionProvider' not in onnxruntime.get_available_providers()
                or not runner.configured() or not FontResources(FONTS).configured()):
            raise RuntimeError('Missing or incompatible CPU image runtime or fonts')
        print('Verified CPU runtime, model, inference lock and fonts')


if __name__ == '__main__':
    os.umask(0o077)
    build_check = sys.argv[1:] == ['--check-runtime']
    check_runtime(build_check)
    if build_check:
        sys.exit(0)
    DATA.mkdir(mode=0o700, exist_ok=True)
    with (DATA / '.server.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        asyncio.run(serve())
