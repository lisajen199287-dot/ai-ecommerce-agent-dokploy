"""Market insight workflows, isolated per workspace and separate from example data."""

import json
import logging
import os
import sqlite3
import threading
import time
from datetime import date
from fastapi import Request, Response
from starlette.concurrency import run_in_threadpool
from .market_analysis import (
    validate,
    analysis,
    allocate,
    bid,
    number,
    require,
    day,
    text,
    example_tables,
    SCHEMAS,
    TITLES,
)
from .market_monitor import config, poll, refresh_sources, evaluate, make_rule, sms_ready
from .market_reports import snapshot, next_report, markdown, pdf
from .store import Failure, encode, uid, now

CHARTS = [k for k in TITLES if k != "bid"]
LOG = logging.getLogger(__name__)


def defaults(example):
    events = [
        dict(
            id="builtin" + str(i),
            name=name,
            day=str(date.today().year) + d,
            repeat=True,
            enabled=True,
            builtin=True,
        )
        for i, (name, d) in enumerate(
            [
                ("元旦", "-01-01"),
                ("劳动节", "-05-01"),
                ("年中大促", "-06-18"),
                ("国庆节", "-10-01"),
                ("双十一", "-11-11"),
                ("圣诞节", "-12-25"),
            ]
        )
    ]
    s = dict(
        example=example,
        tables=example_tables() if example else {},
        events=events,
        results={},
        inputs={},
        monitors=[],
        feeds=[],
        risks=[],
        captures=[],
        rules=[],
        notices=[],
        charts=["supply", "budget", "reviews", "marketing"],
        reports=[],
        plan=None,
    )
    if example:
        s["inputs"] = {
            "budget": dict(total=3000, goal="成交额"),
            "reviews": dict(brand="山谷杯"),
            "difference": dict(brand="山谷杯"),
            "score": dict(category="保温杯", name="轻量通勤杯", price=109),
        }
        for k in ("budget", "reviews", "supply", "marketing", "score", "difference", "concepts"):
            s["results"][k] = dict(analysis(k, s["inputs"].get(k, {}), s["tables"], events), at=now())
        config(
            s,
            dict(interval=60, source="example", name="山谷杯", metrics=["price", "sales"], keyword=""),
            False,
            True,
        )
        poll(s, s["monitors"][0], True)
    return s


