"""Run via verify.sh in a fresh container with no external network or gateway key."""

import base64
import hashlib
import json
import os
import re
import sys
import time
import uuid
from io import BytesIO

import httpx
from PIL import Image

origin = "http://127.0.0.1:8080"
client = httpx.Client(base_url=origin, trust_env=False, timeout=20)


def wait_for_startup():
    for _ in range(90):
        try:
            if client.get("/healthz").is_success:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    raise RuntimeError("Workbench failed to start")


def request(path, **kwargs):
    if kwargs:
        r = client.post(path, headers={"Idempotency-Key": uuid.uuid4().hex}, **kwargs)
    else:
        r = client.get(path)
    return r.raise_for_status().json()["data"]


def download(info):
    blob = client.get(api + "/artifacts/" + info["version"]["id"] + "/content").raise_for_status().content
    assert len(blob) == info["byte_length"]
    assert hashlib.sha256(blob).hexdigest() == info["version"]["sha256"]
    return blob


def cutout(content, setup):
    artifact = request(
        api + "/artifacts", data={"purpose": "image"}, files={"file": ("sample.jpg", content, "image/jpeg")}
    )
    source = request(local + "/images/sources/" + artifact["version"]["id"])
    data = {
        "source_image": source["artifact"],
        "model_version": setup["model_version"],
        "quality_policy_version": setup["quality_policy_version"],
        "calculation_mode": "evaluation",
        "purpose": "analytics",
    }
    request(local + "/images/authorizations", json=dict(data, confirmed_public_or_fictional=True))
    job = request(api + "/images:remove-background", json=data)
    deadline = time.monotonic() + 150
    while job["state"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(0.7)
        job = request(api + "/jobs/" + job["id"])
    if job["state"] != "succeeded":
        raise RuntimeError((job["state"], job.get("problems")))
    return job["output_version"]["id"]


wait_for_startup()
assert client.post("/__aiec/local/session").status_code == 401
client.headers["Origin"] = origin
assert client.post("/_login", data={"password": os.environ["AIEC_ACCESS_PASSWORD"]}).status_code == 303
assets = re.findall(r'(?:src|href)="\.?(/assets/[^"]+)"', client.get("/").text)
assert assets and all(client.get(path).status_code == 200 for path in assets)
assert client.get("/access.sha256").status_code == 404
client.headers["X-AIEC-Local"] = "1"
session = client.post("/__aiec/local/session").raise_for_status().json()
client.headers["Authorization"] = "Bearer " + session["token"]
workspace = session["workspaces"][0]["id"]
api = "/__aiec/v1/workspaces/" + workspace
local = "/__aiec/local/workspaces/" + workspace
for path in (
    "profiles/plans?purpose=analytics",
    "audiences/definitions?purpose=analytics",
    "audience-packages/saved",
    "seeds/setup",
    "lookalikes/setup",
    "scenarios/setup",
    "guided-strategies",
    "templates/setup",
    "creative-library",
):
    request(local + "/" + path)
request(local + "/guided-copy/check", json={"text": "日常通勤"})
setup = request(local + "/images/setup")
assert setup["enabled"]
print("Login, UI assets, advertising endpoints, copy checks and model setup passed")
market = local + "/market"
example = "?example=1"
state = request(market + example)
assert not request(market)["tables"]
auth = {"Authorization": "Bearer " + os.environ["AIEC_MARKET_API_TOKEN"]}
assert client.post("/api/market/bid", json={}).status_code == 401
budget = {"total": 3000, "goal": "成交额", "rows": state["tables"]["budget"]}
alloc = client.post("/api/market/budget", headers=auth, json=budget).raise_for_status().json()
assert sum(round(row[1] * 100) for row in alloc["rows"]) == 300000
bid = {
    "goal": "目标获客成本",
    "target": 60,
    "limit": 80,
    "click": 3,
    "conversion": 5,
    "value": 109,
    "floor": 12,
    "winning": 35,
}
assert client.post("/api/market/bid", headers=auth, json=bid).raise_for_status().json()["cpm"] == 35
if sys.argv[1] == "create":
    for action, payload in [
        ("forecast", {"rows": state["tables"]["forecast"], "category": "保温杯", "horizon": 14}),
        ("dashboard", {"charts": ["forecast", "supply"]}),
        (
            "rule",
            {
                "name": "测试提醒",
                "metric": "price",
                "ref": state["monitors"][0]["id"],
                "op": "<=",
                "threshold": 100,
            },
        ),
        ("report", {}),
    ]:
        state = request(
            market + "/" + action + example, json={"rev": state["rev"], "input": payload}, timeout=100
        )
    request(market + "/bid", json={"rev": request(market)["rev"], "input": bid})
    # Enabling a paused source schedules a background collection immediately.
    target = {"group": "monitors", "id": state["monitors"][0]["id"]}
    for _ in range(2):
        state = request(market + "/toggle" + example, json={"rev": state["rev"], "input": target})
    deadline = time.monotonic() + 30
    while len(state["captures"]) < 2 and time.monotonic() < deadline:
        time.sleep(0.5)
        state = request(market + example)
assert len(state["captures"]) >= 2 and len(state["notices"]) == 1
bid.update(workspace=workspace, winning=81, limit=1000)
assert not client.post("/api/market/bid", headers=auth, json=bid).raise_for_status().json()["participate"]
assert len(state["results"]["forecast"]["rows"]) == 14 and state["notices"][0]["sms"] == "未启用"
report = state["reports"][0]
assert len(report["sections"]) == 2
prefix = market + "/reports/" + report["id"] + "/"
assert client.get(prefix + "pdf" + example).raise_for_status().content.startswith(b"%PDF")
assert (
    state["results"]["forecast"]["rows"][-1][0] in client.get(prefix + "md" + example).raise_for_status().text
)
print("Market decision API, forecast, alerts, dashboard, PDF and Markdown passed:", sys.argv[1])
sample = sys.stdin.buffer.read()
care = local + "/care"
assert len(request(care + "?demo=1")["rooms"]) >= 4


def operator(action, **payload):
    r = request(care)["room"] or {}
    return request(care + "/" + action, json={"id": r.get("id"), "rev": r.get("rev"), "input": payload})


if sys.argv[1] == "create":
    assert request(care)["room"] is None
    operator(
        "settings",
        version=0,
        automatic=True,
        confirmed=True,
        routes=["requested"],
        faq=[{"question": "客服几点上班", "answer": "上午九点。"}],
    )
    operator("create", name="容器顾客")
    secret = operator("invite")["secret"]
    with httpx.Client(
        base_url=origin,
        trust_env=False,
        headers={"X-AIEC-Local": "1", "Origin": origin, "Authorization": "Bearer " + secret},
    ) as guest:
        assert "在线客服" in guest.get("/care.html").raise_for_status().text
        assert guest.post("/__aiec/local/session").status_code == 401

        def visit(action, **payload):
            return (
                guest.post(
                    "/__aiec/local/care/visit",
                    json=dict(action=action, **payload),
                    headers={"Idempotency-Key": uuid.uuid4().hex},
                )
                .raise_for_status()
                .json()
            )

        visit("customer", text="客服几点上班？")
        assert visit("read")["posts"][-1]["text"] == "上午九点。"
        visit("customer", text="我要买两件蓝色保温杯，麻烦转人工")
        insight = request(care)["room"]["insight"]
        assert insight["high"] and insight["when"] == "立即转人工" and insight["mood"] == "中性", insight
        assert request(care)["room"]["state"]["ownership"] == "transfer_requested"
        operator("accept", agent="小王")
        operator(
            "answer",
            text="请看图",
            kind="image",
            file="data:image/jpeg;base64," + base64.b64encode(sample).decode(),
        )
        view = visit("read")
        assert "顾客要求人工服务。" not in str(view)
        answer = view["posts"][-1]
        assert visit("media", id=answer["media"])["src"].startswith("data:image/jpeg")
        visit("feedback", message=answer["id"], helpful=True, relevant=True, rating=5)
        operator("resolve")
        operator("close", resolved=True, correct=True)
        assert visit("read")["closed"]
archive = request(care + "?focus=archive&term=保温杯")
assert archive["policy"]["automatic"] and archive["policy"]["routes"] == ["requested"]
assert any(m.get("automated") and m["text"] == "上午九点。" for m in archive["posts"])
assert archive["room"]["state"]["lifecycle"] == "closed"
assert archive["history"]["total"] == 1 and archive["stats"]["rated"] == archive["stats"]["manualSolved"] == 1
assert request(care + "/media/" + next(m["media"] for m in archive["posts"] if m.get("media")))[
    "src"
].startswith("data:image/jpeg")
print("Customer chat, scoped guest, handoff, image, archive and feedback passed:", sys.argv[1])
if sys.argv[1] == "create":
    result_id = cutout(sample, setup)
else:
    result_id = request(local + "/images/results")["items"][0]["version"]["id"]
result = request(local + "/images/results/" + result_id)
assert download(result["source_image"]) == sample
output = download(result["result"]["data"]["transparent_image"])
with Image.open(BytesIO(output)) as png, Image.open(BytesIO(sample)) as original:
    assert png.format == "PNG" and png.mode == "RGBA" and png.size == original.size
    low, high = png.getchannel("A").getextrema()
    assert low < 10 and high > 245
observation = json.loads(download(result["diagnostic"]))["observation"]
assert observation["provider"] == "CPUExecutionProvider"
with open("experiments/background-runtime/model-lock.json") as model_lock:
    assert observation["model_sha256"] == json.load(model_lock)["sha256"]
print(
    sys.argv[1],
    "PNG",
    png.size,
    "alpha",
    (low, high),
    "seconds",
    round(observation["total_seconds"], 2),
    "peak MiB",
    round(observation["peak_rss_kib"] / 1024),
)
assert client.get("/healthz").is_success
