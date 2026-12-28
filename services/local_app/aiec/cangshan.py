"""Cangshan 1.94 public V2 protocol. Only the application server handles platform tokens."""

import base64
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlencode, urlsplit

import httpx

from .store import Failure

DEFAULT_PORTAL = "https://ai.u4027967.nyat.app:51260/identity/connect"
CALLBACK = "/auth/cangshan/callback"


def reject(message="平台身份与当前应用不匹配。", status=403):
    raise Failure(status, message, "identity")


def endpoint(value):
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.query
        or url.fragment
        or not value.isascii()
        or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]+)?(?:/[A-Za-z0-9_-]+)*", value)
        or url.port == 0
    ):
        raise ValueError("需要完整 HTTPS 地址")
    return value


def identifier(value):
    if isinstance(value, int) and not isinstance(value, bool):
        value = str(value)
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 180
        or any(c.isspace() or not c.isprintable() for c in value)
    ):
        reject()
    return value


@dataclass(frozen=True)
class Config:
    public: str
    portal: str
    project: str
    instance: str
    secret: str = field(repr=False)
    admins: dict = field(repr=False)
    team_only: bool = False
    authorize_url: str = ""

    @property
    def origin(self):
        return "https://" + urlsplit(self.public).netloc

    @property
    def mount(self):
        return urlsplit(self.public).path

    @property
    def callback(self):
        return self.public + CALLBACK

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        mode = env.get("AIEC_AUTH_MODE", "").strip()
        configured = any(k.startswith("AIEC_SSO_") for k in env)
        if not configured and mode in ("", "password"):
            return None
        try:
            if mode not in ("", "sso"):
                raise ValueError()
            admins = json.loads(env.get("AIEC_SSO_ADMINS", "{}") or "{}")
            if not isinstance(admins, dict) or any(not isinstance(v, list) or not v for v in admins.values()):
                raise ValueError()
            admins = {identifier(k): [identifier(x) for x in v] for k, v in admins.items()}
            access = env.get("AIEC_SSO_SCOPE", "both")
            if access not in ("team", "both"):
                raise ValueError()
            instance = identifier(env["AIEC_SSO_INSTANCE_ID"])
            secret = env["AIEC_SSO_SERVICE_SECRET"]
            if (
                not secret.isascii()
                or not secret.isprintable()
                or not secret.strip()
                or secret != secret.strip()
            ):
                raise ValueError()
            public = endpoint(env["AIEC_PUBLIC_URL"].rstrip("/"))
            portal = endpoint(env.get("AIEC_SSO_BASE_URL", DEFAULT_PORTAL).rstrip("/"))
            # Only the browser may use the separate portal entry. Token requests
            # and service credentials always stay on the configured API base.
            auth_url = endpoint(env.get("AIEC_SSO_AUTHORIZE_URL", "").strip() or portal + "/login")
            if auth_url == public or auth_url.startswith(public + "/"):
                raise ValueError("授权入口不能指向电商工作台")
            return cls(
                public,
                portal,
                identifier(env.get("AIEC_SSO_PROJECT_ID", "cangshan-ai")),
                instance,
                secret,
                admins,
                access == "team",
                auth_url,
            )
        except (Failure, ValueError, KeyError, TypeError, RecursionError):
            raise RuntimeError(
                "仓山登录配置不完整，请核对域名、实例、密钥及管理员映射。未启用密码回退。"
            ) from None


@dataclass(frozen=True)
class Identity:
    account: str
    name: str
    team: str
    company: str
    team_role: str


def label(value, fallback):
    return value.strip()[:100] if isinstance(value, str) and value.strip() else fallback


def pkce(verifier):
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).decode().rstrip("=")


class Platform:
    def __init__(self, config, transport=None):
        self.config = config
        self.transport = transport

    def start(self, state, verifier):
        c = self.config
        return (
            (c.authorize_url or c.portal + "/login")
            + "?"
            + urlencode(
                {
                    "app": c.instance,
                    "project_id": c.project,
                    "redirect_uri": c.callback,
                    "state": state,
                    "challenge": pkce(verifier),
                }
            )
        )

    async def post(self, action, payload, service=True):
        c = self.config
        headers = {"Origin": "https://" + urlsplit(c.portal).netloc}
        if service:
            headers["Authorization"] = "Service " + c.secret
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=10, follow_redirects=False, trust_env=False
            ) as client:
                r = await client.post(
                    c.portal + "/api/platform/v1/oauth/" + action,
                    headers=headers,
                    json={"appInstanceId": c.instance, **payload},
                )
            if r.status_code in (401, 403):
                reject("账号未获授权或平台登录已失效。", r.status_code)
            if r.status_code in (400, 422):
                reject("登录授权已失效，请重新登录。", 401)
            if r.status_code != 200:
                reject("暂时无法连接仓山平台，请稍后重试。", 503)
            body = r.json()
            if not isinstance(body, dict) or not isinstance(body.get("data"), dict):
                reject("平台响应不完整。", 502)
            return body["data"]
        except (httpx.HTTPError, ValueError, RecursionError):
            reject("无法核实平台身份，请稍后再试。", 503)

    async def exchange(self, code, verifier):
        d = await self.post(
            "token", {"code": code, "verifier": verifier, "redirectUri": self.config.callback}, False
        )
        token = d.get("access_token")
        ttl = d.get("expires_in")
        if (
            not isinstance(token, str)
            or not token.strip()
            or type(ttl) is not int
            or ttl <= 0
            or str(d.get("token_type", "bearer")).lower() != "bearer"
        ):
            reject("无效的平台登录凭证。", 502)
        return token, min(ttl, 3600)

    async def identity(self, token):
        c = self.config
        data = await self.post("introspect", {"token": token})
        ctx = await self.post("context", {"token": token})
        who = ctx.get("identity")
        if (
            not isinstance(who, dict)
            or ctx.get("contractVersion", 2) != 2
            or (data.get("project_id"), data.get("app_instance_id")) != (c.project, c.instance)
            or (ctx.get("projectId"), ctx.get("appInstanceId")) != (c.project, c.instance)
        ):
            reject()
        account = identifier(data.get("account_id"))

        def team(d):
            value = d.get("team_id")
            return "" if value in ("", None) else identifier(value)

        org = team(data)
        if identifier(who.get("account_id")) != account or team(who) != org:
            reject()
        for item in (data, who):
            if (
                item.get("realm", "customer") != "customer"
                or item.get("project_id", c.project) != c.project
                or item.get("app_instance_id", c.instance) != c.instance
                or (not org and item.get("subject_type") in ("team", "enterprise", "organization"))
            ):
                reject()
        if c.team_only and not org:
            reject("当前应用只对已获授权的企业开放，请使用企业身份登录。")
        return Identity(
            account,
            label(data.get("name"), label(data.get("username"), account)),
            org,
            label(data.get("team_name"), "企业工作空间") if org else "个人工作空间",
            label(data.get("team_role"), "") if org else "",
        )

    async def logout(self, token):
        d = await self.post("logout", {"token": token})
        if (
            d.get("revoked") is not True
            or d.get("projectId", self.config.project) != self.config.project
            or d.get("appInstanceId", self.config.instance) != self.config.instance
        ):
            reject("平台未确认退出。", 502)
