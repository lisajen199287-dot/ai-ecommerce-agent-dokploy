"""Versioned event maintenance and point-in-time features behind one calendar interface."""
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
import re
from uuid import UUID, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, TZPATH

from .store import Failure, encode, now, digest
from .event_recurrence import materialize, source_fingerprint

BUILTINS = Path(__file__).resolve().parents[1] / 'fixtures/builtin-events-20261030.json'
GAPS = ['日历仅作本地模型评估；记录事件不证明其对销量有因果影响。',
        '事件以[start,end)表示，当前版本首次可用时间由服务端记录，不能事后回填。']


def timezone_database():
    for directory in TZPATH:
        file=Path(directory)/'tzdata.zi'
        if file.is_file():
            with file.open() as stream:return stream.readline().strip().removeprefix('# version ')
    try:
        from importlib.metadata import version
        return 'tzdata-package-'+version('tzdata')
    except Exception:
        return 'unreported-system-registry'


def instant(value):
    try:
        result = datetime.fromisoformat(value.replace('Z','+00:00'))
        if result.tzinfo is None or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})',value):
            raise ValueError()
        return result
    except (ValueError, TypeError):
        raise Failure(422, '事件时间须含有效日期、秒及明确UTC偏移。')


def validate_event(payload):
    name, market = payload['name'].strip(), payload['market']
    if not name or not re.fullmatch(r'[A-Za-z0-9_-]{2,80}',market):
        raise Failure(422, '名称不能为空；市场标识须为2至80位字母、数字、下划线或连字符。')
    try:
        zone = ZoneInfo(payload['time_zone'])
    except (ValueError, ZoneInfoNotFoundError):
        raise Failure(422, '时区不在本机IANA登记表中。')
    start, end = instant(payload['start']), instant(payload['end'])
    for value in [start,end]:
        local = value.astimezone(zone)
        if local.replace(tzinfo=None) != value.replace(tzinfo=None) or local.utcoffset() != value.utcoffset():
            raise Failure(422, '时间偏移与声明时区不相符；夏令时跳过或重复时段须核对偏移。')
    if not start < end or end-start > timedelta(days=366):
        raise Failure(422, '结束须晚于开始且跨度不超过366天，结束时刻不包含。')
    return dict(name=name,start=start.isoformat(),end=end.isoformat(),time_zone=payload['time_zone'],market=market)


