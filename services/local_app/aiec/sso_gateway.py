"""SSO boundary for a single-instance workbench at its registered HTTPS URL."""

import asyncio
import html
import json
import secrets
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from .cangshan import CALLBACK, Platform, reject
from .enterprise import ACTIVE, Directory
from .store import Failure, encode

FLOW = "__Host-aiec-flow"
SESSION = "__Host-aiec-sso"
HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
}
LOGIN = "/auth/cangshan/login"
LOGOUT = "/auth/cangshan/logout"
SIGNED_OUT = "/auth/cangshan/signed-out"
PORTAL_ENTRY = "/auth/cangshan/portal"
API = "/__aiec"
LOCAL = API + "/local/session"


@dataclass(repr=False)
class Session:
    token: str
    api: str
    account: str
    team: str
    expires: float
    checked: float
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def message(mount, detail="", status=200):
    return HTMLResponse(
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>登录 · AI 电商智能体</title>
<style>
*{box-sizing:border-box}body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#f1f6f6;
font:15px/1.65 system-ui,sans-serif;color:#17293e}main{width:min(420px,92vw);background:white;border-radius:18px;
border:1px solid #dce7e6;padding:36px;box-shadow:0 12px 42px #1139400c}small{color:#08756d;font-weight:650}
h1{font-size:26px;margin:8px 0}p{color:#526479;margin:6px 0 22px}a{display:block;text-align:center;background:#08766c;
color:white;text-decoration:none;font-weight:650;border-radius:9px;padding:12px}a:hover{background:#075e58}
</style><main><small>仓山人工智能公共服务平台</small><h1>AI 电商智能体</h1>
<p>"""
        + html.escape(detail or "使用仓山平台账号登录，进入你的电商经营工作台。")
        + '</p><a href="'
        + html.escape(mount + LOGIN, quote=True)
        + '">使用仓山账号登录</a></main></html>',
        status,
        headers=HEADERS,
    )


def info(data, status=200):
    return JSONResponse(data, status, headers=HEADERS)


def permits(user, path, method):
    role = user["role"]
    w = user["workspace"]["id"]
    if role not in ACTIVE:
        return False
    for version in ("local", "v1"):
        root = API + "/" + version + "/workspaces/" + w + "/"
        if not path.startswith(root):
            continue
        rest = path[len(root) :]
        if role == "support":
            if version != "local":
                return False
            if method == "GET":
                return rest == "care" or rest.startswith("care/media/")
            return method == "POST" and rest in {
                "care/" + k
                for k in (
                    "create",
                    "answer",
                    "invite",
                    "accept",
                    "transfer",
                    "resolve",
                    "reopen",
                    "close",
                    "profile",
                    "model",
                    "feedback",
                    "customer",
                )
            }
        return not (role == "operations" and rest.split("/")[0] in ("care", "support"))
    return False


class SsoGateway:
    def __init__(self, config, store, setup, index):
        self.config = config
        self.platform = Platform(config)
        self.directory = Directory(store, config, setup)
        self.index = index
        self.pending = {}
        self.sessions = {}
        self.mount = config.mount
        # __Host- requires Path=/. On a shared gateway keep both cookies under the app.
        self.flow_cookie = "__Secure-aiec-flow" if self.mount else FLOW
        self.session_cookie = "__Secure-aiec-sso" if self.mount else SESSION
        self.logout_cookie = self.session_cookie + "-signed-out"

    def cookie(self, response, name, value, seconds):
        response.set_cookie(
            name, value, secure=True, httponly=True, samesite="lax", path=self.mount + "/", max_age=seconds
        )

    async def revoke(self, token):
        try:
            await self.platform.logout(token)
            return True
        except Failure:
            return False

    def begin(self, request, *, automatic=False):
        now = time.time()
        self.pending = {k: v for k, v in self.pending.items() if v[0] > now}
        prior = request.cookies.get(self.flow_cookie)
        if automatic and prior in self.pending:
            # A refresh or a second tab must not invalidate the first login.
            _, state, verifier = self.pending[prior]
            return self.authorize(state, verifier)
        self.pending.pop(prior, None)
        if len(self.pending) >= 4096:
            reject("登录请求过多，请稍后重试。", 429)
        state, verifier, key = secrets.token_urlsafe(24), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        self.pending[key] = (now + 300, state, verifier)
        response = self.authorize(state, verifier)
        self.cookie(response, self.flow_cookie, key, 300)
        return response

    def authorize(self, state, verifier):
        # Explicitly clear the original SPA fragment on the cross-origin redirect.
        return RedirectResponse(self.platform.start(state, verifier) + "#", 303, headers=HEADERS)

    async def finish(self, request):
        saved = self.pending.pop(request.cookies.get(self.flow_cookie), None)
        codes = request.query_params.getlist("code")
        states = request.query_params.getlist("state")
        if (
            not saved
            or saved[0] <= time.time()
            or set(request.query_params) != {"code", "state"}
            or request.scope.get("raw_path", CALLBACK.encode()) != CALLBACK.encode()
            or states != [saved[1]]
            or len(codes) != 1
            or not 0 < len(codes[0]) <= 4096
            or not codes[0].strip()
        ):
            reject("登录请求已过期或与当前浏览器不一致，请重新登录。", 400)
        if len(self.sessions) >= 8192:
            reject("在线会话过多，请稍后重试。", 503)
        token, ttl = await self.platform.exchange(codes[0], saved[2])
        expiry = time.time() + ttl
        try:
            identity = await self.platform.identity(token)
            key, api = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            await asyncio.to_thread(self.directory.login, identity, api, expiry)
            profile = await asyncio.to_thread(self.directory.profile, api)
        except Exception:
            await self.revoke(token)
            raise
        previous = self.sessions.pop(request.cookies.get(self.session_cookie), None)
        if previous:
            await asyncio.to_thread(self.directory.leave, previous.api)
        self.sessions[key] = Session(token, api, identity.account, identity.team, expiry, time.time())
        response = self.workbench(profile)
        self.cookie(response, self.flow_cookie, "", 0)
        self.cookie(response, self.session_cookie, key, ttl)
        if self.logout_cookie in request.cookies:
            self.cookie(response, self.logout_cookie, "", 0)
        return response

    def workbench(self, profile):
        home = "/support/inbox" if profile["role"] == "support" else "/"
        return RedirectResponse(self.mount + "/#" + home, 303, headers=HEADERS)

    async def validate(self, key, session, force=False):
        async with session.lock:
            if force or time.time() - session.checked >= 60:
                try:
                    identity = await self.platform.identity(session.token)
                    if (identity.account, identity.team) != (session.account, session.team):
                        reject("平台身份已更改，请重新登录。", 401)
                except Failure as error:
                    if error.status in (401, 403):
                        self.sessions.pop(key, None)
                        await asyncio.to_thread(self.directory.leave, session.api)
                        reject("平台授权已失效，请重新登录。", 401)
                    raise
                session.checked = time.time()
            if session.expires <= time.time() or self.sessions.get(key) is not session:
                reject("登录已失效。", 401)
            try:
                return await asyncio.to_thread(self.directory.profile, session.api)
            except Failure:
                reject("账号权限已变更，请重新登录。", 401)

    async def handle(self, request):
        path = request.scope["path"]
        main = path in ("/", "/index.html")
        try:
            return await self.dispatch(request, main)
        except Failure as error:
            if main or path in (LOGIN, PORTAL_ENTRY, CALLBACK):
                return message(self.mount, error.detail, error.status)
            return info({"detail": error.detail, "code": "identity"}, error.status)
        except Exception:  # noqa: BLE001 - never serialize credentials or callback URLs on failure
            if main or path in (LOGIN, PORTAL_ENTRY, CALLBACK):
                return message(self.mount, "登录服务暂不可用，请联系管理员。", 503)
            return info({"detail": "身份服务暂不可用，请稍后重试。"}, 503)

    async def dispatch(self, request, main):
        path = request.scope["path"]
        method = request.method
        h = request.headers
        if h.get("host", "").lower() != urlsplit(self.config.public).netloc.lower():
            reject("请通过已登记的应用域名访问。")
        if method not in ("GET", "HEAD") and h.getlist("origin") != [self.config.origin]:
            reject("请求来源无效。")
        now = time.time()
        for expired in [k for k, v in self.sessions.items() if v.expires <= now]:
            self.sessions.pop(expired, None)
        key = request.cookies.get(self.session_cookie)
        session = self.sessions.get(key)
        if method == "GET" and path == SIGNED_OUT:
            return message(self.mount, "已退出或登录已过期。需要继续时，请重新登录。")
        if method == "GET" and path == PORTAL_ENTRY:
            # The portal may have switched users. Always request a fresh code
            # for the current portal identity, even if the browser has a shop cookie.
            return self.begin(request)
        if path == LOGIN and method == "GET":
            if session:
                # A portal bookmark can be opened repeatedly. Recheck the platform
                # identity and local permissions before reusing the original session.
                try:
                    profile = await self.validate(key, session, force=True)
                except Failure as error:
                    if error.status not in (401, 403):
                        raise
                    if self.sessions.pop(key, None):
                        await asyncio.to_thread(self.directory.leave, session.api)
                else:
                    return self.workbench(profile)
            return self.begin(request)
        if path == CALLBACK and method == "GET":
            return await self.finish(request)
        if path == LOGOUT and method == "POST":
            self.pending.pop(request.cookies.get(self.flow_cookie), None)
            self.sessions.pop(key, None)
            ok = True
            if session:
                await asyncio.to_thread(self.directory.leave, session.api)
                ok = await self.revoke(session.token)
            response = (
                RedirectResponse(self.mount + SIGNED_OUT, 303, headers=HEADERS)
                if ok
                else message(self.mount, "已退出电商工作台，平台退出未确认。请同时在仓山平台退出。")
            )
            self.cookie(response, self.session_cookie, "", 0)
            self.cookie(response, self.flow_cookie, "", 0)
            # Avoid an immediate federated sign-in from Back or a stale tab.
            self.cookie(response, self.logout_cookie, "1", 300)
            return response
        if not session:
            if main and method == "GET":
                if request.cookies.get(self.logout_cookie) == "1":
                    return message(self.mount, "已退出电商工作台。")
                if h.get("sec-fetch-dest", "document") != "document" or any(
                    "prefetch" in h.get(k, "").lower() for k in ("purpose", "sec-purpose")
                ):
                    return message(self.mount)
                return self.begin(request, automatic=True)
            reject("请先使用仓山账号登录。", 401)
        if path.startswith("/assets/") and method in ("GET", "HEAD"):
            return None
        user = await self.validate(key, session, main or (path == "/auth/members" and method == "POST"))
        if main and method == "GET":
            meta = '<meta name="aiec-user" content="' + html.escape(encode(user), quote=True) + '">'
            return HTMLResponse(
                self.index.replace("</head>", meta + "</head>"),
                headers={**HEADERS, "Referrer-Policy": "same-origin"},
            )
        if path == "/auth/me" and method == "GET":
            return info(user)
        if path in (LOCAL, "/auth/members") and h.getlist("x-aiec-member") != [user["member"]]:
            reject("此窗口的账号已切换，请刷新工作台。", 401)
        if path == "/auth/members" and method in ("GET", "POST"):
            payload = None
            if method == "POST":
                if h.get("content-type", "").split(";")[0] != "application/json":
                    reject("请使用 JSON 提交。", 422)
                raw = bytearray()
                async for part in request.stream():
                    if len(raw) + len(part) > 2048:
                        reject("提交内容过长。", 413)
                    raw.extend(part)
                try:
                    payload = json.loads(raw)
                except (ValueError, RecursionError):
                    reject("数据格式错误。", 422)
                if not isinstance(payload, dict):
                    reject("请选择成员和岗位。", 422)
            members = await asyncio.to_thread(self.directory.members, session.api, payload)
            return info({"members": members})
        if path == LOCAL and method == "POST" and h.get("x-aiec-local") == "1":
            if user["role"] not in ACTIVE:
                reject("请等待企业管理员分配岗位。")
            return info({"token": session.api, "workspaces": [user["workspace"]], "mode": "sso"})
        if not path.startswith(API + "/"):
            reject("页面不存在。", 404)
        if h.getlist("authorization") != ["Bearer " + session.api]:
            reject("请刷新后重新进入工作台。", 401)
        if not permits(user, path, method):
            reject("当前岗位或工作空间无权执行这项操作。")
        return None
