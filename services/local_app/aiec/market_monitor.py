"""Public sources, recurring checks and delivery. Never run web requests for examples."""

import json
import os
import re
import time
from urllib.parse import quote
from xml.etree import ElementTree as ET

from .https_capture import capture_https, url_parts
from .product_pages import product_node
from .market_analysis import number, require, text, report
from .store import Failure, now, uid

METRICS = {"price": "价格", "sales": "销量", "rank": "关键词排名"}
INTERVALS = [15, 60, 360, 1440]


def public_url(url):
    p = url_parts(url)
    require(p.port in (443, None), "仅支持公开 HTTPS 地址。")
    return url


def read(url, kind):
    media = {"html": "text/html", "json": "application/json", "rss": "application/rss+xml"}[kind]
    out = capture_https(
        public_url(url),
        lambda: None,
        lambda: None,
        media_type=media,
        alternate_media=("text/xml", "application/xml") if kind == "rss" else (),
        method="public-market-v1",
        label="公开来源",
        maximum_bytes=2_000_000,
    )
    return out["raw"]


def config(state, p, risk, example):
    interval = p.get("interval")
    require(interval in INTERVALS, "请选择检查频率。")
    item = dict(
        id=uid(),
        name=text(p.get("name")),
        interval=interval,
        enabled=True,
        next=0,
        status="等待首次检查",
        last=None,
        kind="risk" if risk else "product",
    )
    source = p.get("source")
    if risk:
        require(source in ("json", "rss", "example"), "请选择资讯格式。")
        terms = list(
            dict.fromkeys(x.strip() for x in re.split(r"[,，、\n]", text(p.get("terms"), 240)) if x.strip())
        )
        require(0 < len(terms) <= 20, "请填写 1 至 20 个风险词。")
        item.update(terms=terms)
    else:
        require(source in ("html", "shop", "json", "example"), "请选择商品链接或店铺。")
        fields = p.get("metrics")
        require(
            isinstance(fields, list)
            and 1 <= len(fields) <= 3
            and all(isinstance(x, str) and x in METRICS for x in fields),
            "请至少选择一个监控指标。",
        )
        item.update(metrics=fields, keyword=text(p.get("keyword")) if "rank" in fields else "")
    if example:
        require(source == "example", "示例空间只读取示例数据。")
        url = ""
    elif source == "shop":
        shop = text(p.get("url"))
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", shop), "请输入有效的店铺 ID。")
        template = os.environ.get("AIEC_MARKET_SHOP_URL", "")
        require("{id}" in template, "请先由管理员配置店铺数据源，或选择商品链接。")
        public_url(template.replace("{id}", quote(shop)))
        url = shop
    else:
        require(source != "example", "请填写公开来源。")
        url = public_url(text(p.get("url"), 2000))
    group = state["feeds" if risk else "monitors"]
    require(len(group) < 30, "每个空间最多保存 30 个此类监控。")
    require(not any(x["name"] == item["name"] for x in group), "该名称已在使用，请换一个名称。")
    item.update(source=source, url=url)
    group.insert(0, item)


def parse_product(item, raw):
    obj = product_node(raw)[1] if item["source"] == "html" else json.loads(raw)
    require(isinstance(obj, dict), "未读取到商品数据。")
    offers = obj.get("offers") or {}
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    price = obj.get("price", offers.get("price", offers.get("lowPrice")))
    rank = obj.get("rank")
    if isinstance(rank, dict):
        rank = rank.get(item["keyword"])
    elif obj.get("keyword") != item["keyword"]:
        rank = None
    data = {"price": price, "sales": obj.get("sales", obj.get("unitsSold")), "rank": rank}
    result = {
        k: number(data[k], 1 if k == "rank" else 0, integer=k != "price")
        for k in item["metrics"]
        if data[k] is not None
    }
    require(result, "来源没有所选指标，请检查页面公开字段。")
    if "price" in result:
        result["currency"] = str(offers.get("priceCurrency", obj.get("currency", "")))[:8]
    reviews = obj.get("review", obj.get("reviews", []))
    if isinstance(reviews, dict):
        reviews = [reviews]
    require(isinstance(reviews, list), "评论列表格式不正确。")
    return result, [
        v[:2000]
        for entry in reviews[:200]
        if isinstance(v := (entry.get("reviewBody") if isinstance(entry, dict) else entry), str) and v.strip()
    ]


