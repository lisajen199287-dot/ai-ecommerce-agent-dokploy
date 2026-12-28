"""Customer desk tests, including visitor access. No external requests."""

import base64
import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from aiec import care_automation
from aiec.api import create_app
from aiec.care_reasoning import MOODS, analyse, mood
from aiec.store import Failure
from fastapi.testclient import TestClient
from PIL import Image


class Signals(unittest.TestCase):
    def test_tone(self):
        for text, label in [
            ("并不生气", "中性"),
            ("麻烦转人工", "中性"),
            ("不太满意", "不满"),
            ("不开心", "不满"),
            ("气死了", "愤怒"),
            ("太开心了", "高兴"),
            ("刚才很生气，现在满意了", "满意"),
            ("unhappy", "不满"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(MOODS[mood(text)], label)

    def test_intent(self):
        for text, label in [
            ("查一下订单", "查询"),
            ("想买一件", "购买"),
            ("我要投诉", "投诉"),
            ("有什么颜色", "咨询"),
            ("建议增加颜色", "建议"),
            ("不是投诉", "咨询"),
            ("这两件暂时不买", "咨询"),
            ("现在满意了", "咨询"),
        ]:
            with self.subTest(text=text):
                self.assertEqual(analyse({}, text, [], [])["intent"], label)

    def test_negation_and_quotes(self):
        for t in ["我不要转人工", "不想转人工", "别转人工", "界面上写着“转人工”"]:
            with self.subTest(text=t):
                self.assertNotEqual(analyse({}, t, [], [])["human"], "affirmed")
        self.assertFalse(analyse({}, "还没解决", [], [])["ending"])
        self.assertFalse(analyse({}, "谢谢，麻烦转人工", [], [])["ending"])
        self.assertFalse(analyse({}, "我已经下单了", [], [])["high"])


class Desk(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = create_app(Path(tmp.name))
        self.c = TestClient(self.app, base_url="http://127.0.0.1:8787", headers={"X-AIEC-Local": "1"})
        self.addCleanup(self.c.close)
        s = self.c.post("/local/session").json()
        self.c.headers["Authorization"] = "Bearer " + s["token"]
        w, other = [row["id"] for row in s["workspaces"]]
        self.path = "/local/workspaces/" + w + "/care"
        self.other = self.path.replace(w, other)
        self.demo = False
        self.cid = ""

    def get(self, **kw):
        return (
            self.c.get(self.path, params=dict(demo=self.demo, cid=self.cid, **kw))
            .raise_for_status()
            .json()["data"]
        )

    def op(self, action, status=200, **p):
        r = self.get()["room"] or {}
        response = self.c.post(
            self.path + "/" + action,
            params={"demo": self.demo},
            json={"id": r.get("id"), "rev": r.get("rev"), "input": p},
            headers={"Idempotency-Key": uuid4().hex},
        )
        self.assertEqual(
            response.status_code, status, response.text[:150] if status != response.status_code else ""
        )
        if status == 200:
            data = response.json()["data"]
            if action == "create":
                self.cid = data["id"]
            return data

    def customer(self, action="read", status=200, key=None, **kw):
        r = self.c.post(
            "/local/care/visit",
            headers={"Authorization": "Bearer " + self.secret, "Idempotency-Key": key or uuid4().hex},
            json=dict(action=action, **kw),
        )
        self.assertEqual(r.status_code, status)
        return r.json()

    def start(self):
        self.op("create", name="顾客甲", preference="适合通勤", form="语音")
        self.secret = self.op("invite")["secret"]

    def test_example_scope(self):
        self.demo = True
        d = self.get()
        self.assertEqual(len(d["rooms"]), 4)
        self.assertEqual(d["room"]["name"], "小陈")
        self.assertEqual(d["room"]["insight"]["mood"], "愤怒")
        self.assertEqual(d["room"]["insight"]["when"], "立即转人工")
        self.cid = next(x["id"] for x in d["rooms"] if x["name"] == "小林")
        d = self.get()
        self.assertFalse(d["model"])
        self.assertIn("明天送到杭州", d["tips"][0])
        a = d["room"]["insight"]
        self.assertTrue(a["high"])
        self.assertEqual(
            a["slots"],
            {
                "品牌": "云朵",
                "商品": "轻行保温杯",
                "颜色": "蓝色",
                "规格": "500ml",
                "价格": "120元",
                "数量": "两件",
                "时间": "明天",
                "地点": "杭州",
            },
        )
        self.op("customer", text="换成白色的，数量改成三件")
        a = self.get()["room"]["insight"]
        self.assertEqual([a["slots"][k] for k in ["颜色", "数量", "品牌"]], ["白色", "三件", "云朵"])
        correction = self.get()["tips"][0]
        self.assertIn("白色", correction)
        self.assertIn("三件", correction)
        self.assertNotIn("订单号", correction)
        self.op("customer", text="我暂时不买")
        self.assertFalse(self.get()["room"]["insight"]["high"])
        self.op("model", 422, confirmed=True)
        self.assertEqual(self.c.get(self.other, params={"cid": self.cid, "demo": 1}).status_code, 404)
        self.assertEqual(self.c.get(self.path, params={"cid": self.cid}).status_code, 404)
        self.demo = False
        self.cid = ""
        self.assertEqual(self.get(focus="service")["stats"]["total"], 0)

    def test_changed_variant_and_transfer_refusal(self):
        self.demo = True
        self.policy(draft=True, routes=["distress", "requested"])
        self.op("create", name="追问", text="我想要蓝色保温杯 500ml")
        self.op("customer", text="我想要白色保温杯 500ml")
        self.op("customer", text="我想要红色保温杯 500ml")
        d = self.get()
        self.assertFalse(d["room"]["insight"]["repeat"])
        self.assertIn("红色", d["room"]["draft"])
        self.assertFalse(any(p["eligible"] for p in d["products"] if "保温杯" in p["name"]))
        self.op("customer", text="别转人工。")
        self.assertIn("先不转人工", self.get()["room"]["draft"])
        for _ in range(3):
            self.op("customer", text="这件商品能发到杭州吗？")
        self.assertEqual(self.get()["room"]["state"]["ownership"], "transfer_requested")

    def test_link_and_replay(self):
        self.start()
        self.op("customer", 403, text="伪造")
        prev = self.secret
        fresh = self.op("invite")["secret"]
        self.customer(status=403)
        self.secret = fresh
        self.assertNotEqual(prev, fresh)
        self.customer("customer", text="查询订单", key="once")
        self.customer("customer", text="查询订单", key="once")
        self.customer("customer", status=409, text="查询订单2", key="once")
        self.customer("answer", status=422, text="伪造")
        self.assertEqual(len(self.customer()["posts"]), 1)
        self.assertNotIn("analysis", self.customer()["posts"][0])
        with self.app.state.store.transaction() as db:
            self.assertNotIn(fresh, str(list(map(tuple, db.execute("SELECT * FROM care_visitors")))))
            db.execute("UPDATE care_visitors SET expires=1")
        self.customer(status=403)

    def test_handoff_state_and_metrics(self):
        self.start()
        self.customer("customer", text="订单TK1034567重复扣款，请立即转人工！")
        self.op("transfer", note="仅限后台查看")
        self.op("answer", 409, text="先等一下")
        self.op("accept", agent="小王")
        self.op("accept", 409, agent="小林")
        self.op("answer", text="请提供扣款时间")
        view = self.customer()
        self.assertNotIn("仅限后台查看", str(view))
        self.customer("feedback", message=view["posts"][-1]["id"], relevant=True, helpful=True, rating=5)
        self.op("resolve")
        self.customer("customer", text="还没解决")
        self.assertEqual(self.get()["room"]["state"]["lifecycle"], "active")
        self.customer("customer", text="谢谢，解决了")
        self.op("close", 422, resolved=True)
        self.op("close", correct=True, resolved=True)
        self.customer("customer", 409, text="再问一个")
        d = self.get(focus="performance")
        self.assertEqual(
            [e["stage"] for e in d["room"]["events"]],
            ["new", "active", "closing", "active", "closing", "closed"],
        )
        for k in [
            "total",
            "answered",
            "closed",
            "solved",
            "manualClosed",
            "manualSolved",
            "accepted",
            "correct",
            "rated",
            "helpful",
            "relevant",
        ]:
            self.assertEqual(d["stats"][k], 1, k)
        self.assertEqual(d["stats"]["manualStars"], 5)
        self.op("reopen")
        self.assertFalse(self.customer()["closed"])
        self.assertEqual(self.get(focus="service")["stats"]["reviewed"], 0)

    def test_catalog_media_and_learning(self):
        self.start()
        pic = io.BytesIO()
        Image.new("RGB", (32, 32), "blue").save(pic, "PNG")
        uri = "data:image/png;base64," + base64.b64encode(pic.getvalue()).decode()
        for name, price in [("蓝天保温杯", 89), ("通勤保温杯", 90)]:
            self.op("product", name=name, price=price, features="轻巧", photo=uri if price == 89 else "")
        self.customer("customer", text="蓝色保温杯，预算100元")
        first = self.get()["products"][0]
        self.assertEqual(first["color"], "蓝色")
        self.customer("media", 404, id=first["image"])
        self.op("answer", product=first["id"])
        last = self.customer()["posts"][-1]
        self.assertNotIn("enabled", last["product"])
        self.assertTrue(
            self.customer("media", id=last["product"]["image"])["src"].startswith("data:image/jpeg")
        )
        self.customer("feedback", message=last["id"], vote="查看")
        self.customer("feedback", message=last["id"], vote="不感兴趣")
        self.assertNotEqual(self.get()["products"][0]["id"], first["id"])
        self.customer("feedback", message=last["id"], vote="喜欢")
        self.assertEqual(self.get()["products"][0]["id"], first["id"])
        self.customer("feedback", message=last["id"], helpful=False, relevant=False, rating=1)
        self.assertTrue(self.get()["room"]["poor"])
        data = self.get(focus="results")["stats"]
        self.assertEqual((data["voted"], data["likes"], data["viewed"]), (1, 1, 1))
        self.op("product", id=first["id"], toggle=True)
        self.op("answer", 409, product=first["id"])
        self.op("answer", 422, kind="voice", file=uri)
        voice = io.BytesIO()
        with wave.open(voice, "wb") as audio:
            audio.setparams((1, 2, 8000, 0, "NONE", ""))
            audio.writeframes(b"\0" * 1600)
        self.op(
            "answer",
            kind="voice",
            file="data:audio/wav;base64," + base64.b64encode(voice.getvalue()).decode(),
        )
        self.assertEqual(self.customer()["posts"][-1]["kind"], "voice")

    def test_history(self):
        self.start()
        for n in range(42):
            self.customer("customer", text="保温杯第" + str(n) + "次")
        d = self.get(focus="archive", term="保温杯", hpage=4)
        self.assertEqual(d["history"]["total"], 42)
        self.assertEqual(len(d["history"]["items"]), 2)
        self.assertEqual(d["history"]["items"][-1]["page"], 1)
        self.assertEqual(len(self.get(page=1)["posts"]), 2)
        self.assertEqual(self.get(focus="archive", term="温杯")["history"]["total"], 42)
        self.assertEqual(self.get(focus="history", end="2000-01-01")["history"]["total"], 0)
        self.assertEqual(len(self.customer(page=1)["posts"]), 12)

    def test_model_consent_privacy_idempotency(self):
        self.start()
        self.customer("customer", text="保温杯多少钱，电话13812345678")
        with (
            patch("aiec.care_reasoning.model_gateway.configured", return_value=True),
            patch(
                "aiec.care_reasoning.model_gateway.text_fields",
                return_value={
                    "意图": "咨询",
                    "情绪": "中性",
                    "需求": "询价",
                    "实体": "商品=保温杯|品牌=虚构品牌",
                    "回复": "请问您喜欢什么规格？🙂",
                },
            ) as gateway,
        ):
            self.op("model", 422, confirmed=False)
            r = self.get()["room"]
            payload = {"id": r["id"], "rev": r["rev"], "input": {"confirmed": True}}
            self.assertEqual(self.c.post(self.path + "/model", json=payload).status_code, 422)
            gateway.assert_not_called()
            for _ in range(2):
                self.c.post(
                    self.path + "/model", json=payload, headers={"Idempotency-Key": "same"}
                ).raise_for_status()
            gateway.assert_called_once()
            self.assertNotIn("13812345678", str(gateway.call_args))
            d = self.get()
            self.assertIn("🙂", d["room"]["draft"])
            self.assertNotIn("品牌", d["room"]["insight"]["slots"])
            self.assertNotIn("🙂", str(self.customer()))
            self.assertEqual(
                self.c.post(
                    self.path + "/answer",
                    json=dict(payload, input={"text": "过时的回复"}),
                    headers={"Idempotency-Key": "bad"},
                ).status_code,
                409,
            )

    def policy(self, status=200, **kwargs):
        return self.op("settings", status, **{**self.get()["policy"], **kwargs})

    def process_draft(self):
        state = self.app.state
        with state.store.transaction() as db:
            db.execute("UPDATE care_queue SET due=0")
        return care_automation.process(state.store, state.care_guard)

    def test_rule_consent_scoping_and_exact_reply(self):
        faq = [{"question": "保温杯多少钱", "answer": "标准款 109 元。"}]
        self.policy(422, automatic=True, faq=faq)
        self.policy(422, automatic=True, faq=[], confirmed=True)
        self.policy(422, faq=faq * 2)
        self.policy(confirmed=True, automatic=True, faq=faq)
        self.policy(409, version=0)
        self.assertFalse(self.c.get(self.other).json()["data"]["policy"]["automatic"])
        self.assertFalse(self.c.get(self.path, params={"demo": 1}).json()["data"]["policy"]["automatic"])
        self.start()
        first = self.customer("customer", text="保温杯多少钱？", key="a")
        second = self.customer("customer", text="保温杯多少钱？", key="a")
        self.assertEqual(first["posts"], second["posts"])
        self.assertEqual(first["posts"][-1]["text"], faq[0]["answer"])
        self.assertTrue(self.get()["posts"][-1]["automated"])
        self.assertFalse(self.get()["room"]["waiting"])
        self.customer("customer", text="不是问保温杯多少钱，我要退货")
        self.assertTrue(self.get()["room"]["waiting"])
        self.assertEqual(len(self.customer()["posts"]), 3)
        self.assertFalse(self.process_draft())

    def test_handoff_precedence_and_human_takeover(self):
        self.policy(
            routes=["requested", "distress", "sale"],
            automatic=True,
            confirmed=True,
            faq=[{"question": "保温杯多少钱", "answer": "109 元。"}],
        )
        self.start()
        self.customer("customer", text="多次投诉，先别转人工")
        self.assertIsNone(self.get()["room"]["transfer"])
        self.customer("customer", text="请转人工")
        self.assertEqual(self.get()["room"]["state"]["ownership"], "transfer_requested")
        self.assertEqual(self.get(status="pending")["total"], 1)
        self.op("accept", agent="小张")
        self.customer("customer", text="保温杯多少钱")
        self.assertEqual(self.customer()["posts"][-1]["role"], "customer")
        self.op("answer", text="好的，我来核对")
        self.op("close", resolved=True, correct=True)
        self.assertEqual(self.get(focus="service")["stats"]["manualSolved"], 1)
        self.start()
        self.customer("customer", text="今天我要买两件")
        self.assertEqual(self.get()["room"]["state"]["ownership"], "transfer_requested")

    @patch("aiec.model_gateway.configured", return_value=True)
    @patch("aiec.model_gateway.text_fields")
    def test_ai_decides_draft_product_and_escalation(self, model, _):
        self.start()
        self.op("product", name="通勤杯", features="轻巧", price=100)
        self.op("product", name="晴雨杯", features="轻巧", price=110)
        self.policy(422, draft=True)
        self.policy(draft=True, confirmed=True, notes="用一句话回答", routes=["distress"])
        self.customer("customer", text="想看晴雨杯")
        self.customer("customer", text="通勤时用，能介绍一下吗")
        self.assertTrue(self.get()["working"])
        model.return_value = {
            "意图": "咨询",
            "情绪": "中性",
            "需求": "想要通勤时用的杯子",
            "实体": "商品=晴雨杯",
            "回复": "晴雨杯很轻巧。",
            "主题": "商品选择",
            "处理": "常规回复",
            "推荐商品": "晴雨杯",
        }
        self.assertTrue(self.process_draft())
        self.assertFalse(self.process_draft())
        model.assert_called_once()
        self.assertEqual(model.call_args.args[1]["店铺答复要求"], "用一句话回答")
        self.assertEqual(len(model.call_args.args[1]["最近对话"]), 2)
        d = self.get()
        self.assertEqual(d["room"]["draft"], "晴雨杯很轻巧。")
        self.assertEqual(d["room"]["insight"]["source"], "AI 分析")
        self.assertEqual(d["products"][0]["name"], "晴雨杯")
        self.assertIn("符合这次咨询", d["products"][0]["why"])
        self.assertEqual(len(self.customer()["posts"]), 2)
        self.customer("customer", text="事情有些棘手")
        model.return_value.update(
            {
                "意图": "投诉",
                "情绪": "不满",
                "需求": "售后纠纷",
                "主题": "售后处理",
                "处理": "需要人工",
                "推荐商品": "",
            }
        )
        self.process_draft()
        d = self.get()
        self.assertEqual(d["room"]["transfer"]["mood"], "不满")
        self.assertIn("售后纠纷", d["room"]["transfer"]["note"])
        self.assertIsNone(d["room"]["draft"])
        self.assertNotIn("售后纠纷", str(self.customer()))

    @patch("aiec.model_gateway.configured", return_value=True)
    @patch("aiec.model_gateway.text_fields")
    def test_draft_discard_and_no_paid_replay(self, model, _):
        self.start()
        self.policy(draft=True, confirmed=True)
        self.customer("customer", text="请问白色有货吗")

        def changed(*args, **kwargs):
            self.customer("customer", text="换成蓝色")
            return {"意图": "咨询", "情绪": "中性", "需求": "白色", "实体": "颜色=白色", "回复": "旧消息"}

        model.side_effect = changed
        self.process_draft()
        d = self.get()
        self.assertIsNone(d["room"]["draft"])
        self.assertEqual(d["room"]["insight"]["slots"]["颜色"], "蓝色")
        model.side_effect = Failure(502, "服务出错")
        self.process_draft()
        self.assertIn("未完成", self.get()["problem"])
        self.assertFalse(self.process_draft())
        self.customer("customer", text="还有其他颜色吗")
        self.policy(draft=False)
        self.assertFalse(self.process_draft())
        self.assertEqual(model.call_count, 2)

    @patch("aiec.model_gateway.text_fields")
    def test_demo_never_calls_gateway(self, model):
        self.demo = True
        self.policy(draft=True)
        self.op("create", name="小桃", text="蓝色保温杯多少钱")
        self.assertTrue(self.get()["room"]["draft"])
        self.assertFalse(self.process_draft())
        model.assert_not_called()
