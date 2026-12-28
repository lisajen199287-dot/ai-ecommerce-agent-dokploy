"""归因分析 Python 离线计算内核（AIEC/TKT-014 离线组件）。

严格移植自冻结参考
`apps/design-workbench/src/attribution-model.ts`
（来源提交 0cf8ba45e0ddfee10d0726ebcf2e0d46ada31b13），
只依赖 Python 标准库，不读取数据库、不调用渠道 API、不做换汇。

对外唯一计算入口：``compare_attribution(input, query, id, version, at)``。
返回结构与 TS ``calculateAttribution`` 一致的 ``{"snapshot": ..., "error": ...}``。

移植时逐条对齐的 JS 语义（易错点集中在此，均已在测试中固定）：

* ``JSON.stringify`` 使用 JS 规则：键按插入序、数字按 ECMAScript Number::toString。
  因此 Python 侧所有指纹计算统一走 ``js_*`` 辅助函数，而不是 ``json.dumps``。
* ``timestamp()`` 只接受带时区且格式严格的 RFC3339 子集，小数秒截断到毫秒。
* ``Array.prototype.sort`` 是稳定排序，比较器返回 ``NaN`` 时按 0 处理（等价稳定）。
* ``Infinity - Infinity === NaN``：如按 `at` 排序的键相同，保持原始顺序。
* ``Math.floor(amount / n)`` + 按 touchKey 字典序补余数（最小货币单位）。
"""

from __future__ import annotations

import math
import re
from decimal import Decimal

CHANNELS = ("google_ads", "meta_ads", "email", "organic", "direct")
CURRENCIES = ("USD", "EUR", "CNY")
TIMEZONES = ("UTC", "Asia/Shanghai", "America/New_York")

METHOD_NAMES = {
    "first": "首次点击",
    "last": "末次点击",
    "last_nondirect": "末次非直接点击",
    "linear": "线性分配",
    "any_channel": "每渠道全额 · 非加总",
    "data_driven": "数据驱动 · 未接入",
}
CHANNEL_NAMES = {
    "google_ads": "Google Ads",
    "meta_ads": "Meta Ads",
    "email": "邮件",
    "organic": "自然流量",
    "direct": "直接访问",
}
STATUS_NAMES = {
    "attributed": "路径可归因",
    "unattributed": "无窗口内点击",
    "path_unknown": "路径待核实",
    "no_permission": "用途许可不足",
    "invalid": "来源无效",
    "conflict": "订单来源冲突",
    "outside_window": "统计窗口外",
    "currency_excluded": "其他币种",
    "not_purchase": "草稿或退款",
    "unconfirmed": "购买尚未确认",
    "unknown": "购买输入待核实",
}

ALGORITHM = "demo-attribution-click-rules-v1"
DAY_MS = 86400000
MAX_TOUCHES = 1000
MAX_CONVERSIONS = 500


# --------------------------------------------------------------------------
# JS 语义辅助（JSON.stringify / Number / 排序 / 时间）
# --------------------------------------------------------------------------
_MISSING = object()


def _js_key(key):
    """JS API 从 JSON 解析后不会出现整数型对象键；这里统一按字符串键处理。"""
    return key if isinstance(key, str) else str(key)


def js_number(value):
    """ECMAScript Number::toString（JSON.stringify 对数字的输出）。"""
    if isinstance(value, bool):
        raise TypeError("bool is not a JS number")
    if isinstance(value, int):
        if value == 0:
            return "0"
        text = str(abs(value))
        if len(text) <= 21:
            return ("-" if value < 0 else "") + text
        return _js_exponential(Decimal(text), value < 0)
    number = float(value)
    if math.isnan(number) or math.isinf(number):
        return "null"  # JSON.stringify(Infinity) === 'null'
    if number == 0:
        return "0"
    # repr 已经给出最短可往返表示，直接转成 JS 的排版规则。
    return _js_from_repr(repr(number))


