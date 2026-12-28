"""Typed three-valued conditions shared by saved tags and audience rules."""
from datetime import date
from decimal import Decimal
from rfc3339_validator import validate_rfc3339
from .store import Failure


def validate_rule_set(rules):
    for group in rules['groups']:
        for rule in group['conditions']:
            op, value = rule['operator'], rule['value']
            if op == 'contains' and not isinstance(value, str) or op == 'in' and not isinstance(value, list):
                raise Failure(422, '包含需要文字值，属于列表需要逐项文字值。')
            if op in ['gte', 'lte'] and (isinstance(value, bool) or not isinstance(value, (str, int))):
                raise Failure(422, '数量或时间阈值使用精确文字，整数也可；不使用浮点或布尔阈值。')


def instant(value):
    if not isinstance(value, str) or not validate_rfc3339(value.upper()):
        raise ValueError('时间不是有效RFC3339时刻。')
    value = value.upper()
    if value.endswith('-00:00'):
        raise ValueError('-00:00表示本地偏移未知，不能确定先后或相同时刻。')
    day, rest = value.split('T')
    offset = 0
    if rest.endswith('Z'):
        clock = rest[:-1]
    else:
        clock, zone = rest[:-6], rest[-6:]
        offset = (int(zone[1:3]) * 60 + int(zone[4:])) * 60 * (1 if zone[0] == '+' else -1)
    hour, minute, second = clock.split(':')
    # Tuple comparison retains arbitrary fractional precision without Decimal context rounding.
    whole, _, fraction = second.partition('.')
    seconds = date.fromisoformat(day).toordinal() * 86400 + int(hour) * 3600 + int(minute) * 60 + int(whole) - offset
    return seconds, Decimal('0.' + (fraction or '0'))


def operand(kind, value):
    if kind in ['decimal', 'integer']:
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise ValueError('数值比较需要十进制文字或整数，不能隐式转换其他类型。')
        try:
            result = Decimal(value)
        except Exception:
            raise ValueError('比较值不是有效十进制数。') from None
        if not result.is_finite():
            raise ValueError('比较值须为有限十进制数。')
        return result
    if kind == 'timestamp':
        return instant(value)
    if kind in ['text', 'identifier'] and isinstance(value, str):
        return value
    if kind == 'boolean' and isinstance(value, bool):
        return value
    raise ValueError('比较值与字段明确类型不一致；先在资料区完成转换。')


def validate_rule_fields(rules, fields):
    fields = {f['id']: f for f in fields}
    for group in rules['groups']:
        for rule in group['conditions']:
            field = fields.get(rule['field'])
            if not field:
                raise Failure(422, '规则引用了来源中不存在的字段：' + rule['field'])
            kind, op, value = field['type'], rule['operator'], rule['value']
            try:
                if op in ['gte', 'lte'] and kind not in ['decimal', 'integer', 'timestamp']:
                    raise ValueError('先后或数量比较只用于明确的数值／时间字段。')
                if op == 'contains':
                    if kind not in ['text', 'identifier', 'string_list']:
                        raise ValueError('包含仅用于文字、标识或文字列表字段。')
                else:
                    for item in value if op == 'in' else [value]:
                        operand(kind, item)
            except ValueError as error:
                raise Failure(422, field['label'] + ': ' + str(error)) from None


def combine(values, mode):
    if mode == 'and':
        return False if False in values else None if None in values else True
    return True if True in values else None if None in values else False


def evaluate(rule, cell):
    if cell['state'] == 'unknown':
        return None, cell['reason']
    try:
        op, value, kind = rule['operator'], rule['value'], cell['type']
        actual = cell['value'] if kind == 'string_list' else operand(kind, cell['value'])
        if op == 'contains':
            result = value in actual
        elif op == 'in':
            result = actual in [operand(kind, item) for item in value]
        else:
            expected = operand(kind, value)
            result = actual == expected if op == 'eq' else actual >= expected if op == 'gte' else actual <= expected
        return (not result if rule['negated'] else result), '按已保存字段类型和条件比较；没有补值或推断。'
    except ValueError as error:
        return None, str(error)
