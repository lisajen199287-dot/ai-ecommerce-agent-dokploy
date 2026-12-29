"""Durable platform accounts, enterprise membership and local business permissions."""

import threading
import time

from .access import CAPABILITIES
from .cangshan import reject
from .store import Failure, Store, digest, now, uid
from .support_context import CAPABILITIES as SUPPORT

ROLES = ("admin", "user")


class ProvisionStore(Store):
    """Reuse each module's normal workspace setup without exposing the local operator."""

    def __init__(self, directory, workspace, system):
        self.bootstrap = {"workspaces": [workspace], "actor": system}
        super().__init__(directory)

    def context(self, db):
        return self.bootstrap


def grant(db, actor, w, enabled):
    """The two roles share business access. Only admins can manage team members."""
    org = db.execute("SELECT org FROM workspaces WHERE id=?", (w,)).fetchone()[0]
    db.execute("INSERT OR REPLACE INTO members VALUES(?,?,?)", (actor, w, enabled))
    db.execute("INSERT OR REPLACE INTO organization_members VALUES(?,?,?)", (actor, org, enabled))
    for cap in CAPABILITIES:
        db.execute(
            "INSERT OR REPLACE INTO policy_permissions VALUES(?,?,?,?)",
            (actor, w, cap, enabled),
        )
    for cap in SUPPORT:
        db.execute(
            "INSERT OR REPLACE INTO support_permissions VALUES(?,?,?,?)",
            (actor, w, cap, enabled),
        )
    db.execute("INSERT OR REPLACE INTO support_state_permissions VALUES(?,?,?)", (actor, w, enabled))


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
                    actor TEXT PRIMARY KEY, person TEXT, w TEXT, role TEXT NOT NULL CHECK(role IN ('admin','user')),
                    revision INTEGER, platform_role TEXT, last_login TEXT,
                    disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)), UNIQUE(w,person));
            """)
        self._migrate_members()

    def _migrate_members(self):
        # Upgrading the schema and updating all old grants must succeed together.
        with self.store.transaction() as db:
            if any(row["name"] == "disabled" for row in db.execute("PRAGMA table_info(sso_staff)")):
                return
            db.execute("ALTER TABLE sso_staff ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1))")
            members = db.execute(
                """SELECT m.actor,m.w,m.role,s.system_actor
                   FROM sso_staff m JOIN sso_spaces s ON s.w=m.w
                   WHERE m.role IS NULL OR m.role NOT IN ('admin','user')"""
            ).fetchall()
            for member in members:
                # Unknown and explicitly disabled accounts must never gain access during an upgrade.
                disabled = member["role"] not in ("personal", "operations", "support", "pending")
                self.change(db, member["system_actor"], member["w"], member["actor"], "user", disabled)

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
                    grant(db, system, w, True)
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
        initial = "user"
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
            if staff and (staff["disabled"] or staff["role"] not in ROLES):
                reject("此账号已停用，请联系管理员。")
            if not staff:
                actor = uid()
                db.execute(
                    """INSERT INTO sso_staff(actor,person,w,role,revision,platform_role,last_login)
                       VALUES(?,?,?,?,1,?,?)""",
                    (actor, person, w, initial, identity.team_role, now()),
                )
                grant(db, actor, w, True)
                self.store.audit(db, actor, w, "account.join." + initial, actor)
            else:
                actor = staff["actor"]
                db.execute(
                    "UPDATE sso_staff SET last_login=?,platform_role=? WHERE actor=?",
                    (now(), identity.team_role, actor),
                )
                # A team may already have users when its first admin is configured.
                # Do not undo an administrator's explicit demotion on the next login.
                if initial == "admin" and staff["role"] == "user" and not db.execute(
                    "SELECT 1 FROM sso_staff WHERE w=? AND role='admin' AND disabled=0", (w,)
                ).fetchone():
                    self.change(db, actor, w, actor, "admin", False)
            db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
            db.execute("INSERT INTO sessions VALUES(?,?,?)", (digest(api_token.encode()), actor, expiry))
            self.store.audit(db, actor, w, "account.login", actor)
            return actor

    def current(self, db, token):
        actor = self.store.actor(db, token)
        row = db.execute(
            """SELECT m.actor,m.role,m.disabled,m.revision,p.name,p.account,s.subject,s.kind,w.id,w.org,w.name company
            FROM sso_staff m JOIN sso_people p ON p.id=m.person JOIN sso_spaces s ON s.w=m.w
            JOIN workspaces w ON w.id=m.w WHERE m.actor=? AND s.project=? AND s.instance=?""",
            (actor, self.config.project, self.config.instance),
        ).fetchone()
        if not row or row["disabled"] or row["role"] not in ROLES:
            reject("账号不可用。", 401)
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
                    or not isinstance(update.get("member"), str)
                    or not ("role" in update or "disabled" in update)
                    or ("role" in update and update["role"] not in ROLES)
                    or ("disabled" in update and not isinstance(update["disabled"], bool))
                ):
                    reject("请选择有效的角色或账号状态。", 422)
                target = update["member"]
                if target == user["member"]:
                    reject("不能修改自己的角色或停用自己。")
                row = db.execute(
                    "SELECT role,disabled,revision FROM sso_staff WHERE actor=? AND w=?", (target, w)
                ).fetchone()
                if not row:
                    reject("未找到本企业成员。", 404)
                if type(update.get("revision")) is not int or update["revision"] != row["revision"]:
                    reject("成员权限已更新，请刷新后重试。", 409)
                role = update.get("role", row["role"])
                disabled = update.get("disabled", bool(row["disabled"]))
                if role != row["role"] and (disabled or row["disabled"]):
                    reject("请在账号启用时单独修改角色。", 422)
                if role != row["role"] or disabled != row["disabled"]:
                    self.change(db, user["member"], w, target, role, disabled)
            return [
                dict(row, disabled=bool(row["disabled"]))
                for row in db.execute(
                    """SELECT m.actor member,m.role,m.disabled,m.revision,p.name,p.account,m.last_login lastLogin
                FROM sso_staff m JOIN sso_people p ON m.person=p.id WHERE m.w=?
                ORDER BY m.disabled,m.last_login DESC,m.actor""",
                    (w,),
                )
            ]

    def change(self, db, actor, w, target, role, disabled):
        db.execute(
            "UPDATE sso_staff SET role=?,disabled=?,revision=revision+1 WHERE actor=? AND w=?",
            (role, disabled, target, w),
        )
        grant(db, target, w, not disabled)
        db.execute("DELETE FROM sessions WHERE actor=?", (target,))
        event = "account.disabled" if disabled else "account.role." + role
        self.store.audit(db, actor, w, event, target)

    def leave(self, token):
        with self.store.transaction() as db:
            try:
                user = self.current(db, token)
            except Failure:
                return
            db.execute("DELETE FROM sessions WHERE hash=?", (digest(token.encode()),))
            self.store.audit(db, user["member"], user["workspace"]["id"], "account.logout", user["member"])