def collect(s, m, example):
    if example:
        raw = json.dumps(
            dict(
                price=99 - len(s["captures"]) % 8,
                sales=230 + len(s["captures"]) * 5,
                keyword=m["keyword"],
                rank=6,
                currency="CNY",
            )
        ).encode()
    else:
        url = m["url"]
        if m["source"] == "shop":
            template = os.getenv("AIEC_MARKET_SHOP_URL", "")
            require("{id}" in template, "店铺数据源未配置。")
            url = template.replace("{id}", quote(url))
        raw = read(url, "html" if m["source"] == "html" else "json")
    data, reviews = parse_product(m, raw)
    s["captures"].insert(0, dict(id=m["id"], name=m["name"], at=now(), **data))
    del s["captures"][500:]
    saved = s["tables"].setdefault("reviews", [])
    for body in reviews:
        if [m["name"], body] not in saved and len(saved) < 3000:
            saved.append([m["name"], body])
            for key in ("reviews", "difference"):
                if key in s["results"] and s["inputs"].get(key, {}).get("brand") == m["name"]:
                    s["results"][key]["outdated"] = True
    missing = [METRICS[k] for k in m["metrics"] if k not in data]
    return "已采集" + ("，来源缺少" + "、".join(missing) if missing else "")


def headlines(raw, source):
    if source == "rss":
        decoded = raw.decode("utf-8-sig")
        require(
            "<!DOCTYPE" not in decoded.upper() and "<!ENTITY" not in decoded.upper(),
            "请输入不含外部声明的 RSS。",
        )
        return [n.findtext("title", "") for n in ET.fromstring(decoded).findall(".//item")][:200]
    items = json.loads(raw)
    if isinstance(items, dict):
        items = items.get("items")
    require(isinstance(items, list), "资讯源应返回标题列表。")
    return [v.get("title") if isinstance(v, dict) else v for v in items[:200]]


def check_risk(s, m, example):
    titles = (
        ["华南港口受台风影响，多条航线延误", "仓库恢复正常发货"]
        if example
        else headlines(read(m["url"], m["source"]), m["source"])
    )
    count = 0
    for title in titles:
        if not isinstance(title, str) or not title.strip():
            continue
        title = title[:300]
        matches = [k for k in m["terms"] if k.casefold() in title.casefold()]
        if not matches or any(r["source"] == m["id"] and r["title"] == title for r in s["risks"]):
            continue
        entry = dict(
            id=uid(), source=m["id"], name=m["name"], at=now(), title=title, words="、".join(matches)
        )
        s["risks"].insert(0, entry)
        notify(s, "供应链风险 · " + m["name"], title, False)
        count += 1
    del s["risks"][500:]
    return f"检查 {len(titles)} 条，新增 {count} 条风险"


def poll(s, m, example):
    try:
        m["status"] = (check_risk if m["kind"] == "risk" else collect)(s, m, example)
    except Failure as e:
        m["status"] = "检查失败，" + e.detail
    except (ValueError, TypeError, AttributeError, RecursionError, ET.ParseError):
        m["status"] = "检查失败，请核对来源格式。"
    m.update(last=now(), next=time.time() + 60 * m["interval"])
    refresh_sources(s, m["kind"])


