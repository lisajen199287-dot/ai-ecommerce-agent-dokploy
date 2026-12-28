"""客服指标 Python 离线计算内核（AIEC/TKT-060 离线组件）。

严格移植自冻结参考
`apps/design-workbench/src/service-analytics-model.ts`
（来源提交 0cf8ba45e0ddfee10d0726ebcf2e0d46ada31b13）中的纯计算部分：
`aggregateServiceRecords` 及其依赖 `deriveLedger` / `latestVersion` / `deduplicate` /
`validateServiceQuery` / `serviceRowMembership`。

只依赖 Python 标准库；**不读取数据库、不连接 Zendesk、不调用模型**，只处理虚构 JSON。

对外主入口：``aggregate_conversations(records, query, id, at, number=1)``，
返回 ``{"snapshot": ..., "errors": {...}}``，与 TS ``aggregateServiceRecords`` 一致。

移植时逐条对齐的 JS 语义（易错点，均由 tests/test_diff_parity.py 固定）：

* ``JSON.stringify``：键按插入序、数字按 ECMAScript ``Number::toString``。
* ``Map`` 以字符串「值等同」为键，重复记录**后写覆盖先写**但槽位保留首次位置。
* ``sort((a,b)=>b.version-a.version)`` 稳定；同 version 保持原序（已被唯一性校验拦截）。
* ``n % 2 ? sorted[(n-1)/2] : (sorted[n/2-1]+sorted[n/2])/2``。
* ``Set`` 去重的 ``+0/-0`` 等价、``NaN≠NaN``。
"""

from __future__ import annotations

import copy
import math

DEFINITION_VERSION = "draft-service-cohort-v1"
TIMEZONES = ("Asia/Shanghai", "UTC", "America/New_York")
ACTORS = ("assistant", "human", "unknown_agent")
DATASETS = {"workspace": "workspace_demo", "sample": "fictional_fixture"}
MAX_RECORDS = 10000


# --------------------------------------------------------------------------
# JS 语义辅助（与 WB-AIEC-001 保持同一套规则）
# --------------------------------------------------------------------------
def js_number(value) -> str:
    """ECMAScript ``Number::toString``；JSON.stringify 对 Infinity/NaN 输出 null。"""
    if isinstance(value, bool):
        raise TypeError("bool is not a JS number")
    if isinstance(value, int):
        if value == 0:
            return "0"
        text = str(abs(value))
        if len(text) <= 21:
            return ("-" if value < 0 else "") + text
        from decimal import Decimal
        return _js_exponential(Decimal(text), value < 0)
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        return "null"
    if number == 0:
        return "0"
    return _js_from_repr(repr(number))


def _js_exponential(dec, negative: bool) -> str:
    _, digits, exponent = dec.as_tuple()
    text = "".join(str(digit) for digit in digits)
    stripped = text.rstrip("0") or "0"
    k = len(stripped) + exponent
    mantissa = stripped if len(stripped) == 1 else stripped[0] + "." + stripped[1:]
    power = k - 1
    return ("-" if negative else "") + mantissa + "e" + ("+" if power >= 0 else "-") + str(abs(power))