def initialize(store):
    with store.transaction() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS market_states (
          workspace TEXT NOT NULL, example INTEGER NOT NULL, actor TEXT NOT NULL, rev INTEGER NOT NULL,
          body TEXT NOT NULL, due REAL NOT NULL, PRIMARY KEY(workspace,example))""")


def lookup(items, identifier):
    row = next((x for x in items if x["id"] == identifier), None)
    if not row:
        raise Failure(404, "记录已变更，请刷新后重试。")
    return row


def read(db, w, example):
    row = db.execute(
        "SELECT rev,body FROM market_states WHERE workspace=? AND example=?", (w, example)
    ).fetchone()
    return (row[0], json.loads(row[1])) if row else (0, defaults(example))


def save(db, w, actor, rev, s):
    times = [m["next"] for m in s["monitors"] + s["feeds"] if m["enabled"]]
    if s["plan"] and s["plan"]["enabled"]:
        times.append(s["plan"]["next"])
    if any(r["sms"] == "待提交" for r in s["notices"]):
        times.append(0)
    body = encode(s)
    require(len(body.encode()) <= 12 * 1024 * 1024, "当前空间的数据过大，请减少单次导入行数。")
    db.execute(
        "INSERT OR REPLACE INTO market_states VALUES(?,?,?,?,?,?)",
        (w, s["example"], actor, rev + 1, body, min(times, default=1e12)),
    )


def apply(s, k, p):
    require(isinstance(p, dict), "请检查输入格式。")
    example = s["example"]
    if k in SCHEMAS or k == "bid":
        require(
            all(
                isinstance(v, (str, int, float)) and len(str(v)) <= 300
                for name, v in p.items()
                if name != "rows"
            ),
            "请检查输入项，单项不超过 300 个字。",
        )
        if k == "bid":
            p.pop("rows", None)
        else:
            rows = validate(k, p.pop("rows", None))
            s["tables"][k] = rows
            if k == "reviews":
                s["results"].pop("difference", None)
        result = analysis(k, p, s["tables"], s["events"])
        s["inputs"][k] = p
        s["results"][k] = dict(result, at=now())
        if result.get("chart") and k not in s["charts"] and not s.get("custom"):
            s["charts"].append(k)
    elif k == "event":
        name = text(p.get("name"))
        event_day = day(p.get("day"))
        require(len(s["events"]) < 150, "最多可保留 150 个日历事件。")
        require(all((e["day"], e["name"]) != (event_day, name) for e in s["events"]), "这个事件已经添加。")
        s["events"].append(
            dict(id=uid(), name=name, day=event_day, repeat=p.get("repeat") is True, enabled=True)
        )
    elif k in ("monitor", "feed"):
        config(s, p, k == "feed", example)
        poll(s, (s["feeds"] if k == "feed" else s["monitors"])[0], example)
    elif k == "collect":
        require(p.get("group") in ("monitors", "feeds"), "请选择来源。")
        poll(s, lookup(s[p["group"]], p.get("id")), example)
    elif k in ("toggle", "remove"):
        group = p.get("group")
        require(group in ("events", "monitors", "feeds", "rules"), "请选择有效记录。")
        obj = lookup(s[group], p.get("id"))
        if k == "remove":
            require(not obj.get("builtin"), "内置事件可以停用。")
            if group == "monitors":
                require(not any(r["ref"] == obj["id"] for r in s["rules"]), "请先删除该竞品关联的预警规则。")
            s[group].remove(obj)
            if group in ("feeds", "monitors"):
                refresh_sources(s, obj["kind"])
        else:
            obj["enabled"] = not obj["enabled"]
            if obj["enabled"] and group in ("monitors", "feeds"):
                obj["next"] = 0
    elif k == "dashboard":
        charts = p.get("charts")
        require(
            isinstance(charts, list) and charts and all(k in CHARTS for k in charts), "请至少勾选一张图表。"
        )
        s.update(charts=list(dict.fromkeys(charts)), custom=True)
    elif k == "schedule":
        require(p.get("cycle") in ("每日", "每周", "每月"), "请选择报告周期。")
        require(
            p.get("enabled") is not True
            or any(s["results"].get(k) and not s["results"][k].get("outdated") for k in s["charts"]),
            "请先在看板中添加已有结果的图表。",
        )
        plan = dict(
            cycle=p["cycle"],
            hour=number(p.get("hour"), 0, 23, True),
            enabled=p.get("enabled") is True,
            day=number(p.get("day"), 1, 7 if p["cycle"] == "每周" else 31, True),
        )
        plan["next"] = next_report(plan, time.time())
        s["plan"] = plan
    elif k == "report":
        snapshot(s)
    elif k == "rule":
        make_rule(s, p, example)
    elif k == "read":
        lookup(s["notices"], p.get("id"))["read"] = True
    else:
        raise Failure(404, "没有这项功能。")
    if k in ("event", "toggle", "remove") and (k == "event" or p.get("group") == "events"):
        if "forecast" in s["results"]:
            s["results"]["forecast"]["outdated"] = True
    evaluate(s)


def capabilities(s, rev):
    return dict(
        s,
        rev=rev,
        columns={k: v[0].split() for k, v in SCHEMAS.items()},
        titles=TITLES,
        smsReady=sms_ready() and not s["example"],
        shopReady="{id}" in os.getenv("AIEC_MARKET_SHOP_URL", ""),
        decisionReady=bool(os.getenv("AIEC_MARKET_API_TOKEN")),
    )


def decision(operation, p, store=None):
    require(isinstance(p, dict), "需要有效的请求数据。")
    if operation == "budget":
        return allocate(p, validate("budget", p.get("rows")))
    if operation == "bid":
        if "workspace" in p:
            require(store is not None, "该接口需要工作台服务。")
            with store.connection() as db:
                _, state = read(db, text(p["workspace"]), False)
            policy = state["inputs"].get("bid")
            require(policy, "请先在该经营空间设置出价目标。")
            p = {**p, **{k: policy[k] for k in ("goal", "target", "limit")}}
        return bid(p)
    raise Failure(404, "没有这项服务。")


def register_market(app, http):
    store = http.store
    initialize(store)
    root = "/local/workspaces/{workspace}/market"

    @app.get(root)
    def overview(workspace: str, request: Request, example: bool = False):
        with store.transaction() as db:
            actor = http.access(db, request, workspace)
            rev, s = read(db, workspace, example)
            if not rev:
                save(db, workspace, actor, rev, s)
                rev = 1
        return http.envelope(workspace, capabilities(s, rev))

    @app.post(root + "/{action}")
    async def execute(workspace: str, action: str, request: Request, example: bool = False):
        data = await http.json_body(request)
        require(isinstance(data, dict) and isinstance(data.get("input"), dict), "请核对提交内容。")

        def run():
            with store.connection() as db:
                http.access(db, request, workspace)
                rev, s = read(db, workspace, example)
            conflict = Failure(409, "数据已更新，请刷新并核对后再试。", "version_conflict")
            if data.get("rev") != rev:
                raise conflict
            apply(s, action, dict(data["input"]))

            def commit(db, actor):
                row = db.execute(
                    "SELECT rev FROM market_states WHERE workspace=? AND example=?", (workspace, example)
                ).fetchone()
                if not row or row[0] != rev:
                    raise conflict
                save(db, workspace, actor, rev, s)
                return 200, dict(id=str(rev + 1))

            store.command(
                http.token(request),
                workspace,
                f"market:{int(example)}:{action}",
                request.headers.get("Idempotency-Key"),
                data,
                commit,
            )
            with store.connection() as db:
                current, live = read(db, workspace, example)
            return http.envelope(workspace, capabilities(live, current))

        return await run_in_threadpool(run)

    @app.get(root + "/reports/{identifier}/{fmt}")
    def export(workspace: str, identifier: str, fmt: str, request: Request, example: bool = False):
        require(fmt in ("pdf", "md"), "请选择 PDF 或 Markdown。")
        with store.connection() as db:
            http.access(db, request, workspace)
            _, s = read(db, workspace, example)
        doc = lookup(s["reports"], identifier)
        return Response(
            pdf(doc) if fmt == "pdf" else markdown(doc),
            media_type="application/pdf" if fmt == "pdf" else "text/markdown",
            headers={"Content-Disposition": f'attachment; filename="market-{identifier}.{fmt}"'},
        )


def tick(store, stamp=None):
    stamp = time.time() if stamp is None else stamp
    with store.connection() as db:
        rows = db.execute(
            "SELECT workspace,actor,rev,body FROM market_states WHERE due<=? ORDER BY due LIMIT 20", (stamp,)
        ).fetchall()
    for w, actor, rev, body in rows:
        s = json.loads(body)
        with store.connection() as db:
            try:
                store.authorize(db, actor, w)
            except Failure:
                continue
        for m in s["monitors"] + s["feeds"]:
            if m["enabled"] and m["next"] <= stamp:
                poll(s, m, s["example"])
        evaluate(s)
        if s["plan"] and s["plan"]["enabled"] and s["plan"]["next"] <= stamp:
            snapshot(s, True)
            s["plan"]["next"] = next_report(s["plan"], stamp)
        messages = [n for n in s["notices"] if n["sms"] == "待提交" and not s["example"]]
        for n in messages:
            n["sms"] = "提交中，结果待核对"
        with store.transaction() as db:
            if read(db, w, s["example"])[0] != rev:
                continue
            store.authorize(db, actor, w)
            save(db, w, actor, rev, s)
        for msg in messages:
            import httpx

            status = "未提交，短信通道未配置"
            if sms_ready():
                try:
                    r = httpx.post(
                        os.environ["AIEC_MARKET_SMS_URL"],
                        timeout=6,
                        follow_redirects=False,
                        trust_env=False,
                        headers={
                            "Authorization": "Bearer " + os.environ["AIEC_MARKET_SMS_TOKEN"],
                            "Idempotency-Key": msg["id"],
                        },
                        json={
                            "to": os.environ["AIEC_MARKET_SMS_TO"],
                            "message": msg["name"] + " " + msg["message"],
                        },
                    )
                    status = "网关已受理" if r.is_success else "网关未受理"
                except (httpx.HTTPError, ValueError):
                    status = "提交结果未知，请核对网关"
            with store.transaction() as db:
                version, current = read(db, w, False)
                lookup(current["notices"], msg["id"])["sms"] = status
                save(db, w, actor, version, current)


def start_market_scheduler(store, stopped):
    initialize(store)

    def run():
        while not stopped.is_set():
            try:
                tick(store)
            except (sqlite3.Error, Failure, ValueError, RuntimeError):
                LOG.exception("Market scheduler could not finish this interval")
            stopped.wait(5)

    thread = threading.Thread(target=run, daemon=True, name="market-scheduler")
    thread.start()
    return thread