class Calendar:
    def __init__(self,store,contracts,clock=None):
        self.store,self.contracts,self.clock = store,contracts,clock

    def time(self):
        return self.clock() if self.clock else now()

    def initialize(self):
        fixture = json.loads(BUILTINS.read_text())
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                key = 'calendar_head:' + workspace['id']
                if db.execute('SELECT 1 FROM settings WHERE key=?',(key,)).fetchone():
                    continue
                at = self.time();entries=[]
                for item in fixture['entries']:
                    body = validate_event(item)
                    event = self.store.put(db,workspace['id'],'calendar_event',dict(body,origin='built_in'))
                    self.contracts.definition('common.schema.json','Event',event)
                    entries.append(dict(event_id=str(uuid5(UUID(workspace['id']),item['key'])),event=event,
                        enabled=True,known_at=at,created_at=at,timezone_database=timezone_database(),source=dict(item['source'],kind='public_calendar',checked_on=fixture['checked_on'])))
                self.publish(db,workspace['id'],None,entries,at)

    def current(self,db,workspace):
        row = db.execute('SELECT value FROM settings WHERE key=?',('calendar_head:'+workspace,)).fetchone()
        if not row:
            raise Failure(503,'事件日历尚未初始化。','capability_unverified')
        ref = json.loads(row['value'])
        return self.read(db,workspace,ref)

    def event_occurrences(self,db,workspace,identifier,event):
        stored,_=self.store.object(db,workspace,event['version']['id'],'calendar_event',event['version'])
        if stored!=event or digest({k:v for k,v in event.items() if k!='version'})!=event['version']['sha256']:
            raise Failure(409,'事件版本内容已不匹配。','source_stale')
        if self.store.origin(db,workspace,event['version']['id'])!='first_party':
            raise Failure(409,'事件来源已变更，停止使用旧日历。','source_stale')
        if 'recurrence' not in event:return None,[dict(id=event['version']['id'],ordinal=1,nominal_date=event['start'][:10],start=event['start'],end=event['end'])]
        ref=event['occurrence_set_version'];value,_=self.store.object(db,workspace,ref['id'],'event_occurrences',ref)
        if (self.store.origin(db,workspace,ref['id'])!='first_party'
            or digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']
            or value['event_id']!=identifier or value['source_sha256']!=source_fingerprint(event) or value['rule']!=event['recurrence']):
            raise Failure(409,'固定发生项已失效，停止读取和建模。','source_stale')
        return value,value['occurrences']

    def read(self,db,workspace,ref):
        value,_=self.store.object(db,workspace,ref['id'],'event_calendar',ref)
        if self.store.origin(db,workspace,ref['id'])!='first_party' or digest({k:v for k,v in value.items() if k!='version'})!=ref['sha256']:
            raise Failure(409,'日历来源或固定内容已失效。','source_stale')
        for entry in value['entries']:self.event_occurrences(db,workspace,entry['event_id'],entry['event'])
        return value

    def cached_guard(self,db,actor,workspace,operation,key):
        row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(workspace,actor,operation,key)).fetchone()
        if not row:return
        reply=json.loads(row['reply']);event=reply.get('event') or reply.get('data',{}).get('event')
        if event:self.event_occurrences(db,workspace,operation.split(':')[-1],event)
        for entry in reply.get('entries',[]):self.event_occurrences(db,workspace,entry['event_id'],entry['event'])

    def lineage(self,db,workspace,refs):
        pending=list(refs);seen=set()
        while pending:
            ref=pending.pop()
            if ref['id'] in seen:continue
            seen.add(ref['id'])
            if len(seen)>16384:raise Failure(413,'日历依据链过长。')
            value,_=self.store.object(db,workspace,ref['id'],version=ref)
            kind=db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?',(workspace,ref['id'])).fetchone()[0]
            if kind=='event_calendar':self.read(db,workspace,ref)
            elif kind in ['artifact','forecast_report']:pending+=value.get('source_versions',[])

    def preview(self,db,workspace,identifier,calendar_id=None):
        ref=self.store.object(db,workspace,calendar_id,'event_calendar')[0]['version'] if calendar_id else self.current(db,workspace)['version']
        value=self.read(db,workspace,ref);entry=next((e for e in value['entries'] if e['event_id']==identifier),None)
        if not entry:raise Failure(404,'此日历中没有该事件。','not_found')
        fixed,occurrences=self.event_occurrences(db,workspace,identifier,entry['event'])
        return dict(calendar_version=ref,event_version=entry['event']['version'],event_id=identifier,
                    occurrence_set_version=fixed['version'] if fixed else None,recurrence=entry['event'].get('recurrence'),
                    time_zone=entry['event']['time_zone'],known_at=entry['known_at'],enabled=entry['enabled'],source=entry['source'],
                    summary=fixed['summary'] if fixed else dict(stored=1),occurrences=occurrences)

    def model_calendar(self,db,workspace,ref):
        value = self.read(db,workspace,ref)
        if value.get('permission',{}).get('scope')!='local_test_only' or 'model_training' not in value.get('permission',{}).get('purposes',[]):
            raise Failure(403,'此固定日历未获得本地模型训练用途许可。','forbidden')
        return value

    def publish(self,db,workspace,previous,entries,at):
        if previous and instant(at) < instant(previous['created_at']):
            raise Failure(409,'服务端时间早于当前日历版本，保留原日历。','version_conflict')
        value = self.store.put(db,workspace,'event_calendar',dict(workspace_id=workspace,
            kind='local_test_event_calendar',created_at=at,parent_version=previous['version'] if previous else None,
            sequence=previous.get('sequence',1)+1 if previous else 1,
            entries=entries,input_versions=[ref for e in entries for ref in [e['event']['version']]+([e['event']['occurrence_set_version']] if 'recurrence' in e['event'] else [])],evaluation_only=True,gaps=GAPS,permission=dict(
                authorization='user-approved-public-or-fictional-local-application-20261030',
                purposes=['analytics','model_training'],scope='local_test_only')))
        db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',('calendar_head:'+workspace,encode(value['version'])))
        return value

    def save(self,db,workspace,identifier,payload,enabled=None,copied_from=None):
        try:
            if str(UUID(identifier)) != identifier:raise ValueError()
        except ValueError:
            raise Failure(422,'事件标识须为标准UUID。')
        current = self.current(db,workspace)
        old = next((e for e in current['entries'] if e['event_id']==identifier),None)
        expected = payload['expected_version']
        source=None
        if copied_from is not None:
            if expected is not None or old:
                raise Failure(409,'复制必须使用新的事件标识。','version_conflict')
            copied=self.store.object(db,workspace,copied_from['id'],'calendar_event',copied_from)[0]
            if self.store.origin(db,workspace,copied_from['id'])!='first_party':raise Failure(409,'复制来源已失效。','source_stale')
            if 'recurrence' in copied:
                fixed=self.store.object(db,workspace,copied['occurrence_set_version']['id'],'event_occurrences',copied['occurrence_set_version'])[0]
                self.event_occurrences(db,workspace,fixed['event_id'],copied)
            row=db.execute("SELECT json_extract(j.value,'$.source') AS source FROM objects o, json_each(o.body,'$.entries') j WHERE o.workspace=? AND o.kind='event_calendar' AND json_extract(j.value,'$.event.version.id')=? LIMIT 1",(workspace,copied_from['id'])).fetchone()
            source=dict(kind='local_test_copy',label='复制后人工维护的本地测试事项',parent_event_version=copied_from,
                        original_source=json.loads(row['source']) if row else None,url=None,note='原来源只证明复制依据，修改后的内容不是平台或官方承诺。')
        if (old is None and expected is not None) or old and expected != old['event']['version']:
            raise Failure(409,'事件已有新版本或标识不匹配；请读取当前日历后核对草稿。','version_conflict')
        if old and old['event']['origin']=='built_in' and enabled is None:
            raise Failure(403,'内置事件只可启停；修改内容请复制为自定义。','forbidden')
        if enabled is not None and not old:
            raise Failure(404,'事件不存在。','not_found')
        if not old and len(current['entries'])>=50:
            raise Failure(413,'本地日历当前最多50个事件；历史版本保留。')
        if enabled is not None and enabled == old['enabled']:
            return old['event'],current
        body = validate_event(payload) if enabled is None else {k:v for k,v in old['event'].items() if k not in ['version','origin']}
        if enabled is None:
            inherited=old['event'] if old else copied if copied_from is not None else {}
            rule=payload.get('recurrence',inherited.get('recurrence'))
            if rule is not None:
                self.contracts.definition('calendar-recurrence.schema.json','Rule',rule)
                body['recurrence']=rule
                fixed=self.store.put(db,workspace,'event_occurrences',materialize(identifier,body,timezone_database()))
                body['occurrence_set_version']=fixed['version']
        event = self.store.put(db,workspace,'calendar_event',dict(body,origin=old['event']['origin'] if old else 'custom'))
        self.contracts.definition('common.schema.json','Event',event)
        at = self.time()
        entry = dict(event_id=identifier,event=event,enabled=enabled if enabled is not None else old['enabled'] if old else True,
                     known_at=at,created_at=old['created_at'] if old else at,
                     timezone_database=old.get('timezone_database') if enabled is not None else timezone_database(),
                     source=old['source'] if old else source or dict(kind='local_test_entry',label='人工录入的本地测试事项',url=None,note='不代表渠道事实或已发生营销活动。'))
        entries = [entry if e['event_id']==identifier else e for e in current['entries']] if old else [*current['entries'],entry]
        return event,self.publish(db,workspace,current,entries,at)

    def model_input(self,db,workspace,ref,training_dates,future_dates,known_by,market,*,grain='day',time_zone='UTC'):
        value = self.model_calendar(db,workspace,ref)
        all_dates = sorted(set(training_dates+future_dates));cutoff=instant(known_by);eligible=[];audit=[]
        bounds=[]
        for day in all_dates:
            if grain=='day' and time_zone=='UTC':
                a=datetime.combine(date.fromisoformat(day),datetime.min.time(),timezone.utc);b=a+timedelta(days=1)
            else:
                from .sales_forecast import following,timestamp
                a=instant(timestamp(day,time_zone));b=instant(timestamp(following(date.fromisoformat(day),grain),time_zone))
            bounds.append((day,a,b))
        for entry in value['entries']:
            event=entry['event']
            fixed,occurrences=self.event_occurrences(db,workspace,entry['event_id'],event)
            reason = 'disabled' if not entry['enabled'] else 'market_mismatch' if event['market']!=market else 'known_after_cutoff' if instant(entry['known_at'])>cutoff else None
            days=[]
            if reason is None:
                from bisect import bisect_left
                merged=[]
                for a,b in sorted((instant(o['start']),instant(o['end'])) for o in occurrences):
                    if merged and a<=merged[-1][1]:merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
                    else:merged.append((a,b))
                starts=[p[0] for p in merged];ends=[p[1] for p in merged]
                for day,a,b in bounds:
                    index=bisect_left(starts,b)-1
                    if index>=0 and ends[index]>a:days.append(day)
                if not days:reason='outside_model_window'
                else:eligible.append(dict(event_id=entry['event_id'],event_version=event['version'],days=days))
            audit.append(dict(event_id=entry['event_id'],event_version=event['version'],name=event['name'],known_at=entry['known_at'],disposition=reason or 'eligible',active_days=len(days)))
            if fixed:audit[-1].update(occurrence_set_version=fixed['version'],occurrence_count=len(occurrences),engine_sha256=fixed['engine_sha256'],timezone_database=fixed['timezone_database'])
        active=sorted(set(day for entry in eligible for day in entry['days']))
        train_active=sum(day in active for day in training_dates)
        enabled=0<train_active<len(training_dates)
        result=dict(calendar_version=ref,known_by=known_by,market=market,entries=audit,
            feature=dict(name='known_event_active',enabled=enabled,active_dates=active if enabled else [],
                         training_active_days=train_active,training_days=len(training_dates),
                         reason=None if enabled else 'insufficient_historical_variation',
                         definition='1 when any eligible event overlaps this UTC date-index day; no causal interpretation'))
        if grain!='day' or time_zone!='UTC':
            result.update(grain=grain,time_zone=time_zone)
            result['feature'].update(training_active_periods=train_active,training_periods=len(training_dates),definition='1 when any eligible event overlaps this complete business-time-zone period; no causal interpretation')
        return result
