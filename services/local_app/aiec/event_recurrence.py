"""Bounded civil recurrence, materialized once; this JSON rule is not iCalendar."""
import calendar
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from .store import Failure, digest

MAX_OCCURRENCES=1000
MAX_PERIODS=20000
UTC=timezone.utc
FIELDS=('name','start','end','time_zone','market','recurrence')


def source_fingerprint(event):
    return digest({key:event[key] for key in FIELDS})


def civil_time(local,zone,gap,fold):
    """Resolve a wall time using UTC round trips, never same-zone comparisons."""
    a=local.replace(tzinfo=zone,fold=0);b=local.replace(tzinfo=zone,fold=1)
    valid=[v for v in (a,b) if v.astimezone(UTC).astimezone(zone).replace(tzinfo=None)==local]
    if valid:
        return min(valid,key=lambda v:v.astimezone(UTC)) if fold=='earlier' else max(valid,key=lambda v:v.astimezone(UTC))
    if gap=='skip':return None
    if gap=='error':raise Failure(422,'重复事件遇到不存在的本地时刻；请选择跳过或向后平移。')
    shifted=[v.astimezone(UTC).astimezone(zone) for v in (a,b)]
    later=[v for v in shifted if v.replace(tzinfo=None)>local]
    if not later:raise Failure(422,'此时区缺失时刻无法向后解析。')
    return min(later,key=lambda v:v.astimezone(UTC))


def month_day(year,month,anchor,rule):
    last=calendar.monthrange(year,month)[1]
    pattern=rule.get('month_weekday')
    if pattern:
        weekday,ordinal=pattern['weekday'],pattern['ordinal']
        if ordinal==-1:return date(year,month,last-((date(year,month,last).weekday()-weekday)%7))
        day=1+(weekday-date(year,month,1).weekday())%7+7*(ordinal-1)
        return date(year,month,day) if day<=last else None
    if anchor.day>last and rule['invalid_date']=='skip':return None
    return date(year,month,min(anchor.day,last))


def candidate_dates(anchor,rule):
    frequency=rule['frequency'];interval=rule['interval']
    for period in range(MAX_PERIODS):
        try:
            if frequency=='daily':yield anchor+timedelta(days=period*interval)
            elif frequency=='weekly':
                monday=anchor-timedelta(days=anchor.weekday())+timedelta(weeks=period*interval)
                for weekday in sorted(rule.get('weekdays',[anchor.weekday()])):
                    value=monday+timedelta(days=weekday)
                    if value>=anchor:yield value
            else:
                months=(period*interval if frequency=='monthly' else period*interval*12)+anchor.year*12+anchor.month-1
                year,month=divmod(months,12)
                if not 1<=year<=9999:raise OverflowError()
                yield month_day(year,month+1,anchor,rule)
        except (OverflowError,ValueError):
            raise Failure(422,'重复规则超出支持的日期范围，未保存任何发生项。')
    raise Failure(413,'重复规则超过20000个候选周期，请缩短规则。')


def materialize(identifier,event,timezone_database):
    rule=event['recurrence'];zone=ZoneInfo(event['time_zone'])
    start=datetime.fromisoformat(event['start']);end=datetime.fromisoformat(event['end'])
    local_start=start.replace(tzinfo=None);duration=end.replace(tzinfo=None)-local_start
    if duration<=timedelta(0):raise Failure(422,'重复事件的本地结束时刻须晚于开始时刻。')
    anchor=start.date();until=date.fromisoformat(rule['until_date']) if 'until_date' in rule else None
    exclusions=set(rule['exclude_dates'])
    if until and until<anchor:raise Failure(422,'重复结束日期不得早于首个事件。')
    if rule.get('weekdays') and anchor.weekday() not in rule['weekdays']:
        raise Failure(422,'每周重复须包含首个事件的星期。')
    if rule.get('month_weekday'):
        if rule['invalid_date']!='skip' or month_day(anchor.year,anchor.month,anchor,rule)!=anchor:
            raise Failure(422,'按第几个星期重复须匹配首个事件，并采用缺失日期跳过策略。')
    occurrences=[];valid=0;skipped=0;excluded=0;fingerprint=source_fingerprint(event)
    for nominal in candidate_dates(anchor,rule):
        if nominal is None:
            skipped+=1;continue
        if until and nominal>until:break
        local=datetime.combine(nominal,local_start.time())
        resolved=start if nominal==anchor else civil_time(local,zone,rule['gap'],rule['fold'])
        if resolved is None:
            skipped+=1;continue
        shift=resolved.replace(tzinfo=None)-local
        finish=end if nominal==anchor else civil_time(local+duration+shift,zone,rule['gap'],rule['fold'])
        if finish is None:
            skipped+=1;continue
        if finish.astimezone(UTC)<=resolved.astimezone(UTC):raise Failure(422,'发生项的结束时刻须晚于开始时刻，请调整重复时刻策略。')
        valid+=1
        if valid>MAX_OCCURRENCES:raise Failure(413,'重复规则最多1000个有效发生项（排除前），请缩短规则。')
        if nominal.isoformat() in exclusions:excluded+=1
        else:occurrences.append(dict(id=digest([identifier,fingerprint,valid,nominal.isoformat()]),ordinal=valid,
            nominal_date=nominal.isoformat(),start=resolved.isoformat(),end=finish.isoformat()))
        if valid==rule.get('count'):break
    return dict(event_id=identifier,source_sha256=fingerprint,rule=rule,occurrences=occurrences,
                summary=dict(valid_before_exclusions=valid,excluded=excluded,skipped_invalid=skipped,stored=len(occurrences)),
                engine_sha256=__import__('hashlib').sha256(Path(__file__).read_bytes()).hexdigest(),
                timezone_database=timezone_database)
