"""Offline integration tests. Run from this folder with services/local_app on PYTHONPATH."""

import json
import os
from http.cookies import SimpleCookie
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import server
from aiec.cangshan import Config, pkce
from aiec.sso_gateway import CALLBACK, FLOW, LOCAL, LOGIN, LOGOUT, PORTAL_ENTRY, SESSION, SIGNED_OUT
from starlette.testclient import TestClient

ORIGIN = "https://shop.example"
PORTAL = "https://ai.u4027967.nyat.app:51260/identity/connect"
ENV = {
    "AIEC_PUBLIC_URL": ORIGIN,
    "AIEC_AUTH_MODE": "sso",
    "AIEC_SSO_BASE_URL": "https://platform.example/identity/connect",
    "AIEC_SSO_SERVICE_SECRET": "test-only",
    "AIEC_SSO_INSTANCE_ID": "shop",
    "AIEC_SSO_ADMINS": '{"acme":["amy"],"bee":["ben"]}',
}


class Fake:
    def __init__(self):
        self.portal = ENV["AIEC_SSO_BASE_URL"]
        self.public = ORIGIN
        self.codes = {}
        self.tokens = {}
        self.used = []
        self.failed = False
        self.calls = []

    def handle(self, req):
        self.calls.append(req.url.path)
        assert req.headers["origin"] == "https://" + urlsplit(self.portal).netloc
        assert str(req.url).startswith(self.portal + "/api/platform/v1/oauth/")
        data = json.loads(req.content)
        path = req.url.path.split("/")[-1]
        assert data["appInstanceId"] == "shop"
        common = {"project_id": "cangshan-ai", "app_instance_id": "shop"}
        if path == "token":
            assert "authorization" not in req.headers and data["redirectUri"] == self.public + CALLBACK
            challenge, who = self.codes.pop(data["code"])
            assert challenge == pkce(data["verifier"])
            token = "private." + uuid4().hex
            self.tokens[token] = dict(common, **who)
            self.used.append(token)
            result = {"access_token": token, "expires_in": 3600, "token_type": "Bearer"}
        else:
            assert req.headers["authorization"] == "Service test-only"
            token = data["token"]
            if self.failed:
                return httpx.Response(503)
            if token not in self.tokens:
                return httpx.Response(401)
            who = self.tokens[token]
            if path == "introspect":
                result = who
            elif path == "context":
                result = {
                    "projectId": "cangshan-ai",
                    "appInstanceId": "shop",
                    "contractVersion": 2,
                    "identity": dict(who, realm="customer"),
                }
                if who["account_id"] == "mismatch":
                    result["identity"]["team_id"] = "wrong"
            elif path == "logout":
                self.tokens.pop(token)
                result = {"revoked": True, "projectId": "cangshan-ai", "appInstanceId": "shop"}
            else:
                raise AssertionError(path)
        return httpx.Response(200, json={"data": result})


