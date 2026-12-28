"""Shared conversation lifecycle, messages, media, and customer feedback."""

import base64
import binascii
import colorsys
import json
import re
import time
from collections import Counter
from datetime import timedelta, timezone
from io import BytesIO

from . import care_reasoning as signals
from . import image_codec, support_state
from .store import Failure, encode, uid

CN = timezone(timedelta(hours=8))
FORMS = ("文字", "图片", "语音", "自动")
STAGES = {"new": "开始", "active": "进行中", "closing": "即将结束", "closed": "已结束"}


def require(ok, message, code=422):
    if not ok:
        raise Failure(code, message)


def string(v, limit=80, optional=False):
    require(
        isinstance(v, str) and "\x00" not in v and len(v.strip()) <= limit and (optional or v.strip()),
        f"请填写有效内容，最多 {limit} 字。",
    )
    return v.strip()


def initialize(store):
    with store.connection() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS care_rooms(id TEXT PRIMARY KEY,w TEXT,d INTEGER,updated REAL,body TEXT);
        CREATE INDEX IF NOT EXISTS care_by_space ON care_rooms(w,d,updated DESC);
        CREATE TABLE IF NOT EXISTS care_posts(id TEXT UNIQUE,cid TEXT,at REAL,role TEXT,body TEXT);
        CREATE INDEX IF NOT EXISTS care_by_room ON care_posts(cid,at DESC);
        CREATE VIRTUAL TABLE IF NOT EXISTS care_words USING fts5(content,tokenize='trigram');
        CREATE TABLE IF NOT EXISTS care_goods(id TEXT PRIMARY KEY,w TEXT,d INTEGER,body TEXT);
        CREATE INDEX IF NOT EXISTS care_store ON care_goods(w,d);
        CREATE TABLE IF NOT EXISTS care_media(id TEXT PRIMARY KEY,w TEXT,d INTEGER,mime TEXT,value BLOB);
        CREATE TABLE IF NOT EXISTS care_visitors(token TEXT PRIMARY KEY,cid TEXT UNIQUE,expires REAL);
        CREATE TABLE IF NOT EXISTS care_requests(cid TEXT,key TEXT,sha TEXT,PRIMARY KEY(cid,key));
        CREATE TABLE IF NOT EXISTS care_generations(w TEXT, actor TEXT, key TEXT, cid TEXT, rev INTEGER, started REAL, PRIMARY KEY(w,actor,key));
        CREATE INDEX IF NOT EXISTS care_generation_room ON care_generations(cid,rev);
        CREATE TABLE IF NOT EXISTS care_seeded(w TEXT PRIMARY KEY);
        """)


def media(db, w, d, content, kind):
    require(
        isinstance(content, str) and "," in content and len(content) <= 4300000,
        "请上传 3 MB 以内的图片或语音。",
    )
    prefix, b64 = content.split(",", 1)
    try:
        raw = base64.b64decode(b64, validate=True)
    except (binascii.Error, ValueError):
        raise Failure(422, "请重新选择文件。")
    require(0 < len(raw) <= 3145728, "附件需在 3 MB 以内。")
    color = ""
    if kind == "image":
        try:
            im = image_codec.decode(raw, maximum=3145728).image
        except image_codec.Rejected:
            raise Failure(422, "请选择有效的 JPG、PNG 或 WebP 单张图片。")
        im.thumbnail((1200, 1200))
        rgb = im.convert("RGB")
        sample = rgb.resize((32, 32))
        colors = Counter()
        for r, g, b in (
            sample.get_flattened_data() if hasattr(sample, "get_flattened_data") else sample.getdata()
        ):
            h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
            if v < 0.22:
                tone = "黑色"
            elif s < 0.13:
                tone = "白色" if v > 0.86 else "灰色"
            else:
                tone = (
                    "红色",
                    "橙色",
                    "黄色",
                    "绿色",
                    "绿色",
                    "绿色",
                    "蓝色",
                    "蓝色",
                    "蓝色",
                    "紫色",
                    "粉色",
                    "红色",
                )[round(h * 12) % 12]
            colors[tone] += 1
        color = max(colors, key=lambda k: colors[k] * (0.15 if k == "白色" else 1))
        out = BytesIO()
        rgb.save(out, format="JPEG", quality=88)
        mime = "image/jpeg"
        raw = out.getvalue()
    else:
        require(kind == "voice" and prefix.startswith("data:audio/"), "请选择语音文件。")
        if raw[:4] == b"RIFF" and raw[8:12] == b"WAVE":
            mime = "audio/wav"
        elif raw.startswith((b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")):
            mime = "audio/mpeg"
        elif raw[:4] == b"OggS":
            mime = "audio/ogg"
        elif raw[:4] == b"\x1a\x45\xdf\xa3":
            mime = "audio/webm"
        elif raw[4:8] == b"ftyp":
            mime = "audio/mp4"
        else:
            raise Failure(422, "请上传 MP3、WAV、M4A、OGG 或 WebM 语音。")
    key = uid()
    db.execute("INSERT INTO care_media VALUES(?,?,?,?,?)", (key, w, d, mime, raw))
    return key, color


def goods(db, w, d):
    return [
        json.loads(row[0])
        for row in db.execute("SELECT body FROM care_goods WHERE w=? AND d=? ORDER BY rowid DESC", (w, d))
    ]


def product(db, w, d, p):
    current = goods(db, w, d)
    item = next((x for x in current if x["id"] == p.get("id")), None)
    require(not p.get("id") or item, "商品不存在。", 404)
    if p.get("toggle") and item:
        item["enabled"] = not item["enabled"]
    else:
        require(item or len(current) < 300, "客服商品库最多保留 300 件商品。")
        name = string(p.get("name"))
        require(all(x == item or x["name"] != name for x in current), "已有同名商品，请编辑原商品。")
        price = str(p.get("price"))
        require(
            re.fullmatch(r"\d{1,8}(?:\.\d{1,2})?", price) and float(price) > 0,
            "请输入大于零的商品价格，最多两位小数。",
        )
        item = item or {"id": uid(), "enabled": True}
        item.update(
            name=name,
            brand=string(p.get("brand", ""), 40, True),
            price=float(price),
            features=string(p.get("features"), 300),
        )
        if p.get("photo"):
            item["image"], item["color"] = media(db, w, d, p["photo"], "image")
    db.execute("INSERT OR REPLACE INTO care_goods VALUES(?,?,?,?)", (item["id"], w, d, encode(item)))
    return item


def profile(r, p):
    form = p.get("form", "自动")
    require(form in FORMS, "请选择顾客偏好的回复形式。")
    r.update(name=string(p.get("name"), 40), preference=string(p.get("preference", ""), 180, True), form=form)


def new(p, at):
    r = {
        "id": uid(),
        "rev": 0,
        "started": at,
        "updated": at,
        "state": support_state.initial("等待顾客提问"),
        "turns": 0,
        "insight": None,
        "transfer": None,
        "resolved": None,
        "poor": False,
        "first": None,
        "replySeconds": None,
        "waiting": False,
        "last": "等待顾客发来消息",
        "events": [],
        "count": 0,
    }
    profile(r, p)
    return r


def save(db, w, d, r):
    r["rev"] += 1
    db.execute(
        "INSERT INTO care_rooms VALUES(?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET updated=excluded.updated,body=excluded.body",
        (r["id"], w, d, r["updated"], encode(r)),
    )


def load(db, w, d, cid):
    row = db.execute(
        "SELECT body FROM care_rooms WHERE id=? AND w=? AND d=?", (string(cid, 64), w, d)
    ).fetchone()
    require(row, "当前经营空间里找不到这段会话。", 404)
    return json.loads(row[0])


def posts(db, cid, limit=60, offset=0):
    rows = db.execute(
        "SELECT body FROM care_posts WHERE cid=? ORDER BY rowid DESC LIMIT ? OFFSET ?", (cid, limit, offset)
    )
    return [json.loads(x[0]) for x in rows][::-1]


def add(db, r, at, role, text, **fields):
    msg = dict(id=uid(), role=role, text=text, at=at, **fields)
    result = db.execute(
        "INSERT INTO care_posts VALUES(?,?,?,?,?)", (msg["id"], r["id"], at, role, encode(msg))
    )
    db.execute("INSERT INTO care_words(rowid,content) VALUES(?,?)", (result.lastrowid, text))
    r["updated"] = at
    r["last"] = text[:92]
    r["count"] += 1
    return msg


def set_state(r, key, at):
    r["state"] = support_state.transition(r["state"], key)
    stage = r["state"]["lifecycle"]
    if not r["events"] or r["events"][-1]["stage"] != stage:
        r["events"].append({"at": at, "stage": stage})


def learn(db, w, d, r, a):
    similar = db.execute(
        """SELECT count(*) FROM care_rooms WHERE w=? AND d=? AND id<>?
        AND json_extract(body,'$.transfer.topic')=? AND json_extract(body,'$.transfer.correct')=1
        AND json_extract(body,'$.resolved')=1""",
        (w, d, r["id"], a["topic"]),
    ).fetchone()[0]
    a.update(signals.decision(r, a, similar >= 2))
    r["state"]["topic"] = a["topic"]
    r["insight"] = a


def incoming(db, w, d, r, p, at):
    text = string(p.get("text"), 1200)
    require(r["state"]["lifecycle"] != "closed", "对话已结束，请先重新打开。", 409)
    old = posts(db, r["id"], 10)
    a = signals.analyse(r, text, goods(db, w, d), old)
    if r["state"]["lifecycle"] == "new":
        r["events"].append({"at": at, "stage": "new"})
    if r["state"]["lifecycle"] == "closing":
        set_state(r, "update_topic", at)
    if r["state"]["lifecycle"] == "new":
        set_state(r, "start", at)
    r["turns"] += 1
    if r["first"] is None:
        r["first"] = at
    r.update(lastQuestion=text, waiting=True, draft=None)
    learn(db, w, d, r, a)
    if a["ending"] and r["state"]["ownership"] != "transfer_requested":
        set_state(r, "resolve", at)
    msg = add(db, r, at, "customer", text, analysis=a)
    r["latest"] = msg["id"]


def update_post(db, m):
    db.execute("UPDATE care_posts SET body=? WHERE id=?", (encode(m), m["id"]))


def feedback(db, r, p):
    row = db.execute(
        "SELECT body FROM care_posts WHERE cid=? AND id=? AND role='staff'",
        (r["id"], string(p.get("message"), 64)),
    ).fetchone()
    require(row, "请对已收到的客服回复进行评价。", 404)
    m = json.loads(row[0])
    if "vote" in p:
        require(m.get("product") and p["vote"] in ("喜欢", "不感兴趣", "查看"), "这条消息不含商品。")
        m["viewed"] = True
        if p["vote"] != "查看":
            m["vote"] = p["vote"]
    else:
        rating = p.get("rating")
        require(
            type(rating) == int
            and rating in range(1, 6)
            and type(p.get("relevant")) == bool
            and type(p.get("helpful")) == bool,
            "请选择是否有帮助、是否答题及满意度。",
        )
        m.update(rating=rating, relevant=p["relevant"], helpful=p["helpful"])
        if r.get("lastReply") == m["id"]:
            r["poor"] = not p["helpful"] or not p["relevant"] or rating <= 2
    update_post(db, m)


def votes(db, w, d, cid):
    rows = db.execute(
        """SELECT json_extract(m.body,'$.product.id'),
      SUM(json_extract(m.body,'$.vote')='喜欢'),SUM(json_extract(m.body,'$.vote')='不感兴趣'),
      SUM(coalesce(json_extract(m.body,'$.viewed'),0)),
      SUM(CASE WHEN m.cid=? THEN CASE json_extract(m.body,'$.vote') WHEN '喜欢' THEN 1 WHEN '不感兴趣' THEN -1 ELSE 0 END ELSE 0 END)
      FROM care_posts m JOIN care_rooms c ON m.cid=c.id WHERE c.w=? AND c.d=? AND m.role='staff'
      AND json_extract(m.body,'$.product.id') IS NOT NULL GROUP BY 1""",
        (cid, w, d),
    )
    return {row[0]: tuple(v or 0 for v in row[1:]) for row in rows}


def ranked(db, w, d, r):
    return signals.recommend(r, goods(db, w, d), votes(db, w, d, r["id"]))


def answer(db, w, d, r, p, at):
    state = r["state"]
    require(
        state["lifecycle"] != "closed" and state["ownership"] in ("assistant", "human"),
        "请先接入或重新打开会话。",
        409,
    )
    text = string(p.get("text", ""), 1200, True)
    fields = {"automated": True} if p.get("byFAQ") else {}
    attachment = p.get("file")
    if attachment:
        k = p.get("kind")
        media_id, _ = media(db, w, d, attachment, k)
        fields.update(media=media_id, kind=k)
        text = text or ("[图片]" if k == "image" else "[语音]")
    if p.get("product"):
        item = next((v for v in goods(db, w, d) if v["enabled"] and v["id"] == p.get("product")), None)
        require(item, "商品已下架或不存在。", 409)
        fields["product"] = item
        text = text or f"为您推荐{item['name']}，标价 {item['price']:g} 元。"
    require(text, "请先填写回复或选择附件。")
    if r["replySeconds"] is None and r["first"] is not None:
        r["replySeconds"] = round(at - r["first"], 2)
    msg = add(db, r, at, "staff", text, owner=state["ownership"], **fields)
    r.update(waiting=False, lastReply=msg["id"], draft=None, poor=False)
    if state["ownership"] == "human" and r["transfer"].get("answered") is None:
        r["transfer"]["answered"] = at


def change(db, w, d, r, k, p, at):
    state = r["state"]
    owner = state["ownership"]
    active = state["lifecycle"] != "closed"
    if k == "customer":
        incoming(db, w, d, r, p, at)
    elif k == "answer":
        answer(db, w, d, r, p, at)
    elif k == "feedback":
        feedback(db, r, p)
        if r["insight"]:
            learn(db, w, d, r, r["insight"])
    elif k == "profile":
        profile(r, p)
    elif k == "model":
        require(active and owner == "assistant" and r["insight"], "当前会话不能生成回复。")
        a = r["insight"]
        a.update(intent=p["intent"], mood=p["mood"], meaning=p["meaning"], source="AI 分析")
        if p.get("topic"):
            a["topic"] = p["topic"]
        if p.get("action") == "需要人工":
            a["complex"] = True
        if (
            p.get("action") == "优先跟进"
            and a["intent"] == "购买"
            and not re.search(signals.NEG_BUY, r["lastQuestion"], re.IGNORECASE)
        ):
            a.update(high=True, purchase=True)
        a["recommended"] = p.get("recommended")
        if a["intent"] != "购买":
            a.update(high=False, purchase=False)
        for field, value in p["entities"].items():
            if field not in a["mentions"] and (field not in a["slots"] or value in r["lastQuestion"]):
                a["slots"][field] = value
                if value in r["lastQuestion"]:
                    a["mentions"][field] = value
        learn(db, w, d, r, a)
        row = db.execute(
            "SELECT body FROM care_posts WHERE id=? AND cid=?", (r["latest"], r["id"])
        ).fetchone()
        m = json.loads(row[0])
        m.update(analysis=a)
        update_post(db, m)
        r["draft"] = p["draft"]
    elif k == "transfer":
        require(active and owner == "assistant" and r["insight"], "当前会话不可重复转接。", 409)
        a = r["insight"]
        r["transfer"] = {
            "at": at,
            "note": string(p.get("note"), 360),
            "topic": a["topic"],
            "need": r["lastQuestion"],
            "slots": a["slots"].copy(),
            "intent": a["intent"],
            "mood": a["mood"],
            "accepted": None,
            "correct": None,
        }
        set_state(r, "handoff_requested", at)
        r["draft"] = None
        add(db, r, at, "event", "正在等待人工客服接入")
    elif k == "accept":
        require(active and owner == "transfer_requested", "该会话已被接入或没有等待转接。", 409)
        set_state(r, "handoff_accepted", at)
        r["transfer"].update(accepted=at, agent=string(p.get("agent"), 32))
        add(db, r, at, "event", "人工客服已接入")
    elif k == "resolve":
        require(r["turns"] and owner != "transfer_requested", "请先处理顾客的问题。")
        set_state(r, "resolve", at)
        add(db, r, at, "event", "等待确认处理结果")
    elif k == "close":
        require(type(p.get("resolved")) == bool and owner != "transfer_requested", "请选择本次处理结果。")
        if owner == "human":
            require(type(p.get("correct")) == bool, "请评价本次转接是否必要。")
            r["transfer"]["correct"] = p["correct"]
        if state["lifecycle"] == "active" and r["turns"]:
            set_state(r, "resolve", at)
        set_state(r, "close", at)
        r["resolved"] = p["resolved"]
        r["waiting"] = False
        add(db, r, at, "event", "会话已结束")
    elif k == "reopen":
        set_state(r, "reopen", at)
        r["resolved"] = None
        if r["transfer"]:
            r["transfer"]["correct"] = None
        add(db, r, at, "event", "会话已重新打开")
    else:
        raise Failure(404, "找不到该操作。")
    save(db, w, d, r)


def seed(db, w):
    if not db.execute("INSERT OR IGNORE INTO care_seeded VALUES(?)", (w,)).rowcount:
        return
    now = time.time() - 90
    for name, brand, price, features in [
        ("轻行保温杯", "云朵", 109, "蓝色 500ml，单手开盖，通勤防漏"),
        ("随行保温杯", "山谷", 89, "白色 350ml，轻巧便携"),
        ("城市跑鞋", "晨风", 199, "黑色 42码，透气，适合日常跑步"),
    ]:
        product(db, w, True, {"name": name, "brand": brand, "price": price, "features": features})
    for name, preference, actions in [
        (
            "小林",
            "通勤，喜欢蓝色，预算 120 元",
            [
                ("customer", "你好，云朵轻行保温杯有蓝色 500ml 吗？"),
                ("answer", "有蓝色 500ml 款，标价 109 元。"),
                ("customer", "那我要买两件，预算每件120元，明天能送到杭州吗？"),
            ],
        ),
        (
            "小陈",
            "希望尽快处理售后",
            [
                ("customer", "订单 TK2030415 怎么还没收到？"),
                ("answer", "我先帮您核实物流进度。"),
                ("customer", "我已经催了多次，非常生气！请马上处理，转人工客服！"),
            ],
        ),
        (
            "小夏",
            "日常跑步，喜欢轻便款",
            [
                ("customer", "城市跑鞋多少钱？"),
                ("answer", "城市跑鞋标价 199 元。"),
                ("customer", "谢谢，很满意！"),
                ("close", True),
            ],
        ),
        (
            "小周",
            "",
            [
                ("customer", "订单 TK9021564 重复扣款了，转人工"),
                ("transfer", "请协助核实支付记录"),
                ("accept", "小王"),
                ("answer", "已记录订单号，请勿重复付款。"),
                ("customer", "好的，谢谢"),
                ("close", True),
            ],
        ),
    ]:
        at = now
        r = new({"name": name, "preference": preference}, at)
        for key, value in actions:
            change(
                db,
                w,
                True,
                r,
                key,
                {
                    "transfer": {"note": value},
                    "accept": {"agent": value},
                    "close": {"resolved": True, "correct": True},
                }.get(key, {"text": value}),
                at,
            )
            at += 14
        if r["resolved"]:
            change(
                db,
                w,
                True,
                r,
                "feedback",
                {"message": r["lastReply"], "helpful": True, "relevant": True, "rating": 5},
                at,
            )
        now -= 900