def _js_from_repr(text: str) -> str:
    negative = text.startswith("-")
    if negative:
        text = text[1:]
    mantissa, _, exponent_text = text.partition("e")
    exponent = int(exponent_text) if exponent_text else 0
    integer_part, _, fraction_part = mantissa.partition(".")
    combined = integer_part + fraction_part
    digits = combined.lstrip("0")
    lead_zeros = len(combined) - len(digits)
    n = len(integer_part) - lead_zeros + exponent
    trailing = digits.rstrip("0")
    if not trailing:
        return "0"
    k = len(trailing)
    sign = "-" if negative else ""
    if k <= n <= 21:
        return sign + trailing + "0" * (n - k)
    if 0 < n <= 21:
        return sign + trailing[:n] + "." + trailing[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + trailing
    power = n - 1
    body = trailing if k == 1 else trailing[0] + "." + trailing[1:]
    return sign + body + "e" + ("+" if power >= 0 else "-") + str(abs(power))


_ESCAPES = {'"': '\\"', "\\": "\\\\", "\b": "\\b", "\f": "\\f", "\n": "\\n", "\r": "\\r", "\t": "\\t"}


def _js_quote(text: str) -> str:
    out = ['"']
    for char in text:
        if char in _ESCAPES:
            out.append(_ESCAPES[char])
        elif ord(char) < 0x20:
            out.append("\\u%04x" % ord(char))
        elif 0xD800 <= ord(char) <= 0xDFFF:
            out.append("\\u%04x" % ord(char))
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def js_json(value) -> str:
    """``JSON.stringify(value)`` 等价实现（undefined/缺失 => null）。"""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, float)):
        return js_number(value)
    if isinstance(value, str):
        return _js_quote(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(js_json(item) for item in value) + "]"
    if isinstance(value, dict):
        return "{" + ",".join(_js_quote(key) + ":" + js_json(item) for key, item in value.items()) + "}"
    raise TypeError(f"unsupported value: {type(value)!r}")


def _at(obj, key):
    return obj.get(key) if isinstance(obj, dict) else None


def _list(obj, key):
    value = _at(obj, key)
    return value if isinstance(value, list) else []


def _copy(value):
    return copy.deepcopy(value)


_DATE_RE = None
_STAMP_RE = None


def _regexes():
    global _DATE_RE, _STAMP_RE
    if _DATE_RE is None:
        import re
        _DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
        _STAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?(Z|[+-]\d{2}:\d{2})$")
    return _DATE_RE, _STAMP_RE


def _days_from_civil(year: int, month: int, day: int) -> int:
    year -= month <= 2
    era = (year if year >= 0 else year - 399) // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def valid_date(value) -> bool:
    date_re, _ = _regexes()
    if not isinstance(value, str) or not date_re.match(value):
        return False
    year, month, day = int(value[:4]), int(value[5:7]), int(value[8:10])
    if year < 1000 or not 1 <= month <= 12:
        return False
    leap = (year % 4 == 0 and year % 100 != 0) or year % 400 == 0
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return 1 <= day <= month_days[month - 1]


def timestamp(value):
    """严格 RFC3339 子集 => epoch 毫秒；不合法返回 None。小数秒截断到毫秒。"""
    if not value or not isinstance(value, str):
        return None
    _, stamp_re = _regexes()
    match = stamp_re.match(value)
    if not match or not valid_date(match.group(1)):
        return None
    hour, minute, second = int(match.group(2)), int(match.group(3)), int(match.group(4))
    if hour > 23 or minute > 59 or second > 59:
        return None
    zone = match.group(6)
    if zone != "Z":
        if int(zone[1:3]) > 14 or int(zone[4:6]) > 59 or (int(zone[1:3]) == 14 and int(zone[4:6]) != 0):
            return None
    millis = int((match.group(5) or "0").ljust(3, "0"))
    days = _days_from_civil(int(match.group(1)[:4]), int(match.group(1)[5:7]), int(match.group(1)[8:10]))
    seconds = days * 86400 + hour * 3600 + minute * 60 + second
    if zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        seconds -= sign * (int(zone[1:3]) * 3600 + int(zone[4:6]) * 60)
    return seconds * 1000 + millis


def _stable_sort(items, compare):
    import functools

    def wrapped(left, right):
        result = compare(left, right)
        if isinstance(result, float) and math.isnan(result):
            return 0
        return -1 if result < 0 else (1 if result > 0 else 0)

    return sorted(items, key=functools.cmp_to_key(wrapped))


def _map_values(records, fingerprint):
    """``new Map(records.map(r => [fingerprint(r), r]))`` 的 values()：后写覆盖先写、槽位保序。"""
    slots, index = [], {}
    for record in records:
        key = fingerprint(record)
        lookup = (type(key).__name__, key)
        if lookup in index:
            slots[index[lookup]][1] = record
        else:
            index[lookup] = len(slots)
            slots.append([key, record])
    return [slot[1] for slot in slots]


def _is_integer(value) -> bool:
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _set_distinct(values) -> int:
    """``new Set(values).size``：SameValueZero（+0/-0 等价、NaN 互不相等）。"""
    seen, result = [], 0
    for value in values:
        key = _same_value_zero_key(value)
        if key not in seen:
            seen.append(key)
            result += 1
    return result


def _same_value_zero_key(value):
    if isinstance(value, float):
        if math.isnan(value):
            return ("nan", id(value))  # NaN 永不等于自身
        if value == 0:
            return ("0",)
        return ("n", value)
    if isinstance(value, bool):
        return ("b", value)
    if isinstance(value, int):
        return ("0",) if value == 0 else ("n", value)
    return ("s", value)


def _truthy(value) -> bool:
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, (int, float)):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    if isinstance(value, str):
        return value != ""
    return True