class TestSSO(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "dist/assets").mkdir(parents=True)
        (root / "dist/assets/app.js").write_text("/* workbench */")
        (root / "dist/care.html").write_text("在线客服")
        index = Path("dist/index.html")
        (root / "dist/index.html").write_text(
            index.read_text() if index.exists() else "<html><head></head></html>"
        )
        home = Path.cwd()
        (root / "login.html").write_bytes((home / "login.html").read_bytes())
        os.chdir(root)
        self.addCleanup(os.chdir, home)
        self.enterContext(patch.object(server, "DATA", root / "data"))
        self.enterContext(patch.dict(os.environ, ENV, clear=True))
        self.fake = Fake()
        self.restart()

    def restart(self):
        self.app = server.Workbench()
        self.app.sso.platform.transport = httpx.MockTransport(self.fake.handle)

    def client(self, origin=ORIGIN):
        c = TestClient(
            self.app, base_url=origin, follow_redirects=False, headers={"Origin": origin, "X-AIEC-Local": "1"}
        )
        self.addCleanup(c.close)
        return c

    def check_cookie(self, response, name, path, seconds):
        values = SimpleCookie()
        for header in response.headers.get_list("set-cookie"):
            values.load(header)
        cookie = values[name]
        self.assertEqual(cookie["path"], path)
        self.assertEqual(cookie["max-age"], str(seconds))
        self.assertEqual(cookie["samesite"].lower(), "lax")
        self.assertFalse(cookie["domain"])
        self.assertTrue(cookie["secure"] and cookie["httponly"])

    def start(self, c, account="amy", team="acme", mount="", entry=LOGIN):
        start = c.get(mount + entry)
        self.assertEqual(start.status_code, 303)
        self.check_cookie(start, "__Secure-aiec-flow" if mount else FLOW, mount + "/", 300)
        u = urlsplit(start.headers["location"])
        self.assertEqual(u._replace(query="").geturl(), self.app.sso.config.authorize_url)
        self.assertTrue(start.headers["location"].endswith("#"))
        q = parse_qs(u.query)
        self.assertEqual(q["redirect_uri"], [self.fake.public + CALLBACK])
        self.assertEqual(q["app"], ["shop"])
        self.assertEqual(q["project_id"], ["cangshan-ai"])
        self.assertRegex(q["state"][0], r"^[A-Za-z0-9_-]{32}$")
        self.assertRegex(q["challenge"][0], r"^[A-Za-z0-9_-]{43}$")
        self.assertNotIn("verifier", q)
        code = uuid4().hex
        self.fake.codes[code] = (
            q["challenge"][0],
            {
                "account_id": account,
                "name": account,
                "team_id": team,
                "team_name": team,
                "team_role": "admin",
            },
        )
        return mount + CALLBACK + "?code=" + code + "&state=" + q["state"][0]

    def connect(self, account="amy", team="acme", status=303):
        c = self.client()
        r = c.get(self.start(c, account, team))
        self.assertEqual(r.status_code, status, r.text[:128])
        if status == 303:
            self.assertEqual(r.headers["location"], "/#/")
            self.check_cookie(r, FLOW, "/", 0)
            self.check_cookie(r, SESSION, "/", 3600)
            self.assertNotIn(self.fake.used[-1], r.headers["set-cookie"])
            self.assertIn("aiec-user", c.get("/").text)
            c.headers["X-AIEC-Member"] = c.get("/auth/me").json()["member"]
        return c

    def api(self, c, mount=""):
        response = c.post(mount + LOCAL)
        self.assertEqual(response.status_code, 200, response.text[:128])
        data = response.json()
        self.assertNotIn(self.fake.used[-1], response.text)
        self.assertEqual(len(data["workspaces"]), 1)
        c.headers["Authorization"] = "Bearer " + data["token"]
        return mount + LOCAL.removesuffix("/session") + "/workspaces/" + data["workspaces"][0]["id"]

    def member(self, admin, account):
        res = admin.get("/auth/members")
        self.assertEqual(res.status_code, 200, res.text[:128])
        member = next(m for m in res.json()["members"] if m["account"] == account)
        self.assertIn(member["role"], ("user", "admin"))
        self.assertIsInstance(member["disabled"], bool)
        return member

    def update_member(self, admin, member, **changes):
        payload = {"member": member["member"], "revision": member["revision"], **changes}
        return admin.post("/auth/members", json=payload)

    def test_configuration(self):
        self.assertIsNone(Config.from_env({}))
        for x in (
            {"AIEC_PUBLIC_URL": "http://invalid"},
            {"AIEC_PUBLIC_URL": ORIGIN + "/shop/../other"},
            {"AIEC_PUBLIC_URL": ORIGIN + "/shop%2Fother"},
            {"AIEC_PUBLIC_URL": ORIGIN + "/shop?next=other"},
            {"AIEC_PUBLIC_URL": ORIGIN + "/shop#other"},
            {"AIEC_SSO_ADMINs": "bad", "AIEC_SSO_ADMINS": "no"},
            {"AIEC_AUTH_MODE": "password"},
            {"AIEC_SSO_AUTHORIZE_URL": "http://wrong.example/authorize"},
            {"AIEC_SSO_AUTHORIZE_URL": "https://auth.example/authorize?next=elsewhere"},
            {"AIEC_SSO_AUTHORIZE_URL": "https://auth.example/authorize#fragment"},
            {"AIEC_SSO_AUTHORIZE_URL": ORIGIN + CALLBACK},
            {"AIEC_SSO_AUTHORIZE_URL": ORIGIN + "/"},
            {"AIEC_SSO_AUTHORIZE_URL": "https://user@auth.example/login"},
            {"AIEC_SSO_SERVICE_SECRET": ""},
        ):
            with self.assertRaises(RuntimeError):
                Config.from_env({**ENV, **x})
        self.assertEqual(Config.from_env(ENV).callback, ORIGIN + CALLBACK)
        self.assertEqual(Config.from_env(ENV).mount, "")
        self.assertEqual(Config.from_env(ENV).origin, ORIGIN)
        self.assertNotIn("test-only", repr(Config.from_env(ENV)))
        self.assertNotIn("password", self.client().get("/").text)
        self.assertEqual(self.client().post("/_login").status_code, 401)
        self.assertEqual(self.client().post(LOCAL).status_code, 401)
        self.assertEqual(self.client().get(LOGIN, headers={"host": "other.example"}).status_code, 403)

    def test_auto_entry_reuses_pending_flow_and_validates_existing_session(self):
        c = self.client()
        callback = self.start(c, team=None, entry="/")
        key = c.cookies[FLOW]
        repeat = c.get("/index.html")
        self.assertEqual(repeat.status_code, 303)
        self.assertNotIn("set-cookie", repeat.headers)
        self.assertEqual(c.cookies[FLOW], key)
        self.assertEqual(parse_qs(urlsplit(repeat.headers["location"]).query)["state"],
                         parse_qs(urlsplit(callback).query)["state"])
        self.assertEqual(c.get(callback).status_code, 303)
        self.fake.calls.clear()
        self.assertIn("aiec-user", c.get("/").text)
        self.assertEqual([x.rsplit("/", 1)[1] for x in self.fake.calls], ["introspect", "context"])
        self.fake.tokens.clear()
        self.assertEqual(c.get("/").status_code, 401)
        self.assertEqual(c.get("/auth/me").status_code, 401)
        self.assertNotIn(FLOW, c.cookies)

    def test_anonymous_navigation_only_and_no_reauth_loop(self):
        c = self.client()
        for h in ({"Sec-Fetch-Dest": "image"}, {"Sec-Fetch-Dest": "iframe"},
                  {"Sec-Purpose": "prefetch;prerender"}, {"Purpose": "prefetch"}):
            self.assertNotIn("location", c.get("/", headers=h).headers)
        self.assertEqual(c.get("/auth/me").status_code, 401)
        self.assertEqual(c.get("/assets/app.js").status_code, 401)
        self.assertEqual(c.get(CALLBACK).status_code, 400)
        self.assertEqual(c.get(SIGNED_OUT).status_code, 200)
        self.assertFalse(self.app.sso.pending)
        self.assertNotIn(FLOW, c.cookies)
        response = c.get("/?redirect_uri=https://wrong.invalid&account=someone&next=elsewhere")
        q = parse_qs(urlsplit(response.headers["location"]).query)
        self.assertEqual(set(q), {"app", "project_id", "challenge", "redirect_uri", "state"})
        self.assertEqual(q["redirect_uri"], [ORIGIN + CALLBACK])

    def test_explicit_logout_stops_auto_entry_and_allows_manual_sign_in(self):
        c = self.connect()
        out = c.post(LOGOUT)
        self.assertEqual(out.headers["location"], SIGNED_OUT)
        self.check_cookie(out, self.app.sso.logout_cookie, "/", 300)
        for path in [SIGNED_OUT, "/", "/index.html"]:
            r = c.get(path)
            self.assertEqual(r.status_code, 200)
            self.assertIn("已退出", r.text)
            self.assertNotIn("location", r.headers)
        self.assertNotIn(FLOW, c.cookies)
        self.assertEqual(c.get(self.start(c)).status_code, 303)
        self.assertNotIn(self.app.sso.logout_cookie, c.cookies)
        self.assertIn("aiec-user", c.get("/").text)

    def test_alternate_authorization_entry_keeps_token_api_isolated(self):
        url = "https://customer.example/cangshan/authorize"
        with patch.dict(os.environ, {"AIEC_SSO_AUTHORIZE_URL": url}):
            self.restart()
        self.assertEqual(self.app.sso.config.authorize_url, url)
        self.assertEqual(self.app.sso.config.portal, ENV["AIEC_SSO_BASE_URL"])
        c = self.client()
        self.assertEqual(c.get(self.start(c, entry="/")).status_code, 303)
        self.assertEqual(c.get("/auth/me").json()["account"], "amy")
        # Fake.handle also checks that token and service requests stay on the API origin.
        self.assertNotIn(url, "".join(self.fake.calls))

    def test_portal_entry_requires_fresh_code_on_account_switch(self):
        c = self.connect("amy", None)
        old = c.cookies[SESSION]
        callback = self.start(c, "ben", None, entry=PORTAL_ENTRY)
        self.assertEqual(c.get(callback).status_code, 303)
        self.assertNotEqual(c.cookies[SESSION], old)
        self.assertNotIn(old, self.app.sso.sessions)
        self.assertEqual(c.get("/auth/me").json()["account"], "ben")
        self.assertEqual(c.post(LOCAL).status_code, 401)
        self.assertEqual(c.get(callback).status_code, 400)

    def test_mounted_workbench(self):
        origin = ORIGIN + ":8443"
        mount = "/dokpoly/aiec"
        home = mount + "/"
        self.fake.public = origin + mount
        self.fake.portal = PORTAL
        os.environ["AIEC_PUBLIC_URL"] = origin + home
        del os.environ["AIEC_SSO_BASE_URL"]
        self.restart()
        config = self.app.sso.config
        self.assertEqual(config.portal, PORTAL)
        self.assertEqual(config.mount, mount)
        self.assertEqual(config.origin, origin)
        self.assertEqual(config.callback, origin + mount + CALLBACK)
        c = self.client(origin)
        self.assertEqual(c.get(mount).headers["location"], home)
        self.assertNotEqual(c.get(mount + "-other" + LOGIN).status_code, 303)
        self.assertEqual(c.get(mount + LOGIN, headers={"Host": "shop.example"}).status_code, 403)
        self.assertEqual(self.client(origin).get(home).status_code, 303)
        self.assertEqual(c.get(home + "care.html").text, "在线客服")
        asset = home + "assets/app.js"
        self.assertEqual(c.get(asset).status_code, 401)
        self.assertEqual(c.post(mount + LOCAL).status_code, 401)
        callback = self.start(c, team=None, mount=mount, entry="/index.html")
        flow, session = "__Secure-aiec-flow", "__Secure-aiec-sso"
        self.assertNotIn("cookie", c.build_request("GET", "/identity/connect/login").headers)
        response = c.get(callback)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], home + "#/")
        self.assertEqual(c.get(mount + LOGIN).headers["location"], home + "#/")
        self.check_cookie(response, flow, home, 0)
        self.check_cookie(response, session, home, 3600)
        self.assertNotIn(flow, c.cookies)
        self.assertNotIn("cookie", c.build_request("GET", "/dokpoly/aiec-other/").headers)
        replay = c.get(callback)
        self.assertEqual(replay.status_code, 400)
        self.assertIn(f'href="{mount + LOGIN}"', replay.text)
        self.assertIn("aiec-user", c.get(home).text)
        self.assertEqual(c.get(asset).text, "/* workbench */")
        me = c.get(mount + "/auth/me").json()
        self.assertEqual(me["role"], "user")
        self.assertEqual(me["team"], "")
        c.headers["X-AIEC-Member"] = me["member"]
        for invalid in (ORIGIN, origin + mount, origin.replace("https:", "http:")):
            self.assertEqual(c.post(mount + LOCAL, headers={"Origin": invalid}).status_code, 403)
        workspace = self.api(c, mount)
        self.assertEqual(c.get(workspace + "/care").status_code, 200)
        self.assertEqual(c.get(mount + "/auth/members").status_code, 403)
        response = c.post(mount + LOGOUT)
        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["location"], mount + SIGNED_OUT)
        self.assertIn("已退出", c.get(mount + SIGNED_OUT).text)
        self.check_cookie(response, session, home, 0)
        self.check_cookie(response, flow, home, 0)
        self.assertNotIn(session, c.cookies)
        self.assertFalse(self.fake.tokens)
        self.assertEqual(c.get(workspace + "/care").status_code, 401)
        self.assertEqual(c.get(asset).status_code, 401)

    def test_repeat_entry_validates_and_keeps_existing_login(self):
        c = self.connect(team=None)
        key = c.cookies[SESSION]
        session = self.app.sso.sessions[key]
        expiry = session.expires
        self.fake.calls.clear()
        r = c.get(LOGIN)
        self.assertEqual((r.status_code, r.headers["location"]), (303, "/#/"))
        self.assertEqual([p.split("/")[-1] for p in self.fake.calls], ["introspect", "context"])
        self.assertNotIn("set-cookie", r.headers)
        self.assertNotIn(FLOW, c.cookies)
        self.assertIs(self.app.sso.sessions[key], session)
        self.assertEqual(session.expires, expiry)
        self.assertEqual(len(self.fake.used), 1)
        self.assertEqual(c.post(LOGOUT).status_code, 303)
        self.start(c)

    def test_repeat_entry_rejects_invalid_sessions_and_handles_outage(self):
        c = self.connect()
        self.fake.failed = True
        self.assertEqual(c.get(LOGIN).status_code, 503)
        self.assertNotIn(FLOW, c.cookies)
        self.fake.failed = False
        self.fake.tokens.clear()
        self.start(c)
        self.assertEqual(c.get("/auth/me").status_code, 401)

        c = self.connect()
        self.app.sso.sessions[c.cookies[SESSION]].expires = 0
        self.start(c)
        self.assertEqual(c.get("/auth/me").status_code, 401)

        c = self.connect()
        self.fake.tokens[self.fake.used[-1]]["account_id"] = "another-account"
        self.start(c)
        self.assertEqual(c.get("/auth/me").status_code, 401)

    def test_proxy_strips_mount(self):
        mount = "/dokpoly/aiec"
        self.fake.public = ORIGIN + mount
        os.environ["AIEC_PUBLIC_URL"] = self.fake.public
        self.restart()

        # The public path stays in the browser, only the upstream request is rewritten.
        async def proxy(scope, receive, send):
            self.assertTrue(scope["path"].startswith(mount + "/"))
            inner = dict(scope, path=scope["path"][len(mount):], raw_path=scope["raw_path"][len(mount):])
            await self.app(inner, receive, send)

        c = TestClient(
            proxy, base_url=ORIGIN, follow_redirects=False, headers={"Origin": ORIGIN, "X-AIEC-Local": "1"}
        )
        self.addCleanup(c.close)
        r = c.get(self.start(c, team=None, mount=mount, entry="/"))
        self.assertEqual(r.headers["location"], mount + "/#/")
        self.assertEqual(c.get(mount + LOGIN).headers["location"], mount + "/#/")
        self.assertIn("aiec-user", c.get(mount + "/").text)
        c.headers["X-AIEC-Member"] = c.get(mount + "/auth/me").json()["member"]
        self.assertEqual(c.get(self.api(c, mount) + "/market").status_code, 200)
        self.assertEqual(c.post(mount + LOGOUT).headers["location"], mount + SIGNED_OUT)
        self.assertEqual(c.get(mount + "/auth/me").status_code, 401)

    def test_invalid_or_expired_callback(self):
        c = self.client()
        for invalid in (
            lambda url: url + "&extra=1",
            lambda url: url + "&state=other",
            lambda url: url.split("&state=")[0],
            lambda url: CALLBACK + "?code=%20&state=" + url.split("&state=")[1],
            lambda url: url.replace("/callback", "/%63allback"),
        ):
            url = self.start(c)
            self.assertEqual(c.get(invalid(url)).status_code, 400)
            self.assertEqual(c.get(url).status_code, 400)
        url = self.start(c)
        pending = self.app.sso.pending
        key = c.cookies[FLOW]
        pending[key] = (0, *pending[key][1:])
        self.assertEqual(c.get(url).status_code, 400)
        self.assertNotIn(key, pending)
        self.assertFalse(self.fake.calls)

    def test_browser_bound_one_use(self):
        c = self.client()
        url = self.start(c)
        self.assertEqual(self.client().get(url).status_code, 400)
        self.assertEqual(c.get(url + "&code=other").status_code, 400)
        self.assertEqual(c.get(url).status_code, 400)
        url = self.start(c)
        self.assertEqual(c.get(url + "bad").status_code, 400)
        self.assertFalse(self.fake.calls)
        url = self.start(c)
        self.assertEqual(c.get(url).status_code, 303)
        self.assertEqual(c.get(url).status_code, 400)
        self.assertEqual(len(self.fake.used), 1)
        self.connect("mismatch", status=403)
        self.assertNotIn(self.fake.used[-1], self.fake.tokens)

    def test_scopes(self):
        admin = self.connect()
        a = self.api(admin)
        self.assertEqual(admin.get(a + "/care").status_code, 200)
        self.assertEqual(admin.post(LOCAL, headers={"X-AIEC-Member": "old-tab"}).status_code, 401)
        self.assertEqual(admin.get(a + "/market").status_code, 200)
        self.assertEqual(admin.get(a + "/seeds/setup").status_code, 200)
        other = self.connect("ben", "bee")
        b = self.api(other)
        self.assertNotEqual(a, b)
        self.assertEqual(admin.get(b + "/care").status_code, 403)
        self.assertEqual(other.get(a + "/market").status_code, 403)
        self.assertEqual(
            other.get(a + "/care", headers={"Authorization": admin.headers["Authorization"]}).status_code, 401
        )
        personal = self.connect("amy", None)
        self.assertNotIn(self.api(personal), (a, b))
        self.assertEqual(personal.get("/auth/me").json()["role"], "user")
        self.assertEqual(personal.get("/auth/me").json()["team"], "")
        self.assertEqual(personal.get("/auth/members").status_code, 403)
        self.assertEqual(admin.post(LOGOUT, headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertEqual(admin.post(LOGOUT).status_code, 303)
        self.assertEqual(admin.get(a + "/care").status_code, 401)
        self.assertNotIn(self.fake.used[0], self.fake.tokens)
        self.assertEqual(other.get(b + "/care").status_code, 200)

    def test_team_user_has_business_access_but_cannot_manage_members(self):
        admin = self.connect()
        a = self.api(admin)
        c = self.connect("c")
        # The platform team_role in the fixture is admin. That alone grants no app admin access.
        me = c.get("/auth/me").json()
        self.assertEqual((me["role"], me["team"]), ("user", "acme"))
        self.assertEqual(c.get(LOGIN).headers["location"], "/#/")
        self.assertEqual(self.api(c), a)
        for route in ("/care", "/market", "/seeds/setup"):
            self.assertEqual(c.get(a + route).status_code, 200)
        self.assertEqual(c.get("/auth/members").status_code, 403)
        member = self.member(admin, "c")
        self.assertEqual(member["role"], "user")
        self.assertFalse(member["disabled"])
        self.assertEqual(self.update_member(c, member, role="admin").status_code, 403)
        self.assertEqual(self.update_member(c, self.member(admin, "amy"), disabled=True).status_code, 403)
        self.assertEqual(
            c.post(
                a + "/care/create", json={"input": {"name": "顾客"}}, headers={"Idempotency-Key": uuid4().hex}
            ).status_code,
            200,
        )
        self.assertEqual(admin.get(a + "/care").json()["data"]["room"]["name"], "顾客")

    def test_promotion_and_demotion_revoke_previous_sessions(self):
        admin = self.connect()
        c = self.connect("c")
        a = self.api(c)
        old = self.member(admin, "c")
        self.assertEqual(self.update_member(admin, old, role="admin").status_code, 200)
        self.assertEqual(self.update_member(admin, old, disabled=True).status_code, 409)
        self.assertEqual(c.get(a + "/care").status_code, 401)
        c = self.connect("c")
        self.assertEqual(self.api(c), a)
        self.assertEqual(c.get("/auth/me").json()["role"], "admin")
        self.assertEqual(c.get("/auth/members").status_code, 200)
        promoted = self.member(admin, "c")
        self.assertEqual(promoted["role"], "admin")
        self.assertFalse(promoted["disabled"])
        # Clients sending the full member row may change only one property at a time.
        self.assertEqual(admin.post("/auth/members", json=dict(promoted, role="user")).status_code, 200)
        self.assertEqual(c.get("/auth/members").status_code, 401)
        self.assertEqual(c.get(a + "/market").status_code, 401)
        c = self.connect("c")
        self.assertEqual(c.get("/auth/me").json()["role"], "user")
        self.assertEqual(c.get("/auth/members").status_code, 403)

    def test_disabled_is_independent_of_role_and_survives_restart(self):
        admin = self.connect()
        c = self.connect("c")
        a = self.api(c)
        member = self.member(admin, "c")
        self.assertEqual(self.update_member(admin, member, disabled=True).status_code, 200)
        self.assertEqual(c.post(LOCAL).status_code, 401)
        self.assertEqual(c.get(a + "/care").status_code, 401)
        self.connect("c", status=403)
        self.restart()
        admin = self.connect()
        self.assertEqual(self.api(admin), a)
        self.connect("c", status=403)
        disabled = self.member(admin, "c")
        self.assertEqual(disabled["role"], "user")
        self.assertTrue(disabled["disabled"])
        self.assertEqual(self.update_member(admin, disabled, role="admin").status_code, 422)
        self.assertEqual(self.update_member(admin, disabled, disabled=False).status_code, 200)
        self.assertFalse(self.member(admin, "c")["disabled"])
        c = self.connect("c")
        self.assertEqual(c.get("/auth/me").json()["role"], "user")
        self.assertEqual(self.api(c), a)
        self.assertEqual(c.get(a + "/market").status_code, 200)

    def test_rejects_removed_roles_and_invalid_status_updates(self):
        admin = self.connect()
        c = self.connect("c")
        member = self.member(admin, "c")
        for role in ("pending", "operations", "support", "personal", "disabled", "unknown"):
            with self.subTest(role=role):
                self.assertEqual(self.update_member(admin, member, role=role).status_code, 422)
        for changes in ({}, {"disabled": "false"}, {"disabled": 1}, {"role": "admin", "disabled": True}):
            with self.subTest(changes=changes):
                self.assertEqual(self.update_member(admin, member, **changes).status_code, 422)
        self.assertEqual(self.member(admin, "c"), member)
        self.assertEqual(c.get("/auth/me").json()["role"], "user")

    def test_team_scope_and_admin_boundaries(self):
        with patch.dict(os.environ, {"AIEC_SSO_SCOPE": "team"}):
            self.restart()
        self.connect("amy", None, status=403)
        admin = self.connect()
        other = self.connect("ben", "bee")
        for user, expected in ((other, 404), (admin, 403)):
            record = user.get("/auth/members").json()["members"][0]
            self.assertEqual(self.update_member(admin, record, role="user").status_code, expected)
            self.assertEqual(self.update_member(admin, record, disabled=True).status_code, expected)
        self.assertEqual(admin.get("/auth/me").json()["role"], "admin")
        self.assertEqual(other.get("/auth/me").json()["role"], "admin")

    def test_upgrade_old_roles_keeps_spaces_disables_stale_sessions_and_is_idempotent(self):
        admin = self.connect()
        team_base = self.api(admin)
        legacy = ("personal", "operations", "support", "pending", "disabled", "unrecognized")
        before = {}
        for role in legacy:
            member = self.connect(role, None if role == "personal" else "acme")
            before[role] = member.get("/auth/me").json()

        store = self.app.sso.directory.store
        with store.transaction() as db:
            # Recreate the seven-column table shipped before the two-role migration.
            db.execute("ALTER TABLE sso_staff RENAME TO new_staff")
            db.execute("""CREATE TABLE sso_staff(
                actor TEXT PRIMARY KEY, person TEXT, w TEXT, role TEXT, revision INTEGER, platform_role TEXT,
                last_login TEXT, UNIQUE(w,person))""")
            db.execute("""INSERT INTO sso_staff
                SELECT actor, person, w, role, revision, platform_role, last_login FROM new_staff""")
            db.execute("DROP TABLE new_staff")
            for role, old in before.items():
                actor = old["member"]
                db.execute("UPDATE sso_staff SET role=? WHERE actor=?", (role, actor))
                # A migrated user must receive the missing grants, not just a new label.
                db.execute("UPDATE policy_permissions SET active=0 WHERE actor=?", (actor,))
                db.execute("UPDATE support_permissions SET active=0 WHERE actor=?", (actor,))
                db.execute("UPDATE members SET active=0 WHERE actor=?", (actor,))

        self.restart()
        with store.connection() as db:
            for role, old in before.items():
                actor = old["member"]
                record = db.execute("SELECT role,disabled,revision FROM sso_staff WHERE actor=?", (actor,)).fetchone()
                self.assertEqual(tuple(record), ("user", int(role in ("disabled", "unrecognized")), 2))
                self.assertIsNone(db.execute("SELECT 1 FROM sessions WHERE actor=?", (actor,)).fetchone())
                for table in ("members", "organization_members", "policy_permissions",
                              "support_permissions", "support_state_permissions"):
                    states = [x[0] for x in db.execute("SELECT active FROM " + table + " WHERE actor=?", (actor,))]
                    self.assertEqual(set(states), {int(not record["disabled"])})
        admin = self.connect()
        self.assertEqual(admin.get("/auth/me").json()["role"], "admin")
        self.assertEqual(self.api(admin), team_base)
        for role in legacy:
            if role in ("disabled", "unrecognized"):
                self.connect(role, status=403)
                continue
            member = self.connect(role, None if role == "personal" else "acme")
            self.assertEqual(member.get("/auth/me").json(), before[role])
            base = self.api(member)
            self.assertEqual(base == team_base, role != "personal")
            self.assertEqual(member.get(base + "/care").status_code, 200)
            self.assertEqual(member.get(base + "/market").status_code, 200)
            self.assertEqual(member.get("/auth/members").status_code, 403)
        self.restart()
        with store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sso_staff WHERE revision=2").fetchone()[0], len(legacy))
            self.assertEqual(db.execute("SELECT count(*) FROM sso_staff WHERE disabled=1").fetchone()[0], 2)

    def test_existing_team_user_can_bootstrap_first_admin_and_demotion_sticks(self):
        with patch.dict(os.environ, {"AIEC_SSO_ADMINS": "{}"}):
            self.restart()
            first = self.connect()
            self.assertEqual(first.get("/auth/me").json()["role"], "user")
            self.assertEqual(first.get("/auth/members").status_code, 403)
        self.restart()
        admin = self.connect()
        self.assertEqual(admin.get("/auth/me").json()["role"], "admin")
        self.connect("second")
        self.assertEqual(self.update_member(admin, self.member(admin, "second"), role="admin").status_code, 200)
        second = self.connect("second")
        self.assertEqual(self.update_member(second, self.member(second, "amy"), role="user").status_code, 200)
        self.assertEqual(self.connect().get("/auth/me").json()["role"], "user")

    def test_expiry_and_external_revocation(self):
        c = self.connect()
        a = self.api(c)
        session = self.app.sso.sessions[c.cookies[SESSION]]
        session.checked = 0
        self.fake.failed = True
        self.assertEqual(c.get(a + "/care").status_code, 503)
        self.fake.failed = False
        self.fake.tokens.clear()
        self.assertEqual(c.get(a + "/care").status_code, 401)
        c = self.connect()
        self.app.sso.sessions[c.cookies[SESSION]].expires = 0
        self.assertEqual(c.post(LOCAL).status_code, 401)
        c = self.connect()
        self.fake.failed = True
        self.assertIn("已退出", c.post(LOGOUT).text)
        self.assertEqual(c.post(LOCAL).status_code, 401)


if __name__ == "__main__":
    import unittest

    unittest.main(verbosity=2)