def refresh_sources(s, kind):
    if kind == "product":
        latest = {}
        for record in s["captures"]:
            latest.setdefault(record["id"], record)
        rows = []
        for m in s["monitors"]:
            r = latest.get(m["id"])
            if r:
                rows.append(
                    [
                        m["name"],
                        r.get("price", "—"),
                        r.get("currency") or "未标注",
                        r.get("sales", "—"),
                        r.get("rank", "—"),
                        m["keyword"] or "—",
                    ]
                )
        if not rows:
            s["results"].pop("capture", None)
            return
        result = report(
            "竞品最新数据",
            "每个竞品最近一次有效采集，缺失指标用横线表示。",
            "竞品 价格 币种 销量 排名 关键词",
            rows,
        )
        prices = [row for row in rows if row[1] != "—"]
        if prices and len({r[2] for r in prices}) == 1 and prices[0][2] != "未标注":
            result["chart"] = report("", "", "", prices, prices[0][2])["chart"]
        elif sales := [r for r in rows if r[3] != "—"]:
            result["chart"] = report("", "", "", sales, "件", 3)["chart"]
        elif ranks := [r for r in rows if r[4] != "—"]:
            result["chart"] = report("", "", "", ranks, "名", 4)["chart"]
        result["at"] = max(r["at"] for i, r in latest.items() if any(m["id"] == i for m in s["monitors"]))
        s["results"]["capture"] = result
    else:
        counts = [[x["name"], sum(r["source"] == x["id"] for r in s["risks"])] for x in s["feeds"]]
        if not counts:
            s["results"].pop("risk", None)
            return
        s["results"]["risk"] = dict(
            report("供应链风险", "各来源最近保留的风险条数。", "来源 风险数", counts, "条"), at=now()
        )


def sms_ready():
    return os.getenv("AIEC_MARKET_SMS_URL", "").startswith("https://") and bool(
        os.getenv("AIEC_MARKET_SMS_TOKEN") and os.getenv("AIEC_MARKET_SMS_TO")
    )


def notify(s, name, message, sms):
    s["notices"].insert(
        0, dict(id=uid(), name=name, message=message, at=now(), read=False, sms="待提交" if sms else "未启用")
    )
    del s["notices"][500:]


def make_rule(s, p, example):
    metric = p.get("metric")
    require(metric in ("price", "sales", "growth", "risk"), "请选择监控指标。")
    ref = p.get("ref", "")
    if metric in ("price", "sales"):
        require(
            any(x["id"] == ref and metric in x["metrics"] for x in s["monitors"]),
            "请先配置包含此指标的竞品。",
        )
    elif metric == "risk":
        require(s["feeds"], "请先在智能供应链中添加资讯源。")
        ref = text(ref)
    else:
        require(s["results"].get("forecast", {}).get("category") == ref, "请先生成该品类的预测报告。")
    require(p.get("op") in (">=", "<="), "请选择条件。")
    sms = p.get("sms") is True
    require(not sms or (not example and sms_ready()), "短信通道未配置或正在体验示例。")
    require(len(s["rules"]) < 50, "最多保存 50 条规则。")
    s["rules"].insert(
        0,
        dict(
            id=uid(),
            name=text(p.get("name")),
            metric=metric,
            ref=ref,
            op=p["op"],
            threshold=number(p.get("threshold"), -100 if metric == "growth" else 0),
            enabled=True,
            sms=sms,
            matched=False,
        ),
    )


def evaluate(s):
    for rule in s["rules"]:
        if not rule["enabled"]:
            continue
        key = rule["metric"]
        if key == "risk":
            matches = [r for r in s["risks"] if rule["ref"].casefold() in r["title"].casefold()]
            if not matches:
                continue
            # Do not send a backlog of historical notices when a new rule is created.
            last = rule.get("seen")
            unread = next(
                (i for i, record in enumerate(matches) if record["id"] == last), len(matches) if last else 1
            )
            for entry in reversed(matches[:unread]):
                notify(s, rule["name"], entry["title"], rule["sms"])
            rule["seen"] = matches[0]["id"]
            continue
        if key == "growth":
            f = s["results"].get("forecast", {})
            value = f.get("growth") if not f.get("outdated") and f.get("category") == rule["ref"] else None
        else:
            value = next((r[key] for r in s["captures"] if r["id"] == rule["ref"] and key in r), None)
        if value is None:
            continue
        match = value >= rule["threshold"] if rule["op"] == ">=" else value <= rule["threshold"]
        if match and not rule["matched"]:
            label = (
                rule["ref"] + "未来 7 天销量增幅"
                if key == "growth"
                else next(
                    (m["name"] + " · " + METRICS[key] for m in s["monitors"] if m["id"] == rule["ref"]),
                    METRICS[key],
                )
            )
            unit = "%" if key == "growth" else ""
            notify(
                s,
                rule["name"],
                f"{label}为 {value:g}{unit}，达到条件 {rule['op']} {rule['threshold']:g}{unit}。",
                rule["sms"],
            )
        rule["matched"] = match