def _to_number(value):
    """JS 真值/算术里的隐式数值转换（仅用于 version 唯一性比较场景之外的安全路径）。"""
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, (int, float)):
        return value
    return float("nan")


# --------------------------------------------------------------------------
# 键与校验
# --------------------------------------------------------------------------
def service_record_key(record) -> str:
    return js_json([_at(record, "channel"), _at(record, "id")])


def service_source_key(records) -> str:
    return js_json(records)


def validate_service_query(query, at, channels) -> dict:
    errors: dict[str, str] = {}
    start = timestamp(_at(query, "start"))
    end = timestamp(_at(query, "end"))
    now = timestamp(at)
    if start is None:
        errors["start"] = "开始时刻需为有效日期并带时区，例如2026-10-27T00:00:00+08:00。"
    if end is None:
        errors["end"] = "结束时刻需为有效日期并带时区。结束边界不计入队列。"
    if start is not None and end is not None and (end <= start or end - start > 366 * 86400000):
        errors["end"] = "结束需晚于开始，演示窗口不超过366天。"
    if now is None:
        errors["at"] = "统计快照时刻无效。"
    if start is not None and now is not None and start > now:
        errors["start"] = "开始时刻尚未到达，不能把未来数据缺失算作0。"
    channel = _at(query, "channel")
    if channel != "all" and channel not in channels:
        errors["channel"] = "该来源没有此渠道，请重新选择。"
    if _at(query, "timezone") not in TIMEZONES:
        errors["timezone"] = "选择有效展示时区。"
    return errors


def _deduplicate(values):
    buckets: dict[str, list] = {}
    for value in values:
        key = js_json([_at(value, "id")])
        buckets.setdefault(key, []).append(value)
    groups = list(buckets.values())
    items = [group[0] for group in groups]
    conflict = False
    for group in groups:
        first = js_json(group[0])
        if any(js_json(row) != first for row in group):
            conflict = True
            break
    return {"items": items, "conflict": conflict}


def latest_version(items, as_of):
    dedup = _deduplicate(items)
    versions = [_at(item, "version") for item in dedup["items"]]
    if (
        dedup["conflict"]
        or any(not _is_integer(version) or version < 1 for version in versions)
        or _set_distinct(versions) != len(versions)
    ):
        return {"value": None, "unknown": True}
    available = [item for item in dedup["items"] if timestamp(_at(item, "at")) is None or timestamp(_at(item, "at")) <= as_of]
    ordered = _stable_sort(available, lambda left, right: _at(right, "version") - _at(left, "version"))
    value = ordered[0] if ordered else None
    return {"value": value, "unknown": bool(value) and timestamp(_at(value, "at")) is None}


