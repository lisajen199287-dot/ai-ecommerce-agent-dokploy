"""Durable platform accounts, enterprise membership and local business permissions."""

import threading
import time

from .access import CAPABILITIES
from .cangshan import reject
from .store import Failure, Store, digest, now, uid
from .support_context import CAPABILITIES as SUPPORT

ACTIVE = ("admin", "operations", "support", "personal")
ASSIGNABLE = ("admin", "operations", "support", "disabled")


class ProvisionStore(Store):
    """Reuse each module's normal workspace setup without exposing the local operator."""

    def __init__(self, directory, workspace, system):
        self.bootstrap = {"workspaces": [workspace], "actor": system}
        super().__init__(directory)

    def context(self, db):
        return self.bootstrap


def grant(db, actor, w, role):
    org = db.execute("SELECT org FROM workspaces WHERE id=?", (w,)).fetchone()[0]
    on = role in ACTIVE
    service = role in ("personal", "admin", "support")
    db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?)", (actor, w, on))
    db.execute("INSERT OR REPLACE INTO organization_members VALUES(?,?,?)", (actor, org, on))
    for cap in CAPABILITIES:
        db.execute(
            "INSERT OR REPLACE INTO policy_permissions VALUES(?,?,?,?)",
            (actor, w, cap, on and role != "support"),
        )
    for cap in SUPPORT:
        db.execute(
            "INSERT OR REPLACE INTO support_permissions VALUES(?,?,?,?)",
            (actor, w, cap, service and (role != "support" or cap != "support.ingest_fixture")),
        )
    db.execute("INSERT OR REPLACE INTO support_state_permissions VALUES(?,?,?)", (actor, w, service))


