"""Indexed search and measurements, scoped to one workspace and example flag."""

import json
from datetime import datetime, timedelta

from . import care_reasoning as signals
from . import model_gateway
from .care_desk import CN, goods, load, posts, ranked, require


def boundary(value, until=False):
    try:
        day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=CN)
        return (day + timedelta(days=int(until))).timestamp()
    except (ValueError, OverflowError):
        require(False, "请检查筛选日期。")


def history(db, w, d, q, start, end, page, cid=""):
    args = [w, d]
    cond = " FROM care_posts m JOIN care_rooms c ON c.id=m.cid WHERE c.w=? AND c.d=?"
    if cid:
        cond += " AND c.id=?"
        args.append(cid)
    if q:
        if len(q) >= 3:
            cond += " AND m.rowid IN (SELECT rowid FROM care_words WHERE care_words MATCH ?)"
            args.append('"' + q.replace('"', '""') + '"')
        else:
            cond += " AND instr(lower(json_extract(m.body,'$.text')),lower(?))>0"
            args.append(q)
    if start:
        cond += " AND m.at>=?"
        args.append(boundary(start))
    if end:
        cond += " AND m.at<?"
        args.append(boundary(end, True))
    require(not (start and end and start > end), "开始日期不能晚于结束日期。")
    total = db.execute("SELECT count(*)" + cond, args).fetchone()[0]
    query = """SELECT m.cid,json_extract(c.body,'$.name'),m.at,m.role,json_extract(m.body,'$.text'),m.id,
        (SELECT count(*) FROM care_posts newer WHERE newer.cid=m.cid AND newer.rowid>m.rowid)"""
    rows = db.execute(query + cond + " ORDER BY m.at DESC,m.rowid DESC LIMIT 10 OFFSET ?", args + [page * 10])
    return {
        "total": total,
        "items": [
            {"cid": i, "name": n, "at": t, "role": r, "text": v, "id": m, "page": skip // 40}
            for i, n, t, r, v, m, skip in rows
        ],
    }


def stats(db, w, d, days):
    start = (
        (
            datetime.now(CN).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
        ).timestamp()
        if days
        else 0
    )
    args = (w, d, start)
    group = " FROM care_rooms c WHERE c.w=? AND c.d=? AND json_extract(c.body,'$.first')>=?"
    row = db.execute(
        """SELECT count(*) AS total, count(json_extract(body,'$.resolved')) AS closed,
        sum(json_extract(body,'$.resolved')) AS solved,
        avg(json_extract(body,'$.replySeconds')) AS response,count(json_extract(body,'$.replySeconds')) AS answered,
        count(json_extract(body,'$.transfer')) AS requested,
        count(json_extract(body,'$.transfer.accepted')) AS accepted,
        count(json_extract(body,'$.transfer.correct')) AS reviewed,
        sum(json_extract(body,'$.transfer.correct')) AS correct,
        sum(CASE WHEN json_extract(body,'$.transfer.accepted') IS NOT NULL THEN json_extract(body,'$.resolved') END) AS manualSolved,
        count(CASE WHEN json_extract(body,'$.transfer.accepted') IS NOT NULL THEN json_extract(body,'$.resolved') END) AS manualClosed,
        avg(json_extract(body,'$.transfer.accepted')-json_extract(body,'$.transfer.at')) AS wait"""
        + group,
        args,
    ).fetchone()
    stats = {k: (round(v, 2) if v is not None else None) for k, v in dict(row).items()}
    messages = """ FROM care_posts m JOIN care_rooms c ON m.cid=c.id
             WHERE c.w=? AND c.d=? AND json_extract(c.body,'$.first')>=?"""
    stats.update(
        dict(
            db.execute(
                """SELECT count(json_extract(m.body,'$.rating')) AS rated,
      round(avg(json_extract(m.body,'$.rating')),2) AS stars,
      sum(json_extract(m.body,'$.rating')>=4) AS happy,
      round(avg(CASE WHEN json_extract(m.body,'$.owner')='human' THEN json_extract(m.body,'$.rating') END),2) AS manualStars,
      sum(json_extract(m.body,'$.helpful')) AS helpful,sum(json_extract(m.body,'$.relevant')) AS relevant,
      count(json_extract(m.body,'$.product')) AS sent, sum(json_extract(m.body,'$.viewed')) AS viewed,
      sum(json_extract(m.body,'$.vote')='喜欢') AS likes, count(json_extract(m.body,'$.vote')) AS voted"""
                + messages
                + " AND m.role='staff'",
                args,
            ).fetchone()
        )
    )
    for key in ("topic", "intent", "mood"):
        sql = (
            "SELECT json_extract(m.body,'$.analysis."
            + key
            + "'),count(*)"
            + messages
            + " AND role='customer' GROUP BY 1 ORDER BY 2 DESC"
        )
        stats[key] = [list(x) for x in db.execute(sql, args)]
    return stats


def desk(db, w, d, cid, search, status, offset, page, focus, term, start, end, hpage, scope, days):
    filters = {
        "all": "",
        "waiting": "AND json_extract(body,'$.waiting')=1",
        "pending": "AND json_extract(body,'$.state.ownership')='transfer_requested'",
        "human": "AND json_extract(body,'$.state.ownership')='human' AND json_extract(body,'$.state.lifecycle')!='closed'",
        "high": "AND json_extract(body,'$.insight.high')=1 AND json_extract(body,'$.state.lifecycle')!='closed'",
        "closed": "AND json_extract(body,'$.state.lifecycle')='closed'",
    }
    require(
        status in filters and days in (0, 7, 30) and all(0 <= n <= 100000 for n in (offset, page, hpage)),
        "请检查筛选项。",
    )
    require(len(term) <= 100 and len(search) <= 80, "请缩短关键词。")
    cond = " FROM care_rooms WHERE w=? AND d=? " + filters[status]
    args = [w, d]
    if search:
        cond += " AND (instr(lower(json_extract(body,'$.name')),lower(?))>0 OR instr(lower(json_extract(body,'$.last')),lower(?))>0)"
        args += [search, search]
    total = db.execute("SELECT count(*)" + cond, args).fetchone()[0]
    rooms = []
    for row in db.execute(
        "SELECT body"
        + cond
        + """ ORDER BY (json_extract(body,'$.state.ownership')='transfer_requested') DESC,
        json_extract(body,'$.waiting') DESC, COALESCE(json_extract(body,'$.insight.priority'),0) DESC, updated DESC LIMIT 20 OFFSET ?""",
        args + [offset * 20],
    ):
        r = json.loads(row[0])
        rooms.append(
            {
                "id": r["id"],
                "name": r["name"],
                "at": r["updated"],
                "state": r["state"],
                "last": r["last"],
                "waiting": r["waiting"],
                "high": bool((r["insight"] or {}).get("high")),
            }
        )
    if not cid and rooms:
        cid = rooms[0]["id"]
    r = load(db, w, d, cid) if cid else None
    items = (
        ranked(db, w, d, r)
        if r
        else [dict(**g, score=0, why=[], likes=0, dislikes=0, views=0) for g in goods(db, w, d)]
    )
    if r:
        disabled = [
            dict(**g, score=0, why=[], likes=0, dislikes=0, views=0)
            for g in goods(db, w, d)
            if not g["enabled"]
        ]
        items += disabled
    data = {
        "rooms": rooms,
        "total": total,
        "room": r,
        "posts": posts(db, cid, 40, page * 40) if cid else [],
        "tips": signals.suggestions(r, [p for p in items if p["enabled"]]) if r else [],
        "products": items,
        "model": model_gateway.configured() and not d,
    }
    if focus in ("history", "archive"):
        data["history"] = history(db, w, d, term, start, end, hpage, cid if scope else "")
    if focus in ("archive", "service", "review", "results", "performance"):
        data["stats"] = stats(db, w, d, days)
    return data