# --------------------------------------------------------------------------
# 账本派生
# --------------------------------------------------------------------------
def derive_ledger(record, query, at, duplicate_count, conflict) -> dict:
    messages = _deduplicate(_list(record, "messages"))
    first_index = next((index for index, item in enumerate(messages["items"]) if _at(item, "actor") == "consumer"), -1)
    first_consumer = messages["items"][first_index] if first_index >= 0 else None
    start = timestamp(_at(query, "start"))
    end = timestamp(_at(query, "end"))
    now = timestamp(at)
    first_at = timestamp(_at(first_consumer, "at")) if first_consumer is not None else None

    admission = "已纳入首条顾客消息队列"
    if conflict:
        admission = "同渠道会话ID有冲突版本，隔离待核实"
    elif messages["conflict"]:
        admission = "同会话消息ID内容冲突，隔离待核实"
    elif first_consumer is None:
        admission = "没有顾客消息，无法确定入队起点"
    elif first_at is None:
        admission = "首条顾客消息时间未知，不能分配到窗口"
    elif first_at < start or first_at >= end:
        admission = "首条顾客消息位于窗口外"
    elif first_at > now:
        admission = "首条顾客消息晚于快照时刻"
    cohort = admission == "已纳入首条顾客消息队列"

    # 源顺序决定首条回复：更晚的时间戳不能替换「时间未知」的首回复。
    reply = None
    for item in messages["items"][first_index + 1:]:
        if _at(item, "actor") != "consumer" and _at(item, "visibility") == "public" and _at(item, "delivery") == "confirmed":
            reply = item
            break

    response_seconds = None
    response_reason = "没有已确认送达的公开回复；草稿、备注和不明回执不计"
    if not cohort:
        response_reason = "未纳入队列，不计首响应"
    elif reply is not None:
        reply_at = timestamp(_at(reply, "at"))
        if reply_at is None:
            response_reason = "首条合格公开回复时间未知，不用后续回复补值"
        elif reply_at > now:
            response_reason = "首条合格公开回复时间晚于快照时刻，暂不计时"
        elif reply_at < first_at:
            response_reason = "首响应时间早于首条顾客消息，时间矛盾待核实"
        else:
            response_seconds = (reply_at - first_at) / 1000
            response_reason = "首条顾客消息至首条有回执公开回复的自然经过秒数"

    outcome = latest_version(_list(record, "statuses"), now)
    if conflict or messages["conflict"]:
        status = "unknown"
    elif outcome["unknown"]:
        status = "unknown"
    else:
        status = _at(outcome["value"], "status") if outcome["value"] is not None else _at(record, "initialStatus")
    if conflict or messages["conflict"]:
        status_reason = "来源冲突，不采用任一版本的处理结果"
    elif outcome["unknown"]:
        status_reason = "状态版本冲突或时间未知"
    else:
        note = _at(outcome["value"], "note") if outcome["value"] is not None else None
        status_reason = note if _truthy(note) else (
            "没有可核实当前处理结果" if status == "unknown" else "来源明确记录为未解决/处理中"
        )

    ratings = [item for item in _list(record, "ratings") if _at(item, "respondent") == "consumer"]
    latest_rating = latest_version(ratings, now)
    if conflict or messages["conflict"]:
        rating = "unknown"
    elif latest_rating["unknown"]:
        rating = "unknown"
    else:
        value = _at(latest_rating["value"], "value") if latest_rating["value"] is not None else None
        rating = value if _truthy(value) else "missing"
    if conflict or messages["conflict"]:
        rating_reason = "来源冲突，不采用任一版本的评价"
    elif latest_rating["unknown"]:
        rating_reason = "最新消费者反馈版本或时间待核实，不回退旧评价"
    else:
        note = _at(latest_rating["value"], "note") if latest_rating["value"] is not None else None
        if _truthy(note):
            rating_reason = note
        elif any(_at(item, "respondent") == "operator" for item in _list(record, "ratings")):
            rating_reason = "只有运营评价，不计消费者满意度"
        else:
            rating_reason = "没有消费者反馈"

    return {
        "key": service_record_key(record),
        "record": _copy(record),
        "conflictingRecords": [],
        "cohort": cohort,
        "admission": admission,
        "firstConsumer": _copy(first_consumer) if first_consumer is not None else None,
        "firstResponse": _copy(reply) if reply is not None else None,
        "responseSeconds": response_seconds,
        "responseReason": response_reason,
        "status": status,
        "statusReason": status_reason,
        "rating": rating,
        "ratingReason": rating_reason,
        "duplicateCount": duplicate_count,
    }


def _ordered_unique(values):
    result = []
    for value in values:
        if value not in result:
            result.append(value)
    return result


