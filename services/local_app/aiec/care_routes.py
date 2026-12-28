"""Private operator API and a separately scoped, expiring visitor capability."""

import base64
import json
import secrets
import time

from fastapi import Request
from starlette.concurrency import run_in_threadpool

from . import care_automation as auto
from . import care_desk as desk
from . import care_queries, care_reasoning
from .care_desk import require, string
from .store import digest


def media_data(db, w, d, identifier):
    row = db.execute(
        "SELECT mime,value FROM care_media WHERE id=? AND w=? AND d=?", (string(identifier), w, d)
    ).fetchone()
    require(row, "附件不存在。", 404)
    return "data:" + row[0] + ";base64," + base64.b64encode(row[1]).decode()


def guest_post(m):
    keys = ("id", "text", "role", "at", "kind", "media", "rating", "relevant", "helpful", "vote", "viewed")
    msg = {k: m[k] for k in keys if k in m}
    if m.get("product"):
        msg["product"] = {
            k: v for k, v in m["product"].items() if k in ("name", "brand", "features", "price", "image")
        }
    return msg


def guest_call(store, token, data, key, guard):
    require(isinstance(data, dict) and len(token) == 43, "聊天链接无效。", 403)
    action = data.get("action")
    require(action in ("read", "customer", "feedback", "media"), "请选择有效操作。")
    with store.connection() if action in ("read", "media") else store.transaction() as db:
        row = db.execute(
            """SELECT c.w,c.d,c.body FROM care_visitors v JOIN care_rooms c ON c.id=v.cid
            WHERE v.token=? AND v.expires>?""",
            (digest(token.encode()), time.time()),
        ).fetchone()
        require(row, "链接已失效，请联系店铺获取新链接。", 403)
        w, d = row[:2]
        r = json.loads(row[2])
        cid = r["id"]
        if action == "media":
            identifier = string(data.get("id"))
            match = db.execute(
                """SELECT 1 FROM care_posts WHERE cid=? AND role='staff'
               AND (json_extract(body,'$.media')=? OR json_extract(body,'$.product.image')=?)""",
                (cid, identifier, identifier),
            ).fetchone()
            require(match, "该会话无此附件。", 404)
            return {"src": media_data(db, w, d, identifier)}
        if action in ("customer", "feedback"):
            require(isinstance(key, str) and 1 <= len(key) <= 100, "请重新提交消息。")
            old = db.execute("SELECT sha FROM care_requests WHERE cid=? AND key=?", (cid, key)).fetchone()
            if old:
                require(old[0] == digest(data), "重复提交的内容不同。", 409)
            else:
                require(
                    db.execute("SELECT count(*) FROM care_requests WHERE cid=?", (cid,)).fetchone()[0] < 3000,
                    "本次会话消息过多，请联系店铺。",
                    429,
                )
                desk.change(db, w, d, r, action, data, time.time())
                if action == "customer":
                    auto.received(db, w, d, r, time.time(), guard)
                else:
                    auto.stop_if_changed(db, r)
                db.execute("INSERT INTO care_requests VALUES(?,?,?)", (cid, key, digest(data)))
        page = data.get("page", 0)
        require(type(page) == int and 0 <= page <= 100000, "请检查页码。")
        if action == "read" and data.get("rev") == r["rev"] and page == 0:
            return {"unchanged": True}
        return {
            "rev": r["rev"],
            "closed": r["state"]["lifecycle"] == "closed",
            "demo": bool(d),
            "more": r["count"] > (page + 1) * 30,
            "posts": [guest_post(m) for m in desk.posts(db, cid, 30, page * 30)],
        }