class Directory:
    def __init__(self, store, config, initialize):
        self.store = store
        self.config = config
        self.initialize = initialize
        self.lock = threading.Lock()
        self.ready = set()
        with store.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS sso_people(
                    id TEXT PRIMARY KEY, project TEXT, instance TEXT, account TEXT, name TEXT, last_login TEXT,
                    UNIQUE(project,instance,account));
                CREATE TABLE IF NOT EXISTS sso_spaces(
                    w TEXT PRIMARY KEY, project TEXT, instance TEXT, kind TEXT, subject TEXT, system_actor TEXT,
                    UNIQUE(project,instance,kind,subject));
                CREATE TABLE IF NOT EXISTS sso_staff(
                    actor TEXT PRIMARY KEY, person TEXT, w TEXT, role TEXT, revision INTEGER, platform_role TEXT,
                    last_login TEXT, UNIQUE(w,person));
            """)

    def ensure(self, identity):
        c = self.config
        kind, subject = ("team", identity.team) if identity.team else ("personal", identity.account)
        with self.lock:
            with self.store.transaction() as db:
                key = (c.project, c.instance, kind, subject)
                found = db.execute(
                    "SELECT w,system_actor FROM sso_spaces WHERE project=? AND instance=? AND kind=? AND subject=?",
                    key,
                ).fetchone()
                if not found:
                    w, system = uid(), uid()
                    db.execute("INSERT INTO workspaces VALUES(?,?,?)", (w, uid(), identity.company))
                    db.execute("INSERT INTO sso_spaces VALUES(?,?,?,?,?,?)", (w, *key, system))
                    # SSO changes who can access the workspace. Keep existing analysis-only restrictions.
                    self.store.put(
                        db,
                        w,
                        "authority",
                        {
                            "mode": "local_test_data_only",
                            "purpose": "analytics",
                            "persistent": True,
                            "authorization": "cangshan-sso-analysis-only",
                        },
                    )
                    grant(db, system, w, "admin")
                else:
                    w, system = found
                    db.execute("UPDATE workspaces SET name=? WHERE id=?", (identity.company, w))
                space = dict(db.execute("SELECT * FROM workspaces WHERE id=?", (w,)).fetchone())
            if w not in self.ready:
                self.initialize(ProvisionStore(self.store.path.parent, space, system))
                self.ready.add(w)
        return w

    def login(self, identity, api_token, expiry):
        w = self.ensure(identity)
        c = self.config
        initial = "personal" if not identity.team else "pending"
        if identity.team and identity.account in c.admins.get(identity.team, []):
            initial = "admin"
        with self.store.transaction() as db:
            key = (c.project, c.instance, identity.account)
            db.execute(
                """INSERT INTO sso_people VALUES(?,?,?,?,?,?) ON CONFLICT(project,instance,account)
                       DO UPDATE SET name=excluded.name,last_login=excluded.last_login""",
                (uid(), *key, identity.name, now()),
            )
            person = db.execute(
                "SELECT id FROM sso_people WHERE project=? AND instance=? AND account=?", key
            ).fetchone()[0]
            staff = db.execute("SELECT * FROM sso_staff WHERE w=? AND person=?", (w, person)).fetchone()
            if staff and staff["role"] == "disabled":
                reject("企业管理员已停用此账号，请联系管理员。")
            if not staff:
                actor = uid()
                db.execute(
                    "INSERT INTO sso_staff VALUES(?,?,?,?,1,?,?)",
                    (actor, person, w, initial, identity.team_role, now()),
                )
                grant(db, actor, w, initial)
                self.store.audit(db, actor, w, "account.join." + initial, actor)
            else:
                actor = staff["actor"]
                db.execute(
                    "UPDATE sso_staff SET last_login=?,platform_role=? WHERE actor=?",
                    (now(), identity.team_role, actor),
                )
                if initial == "admin" and staff["role"] == "pending":
                    self.change(db, actor, w, actor, "admin")
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(api_token.encode()), actor, expiry))
            self.store.audit(db, actor, w, "account.login", actor)
            return actor

    def current(self, db, token):
        actor = self.store.actor(db, token)
        row = db.execute(
            """SELECT m.actor,m.role,m.revision,p.name,p.account,s.subject,s.kind,w.id,w.org,w.name company
            FROM sso_staff m JOIN sso_people p ON p.id=m.person JOIN sso_spaces s ON s.w=m.w
            JOIN workspaces w ON w.id=m.w WHERE m.actor=? AND s.project=? AND s.instance=?""",
            (actor, self.config.project, self.config.instance),
        ).fetchone()
        if not row or row["role"] == "disabled":
            reject("账号不可用。", 401)
        if row["role"] in ACTIVE:
            self.store.authorize(db, actor, row["id"])
        return {
            "member": row["actor"],
            "name": row["name"],
            "account": row["account"],
            "role": row["role"],
            "team": row["subject"] if row["kind"] == "team" else "",
            "workspace": {"id": row["id"], "org": row["org"], "name": row["company"]},
        }

    def profile(self, token):
        with self.store.connection() as db:
            return self.current(db, token)

    def members(self, token, update=None):
        with self.store.transaction() as db:
            user = self.current(db, token)
            if user["role"] != "admin" or not user["team"]:
                reject("只有企业管理员可管理成员。")
            w = user["workspace"]["id"]
            if update is not None:
                if (
                    not isinstance(update, dict)
                    or update.get("role") not in ASSIGNABLE
                    or not isinstance(update.get("member"), str)
                ):
                    reject("请选择成员和岗位。", 422)
                target = update["member"]
                if target == user["member"]:
                    reject("不能更改自己的管理员权限。")
                row = db.execute(
                    "SELECT role,revision FROM sso_staff WHERE actor=? AND w=?", (target, w)
                ).fetchone()
                if not row:
                    reject("未找到本企业成员。", 404)
                if update.get("revision") != row["revision"]:
                    reject("成员权限已更新，请刷新后重试。", 409)
                if row["role"] != update["role"]:
                    self.change(db, user["member"], w, target, update["role"])
            return [
                dict(row)
                for row in db.execute(
                    """SELECT m.actor member,m.role,m.revision,p.name,p.account,m.last_login lastLogin
                FROM sso_staff m JOIN sso_people p ON m.person=p.id WHERE m.w=?
                ORDER BY (m.role='pending') DESC,(m.role='disabled'),m.last_login DESC""",
                    (w,),
                )
            ]

    def change(self, db, actor, w, target, role):
        db.execute("UPDATE sso_staff SET role=?,revision=revision+1 WHERE actor=? AND w=?", (role, target, w))
        grant(db, target, w, role)
        db.execute("DELETE FROM sessions WHERE actor=?", (target,))
        self.store.audit(db, actor, w, "account.role." + role, target)

    def leave(self, token):
        with self.store.transaction() as db:
            try:
                user = self.current(db, token)
            except Failure:
                return
            db.execute("DELETE FROM sessions WHERE hash=?", (digest(token.encode()),))
            self.store.audit(db, user["member"], user["workspace"]["id"], "account.logout", user["member"])