def aggregate_conversations(records, query, snapshot_id, at, number=1):
    """纯计算入口；与 TS ``aggregateServiceRecords`` 输出一致。"""
    records = records if isinstance(records, list) else []
    errors = validate_service_query(query, at, _ordered_unique([_at(row, "channel") for row in records]))
    expected = DATASETS.get(_at(query, "dataset"))
    if any(_at(row, "source") != expected for row in records):
        errors["source"] = "数据与所选来源不一致，请重新选择后计算。"
    if len(records) > MAX_RECORDS:
        errors["source"] = "超过10000条本地演示上限，需由服务端批处理。"
    if errors:
        return {"snapshot": None, "errors": errors}

    channel = _at(query, "channel")
    scoped = [row for row in records if channel == "all" or _at(row, "channel") == channel]
    buckets: dict[str, list] = {}
    for record in scoped:
        buckets.setdefault(service_record_key(record), []).append(record)

    rows = []
    for items in buckets.values():
        variants_ = _map_values(items, js_json)
        ledger = derive_ledger(items[0], query, at, len(items) - len(variants_), len(variants_) > 1)
        ledger["conflictingRecords"] = _copy(variants_) if len(variants_) > 1 else []
        rows.append(ledger)

    cohort = [row for row in rows if row["cohort"]]
    durations = [row for row in cohort if row["responseSeconds"] is not None]
    sorted_seconds = _stable_sort([row["responseSeconds"] for row in durations], lambda left, right: left - right)
    n = len(sorted_seconds)

    response_groups = {actor: {"samples": 0, "totalSeconds": 0, "meanSeconds": None} for actor in ACTORS}
    for row in durations:
        actor = _at(row["firstResponse"], "actor")
        group = response_groups.get(actor)
        if group is None:  # TS 侧此路径会因未知 actor 崩溃；保持同等严格，显式报错而非静默归类
            raise ValueError(f"firstResponse.actor 不在 assistant/human/unknown_agent 之内：{actor!r}")
        group["samples"] += 1
        group["totalSeconds"] += row["responseSeconds"]
    for group in response_groups.values():
        group["meanSeconds"] = group["totalSeconds"] / group["samples"] if group["samples"] else None

    resolved = len([row for row in cohort if row["status"] == "resolved"])
    unknown_status = len([row for row in cohort if row["status"] == "unknown"])
    positive = len([row for row in cohort if row["rating"] == "positive"])
    rated = len([row for row in cohort if row["rating"] in ("positive", "negative")])
    rating_unknown = len([row for row in cohort if row["rating"] == "unknown"])
    total_seconds = sum(sorted_seconds)

    metrics = {
        "volume": len(cohort),
        "resolved": resolved,
        "unknownStatus": unknown_status,
        "resolutionRate": (resolved / len(cohort)) if cohort and not unknown_status else None,
        "responseTotalSeconds": total_seconds,
        "responseSamples": n,
        "responseMeanSeconds": (total_seconds / n) if n else None,
        "responseMedianSeconds": (
            sorted_seconds[(n - 1) // 2] if n % 2 else (sorted_seconds[n // 2 - 1] + sorted_seconds[n // 2]) / 2
        ) if n else None,
        "responseGroups": response_groups,
        "positive": positive,
        "rated": rated,
        "ratingUnknown": rating_unknown,
        "csat": (positive / rated) if rated and not rating_unknown else None,
    }

    snapshot = {
        "id": snapshot_id,
        "number": number,
        "at": at,
        "definitionVersion": DEFINITION_VERSION,
        "sourceKey": service_source_key(records),
        "query": _copy(query),
        "rows": rows,
        "metrics": metrics,
        "channelExcluded": len(records) - len(scoped),
    }
    return {"snapshot": _copy(snapshot), "errors": {}}


def service_snapshot_current(state, snapshot, records) -> bool:
    """TS ``serviceSnapshotCurrent``：口径版本 + 查询条件 + 来源指纹三者都必须一致。"""
    return (
        _at(state, "access") == "allowed"
        and _at(snapshot, "definitionVersion") == DEFINITION_VERSION
        and js_json(_at(snapshot, "query")) == js_json(_at(state, "query"))
        and _at(snapshot, "sourceKey") == service_source_key(records)
    )


def service_row_membership(row, metric):
    """TS ``serviceRowMembership``：逐会话的分子/分母/排除归属。"""
    if not row["cohort"]:
        return {"numerator": False, "denominator": False, "excluded": True}
    if metric == "volume":
        return {"numerator": True, "denominator": True, "excluded": False}
    if metric == "resolution":
        return {"numerator": row["status"] == "resolved", "denominator": True, "excluded": row["status"] == "unknown"}
    if metric == "response":
        present = row["responseSeconds"] is not None
        return {"numerator": present, "denominator": present, "excluded": not present}
    return {
        "numerator": row["rating"] == "positive",
        "denominator": row["rating"] in ("positive", "negative"),
        "excluded": row["rating"] not in ("positive", "negative"),
    }
