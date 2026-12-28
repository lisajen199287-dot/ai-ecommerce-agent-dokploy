"""Business calculations shared by the market workbench and decision API."""

from collections import Counter
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
import math
import re
from statistics import median
from .store import Failure
from .market_models import forecast

SCHEMAS = {
    "budget": ("广告组 消耗 点击量 转化量 成交额", "tniin"),
    "forecast": ("日期 品类 销量", "dti"),
    "concepts": ("日期 内容", "dl"),
    "reviews": ("竞品 评论", "tl"),
    "marketing": ("竞品 广告花费 合作达人数 广告访问 达人访问 自然访问", "tniiii"),
    "supply": ("细分市场 搜索量 在售商品数", "tii"),
    "score": ("品类 需求增长率% 竞品均价 供货成本 交货天数", "tsnni"),
    "difference": ("痛点 案例 改进措施", "ttl"),
}
TITLES = dict(
    budget="智能预算分配",
    bid="智能出价",
    forecast="趋势预测智能体",
    concepts="新兴概念挖掘",
    reviews="竞品评论",
    marketing="营销策略逆向分析",
    supply="供需分析",
    score="爆款潜力评分",
    difference="差异化策略建议",
    capture="竞品数据采集",
    risk="供应链风险预警",
)


def require(condition, message):
    if not condition:
        raise Failure(422, message)


def text(value, limit=80):
    require(
        isinstance(value, str) and 0 < len(value.strip()) <= limit and "\0" not in value,
        f"请填写有效内容，最多 {limit} 个字。",
    )
    return value.strip()


def number(value, minimum=0, maximum=1_000_000_000, integer=False):
    try:
        n = Decimal(str(value))
        if not n.is_finite() or n < minimum or n > maximum or n.as_tuple().exponent < -6:
            raise InvalidOperation
        if integer and int(n) != n:
            raise InvalidOperation
    except (InvalidOperation, ValueError, TypeError, OverflowError):
        raise Failure(
            422, f"请输入 {minimum} 到 {maximum} 之间的" + ("整数。" if integer else "数字，最多六位小数。")
        )
    return int(n) if integer else float(n)


def day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        raise Failure(422, "日期请按 2026-05-01 这样的格式填写。")


def validate(key, rows):
    columns, types = SCHEMAS[key]
    require(isinstance(rows, list) and 0 < len(rows) <= 3000, "请先填写或导入 1 至 3000 行数据。")
    out = []
    for i, row in enumerate(rows, 1):
        require(isinstance(row, list) and len(row) == len(types), f"第 {i} 行列数与模板不一致。")
        rec = []
        for v, t, label in zip(row, types, columns.split()):
            try:
                if t == "d":
                    v = day(v)
                elif t in "tl":
                    v = text(v, 2000 if t == "l" else 80)
                else:
                    v = number(v, -100 if t == "s" else 0, integer=t == "i")
                rec.append(v)
            except Failure as e:
                raise Failure(422, f"第 {i} 行「{label}」有误。" + e.detail) from e
        out.append(rec)
    if key in ("budget", "supply", "score", "marketing"):
        require(len({r[0] for r in out}) == len(out), "名称重复，请先合并同一对象的数据。")
    return out


