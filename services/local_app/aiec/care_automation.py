"""Reception policy and durable, latest-message-only draft jobs for the web service."""

import json
import logging
import re
import sqlite3
import threading
import time

from . import care_desk as desk
from . import care_reasoning as logic
from . import model_gateway
from .care_desk import require, string
from .store import Failure, digest, encode, uid


def initialize(store):
    with store.connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS care_policy(w TEXT,d INTEGER,actor TEXT,body TEXT,PRIMARY KEY(w,d));
        CREATE TABLE IF NOT EXISTS care_queue(
          cid TEXT PRIMARY KEY,w TEXT,msg TEXT,revision INTEGER,policy INTEGER,due REAL,
          token TEXT,started REAL,problem TEXT);
        CREATE INDEX IF NOT EXISTS care_queue_due ON care_queue(due) WHERE token IS NULL AND problem IS NULL;
        """)


def settings(db, w, d):
    row = db.execute("SELECT body FROM care_policy WHERE w=? AND d=?", (w, d)).fetchone()
    if row:
        return json.loads(row[0])
    return {
        "version": 0,
        "draft": False,
        "automatic": False,
        "routes": [],
        "notes": "",
        "faq": [
            {"question": "保温杯多少钱", "answer": "轻行保温杯 109 元，随行保温杯 89 元。您想了解哪一款？"}
        ]
        if d
        else [],
    }


def configure(db, w, d, actor, p):
    old = settings(db, w, d)
    require(p.get("version") == old["version"], "接待设置刚刚更新，请重新打开核对。", 409)
    rules = p.get("routes")
    require(
        isinstance(rules, list) and all(k in ("requested", "distress", "sale") for k in rules),
        "请选择转接条件。",
    )
    faq = p.get("faq")
    require(isinstance(faq, list) and len(faq) <= 30, "最多设置 30 条常见问答。")
    pairs = []
    for f in faq:
        require(isinstance(f, dict), "请填写常见问题和答复。")
        q = string(f.get("question"), 100)
        require(
            normal(q) and all(normal(q) != normal(x["question"]) for x in pairs),
            "请检查空白或重复的常见问题。",
        )
        pairs.append({"question": q, "answer": string(f.get("answer"), 500)})
    draft = p.get("draft") is True
    automatic = p.get("automatic") is True
    require(not automatic or pairs, "请先填写一条允许自动发送的常见问答。")
    if not d:
        require(not draft or model_gateway.configured(), "请先在服务器配置文字服务。")
        require(not (draft or automatic) or p.get("confirmed") is True, "请确认自动处理范围。")
    value = {
        "version": old["version"] + 1,
        "draft": draft,
        "automatic": automatic,
        "routes": list(dict.fromkeys(rules)),
        "notes": string(p.get("notes", ""), 600, True),
        "faq": pairs,
    }
    db.execute("INSERT OR REPLACE INTO care_policy VALUES(?,?,?,?)", (w, d, actor, encode(value)))
    if not d:
        db.execute("DELETE FROM care_queue WHERE w=?", (w,))
    return {"versionNumber": value["version"]}


def normal(text):
    return re.sub(r"[\s。？！!?.]+$", "", text.strip().casefold())


def exact(r, policy):
    key = normal(r.get("lastQuestion", ""))
    return next((f["answer"] for f in policy["faq"] if normal(f["question"]) == key), None)


def route(db, w, d, r, policy, at):
    a = r["insight"]
    if not r["waiting"] or r["state"]["ownership"] != "assistant" or a["human"] == "negated" or a["ending"]:
        return False
    rules = policy["routes"]
    reason = None
    if "requested" in rules and a["human"] == "affirmed":
        reason = "顾客要求人工服务"
    elif "distress" in rules and (a["complex"] or a["mood"] in ("愤怒", "不满") or a["repeat"]):
        reason = "复杂问题或顾客不满"
    elif "sale" in rules and a["high"]:
        reason = "顾客有明确下单意愿"
    if not reason:
        return False
    summary = a.get("meaning") or r["lastQuestion"]
    desk.change(db, w, d, r, "transfer", {"note": f"{reason}。{summary}"[:360]}, at)
    return True


def received(db, w, d, r, at, guard):
    """Called only on a new, committed-in-this-transaction customer post, never on a view."""
    db.execute("DELETE FROM care_queue WHERE cid=?", (r["id"],))
    if r["state"]["ownership"] != "assistant":
        return
    policy = settings(db, w, d)
    if not policy["version"]:
        return
    actor = db.execute("SELECT actor FROM care_policy WHERE w=? AND d=?", (w, d)).fetchone()[0]
    try:
        guard(db, actor, w, True)
    except Failure:
        # Still receive the customer's message when the policy owner lost access.
        return
    if route(db, w, d, r, policy, at):
        return
    a = r["insight"]
    match = exact(r, policy)
    if (
        match
        and policy["automatic"]
        and not r["poor"]
        and not a["complex"]
        and not a["repeat"]
        and a["intent"] in ("咨询", "查询")
        and a["mood"] not in ("愤怒", "不满")
        and not a["ending"]
        and a["human"] != "affirmed"
    ):
        # Never publish free-form generated text. Only the exact approved reply goes to the visitor.
        desk.change(db, w, d, r, "answer", {"text": match, "byFAQ": True}, at)
    elif policy["draft"] and not a["ending"]:
        if d:
            r["draft"] = match or logic.suggestions(r, desk.ranked(db, w, d, r))[0]
            desk.save(db, w, d, r)
        else:
            db.execute(
                "INSERT INTO care_queue VALUES(?,?,?,?,?,?,NULL,NULL,NULL)",
                (r["id"], w, r["latest"], r["rev"], policy["version"], at + 1.5),
            )


def stop_if_changed(db, r):
    db.execute("DELETE FROM care_queue WHERE cid=? AND revision<>?", (r["id"], r["rev"]))


def info(db, w, d, data):
    policy = settings(db, w, d)
    data["policy"] = policy
    r = data["room"]
    if r:
        match = exact(r, policy)
        if match and r["waiting"] and not r["poor"]:
            data["tips"] = [match] + [x for x in data["tips"] if x != match]
        row = db.execute(
            "SELECT started,problem FROM care_queue WHERE cid=? AND revision=?", (r["id"], r["rev"])
        ).fetchone()
        if row:
            if row["problem"] or (row["started"] and row["started"] < time.time() - 120):
                data["problem"] = row["problem"] or "拟稿中断，请核实后手动重试。"
            else:
                data["working"] = True


def ready(db, task, guard):
    w = task["w"]
    actor = db.execute("SELECT actor FROM care_policy WHERE w=? AND d=0", (w,)).fetchone()
    if not actor:
        return
    guard(db, actor[0], w, True)
    r = desk.load(db, w, False, task["cid"])
    policy = settings(db, w, False)
    if (
        policy["version"] == task["policy"]
        and policy["draft"]
        and r["latest"] == task["msg"]
        and r["waiting"]
        and r["rev"] == task["revision"]
        and r["state"]["ownership"] == "assistant"
        and r["state"]["lifecycle"] == "active"
    ):
        return r, policy, actor[0]


def process(store, guard):
    sql = "SELECT * FROM care_queue WHERE token IS NULL AND problem IS NULL AND due<=? ORDER BY due LIMIT 1"
    with store.connection() as db:
        if not db.execute(sql, (time.time(),)).fetchone():
            return False
    marker = uid()
    with store.transaction() as db:
        task = db.execute(sql, (time.time(),)).fetchone()
        if not task:
            return False
        cid = task["cid"]
        db.execute("UPDATE care_queue SET token=?,started=? WHERE cid=?", (marker, time.time(), cid))
    try:
        with store.transaction() as db:
            active = db.execute("SELECT * FROM care_queue WHERE cid=? AND token=?", (cid, marker)).fetchone()
            current = ready(db, task, guard) if active else None
            if not current:
                db.execute("DELETE FROM care_queue WHERE token=?", (marker,))
                return True
            r, policy, actor = current
            recent = desk.posts(db, cid, 12)
            products = desk.ranked(db, task["w"], False, r)
            w = task["w"]
            # Limit unattended usage per visitor and per workspace. Manual requests remain explicit.
            count = db.execute(
                "SELECT count(*),sum(cid=?) FROM care_generations WHERE w=? AND started>=? AND key LIKE 'auto:%'",
                (cid, w, time.time() - 86400),
            ).fetchone()
            require(count[0] < 300 and (count[1] or 0) < 30, "自动拟稿达到当日上限。", 429)
            db.execute(
                "INSERT INTO care_generations VALUES(?,?,?,?,?,?)",
                (w, actor, "auto:" + marker, cid, r["rev"], time.time()),
            )
            source = digest(products)
        result = logic.language_result(r, recent, products, policy)
        with store.transaction() as db:
            if not db.execute("SELECT 1 FROM care_queue WHERE cid=? AND token=?", (cid, marker)).fetchone():
                return True
            current = ready(db, task, guard)
            if current:
                r, policy, actor = current
                require(digest(desk.ranked(db, w, False, r)) == source, "商品已调整，请重新拟稿。", 409)
                desk.change(db, w, False, r, "model", result, time.time())
                route(db, w, False, r, policy, time.time())
                store.audit(db, actor, w, "care:auto-draft", cid)
            db.execute("DELETE FROM care_queue WHERE token=?", (marker,))
    except (
        Failure,
        TypeError,
        ValueError,
        KeyError,
        IndexError,
        AttributeError,
        OSError,
        sqlite3.Error,
    ) as exc:
        message = (
            "过去 24 小时的自动拟稿次数已用完，可手动回复。"
            if isinstance(exc, Failure) and exc.status == 429
            else "自动拟稿未完成，请核实后重试或手动回复。"
        )
        with store.transaction() as db:
            db.execute("UPDATE care_queue SET problem=? WHERE token=?", (message, marker))
    return True


def launch(store, guard):
    # The API process owns the private model credential. Never pass it to the general worker.
    def loop():
        while True:
            try:
                if process(store, guard):
                    continue
            except sqlite3.Error:
                logging.getLogger("uvicorn.error").warning("Customer draft queue unavailable")
            time.sleep(1)

    threading.Thread(target=loop, daemon=True, name="care-drafts").start()