def _js_exponential(dec, negative):
    sign, digits, exponent = dec.as_tuple()
    text = "".join(str(digit) for digit in digits)
    stripped = text.rstrip("0") or "0"
    length = len(stripped)
    k = length + exponent  # 值 = 0.digits * 10^k
    if length == 1:
        mantissa = stripped
    else:
        mantissa = stripped[0] + "." + stripped[1:]
    power = k - 1
    return ("-" if negative else "") + mantissa + "e" + ("+" if power >= 0 else "-") + str(abs(power))


def _js_from_repr(text):
    negative = text.startswith("-")
    if negative:
        text = text[1:]
    mantissa, _, exponent_text = text.partition("e")
    exponent = int(exponent_text) if exponent_text else 0
    integer_part, _, fraction_part = mantissa.partition(".")
    digits = (integer_part + fraction_part).lstrip("0")
    # n: 小数点位于去掉前导零后第 n 位
    lead_zeros = len(integer_part + fraction_part) - len((integer_part + fraction_part).lstrip("0"))
    n = len(integer_part) - lead_zeros + exponent
    trailing = digits.rstrip("0")
    k = len(trailing)
    digits = trailing or "0"
    if not trailing:
        return "0"
    sign = "-" if negative else ""
    if k <= n <= 21:
        return sign + digits + "0" * (n - k)
    if 0 < n <= 21:
        return sign + digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return sign + "0." + "0" * (-n) + digits
    power = n - 1
    mantissa_text = digits if k == 1 else digits[0] + "." + digits[1:]
    return sign + mantissa_text + "e" + ("+" if power >= 0 else "-") + str(abs(power))


def js_json(value) -> str:
    """``JSON.stringify(value)`` 的等价实现（undefined/缺失 => null，保持键插入序）。"""
    if value is _MISSING or value is None:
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
        return "{" + ",".join(_js_quote(_js_key(key)) + ":" + js_json(item) for key, item in value.items()) + "}"
    raise TypeError(f"Unsupported value for JSON.stringify: {type(value)!r}")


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


def _value_at(obj, key):
    """Python 的 dict.get 无法区分「缺失」和「JSON null」；JS 中二者都当作 undefined/null。"""
    return obj.get(key) if isinstance(obj, dict) else None


_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_STAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,3}))?(Z|[+-]\d{2}:\d{2})$")


def _days_from_civil(year: int, month: int, day: int) -> int:
    year -= month <= 2
    era = (year if year >= 0 else year - 399) // 400
    yoe = year - era * 400
    doy = (153 * (month + (-3 if month > 2 else 9)) + 2) // 5 + day - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    return era * 146097 + doe - 719468