def example_tables():
    start = date.today() - timedelta(days=56)
    return dict(
        budget=[
            ["通勤兴趣组", 620, 1400, 80, 6400],
            ["运动兴趣组", 480, 800, 35, 2800],
            ["老客复购组", 350, 720, 52, 4680],
        ],
        forecast=[
            [(start + timedelta(days=i)).isoformat(), "保温杯", 78 + i // 2 + [8, 4, 0, 2, 5, 24, 18][i % 7]]
            for i in range(56)
        ],
        concepts=[
            [(start + timedelta(days=i * 7)).isoformat(), v]
            for i, v in enumerate(
                [
                    "#便携杯 带去上班",
                    "#运动水杯 夏日必备",
                    "#通勤杯 刚好放进包里",
                    "#单手开盖 终于找到了",
                    "#单手开盖 骑车很方便",
                    "#单手开盖 通勤轻松",
                    "#便携杯 适合旅行",
                    "#单手开盖 不用拧杯盖",
                ]
            )
        ],
        reviews=[
            ["山谷杯", v]
            for v in [
                "保温效果很好，但是杯盖漏水",
                "外观很漂亮，杯盖容易漏水",
                "保温很好，清洗麻烦",
                "杯盖很难清洗",
                "出门携带方便",
                "颜色好看，杯盖漏水",
            ]
        ],
        marketing=[["山谷杯", 3200, 16, 1800, 5600, 2400], ["云朵杯", 5600, 6, 6800, 1900, 2000]],
        supply=[
            ["单手开盖通勤杯", 36000, 110],
            ["儿童保温杯", 44000, 1850],
            ["轻量骑行杯", 27500, 155],
            ["旅行大容量杯", 13600, 720],
            ["咖啡随行杯", 18500, 920],
        ],
        score=[["保温杯", 22, 129, 43, 5], ["骑行水壶", 13, 79, 32, 7]],
        difference=[
            ["漏水", "通勤防漏杯", "加装双层密封圈和防误触锁扣，倒置测试后再量产。"],
            ["清洗", "可拆洗运动杯", "将杯盖拆成可独立冲洗的两件，减少清洁死角。"],
        ],
    )


def report(title, summary, headers, rows, unit="", index=1):
    chart = None
    if rows and unit:
        chart = dict(
            type="bar", labels=[str(x[0]) for x in rows[:12]], values=[x[index] for x in rows[:12]], unit=unit
        )
    return dict(title=title, summary=summary, headers=headers.split(), rows=rows, chart=chart)


def allocate(p, rows):
    total = number(p.get("total"), 0.01, 100_000_000)
    cents = round(total * 100)
    require(abs(cents - total * 100) < 0.00001, "预算最多两位小数。")
    goal = p.get("goal")
    require(goal in ("成交额", "转化量", "点击量"), "请选择投放目标。")
    col = {"成交额": 4, "转化量": 3, "点击量": 2}[goal]
    require(all(r[1] > 0 for r in rows), "每个广告组都需要大于 0 的历史消耗。")
    scores = [Decimal(str(r[col])) / Decimal(str(r[1])) for r in rows]
    weight = sum(scores)
    require(weight > 0, "没有该目标的有效表现，请调整目标或补充数据。")
    shares = [s * cents / weight for s in scores]
    amounts = list(map(int, shares))
    for i in sorted(range(len(rows)), key=lambda i: shares[i] - amounts[i], reverse=True)[
        : cents - sum(amounts)
    ]:
        amounts[i] += 1
    result = sorted(
        [[r[0], amounts[i] / 100, round(float(scores[i]), 4), r[1], r[col]] for i, r in enumerate(rows)],
        key=lambda r: -r[1],
    )
    return report(
        "广告组预算建议",
        f"总预算 {total:,.2f}，按每元消耗带来的{goal}分配。建议优先投放「{result[0][0]}」。",
        f"广告组 建议预算 每元{goal} 原消耗 {goal}",
        result,
        "元",
    )


def bid(p):
    goal = p.get("goal")
    require(goal in ("目标获客成本", "目标投入产出比"), "请选择业务目标。")
    target = number(p.get("target"), 0.01)
    limit = number(p.get("limit"), 0.01)
    conversion = number(p.get("conversion"), 0, 100) / 100
    click = number(p.get("click"), 0, 100) / 100
    value = number(p.get("value"), 0.01)
    maximum = 1000 * click * conversion * (target if goal == "目标获客成本" else value / target)
    price = number(p.get("floor"), 0)
    cap = math.floor(min(limit, maximum) * 100 + 1e-7) / 100
    estimate = p.get("winning")
    if estimate in (None, ""):
        offer = cap
        reason = "未提供预计赢标价，按成本目标给出可接受的最高报价。"
    else:
        offer = max(0.01, math.ceil(max(price, number(estimate)) * 100 - 1e-7) / 100)
        reason = "按底价和预计赢标价中较高的金额出价，精确到分。实际成交以平台为准。"
    eligible = cap >= offer >= max(price, 0.01)
    return dict(
        cpm=offer if eligible else 0,
        participate=eligible,
        ceiling=cap,
        goal=goal,
        reason=reason if eligible else "预计赢标价或底价超出成本上限，或转化机会不足，建议跳过。",
    )


def concepts(rows, p):
    freq = number(p.get("minimum", 2), 1, 100, True)
    periods = sorted({r[0] for r in rows})
    split = periods[len(periods) // 2]
    old, new = Counter(), Counter()
    for d, v in rows:
        tokens = set(re.findall(r"[#＃]([\w-]{2,24})", v.lower()))
        tokens.update(re.findall(r"[a-z][a-z0-9-]{2,}", v.lower()))
        for word in re.findall(r"[\u4e00-\u9fff]{2,}", v):
            tokens.update(
                word[i : i + n] for n in range(2, min(8, len(word)) + 1) for i in range(len(word) - n + 1)
            )
        (new if d >= split else old).update(tokens)
        require(len(new) + len(old) < 150000, "内容较多，请缩小分析范围。")
    ignored = set(re.split(r"[,，\s]+", str(p.get("exclude", "")))) | {
        "一个",
        "这个",
        "喜欢",
        "真的",
        "非常",
        "可以",
        "我们",
        "今天",
        "还是",
        "就是",
    }
    found = []
    for k, count in sorted(new.items(), key=lambda a: (old[a[0]] - a[1], -len(a[0]), a[0])):
        if k in ignored or count < freq or count <= old[k] or any(k in x[0] for x in found):
            continue
        found.append(
            [k, count, old[k], count - old[k], next(v[:90] for d, v in rows if d >= split and k in v.lower())]
        )
        if len(found) == 20:
            break
    return report(
        "新兴热词",
        f"按日期前后两段比较，{split} 起为近期。找到 {len(found)} 个提及增加的词，已保存。"
        if len(periods) > 1
        else f"仅有一天数据，已保存 {len(found)} 个高频候选词，暂不能判断增长。",
        "热词 近期提及 前期提及 增加 相关原文",
        found,
        "次",
    )


# A small character n-gram multinomial Naive Bayes classifier. Split mixed reviews into clauses.
POS = "很好 好用 不错 方便 喜欢 满意 舒服 舒适 实惠 清晰 结实 好看 漂亮 优秀 很棒 很快 轻便 耐用 值得 稳定 便宜 保温好 不漏水 舒服 柔软 完美 很轻 很香 很赞 惊喜 great good comfortable love excellent perfect easy"
NEG = "不好 很差 差劲 难用 不舒服 失望 麻烦 漏水 容易漏水 太贵 很贵 刺鼻 异味 破损 很慢 太小 太大 太重 掉色 磨脚 变形 断裂 坏了 难清洗 不便宜 不方便 不好用 不耐用 不满意 退货 卡顿 不保温 poor bad broken leaks expensive disappointed"
ASPECTS = {
    "密封防漏": "漏水|渗水|密封|leak",
    "清洗": "清洗|清洁|洗涤|clean",
    "保温": "保温|保冷",
    "外观": "外观|颜色|好看|颜值|设计|color",
    "质量": "耐用|质量|做工|破损|断裂|坏|结实|quality",
    "价格": "价格|便宜|实惠|贵|price",
    "便携": "携带|轻便|太重|重量|portable",
    "舒适度": "舒适|舒服|磨脚|脚感|comfortable",
    "物流": "配送|物流|到货|快递|delivery",
    "尺寸": "尺码|尺寸|太小|太大|size",
    "气味": "异味|刺鼻|气味",
}


def features(s):
    return [s[i : i + n] for n in (1, 2, 3) for i in range(len(s) - n + 1)]


MODELS = [Counter(g for word in corpus.split() for g in features(word)) for corpus in (POS, NEG)]
VOCAB = set(MODELS[0]) | set(MODELS[1])


def opinions(rows, brand):
    counts = Counter()
    samples = {}
    selected = [s for b, s in rows if b == brand]
    require(selected, "请先导入该竞品的评论。")
    for review in selected:
        seen = set()
        for part in re.split(r"[，。！？,;；!?\n]|但是|不过|可是|但|(?i:\bbut\b)", review):
            s = part.strip().lower()
            if not s:
                continue
            words = [x for x in features(s) if x in VOCAB and len(x) > 1]
            scores = [sum(math.log((m[g] + 1) / (m.total() + len(VOCAB))) for g in words) for m in MODELS]
            if not words or abs(scores[0] - scores[1]) < 0.35:
                continue
            mood = "优点" if scores[0] > scores[1] else "痛点"
            topic = next((k for k, v in ASPECTS.items() if re.search(v, s)), s[:16])
            key = (mood, topic)
            samples.setdefault(key, part[:130])
            seen.add(key)
        counts.update(seen)
    return [[topic, n, mood, samples[mood, topic]] for (mood, topic), n in counts.most_common(40)]


def analysis(k, p, tables, events):
    rows = tables.get(k, [])
    if k == "budget":
        return allocate(p, rows)
    if k == "bid":
        r = bid(p)
        return report(
            "本次竞价建议",
            r["reason"],
            "决策 建议千次展示出价 目标允许上限",
            [["参与竞价" if r["participate"] else "跳过", r["cpm"], r["ceiling"]]],
        )
    if k == "forecast":
        return forecast(rows, text(p.get("category")), number(p.get("horizon"), 7, 30, True), events)
    if k == "concepts":
        return concepts(rows, p)
    if k in ("reviews", "difference"):
        brand = text(p.get("brand"))
        topics = opinions(tables.get("reviews", []), brand)
        if k == "reviews":
            return report(
                brand + " · 评论分析",
                f"分析了 {sum(b == brand for b, _ in rows)} 条评论，同一条评论同一主题只计一次。可对照下表中的原文片段核实判断。"
                if topics
                else "未找到明确的评价，请补充有具体体验的评论。",
                "主题 提及数 类型 原文片段",
                topics,
                "条",
            )
        ideas = []
        for topic, count, mood, sample in topics:
            if mood != "痛点":
                continue
            match = next((r for r in rows if r[0].lower() in (topic + sample).lower() or topic in r[0]), None)
            if match:
                ideas.append([topic, count, match[2], match[1], sample])
        return report(
            brand + " · 产品改进方向",
            "优先验证高频痛点对应的改进方案。"
            if ideas
            else "暂时没有可匹配的案例。请检查评论痛点和案例关键词。",
            "痛点 提及数 建议开发方向 参考案例 评论依据",
            ideas,
            "条",
        )
    if k == "marketing":
        result = []
        for name, spend, creators, *visits in rows:
            require(sum(visits) > 0, f"请补充{name}的流量数据。")
            idx = visits.index(max(visits))
            strategy = ["以广告引流", "以达人内容引流", "以自然流量获客"][idx]
            if visits.count(max(visits)) > 1:
                strategy = "多渠道并行"
            result.append(
                [name, round(max(visits) * 100 / sum(visits), 1), strategy, spend, creators, *visits]
            )
        return report(
            "竞品营销打法简报",
            " ".join(
                f"{r[0]}{r[2]}，主要渠道占 {r[1]}%，广告花费 {r[3]:g}，合作达人 {r[4]} 位。"
                for r in result[:5]
            ),
            "竞品 主渠道占比% 主要打法 广告花费 达人数 广告访问 达人访问 自然访问",
            result,
            "%",
        )
    if k == "supply":
        require(len(rows) >= 2, "请至少输入两个细分市场，便于比较需求和竞争。")
        demand = median(r[1] for r in rows)
        stock = median(r[2] for r in rows)
        result = sorted(
            [
                [n, round(q / max(c, 1), 2), q, c, "优先关注" if q > demand and c < stock else "继续观察"]
                for n, q, c in rows
            ],
            key=lambda r: (r[-1] != "优先关注", -r[1]),
        )
        picks = [r[0] for r in result if r[-1] == "优先关注"]
        note = "建议优先看" + "、".join(picks[:3]) + "。" if picks else "暂无同时满足两个条件的市场。"
        return report(
            "供需比较",
            note
            + f"搜索量高于中位数 {demand:g}、商品数低于中位数 {stock:g} 时推荐。供需比按搜索量除以商品数计算，零供给按 1 计。",
            "细分市场 供需比 搜索量 在售商品数 推荐",
            result,
            "次/件",
        )
    if k == "score":
        name = text(p.get("name"))
        cat = text(p.get("category"))
        price = number(p.get("price"), 0.01)
        ref = next((x for x in rows if x[0] == cat), None)
        require(ref, "请先导入新品所属品类的市场、竞品和供货数据。")
        _, growth, avg, cost, days = ref
        require(avg > 0 and cost > 0, "竞品均价与供货成本应大于 0。")
        clamp = lambda v: max(0, min(100, round(v)))
        scores = [
            ["需求趋势", clamp(50 + growth), 40, f"品类增长 {growth:g}%"],
            ["价格竞争力", clamp(70 + (avg - price) / avg * 100), 30, f"竞品均价 {avg:g}，新品 {price:g}"],
            [
                "供应能力",
                clamp((price - cost) / price * 120 + 30 - days * 2),
                30,
                f"成本 {cost:g}，交货 {days} 天",
            ],
        ]
        total = round(sum(s * w / 100 for _, s, w, _ in scores))
        return report(
            name + f" · {total} 分",
            cat
            + "品类，"
            + (
                "建议小批量试销。"
                if total >= 70 and price > cost
                else "建议先优化" + min(scores, key=lambda r: r[1])[0] + "。"
            )
            + "评分用于同口径比较，不代表成交概率。",
            "评估维度 得分 权重% 数据依据",
            scores,
            "分",
        )
    raise Failure(422, "请选择清单中的分析项目。")
