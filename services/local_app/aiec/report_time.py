"""Exact report as-of/window arithmetic; scheduler calendars stay in UTC instants."""
from datetime import date
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError
from decimal import Decimal, ROUND_FLOOR, localcontext
from .conditions import instant
from .store import Failure


def stamp(value):
    if not isinstance(value,str) or len(value)>1000:raise Failure(422,'报告时间需要有效且有界的RFC3339绝对时刻。')
    try:return instant(value)
    except (ValueError,TypeError,OverflowError):raise Failure(422,'报告时间需含明确时区，不能使用未知偏移-00:00。') from None


def number(value):
    seconds,fraction=stamp(value)
    with localcontext() as context:
        context.prec=4096
        return Decimal(seconds)+fraction


def render(value):
    with localcontext() as context:
        context.prec=4096;whole=int(value.to_integral_value(rounding=ROUND_FLOOR));fraction=value-Decimal(whole)
        day,clock=divmod(whole,86400)
        try:day=date.fromordinal(day)
        except (ValueError,OverflowError):raise Failure(422,'报告窗口超出支持的日历范围。') from None
        hour,clock=divmod(clock,3600);minute,second=divmod(clock,60)
        suffix=format(fraction,'f')[1:].rstrip('0') if fraction else ''
        return f'{day.isoformat()}T{hour:02}:{minute:02}:{second:02}{suffix}Z'


def window(value):
    if not isinstance(value,dict) or set(value)!= {'start','end','time_zone','market'}:raise Failure(422,'报告窗口需要明确开始和结束。')
    try:ZoneInfo(value['time_zone'])
    except (ValueError,TypeError,ZoneInfoNotFoundError):raise Failure(422,'报告窗口需要可用的IANA时区。') from None
    if not isinstance(value['market'],str) or not 1<=len(value['market'].strip())<=80 or any(ord(c)<32 for c in value['market']):raise Failure(422,'报告市场需明确非空文字。')
    start,end=stamp(value['start']),stamp(value['end'])
    if start>=end:raise Failure(422,'报告窗口开始须早于结束，采用[start,end)。')
    return start,end


def shift(value,slot,anchor):
    window(value)
    with localcontext() as context:
        context.prec=4096;delta=number(slot)-number(anchor)
        result=dict(value,**{key:render(number(value[key])+delta) for key in ['start','end']})
    window(result)
    return result
