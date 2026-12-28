"""Exercise the checklist with isolated local data. No live traffic or billed gateway."""

from datetime import datetime, date, timedelta
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient

from aiec.api import create_app
from aiec.market_analysis import example_tables, validate, analysis
from aiec.market_monitor import parse_product, headlines, evaluate
from aiec.market_routes import apply, defaults, decision, tick
from aiec.market_reports import next_report, CN, markdown, pdf
from aiec.store import Failure


class Calculations(unittest.TestCase):
    def test_budget_rounding_and_target(self):
        for goal in ("成交额", "转化量", "点击量"):
            data = decision("budget", dict(total=100.01, goal=goal, rows=example_tables()["budget"]))
            self.assertEqual(sum(round(row[1] * 100) for row in data["rows"]), 10001)
        self.assertEqual(data["rows"][0][0], "通勤兴趣组")
        with self.assertRaises(Failure):
            decision("budget", dict(total=67, goal="点击量", rows=[["a", 0, 1, 1, 0]]))

    def test_per_impression(self):
        p = dict(target=60, goal="目标获客成本", limit=80, click=3, conversion=5, value=100, floor=5)
        self.assertEqual(decision("bid", p)["cpm"], 80)
        self.assertEqual(decision("bid", dict(p, winning=10.201))["cpm"], 10.21)
        self.assertEqual(decision("bid", dict(p, goal="目标投入产出比", target=3))["cpm"], 50)
        for kw in [dict(floor=81), dict(click=0), dict(conversion=0), dict(winning=81)]:
            self.assertFalse(decision("bid", {**p, **kw})["participate"])

    def test_opportunities_and_competitors(self):
        s = defaults(True)
        result = s["results"]
        self.assertEqual(result["supply"]["rows"][0][-1], "优先关注")
        self.assertEqual(result["concepts"]["rows"][0][:3], ["单手开盖", 3, 1])
        self.assertEqual({r[2] for r in result["reviews"]["rows"]}, {"优点", "痛点"})
        self.assertIn("单手开盖", result["supply"]["summary"])
        self.assertIn("82 分", result["score"]["title"])
        self.assertIn("密封圈", result["difference"]["rows"][0][2])
        self.assertIn("达人内容", result["marketing"]["summary"])
        with self.assertRaises(Failure):
            validate("supply", [["甲", 1, 0], ["甲", 3, 4]])
        with self.assertRaises(Failure):
            analysis("score", dict(category="未录入", name="杯", price=10), s["tables"], [])
        apply(s, "reviews", dict(brand="山谷杯", rows=[["山谷杯", "好看"]]))
        self.assertNotIn("difference", result)

    def test_calendar_and_complete_forecast(self):
        s = defaults(True)
        tomorrow = (date.fromisoformat(s["tables"]["forecast"][-1][0]) + timedelta(days=1)).isoformat()
        apply(s, "event", dict(name="新品发布", day=tomorrow))
        apply(s, "forecast", dict(category="保温杯", horizon=30, rows=s["tables"]["forecast"]))
        result = s["results"]["forecast"]
        self.assertEqual(result["headers"][2:5], ["ARIMA", "Prophet", "LSTM"])
        self.assertIn("新品发布", result["rows"][0][-1])
        self.assertEqual(len(result["rows"]), 30)
        apply(s, "dashboard", dict(charts=["forecast"]))
        apply(s, "report", {})
        doc = s["reports"][0]
        self.assertIn(result["rows"][-1][0], markdown(doc).decode())
        self.assertTrue(pdf(doc).startswith(b"%PDF"))
        apply(s, "toggle", dict(id=s["events"][-1]["id"], group="events"))
        with self.assertRaises(Failure):
            apply(s, "report", {})
        self.assertEqual(len(doc["sections"][0]["rows"]), 30)
        with self.assertRaises(Failure):
            apply(s, "forecast", dict(category="保温杯", horizon=7, rows=s["tables"]["forecast"][:10]))

    def test_weekly_growth_and_missing_baseline(self):
        s = defaults(True)
        rows = [row[:2] + [0] for row in s["tables"]["forecast"][-28:]]
        apply(s, "forecast", dict(category="保温杯", horizon=7, rows=rows))
        f = s["results"]["forecast"]
        self.assertIsNone(f["growth"])
        self.assertEqual(len(f["rows"]), 7)
        self.assertEqual(sum(r[1] for r in f["rows"]), 0)
        apply(s, "rule", dict(name="趋势监控", metric="growth", ref="保温杯", threshold=5, op=">="))
        self.assertFalse(s["notices"])
        for change in [6, 7, 3, 5]:
            f["growth"] = change
            evaluate(s)
        self.assertEqual(len(s["notices"]), 2)

    def test_web_data_and_risk(self):
        item = dict(source="html", keyword="杯", metrics=["price", "sales", "rank"])
        body = '<script type="application/ld+json">{"@context":"https://schema.org","@type":"Product","offers":{"price":"70.5","priceCurrency":"CNY"},"review":{"reviewBody":"好用"},"rank":{"杯":2}}</script>'
        row, reviews = parse_product(item, body.encode())
        self.assertEqual(row, dict(price=70.5, currency="CNY", rank=2))
        self.assertEqual(reviews, ["好用"])
        self.assertEqual(
            headlines(b"<rss><channel><item><title>delay</title></item></channel></rss>", "rss"), ["delay"]
        )
        with self.assertRaises(Failure):
            headlines(b"<!DOCTYPE rss><rss/>", "rss")
        s = defaults(True)
        apply(s, "feed", dict(name="货运", terms="台风,延误", source="example", interval=15))
        apply(s, "collect", dict(group="feeds", id=s["feeds"][0]["id"]))
        self.assertEqual((len(s["risks"]), len(s["notices"])), (1, 1))
        apply(s, "rule", dict(name="台风", metric="risk", ref="台风", threshold=0, op=">="))
        evaluate(s)
        self.assertEqual(len(s["notices"]), 2)
        s["risks"][:0] = [{"title": "台风一号", "id": "a"}, {"title": "台风二号", "id": "b"}]
        evaluate(s)
        evaluate(s)
        self.assertEqual(len(s["notices"]), 4)
        with self.assertRaises(Failure):
            apply(s, "rule", dict(name="测试", metric="risk", ref="台风", threshold=0, op=">=", sms=True))

    def test_cycle(self):
        stamp = datetime(2026, 1, 31, 10, tzinfo=CN).timestamp()
        for cycle, day, expected in [("每日", 1, "02-01"), ("每周", 1, "02-02"), ("每月", 31, "02-28")]:
            due = next_report(dict(cycle=cycle, day=day, hour=9), stamp)
            self.assertEqual(datetime.fromtimestamp(due, CN).strftime("%m-%d %H"), expected + " 09")