def valid_date(value) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    if int(value[:4]) < 1000:
        return False
    year, month, day = int(value[:4]), int(value[5:7]), int(value[8:10])
    if not 1 <= month <= 12:
        return False
    leap = (year % 4 == 0 and year % 100 != 0) or year % 400 == 0
    month_days = [31, 29 if leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    return 1 <= day <= month_days[month - 1]


def timestamp(value) -> int | None:
    """严格 RFC3339 子集 => epoch 毫秒；不合法返回 None（对应 TS `timestamp()`）。"""
    if not value or not isinstance(value, str):
        return None
    match = _STAMP_RE.match(value)
    if not match or not valid_date(match.group(1)):
        return None
    hour, minute, second = int(match.group(2)), int(match.group(3)), int(match.group(4))
    if hour > 23 or minute > 59 or second > 59:
        return None
    zone = match.group(6)
    if zone != "Z":
        offset_hour, offset_minute = int(zone[1:3]), int(zone[4:6])
        if offset_hour > 14 or offset_minute > 59 or (offset_hour == 14 and offset_minute != 0):
            return None
    millis = int((match.group(5) or "0").ljust(3, "0"))
    days = _days_from_civil(int(match.group(1)[:4]), int(match.group(1)[5:7]), int(match.group(1)[8:10]))
    seconds = days * 86400 + hour * 3600 + minute * 60 + second
    if zone != "Z":
        sign = -1 if zone[0] == "-" else 1
        seconds -= sign * (int(zone[1:3]) * 3600 + int(zone[4:6]) * 60)
    return seconds * 1000 + millis


def _text(value) -> str:
    return "" if value is None else str(value)


def js_compare(left: str, right: str) -> int:
    """对应 TS ``cmp``（UTF-16 码元序）。"""
    left_units, right_units = left.encode("utf-16-be", "surrogatepass"), right.encode("utf-16-be", "surrogatepass")
    if left_units < right_units:
        return -1
    if left_units > right_units:
        return 1
    return 0


def _stable_sort(items, compare):
    """Array.prototype.sort：稳定 + 比较结果 NaN 视为 0。"""
    import functools

    def wrapped(left, right):
        result = compare(left, right)
        if isinstance(result, float):
            if math.isnan(result):
                return 0  # 稳定排序把 NaN 比较视为「保持原顺序」
            return -1 if result < 0 else (1 if result > 0 else 0)
        return -1 if result < 0 else (1 if result > 0 else 0)

    return sorted(items, key=functools.cmp_to_key(wrapped))


def _sort_key_number(value):
    """`(timestamp(a) ?? Infinity) - (timestamp(b) ?? Infinity)`：返回可比较的结构。"""
    return math.inf if value is None else value


# --------------------------------------------------------------------------
# 输入与规则
# --------------------------------------------------------------------------
def valid_id(value) -> bool:
    return isinstance(value, str) and value.strip() != "" and len(value) <= 100


def touch_key(touch) -> str:
    return js_json([_value_at(touch, "instance"), _value_at(touch, "id")])


def conversion_key(conversion) -> str:
    order_id = _value_at(conversion, "orderId")
    conversion_id = _value_at(conversion, "id")
    return js_json([
        _value_at(conversion, "instance"),
        "order" if _truthy(order_id) else "conversion",
        order_id if _truthy(order_id) else conversion_id,
    ])


def touch_fact(touch) -> str:
    return js_json([
        _value_at(touch, "instance"),
        _value_at(touch, "id"),
        _value_at(touch, "personId"),
        _value_at(touch, "at"),
        _value_at(touch, "channel"),
        _value_at(touch, "campaignId"),
        _value_at(touch, "analysisConsent"),
    ])


def conversion_fact(conversion) -> str:
    return js_json([
        conversion_key(conversion),
        _value_at(conversion, "personId"),
        _value_at(conversion, "at"),
        _value_at(conversion, "amountMinor"),
        _value_at(conversion, "currency"),
        _value_at(conversion, "kind"),
        _value_at(conversion, "confirmed"),
        _value_at(conversion, "analysisConsent"),
    ])


def attribution_input_key(source) -> str:
    return js_json(source)


def attribution_context_key(source, query) -> str:
    return js_json({"input": source, "query": query})


def _truthy(value) -> bool:
    """JS 真值语义（空串、0、null 为假）。"""
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    if isinstance(value, str):
        return value != ""
    return True


def _js_list(value):
    return value if isinstance(value, list) else []


def validate_attribution_query(query) -> dict:
    errors: dict[str, str] = {}
    start = timestamp(_value_at(query, "start"))
    end = timestamp(_value_at(query, "end"))
    if start is None:
        errors["start"] = "开始时刻需为有效日期并带时区。"
    if end is None or (start is not None and (end <= start or end - start > 366 * DAY_MS)):
        errors["end"] = "结束时刻需带时区、晚于开始，窗口最多366天。"
    if _value_at(query, "currency") not in CURRENCIES:
        errors["currency"] = "选择单一支持币种，不自动换汇。"
    lookback = _value_at(query, "lookbackDays")
    if not (isinstance(lookback, str) and re.match(r"^\d+$", lookback)):
        errors["lookbackDays"] = "回看天数为1–90整数，每天按经过24小时。"
    else:
        try:
            number = Decimal(lookback)
        except Exception:  # pragma: no cover - 正则已排除
            number = Decimal(0)
        if number < 1 or number > 90:
            errors["lookbackDays"] = "回看天数为1–90整数，每天按经过24小时。"
    if _value_at(query, "timezone") not in TIMEZONES:
        errors["timezone"] = "选择可用展示时区。"
    model_a, model_b = _value_at(query, "modelA"), _value_at(query, "modelB")
    if not isinstance(model_a, str) or not isinstance(model_b, str) or model_a not in METHOD_NAMES or model_b not in METHOD_NAMES:
        errors["models"] = "选择支持的归因模型。"
    elif model_a == "data_driven" or model_b == "data_driven":
        errors["models"] = "数据驱动模型和账户数据未接入，不能生成示例归因权重。"
    elif model_a == model_b:
        errors["models"] = "选择两个不同模型，比较同一购买基数。"
    return errors


def _input_error(source, at) -> str | None:
    now = timestamp(at)
    as_of = timestamp(_value_at(source, "asOf"))
    version = _value_at(source, "version")
    if (
        _value_at(source, "origin") != "fictional_fixture"
        or _value_at(source, "namespace") != "demo-consumers"
        or not valid_id(_value_at(source, "id"))
        or not _is_integer(version)
        or version < 1
        or now is None
        or as_of is None
        or as_of > now
    ):
        return "来源、身份范围或数据截至无效；只能核对当前虚构资料。"
    if len(_js_list(_value_at(source, "touches"))) > MAX_TOUCHES or len(_js_list(_value_at(source, "conversions"))) > MAX_CONVERSIONS:
        return "本地比较最多1000条点击和500条购买记录；不截断输入。"
    return None


def _is_integer(value) -> bool:
    """``Number.isInteger``：int 或整数值 float（JS 只有双精度数字）。"""
    if isinstance(value, bool) or value is None:
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _is_safe_integer(value) -> bool:
    return _is_integer(value) and abs(value) <= 2 ** 53 - 1


def _safe_int(value) -> int:
    return int(value)


# --------------------------------------------------------------------------
# 点击分组与路径
# --------------------------------------------------------------------------
class _Group:
    __slots__ = ("key", "variants", "conflict")

    def __init__(self, key, variants, conflict):
        self.key = key
        self.variants = variants
        self.conflict = conflict


def touch_groups(source):
    buckets: dict[str, list] = {}
    duplicates = 0
    for index, touch in enumerate(_js_list(_value_at(source, "touches"))):
        if valid_id(_value_at(touch, "id")) and valid_id(_value_at(touch, "instance")):
            key = touch_key(touch)
        else:
            key = f"invalid-touch-{index}"
        buckets.setdefault(key, []).append(touch)
    groups = []
    for key, records in buckets.items():
        unique = _map_values(records, touch_fact)
        duplicates += len(records) - len(unique)
        variants = unique
        first = variants[0]
        conflict = len(variants) > 1 or not valid_id(_value_at(first, "id")) or not valid_id(_value_at(first, "instance"))
        groups.append(_Group(key, variants, conflict))
    return groups, duplicates


def _copy(value):
    if isinstance(value, dict):
        return {key: _copy(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_copy(item) for item in value]
    return value


def _new_map(records, fingerprint):
    """复刻 ``new Map(records.map(r => [fingerprint(r), r]))``。

    JS Map 的键比较用的是「值等同」（SameValueZero）：字符串键比较内容而非身份，
    所以内容完全相同的重复记录会落到同一个槽位，并且**后出现的记录覆盖先出现的记录**，
    但槽位保持在首次插入时的位置。Python 的 ``dict`` 只在类型相同时才认为 1 == 1.0，
    这里显式按 (类型, 值) 建键，避免 int/float/bool 互相覆盖。
    """
    slots: list[list] = []  # [key, value]
    index: dict[tuple, int] = {}
    for record in records:
        key = fingerprint(record)
        lookup = (type(key).__name__, key)
        if lookup in index:
            slots[index[lookup]][1] = record
        else:
            index[lookup] = len(slots)
            slots.append([key, record])
    return slots


def _map_values(records, fingerprint):
    return [slot[1] for slot in _new_map(records, fingerprint)]


def path_for(conversion, query, groups):
    end = timestamp(_value_at(conversion, "at"))
    start = end - int(_value_at(query, "lookbackDays")) * DAY_MS
    path = []
    for group in groups:
        matching = [
            touch for touch in group.variants
            if _value_at(touch, "instance") == _value_at(conversion, "instance")
            and _value_at(touch, "personId") == _value_at(conversion, "personId")
        ]
        if not matching:
            continue
        touch = matching[0]
        moment = timestamp(_value_at(touch, "at"))

        def may_affect(item):
            when = timestamp(_value_at(item, "at"))
            return when is None or (start <= when <= end)

        may_affect_any = any(may_affect(item) for item in matching)
        if group.conflict and may_affect_any:
            status, reason = "conflict", "相同点击ID来源冲突或无效，整组隔离，不能移除后重新分配。"
        elif moment is None:
            status, reason = "unknown_time", "同身份点击缺少有效绝对时刻，不能推测是否位于回看窗口。"
        elif moment < start:
            status, reason = "outside_lookback", "早于购买时刻减去经过回看天数。"
        elif moment > end:
            status, reason = "after_conversion", "晚于该笔购买，不作为其归因依据。"
        elif _value_at(touch, "channel") not in CHANNELS:
            status, reason = "unknown_channel", "窗口内点击渠道未知，不能把剩余点击当完整路径。"
        elif _value_at(touch, "analysisConsent") is not True:
            status, reason = "no_permission", "窗口内点击分析用途许可为否或未知，不作无损移除。"
        else:
            status, reason = "eligible", "同计量实例、同消费者、窗口内且用途许可满足。"
        path.append({
            "touch": _copy(touch),
            "key": group.key,
            "status": status,
            "reason": reason,
            "variants": _copy(group.variants) if group.conflict else [],
        })

    def compare(left, right):
        left_at = timestamp(_value_at(left["touch"], "at"))
        right_at = timestamp(_value_at(right["touch"], "at"))
        left_key = math.inf if left_at is None else left_at
        right_key = math.inf if right_at is None else right_at
        delta = left_key - right_key
        if delta != 0 and not (isinstance(delta, float) and math.isnan(delta)):
            return delta
        return js_compare(left["key"], right["key"])

    return _stable_sort(path, compare)


def build_rows(source, query, touches):
    buckets: dict[str, list] = {}
    duplicates = 0
    source_groups: dict[str, list] = {}
    for conversion in _js_list(_value_at(source, "conversions")):
        key = js_json([_value_at(conversion, "instance"), _value_at(conversion, "id")])
        source_groups.setdefault(key, []).append(conversion)
    source_conflicts: dict[str, list] = {}
    for key, records in source_groups.items():
        facts = {conversion_fact(record) for record in records}
        if len(facts) > 1:
            source_conflicts[key] = records
    index = 0
    for index, conversion in enumerate(_js_list(_value_at(source, "conversions"))):
        if valid_id(_value_at(conversion, "id")) and valid_id(_value_at(conversion, "instance")):
            key = conversion_key(conversion)
        else:
            key = f"invalid-conversion-{index}"
        buckets.setdefault(key, []).append(conversion)

    rows = []
    for key, records in buckets.items():
        unique = _map_values(records, conversion_fact)
        duplicates += len(records) - len(unique)
        related = []
        for conversion in records:
            related.extend(source_conflicts.get(js_json([_value_at(conversion, "instance"), _value_at(conversion, "id")]), []))
        variants = _map_values(unique + related, conversion_fact)
        conversion = unique[0]
        at = timestamp(_value_at(conversion, "at"))
        amount = _value_at(conversion, "amountMinor")
        row = {
            "key": key,
            "conversion": _copy(conversion),
            "aliases": _unique([_value_at(item, "id") for item in records]),
            "variants": _copy(variants) if len(variants) > 1 else [],
            "status": "invalid",
            "included": False,
            "reason": "",
            "path": [],
        }
        order_id = _value_at(conversion, "orderId")
        if len(variants) > 1:
            row["status"], row["reason"] = "conflict", "同计量实例和订单ID的购买事实冲突，全部版本隔离，不累加金额。"
        elif (
            not valid_id(_value_at(conversion, "id"))
            or not valid_id(_value_at(conversion, "instance"))
            or (order_id is not None and not valid_id(order_id))
        ):
            row["status"], row["reason"] = "invalid", "购买来源标识无效，不能建立稳定去重身份。"
        elif _value_at(conversion, "kind") != "purchase":
            row["status"], row["reason"] = "not_purchase", "草稿订单和退款记录不计确认购买；此处未实现净销售或退款回冲。"
        elif _value_at(conversion, "confirmed") is not True:
            row["status"], row["reason"] = "unconfirmed", "来源尚未明确确认购买，不按成交收入计算。"
        elif _value_at(conversion, "analysisConsent") is not True:
            row["status"], row["reason"] = "no_permission", "购买数据分析用途许可为否或未知，不纳入可分析基数。"
        elif (
            at is None
            or at > timestamp(_value_at(source, "asOf"))
            or amount is None
            or not _is_safe_integer(amount)
            or amount < 0
            or amount > 1e10
            or _value_at(conversion, "currency") not in CURRENCIES
        ):
            row["status"], row["reason"] = "unknown", "购买时刻、数据截至、币种或最小单位金额待核实；缺失不当0。"
        elif at < timestamp(_value_at(query, "start")) or at >= timestamp(_value_at(query, "end")):
            row["status"], row["reason"] = "outside_window", "购买时刻在所选绝对统计窗口外（含开始、不含结束）。"
        elif _value_at(conversion, "currency") != _value_at(query, "currency"):
            row["status"], row["reason"] = "currency_excluded", "购买属于其他币种；不换汇或跨币种汇总。"
        else:
            row["included"] = True
            if not valid_id(_value_at(conversion, "personId")):
                row["status"], row["reason"] = "path_unknown", "购买已知但消费者身份未知，不跨设备或计量实例拼接；整笔进入未归因。"
            else:
                row["path"] = path_for(conversion, query, touches)
                if any(item["status"] not in ("eligible", "outside_lookback", "after_conversion") for item in row["path"]):
                    row["status"], row["reason"] = "path_unknown", "相关点击存在未知、来源冲突或用途问题；保留整笔未归因，不给剩余点击补权。"
                elif not any(item["status"] == "eligible" for item in row["path"]):
                    row["status"], row["reason"] = "unattributed", "没有已知合格的窗口内点击；不能自动归为直接访问。"
                else:
                    row["status"], row["reason"] = "attributed", "购买及已知路径满足当前核对口径；模型仅分配贡献，不证明增量因果效果。"
        rows.append(row)

    def compare(left, right):
        left_at = timestamp(_value_at(left["conversion"], "at"))
        right_at = timestamp(_value_at(right["conversion"], "at"))
        delta = _sort_key_number(left_at) - _sort_key_number(right_at)
        if isinstance(delta, float) and math.isnan(delta):
            return js_compare(left["key"], right["key"])
        if delta != 0:
            return delta
        return js_compare(left["key"], right["key"])

    return {"rows": _stable_sort(rows, compare), "duplicates": duplicates}


def _unique(values):
    result = []
    for value in values:
        if not any(value == existing and type(value) is type(existing) for existing in result):
            result.append(value)
    return result


# --------------------------------------------------------------------------
# 归因模型
# --------------------------------------------------------------------------
def _allocate(row, method):
    amount = _value_at(row["conversion"], "amountMinor")
    if row["status"] != "attributed":
        return {
            "key": row["key"],
            "credits": [],
            "unattributedCount": 1 if row["included"] else 0,
            "unattributedMinor": amount if row["included"] else 0,
        }
    items = [item for item in row["path"] if item["status"] == "eligible"]
    if method == "last_nondirect" and any(_value_at(item["touch"], "channel") != "direct" for item in items):
        items = [item for item in items if _value_at(item["touch"], "channel") != "direct"]
    if method in ("first", "last", "last_nondirect"):
        target = timestamp(_value_at(items[0]["touch"], "at")) if method == "first" else timestamp(_value_at(items[-1]["touch"], "at"))
        items = [item for item in items if timestamp(_value_at(item["touch"], "at")) == target]
    if method == "any_channel":
        deduped = []
        for item in items:
            if not any(_value_at(other["touch"], "channel") == _value_at(item["touch"], "channel") for other in deduped):
                deduped.append(item)
        items = deduped
    weight = 1 if method == "any_channel" else 1 / len(items)
    credits = [{
        "touchKey": item["key"],
        "channel": _value_at(item["touch"], "channel"),
        "weight": weight,
        "amountMinor": amount if method == "any_channel" else math.floor(amount / len(items)),
    } for item in items]
    if method != "any_channel":
        remainder = int(amount) - sum(credit["amountMinor"] for credit in credits)
        order = _stable_sort(list(credits), lambda left, right: js_compare(left["touchKey"], right["touchKey"]))
        for index in range(remainder):
            order[index]["amountMinor"] += 1
    return {"key": row["key"], "credits": credits, "unattributedCount": 0, "unattributedMinor": 0}


def model_result(rows, method):
    allocations = [_allocate(row, method) for row in rows]
    channels = []
    for channel in CHANNELS:
        credits = [credit for allocation in allocations for credit in allocation["credits"] if credit["channel"] == channel]
        channels.append({
            "channel": channel,
            "count": sum(credit["weight"] for credit in credits),
            "amountMinor": sum(credit["amountMinor"] for credit in credits),
            "conversionKeys": [allocation["key"] for allocation in allocations if any(credit["channel"] == channel for credit in allocation["credits"])],
        })
    return {
        "method": method,
        "conserves": method != "any_channel",
        "allocations": allocations,
        "channels": channels,
        "attributedCount": sum(channel["count"] for channel in channels),
        "attributedMinor": sum(channel["amountMinor"] for channel in channels),
        "unattributedCount": sum(allocation["unattributedCount"] for allocation in allocations),
        "unattributedMinor": sum(allocation["unattributedMinor"] for allocation in allocations),
    }


def compare_attribution(source, query, snapshot_id, version, at):
    """纯计算入口；与 TS ``calculateAttribution`` 输出一致。"""
    error = _input_error(source, at) or " ".join(validate_attribution_query(query).values())
    if error:
        return {"snapshot": None, "error": error}
    touches, touch_duplicates = touch_groups(source)
    built = build_rows(source, query, touches)
    rows = built["rows"]
    snapshot = {
        "id": snapshot_id,
        "version": version,
        "at": at,
        "inputKey": attribution_input_key(source),
        "contextKey": attribution_context_key(source, query),
        "input": _copy(source),
        "query": _copy(query),
        "rows": rows,
        "models": [model_result(rows, _value_at(query, "modelA")), model_result(rows, _value_at(query, "modelB"))],
        "baseCount": len([row for row in rows if row["included"]]),
        "baseMinor": sum(_value_at(row["conversion"], "amountMinor") for row in rows if row["included"]),
        "duplicatesIgnored": {"touches": touch_duplicates, "conversions": built["duplicates"]},
        "algorithm": ALGORITHM,
    }
    return {"snapshot": snapshot, "error": None}


def attribution_snapshot_current(state, source, snapshot) -> bool:
    """TS ``attributionSnapshotCurrent``：只做字符串键比对，不触碰访问状态之外的数据。"""
    return (
        _value_at(state, "access") == "allowed"
        and _value_at(state, "inputVersion") == _value_at(state, "latestInputVersion")
        and _value_at(state, "confirmedInputKey") == attribution_input_key(source)
        and _value_at(snapshot, "contextKey") == attribution_context_key(source, _value_at(state, "query"))
    )