def register_care(app, http, support):
    store = http.store
    desk.initialize(store)
    auto.initialize(store)
    root = "/local/workspaces/{workspace}/care"

    def guard(db, actor, w, write=False):
        support.guard(db, actor, w, "support.draft" if write else "support.read")

    app.state.launch_care = lambda: auto.launch(store, guard)
    app.state.care_guard = guard

    @app.get(root)
    def overview(
        workspace: str,
        request: Request,
        demo: bool = False,
        cid: str = "",
        search: str = "",
        status: str = "all",
        offset: int = 0,
        page: int = 0,
        focus: str = "chat",
        term: str = "",
        start: str = "",
        end: str = "",
        hpage: int = 0,
        scope: bool = False,
        days: int = 0,
    ):
        with store.connection() as db:
            guard(db, http.access(db, request, workspace), workspace)
            if demo and not db.execute("SELECT 1 FROM care_seeded WHERE w=?", (workspace,)).fetchone():
                with store.transaction() as other:
                    desk.seed(other, workspace)
            db.execute("BEGIN")
            data = care_queries.desk(
                db,
                workspace,
                demo,
                cid,
                search.strip(),
                status,
                offset,
                page,
                focus,
                term.strip(),
                start,
                end,
                hpage,
                scope,
                days,
            )
            auto.info(db, workspace, demo, data)
        return http.envelope(workspace, data)

    @app.get(root + "/media/{identifier}")
    def get_media(workspace: str, identifier: str, request: Request, demo: bool = False):
        with store.connection() as db:
            guard(db, http.access(db, request, workspace), workspace)
            return http.envelope(workspace, {"src": media_data(db, workspace, demo, identifier)})

    @app.post(root + "/{action}")
    async def execute(workspace: str, action: str, request: Request, demo: bool = False):
        data = await http.json_body(request)
        require(isinstance(data, dict) and isinstance(data.get("input"), dict), "请核对输入格式。")
        key = request.headers.get("Idempotency-Key")
        token = http.token(request)
        w = workspace
        d = demo
        payload = data["input"]

        def run():
            def current(db):
                r = desk.load(db, w, d, data.get("id"))
                require(r["rev"] == data.get("rev"), "会话有新消息，请核对后再操作。", 409)
                return r

            generated = None
            if action == "invite":
                with store.transaction() as db:
                    guard(db, http.access(db, request, w), w, True)
                    r = current(db)
                    require(r["state"]["lifecycle"] != "closed", "请先重新打开会话。")
                    secret = secrets.token_urlsafe(32)
                    db.execute(
                        "INSERT OR REPLACE INTO care_visitors VALUES(?,?,?)",
                        (digest(secret.encode()), r["id"], time.time() + 7 * 86400),
                    )
                    store.audit(db, store.actor(db, token), w, "care:invite", r["id"])
                return http.envelope(w, {"id": r["id"], "secret": secret})
            if action == "model":
                require(not d and payload.get("confirmed") is True, "请确认是否使用已配置的文字服务。")
                require(key and len(key) <= 200, "请重新提交生成请求。")
                # Reserve before external I/O. A retry must never charge twice, even after timeout.
                with store.transaction() as db:
                    actor = http.access(db, request, w)
                    guard(db, actor, w, True)
                    done = db.execute(
                        "SELECT fingerprint,reply FROM commands WHERE workspace=? AND actor=? AND operation='care:0:model' AND key=?",
                        (w, actor, key),
                    ).fetchone()
                    if done:
                        require(done[0] == digest(data), "提交内容已经改变。", 409)
                        return http.envelope(w, json.loads(done[1]))
                    r = current(db)
                    require(
                        r["insight"]
                        and r["waiting"]
                        and r["state"]["ownership"] == "assistant"
                        and r["state"]["lifecycle"] != "closed",
                        "请在待回复的 AI 会话中使用。",
                    )
                    require(
                        not db.execute(
                            "SELECT 1 FROM care_generations WHERE cid=? AND rev=? AND started>?",
                            (r["id"], r["rev"], time.time() - 120),
                        ).fetchone(),
                        "正在生成或刚刚请求过回复，请稍后查看。",
                        409,
                    )
                    require(
                        db.execute(
                            "INSERT OR IGNORE INTO care_generations VALUES(?,?,?,?,?,?)",
                            (w, actor, key, r["id"], r["rev"], time.time()),
                        ).rowcount,
                        "已提交过该请求，请先刷新会话。",
                        409,
                    )
                    db.execute("DELETE FROM care_queue WHERE cid=?", (r["id"],))
                    policy = auto.settings(db, w, d)
                    recent = desk.posts(db, r["id"], 12)
                    products = desk.ranked(db, w, d, r)
                generated = care_reasoning.language_result(r, recent, products, policy)

            def commit(db, actor):
                if action == "settings":
                    return 200, auto.configure(db, w, d, actor, payload)
                if action == "create":
                    at = time.time()
                    r = desk.new(payload, at)
                    if d and payload.get("text"):
                        desk.incoming(db, w, d, r, payload, at)
                    desk.save(db, w, d, r)
                    if r["waiting"]:
                        auto.received(db, w, d, r, at, guard)
                    return 200, {"id": r["id"]}
                if action == "product":
                    return 200, {"product": desk.product(db, w, d, payload)["id"]}
                r = current(db)
                if action in ("customer", "feedback"):
                    require(d, "由顾客在专属会话页发送消息和评价。", 403)
                if action == "model":
                    require(
                        auto.settings(db, w, d) == policy
                        and digest(desk.ranked(db, w, d, r)) == digest(products),
                        "商品或接待设置已变更，请重新核对。",
                        409,
                    )
                if action == "answer":
                    payload.pop("byFAQ", None)
                desk.change(db, w, d, r, action, generated if action == "model" else payload, time.time())
                if action == "customer":
                    auto.received(db, w, d, r, time.time(), guard)
                else:
                    auto.stop_if_changed(db, r)
                    if action == "model":
                        auto.route(db, w, d, r, policy, time.time())
                return 200, {"id": r["id"]}

            _, result = store.command(
                token,
                w,
                "care:" + str(int(d)) + ":" + action,
                key,
                data,
                commit,
                precheck=lambda db, actor: guard(db, actor, w, True),
            )
            return http.envelope(w, result)

        return await run_in_threadpool(run)

    @app.post("/local/care/visit")
    async def visit(request: Request):
        data = await http.json_body(request)
        return await run_in_threadpool(
            guest_call, store, http.token(request), data, request.headers.get("Idempotency-Key"), guard
        )