class Workspaces(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name))
        self.c = TestClient(self.app, base_url="http://127.0.0.1:8787", headers={"X-AIEC-Local": "1"})
        self.addCleanup(self.c.close)
        session = self.c.post("/local/session").json()
        self.c.headers["Authorization"] = "Bearer " + session["token"]
        self.workspace, other = [w["id"] for w in session["workspaces"]]
        self.path = "/local/workspaces/" + self.workspace + "/market"
        self.other = self.path.replace(self.workspace, other)
        self.s = self.get()

    def get(self, query=""):
        return self.c.get(self.path + query).raise_for_status().json()["data"]

    def post(self, k, **p):
        r = self.c.post(
            self.path + "/" + k,
            json={"rev": self.s["rev"], "input": p},
            headers={"Idempotency-Key": str(uuid4())},
        )
        self.assertEqual(r.status_code, 200, r.text[:200])
        self.s = r.json()["data"]

    def test_isolation_and_saved_policy(self):
        self.assertFalse(self.s["tables"])
        self.assertTrue(self.get("?example=1")["tables"])
        self.post("bid", goal="目标获客成本", target=60, limit=50, click=1, conversion=3, value=30, floor=1)
        b = decision(
            "bid",
            dict(workspace=self.workspace, click=4, conversion=5, value=70, floor=12),
            self.app.state.store,
        )
        self.assertEqual(b["cpm"], 50)
        self.post("supply", rows=example_tables()["supply"])
        self.assertFalse(self.c.get(self.other).json()["data"]["results"])
        self.post("dashboard", charts=["supply"])
        self.post("report")
        url = "/reports/" + self.s["reports"][0]["id"] + "/"
        self.assertEqual(self.c.get(self.other + url + "md").status_code, 404)
        self.assertEqual(self.c.get(self.path + url + "md?example=1").status_code, 404)
        self.assertIn("单手开盖", self.c.get(self.path + url + "md").text)
        self.assertTrue(self.c.get(self.path + url + "pdf").content.startswith(b"%PDF"))
        r = self.c.post(
            self.path + "/report", json={"rev": 1, "input": {}}, headers={"Idempotency-Key": str(uuid4())}
        )
        self.assertEqual(r.status_code, 409)

    @patch.dict(
        os.environ,
        {
            "AIEC_MARKET_SHOP_URL": "https://example.invalid/shops/{id}",
            "AIEC_MARKET_SMS_URL": "https://sms.invalid/submit",
            "AIEC_MARKET_SMS_TOKEN": "fake",
            "AIEC_MARKET_SMS_TO": "fake",
        },
    )
    @patch("httpx.post")
    @patch("aiec.market_monitor.read")
    def test_scheduled_refresh_report_trigger_delivery(self, read, post):
        read.return_value = b'{"price":115,"sales":37,"currency":"CNY","reviews":["great"]}'
        self.post("monitor", source="shop", url="TK101", interval=15, name="杯子", metrics=["price", "sales"])
        read.assert_called_once_with("https://example.invalid/shops/TK101", "json")
        self.assertEqual(self.s["tables"]["reviews"], [["杯子", "great"]])
        self.post(
            "rule",
            name="降价",
            metric="price",
            ref=self.s["monitors"][0]["id"],
            op="<=",
            threshold=100,
            sms=True,
        )
        self.assertFalse(self.s["notices"])
        self.post("dashboard", charts=["capture"])
        self.post("schedule", cycle="每日", day=1, hour=9, enabled=True)
        read.return_value = b'{"price":90,"sales":38,"currency":"CNY"}'
        stamp = max(self.s["plan"]["next"], self.s["monitors"][0]["next"]) + 1
        tick(self.app.state.store, stamp)
        self.s = self.get()
        self.assertTrue(self.s["reports"][0]["automatic"])
        self.assertEqual(self.s["reports"][0]["sections"][0]["rows"][0][1], 90)
        self.assertEqual(self.s["notices"][0]["sms"], "网关已受理")
        self.post("read", id=self.s["notices"][0]["id"])
        self.assertTrue(self.s["notices"][0]["read"])
        tick(self.app.state.store, stamp + 1)
        post.assert_called_once()
        self.assertEqual(post.call_args.kwargs["json"]["to"], "fake")
