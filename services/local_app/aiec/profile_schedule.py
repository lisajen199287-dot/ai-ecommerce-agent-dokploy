"""Calendar slots for the local profile workflow; all comparisons use UTC instants."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .store import Failure

UTC=timezone.utc
MAX_CATCHUP_DAYS=3660


def validate_schedule(schedule):
    frequency=schedule.get('frequency')
    if frequency not in ['manual','hourly','daily','weekly']:
        raise Failure(422,'选择手动、每小时、每天或每周。')
    try:
        zone=ZoneInfo(schedule['time_zone'])
    except (KeyError,ValueError,ZoneInfoNotFoundError,TypeError):
        raise Failure(422,'计划时区需要可用的IANA时区。') from None
    allowed={'frequency','time_zone'} | ({'local_time'} if frequency in ['hourly','daily'] else {'local_time','weekdays'} if frequency=='weekly' else set())
    if set(schedule)-allowed:
        raise Failure(422,'此频率不使用额外的时刻或星期；请明确移除，没有忽略设置。')
    if frequency=='manual':
        return zone
    clock=schedule.get('local_time')
    try:
        if not isinstance(clock,str) or len(clock)!=5 or clock[2]!=':' or not clock[:2].isdigit() or not clock[3:].isdigit():
            raise ValueError()
        hour,minute=int(clock[:2]),int(clock[3:])
        if hour>23 or minute>59 or frequency=='hourly' and hour!=0:
            raise ValueError()
    except ValueError:
        raise Failure(422,'填写有效HH:MM；每小时计划用00:MM明确每小时的第几分钟。') from None
    if frequency=='weekly':
        days=schedule.get('weekdays')
        if not isinstance(days,list) or not days or any(type(v) is not int or not 1<=v<=7 for v in days) or len(set(days))!=len(days):
            raise Failure(422,'每周计划需要不重复的星期1至7，周一为1。')
    return zone


def day_slots(day,schedule,zone):
    frequency=schedule['frequency']
    if frequency=='weekly' and day.isoweekday() not in schedule['weekdays']:
        return []
    hour,minute=map(int,schedule['local_time'].split(':'))
    slots=[]
    for hour in range(24) if frequency=='hourly' else [hour]:
        naive=datetime(day.year,day.month,day.day,hour,minute)
        try:
            utc=naive.replace(tzinfo=zone,fold=0).astimezone(UTC)
            restored=utc.astimezone(zone)
        except (ValueError,OverflowError):
            continue
        if restored.replace(tzinfo=None)==naive and restored.fold==0:
            slots.append(utc)
    return sorted(set(slots))


def next_slot(after,schedule):
    zone=validate_schedule(schedule)
    if schedule['frequency']=='manual':
        raise Failure(422,'手动运行没有下一次计划时点。')
    after=after.astimezone(UTC);start=after.astimezone(zone).date()
    for offset in range(32):
        try:day=start+timedelta(days=offset)
        except OverflowError:break
        for candidate in day_slots(day,schedule,zone):
            if candidate>after:
                return candidate
    raise Failure(422,'未找到有效的下一时点；请核对日历范围与时区。')


def latest_due(now,schedule,lower):
    zone=validate_schedule(schedule)
    if schedule['frequency']=='manual':
        raise Failure(422,'手动运行没有待补计划时点。')
    now,lower=now.astimezone(UTC),lower.astimezone(UTC)
    start=now.astimezone(zone).date()
    for offset in range(32):
        try:day=start-timedelta(days=offset)
        except OverflowError:break
        for candidate in reversed(day_slots(day,schedule,zone)):
            if lower<=candidate<=now:
                return candidate
    return None


def skipped_slots(lower,latest,schedule):
    zone=validate_schedule(schedule)
    lower,latest=lower.astimezone(UTC),latest.astimezone(UTC)
    start,end=lower.astimezone(zone).date(),latest.astimezone(zone).date()
    days=(end-start).days
    if days>MAX_CATCHUP_DAYS:
        raise Failure(409,'未执行区间超过本地10年检查上限；计划等待核对，没有批量补造历史输出。','version_conflict')
    return sum(lower<=slot<latest for offset in range(max(0,days)+1) for slot in day_slots(start+timedelta(days=offset),schedule,zone))
