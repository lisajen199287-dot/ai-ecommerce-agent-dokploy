"""Dated sales to complete periods, isolated evaluation and separately fitted futures."""
import copy
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .event_calendar import Calendar, timezone_database
from .pipeline import parse_csv
from .service import Service
from .store import Failure, digest, encode, now

PROFILE = 'sales-period-future-v1'
ENGINES = ['arima', 'prophet', 'lstm']
GRAINS = dict(day=dict(freq='D', holdout=28, season=7, maximum=365),
              week=dict(freq='W-MON', holdout=8, season=52, maximum=365),
              month=dict(freq='MS', holdout=6, season=12, maximum=365))
GAPS = ['文件来源未核验；仅按本次明确许可用于本地测试分析和模型训练，不证明真实成交。',
        '历史销售按时间切分进行离线评估，不证明该文件在历史截点已经存在。',
        '误差对应独立回测模型；未来模型另用全部完整历史重训，未来实测与校准区间未知。',
        '模型配置及业务误差阈值未确认，不自动推荐模型或承诺经营效果。']


def period(day, grain):
    return day if grain == 'day' else day-timedelta(days=day.weekday()) if grain == 'week' else day.replace(day=1)


def following(day, grain):
    if grain != 'month':
        return day+timedelta(days=1 if grain == 'day' else 7)
    return date(day.year+day.month//12,day.month%12+1,1)


def timestamp(day, zone):
    return datetime.combine(date.fromisoformat(day) if isinstance(day,str) else day,datetime.min.time(),ZoneInfo(zone)).isoformat()


def moment(value):
    try:
        result=datetime.fromisoformat(value.replace('Z','+00:00'))
        if result.tzinfo is None:raise ValueError()
        return result
    except (ValueError,TypeError,AttributeError):
        raise Failure(422,'预测可用截点必须是包含时区偏移的有效时间。') from None


class SalesForecast:
    def __init__(self, store, contracts):
        self.store,self.contracts=store,contracts
        self.service=Service(store,contracts)

    def inspect(self,db,workspace,payload):
        if not isinstance(payload,dict) or set(payload)-{'artifact_version','category_field'} or 'artifact_version' not in payload:
            raise Failure(422,'请选择固定的销量CSV文件版本。')
        self.contracts.definition('common.schema.json','VersionRef',payload['artifact_version'])
        _,content=self.store.object(db,workspace,payload['artifact_version']['id'],'artifact',payload['artifact_version'])
        headers,rows=parse_csv(content,5000,row_limit=5000)
        categories=[];field=payload.get('category_field')
        if field:
            if field not in headers:raise Failure(422,'品类字段不存在于文件中。')
            categories=sorted(set(row[headers.index(field)] for row in rows))
            if len(categories)>100 or any(len(v)>200 for v in categories):
                raise Failure(422,'品类最多100项，每项最多200字符；请先按业务范围整理文件。')
        return dict(headers=headers,row_count=len(rows),categories=categories)

    def create(self,db,workspace,payload):
        fields={'artifact_version','name','date_field','units_field','category_field','category','time_zone','market','confirmed_local_test'}
        if not isinstance(payload,dict) or set(payload)!=fields or payload['confirmed_local_test'] is not True:
            raise Failure(422,'请确认公开或虚构测试资料及本地分析、模型训练用途。')
        for key in fields-{'artifact_version','confirmed_local_test'}:
            if not isinstance(payload[key],str) or len(payload[key])>200 or (key not in ['category_field','category'] and not payload[key].strip()):
                raise Failure(422,'销量名称、字段、时区及市场须为有效文本。')
        try:ZoneInfo(payload['time_zone'])
        except (ZoneInfoNotFoundError,ValueError):raise Failure(422,'请使用有效的IANA经营时区。') from None
        inspected=self.inspect(db,workspace,{k:payload[k] for k in ['artifact_version','category_field']})
        headers=inspected['headers']
        if payload['date_field']==payload['units_field'] or any(payload[k] not in headers for k in ['date_field','units_field']):
            raise Failure(422,'日期与销量必须选择两个不同的文件列。')
        if payload['category_field'] in [payload['date_field'],payload['units_field']]:
            raise Failure(422,'品类列必须与日期、销量列不同。')
        if payload['category_field'] and payload['category'] not in inspected['categories'] or not payload['category_field'] and payload['category']:
            raise Failure(422,'请选择文件中存在的精确品类，或明确按整个文件计算。')
        _,content=self.store.object(db,workspace,payload['artifact_version']['id'],'artifact',payload['artifact_version'])
        _,rows=parse_csv(content,5000,row_limit=5000)
        selected={};today=moment(now()).astimezone(ZoneInfo(payload['time_zone'])).date()
        for index,row in enumerate(rows,2):
            if payload['category_field'] and row[headers.index(payload['category_field'])]!=payload['category']:continue
            raw=row[headers.index(payload['date_field'])];units=row[headers.index(payload['units_field'])]
            try:
                if not re.fullmatch(r'\d{4}-\d{2}-\d{2}',raw):raise ValueError()
                day=date.fromisoformat(raw)
                if day>=today:raise ValueError()
                if not re.fullmatch(r'[0-9]{1,10}',units) or int(units)>1000000000:raise ValueError()
            except ValueError:raise Failure(422,f'CSV第{index}行需要已结束的经营日期及0至10亿的整数销量；空白不会填0。') from None
            if raw in selected:raise Failure(422,f'CSV第{index}行日期重复；请先明确同品类每日汇总口径，未自动相加。')
            selected[raw]=int(units)
        if len(selected)<84:raise Failure(422,'所选范围至少需要84个连续完整日；周、月还需更多历史。')
        days=sorted(selected)
        if (date.fromisoformat(days[-1])-date.fromisoformat(days[0])).days+1!=len(days):
            raise Failure(422,'销量日期存在缺日；未知记录不能作为零销量进入训练。')
        created=now()
        evaluation=self.store.put(db,workspace,'sales_evaluation',dict(profile=PROFILE,created_at=created,
            business_confirmed=False,permission=dict(purposes=['analytics','model_training'],basis='explicit_local_test_attestation'),
            configuration='fixed CPU technical-test models; no automatic tuning or business quality approval'))
        origin=self.store.origin(db,workspace,payload['artifact_version']['id'])
        return self.store.put(db,workspace,'business_sales',dict(profile=PROFILE,name=payload['name'],category=payload['category'],
            category_label=(payload['category'] or '（空品类值）') if payload['category_field'] else '整个文件',
            time_zone=payload['time_zone'],market=payload['market'],mapping={k:payload[k] for k in ['date_field','units_field','category_field']},
            rows=[dict(date=day,units=selected[day]) for day in days],first_day=days[0],last_day=days[-1],day_count=len(days),
            artifact_version=payload['artifact_version'],evaluation_policy_version=evaluation['version'],created_at=created,
            origin=origin,evaluation_only=True,permission=dict(purposes=['analytics','model_training'],confirmed_local_test=True)),origin=origin)

    def list(self,db,workspace):
        rows=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='business_sales' ORDER BY rowid DESC",(workspace,))
        return [self.summary(json.loads(r['body'])) for r in rows]

    @staticmethod
    def summary(source):
        return {k:v for k,v in source.items() if k not in ['rows']}

    def setup(self,db,workspace,identifier,grain,horizon,as_of=None):
        if grain not in GRAINS or type(horizon) is not int or not 1<=horizon<=GRAINS[grain]['maximum']:
            raise Failure(422,'请选择日、周或月粒度的1至365期。')
        source,_=self.store.object(db,workspace,identifier,'business_sales')
        observed=moment(as_of or now());current=moment(now());zone=source['time_zone'];today=observed.astimezone(ZoneInfo(zone)).date()
        if observed>current or today!=current.astimezone(ZoneInfo(zone)).date():
            raise Failure(409,'预测可用截点已跨经营日期或晚于当前时间，请刷新；历史任务保留。','source_stale')
        if date.fromisoformat(source['last_day'])!=today-timedelta(days=1):
            raise Failure(409,'销量尚未覆盖最近一个完整经营日；请补齐文件后保存新来源，不会把历史尾部冒充当前未来。','source_stale')
        buckets={}
        for row in source['rows']:
            start=period(date.fromisoformat(row['date']),grain)
            buckets.setdefault(start,[]).append(row)
        complete=[];excluded=[]
        for start,rows in sorted(buckets.items()):
            end=following(start,grain)
            if len(rows)==(end-start).days and end<=today:complete.append(dict(date=str(start),units=sum(r['units'] for r in rows)))
            else:excluded.append(dict(start=str(start),end=str(end),reason='incomplete_period',recorded_days=len(rows)))
        cfg=GRAINS[grain];minimum=max(56,2*cfg['season'])
        if len(complete)<minimum+cfg['holdout']:
            raise Failure(422,f'{grain}粒度需要至少{minimum+cfg["holdout"]}个完整期间，当前仅{len(complete)}个；不以短样本替代。')
        cutoff=complete[-cfg['holdout']-1]['date'];holdout=complete[-cfg['holdout']]['date'];last=complete[-1]['date']
        cursor=following(date.fromisoformat(last),grain);future=[];skipped=[]
        while len(future)<horizon:
            if cursor<=today:skipped.append(str(cursor))
            else:future.append(str(cursor))
            cursor=following(cursor,grain)
        calendar=Calendar(self.store,self.contracts).current(db,workspace)
        if observed<moment(source['created_at']) or observed<moment(calendar['created_at']):
            raise Failure(409,'可用截点早于当前销量或日历版本首次保存时间，请刷新；不事后回填依据。','source_stale')
        payload=dict(sales_snapshot=source['version'],event_calendar_version=calendar['version'],
            evaluation_policy_version=source['evaluation_policy_version'],target_metric='units',grain=grain,horizon_steps=horizon,
            engines=ENGINES,training_end=timestamp(cutoff,zone),holdout_start=timestamp(holdout,zone),as_of=observed.isoformat())
        return dict(profile=PROFILE,mode='future',source=self.summary(source),input=payload,rows=complete,
            future_dates=future,future_training_end=last,excluded_periods=excluded,skipped_started_periods=skipped,
            backtest_periods=cfg['holdout'],training_periods=len(complete)-cfg['holdout'],calendar_sequence=calendar.get('sequence',1),
            gaps=GAPS,evaluation_only=True)

    def prepare(self,db,workspace,payload,active=True):
        setup=self.setup(db,workspace,payload['sales_snapshot']['id'],payload['grain'],payload['horizon_steps'],payload.get('as_of'))
        if payload!=setup['input']:raise Failure(409,'销量、日历、截点或评价依据已变化，请刷新固定输入后重试。','source_stale')
        source=setup['source'];self.store.object(db,workspace,source['version']['id'],'business_sales',payload['sales_snapshot'])
        authority,_=self.store.object(db,workspace,payload['evaluation_policy_version']['id'],'sales_evaluation',payload['evaluation_policy_version'])
        if 'model_training' not in authority['permission']['purposes'] or 'model_training' not in source['permission']['purposes']:
            raise Failure(403,'销量来源的模型训练用途许可不可用。','forbidden')
        Calendar(self.store,self.contracts).model_calendar(db,workspace,payload['event_calendar_version'])
        if active and any(json.loads(r['body'])['state'] in ['queued','running'] for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='forecastTrends'",(workspace,))):
            raise Failure(409,'该经营空间已有模型任务，请先查看或停止它。','version_conflict')
        return [payload[k] for k in ['sales_snapshot','event_calendar_version','evaluation_policy_version']]+[source['artifact_version']]

    def execution(self,db,workspace,payload):
        self.prepare(db,workspace,payload,active=False)
        setup=self.setup(db,workspace,payload['sales_snapshot']['id'],payload['grain'],payload['horizon_steps'],payload['as_of'])
        grain=payload['grain'];cfg=GRAINS[grain];source=setup['source'];calendar=Calendar(self.store,self.contracts)
        train=[r['date'] for r in setup['rows'] if r['date']<=payload['training_end'][:10]]
        holdout=[r['date'] for r in setup['rows'] if r['date']>payload['training_end'][:10]]
        features=lambda a,b,known:calendar.model_input(db,workspace,payload['event_calendar_version'],a,b,known,source['market'],grain=grain,time_zone=source['time_zone'])
        protocol=dict(seed=20261030,cpu_threads=1,frequency=cfg['freq'],minimum_history=max(56,2*cfg['season']),allow_constant_history=True,timezone_database=timezone_database(),
            arima=dict(order=[1,1,1],seasonal_order=[1,0,0,7 if grain=='day' else 12] if grain!='week' else [0,0,0,0],trend='t',maxiter=100),
            prophet=dict(growth='linear',yearly_seasonality=False,weekly_seasonality=grain=='day',daily_seasonality=False,seasonality_mode='additive',uncertainty_samples=0),
            lstm=dict(lookback=28 if grain=='day' else 12,hidden_size=12,layers=1,learning_rate=.01,epochs=60))
        evaluation=copy.deepcopy(protocol);evaluation['event_calendar']=features(train,holdout,payload['holdout_start'])
        forecast=copy.deepcopy(protocol);forecast['event_calendar']=features([r['date'] for r in setup['rows']],setup['skipped_started_periods']+setup['future_dates'],payload['as_of'])
        return dict(profile=PROFILE,rows=setup['rows'],cutoff=payload['training_end'][:10],protocol=evaluation,future_protocol=forecast,
            future_dates=setup['future_dates'],future_steps=len(setup['future_dates'])+len(setup['skipped_started_periods']),
            seasonal_period=cfg['season'],horizon=cfg['holdout'],setup={k:v for k,v in setup.items() if k!='rows'})

    def publish(self,db,workspace,payload,prepared):
        value=self.execution(db,workspace,payload);setup=value['setup'];source=setup['source'];refs=self.prepare(db,workspace,payload,active=False)
        if len(prepared)!=3 or {r['engine'] for r in prepared}!=set(ENGINES):raise Failure(502,'三模型未来结果不完整，未保存任何部分报告。','internal_error')
        provenance=self.service.provenance(db,workspace,refs,payload['evaluation_policy_version']);provenance['gaps']=GAPS
        zone=source['time_zone'];window=dict(start=timestamp(setup['future_dates'][0],zone),end=timestamp(following(date.fromisoformat(setup['future_dates'][-1]),payload['grain']),zone),time_zone=zone,market=source['market'])
        evaluation_window=dict(start=payload['holdout_start'],end=timestamp(following(date.fromisoformat(setup['future_training_end']),payload['grain']),zone),time_zone=zone,market=source['market'])
        forecasts=[];audit=[]
        for engine in ENGINES:
            row=next(r for r in prepared if r['engine']==engine)
            for part,expected_dates,expected_training,protocol in [('backtest',[r['date'] for r in value['rows'] if r['date']>value['cutoff']],value['cutoff'],value['protocol']),('future',setup['future_dates'],setup['future_training_end'],value['future_protocol'])]:
                item=row[part]
                training=[r for r in value['rows'] if r['date']<=expected_training]
                if ([p['date'] for p in item['points']]!=expected_dates or item['metadata']['training_end']!=expected_training
                    or item['metadata']['training_rows']!=len(training) or item['metadata']['training_sha256']!=digest([[r['date'],float(r['units'])] for r in training])
                    or item['metadata']['state_sha256']!=digest(item['state']) or item['metadata'].get('protocol')!=protocol
                    or item['metadata'].get('event_calendar')!=protocol['event_calendar']):
                    raise Failure(502,'训练范围、日期、模型状态或事件版本不符，报告未保存。','internal_error')
                for point in item['points']:
                    numbers=['estimate','actual','baseline'] if part=='backtest' else ['estimate']
                    if set(point)!={'date',*numbers} or any(type(point[k]) not in [int,float] or not math.isfinite(point[k]) or point[k]<0 for k in numbers):raise Failure(502,'模型输出数值或未来实测状态无效。','internal_error')
                model=self.store.put(db,workspace,'forecast_model',dict(engine=engine,mode=part,metadata=item['metadata'],input_versions=refs,evaluation_only=True),encode(item['state']).encode())
                item['model_version']=model['version'];item.pop('state')
            metrics=[]
            for group in [row['metrics'],row['baseline_metrics']]:
                if set(group)!={'MAE','RMSE','WAPE','MASE'} or any(v is not None and (type(v) not in [int,float] or not math.isfinite(v) or v<0) for v in group.values()):raise Failure(502,'回测误差无效。','internal_error')
            training=[r['units'] for r in value['rows'] if r['date']<=value['cutoff']]
            targets=[r['units'] for r in value['rows'] if r['date']>value['cutoff']];season=value['seasonal_period']
            scale=sum(abs(training[n]-training[n-season]) for n in range(season,len(training)))/(len(training)-season)
            for n,point in enumerate(row['backtest']['points']):
                if point['actual']!=targets[n] or point['baseline']!=training[-season+n%season]:raise Failure(502,'留出实测或周期基准与固定销量不一致。','internal_error')
            for group,column in [('metrics','estimate'),('baseline_metrics','baseline')]:
                errors=[abs(p['actual']-p[column]) for p in row['backtest']['points']];mae=sum(errors)/len(errors)
                expected=dict(MAE=mae,RMSE=math.sqrt(sum(e*e for e in errors)/len(errors)),WAPE=sum(errors)/sum(targets) if sum(targets)>0 else None,MASE=mae/scale if scale>0 else None)
                if any(row[group][k] is not None if v is None else row[group][k] is None or not math.isclose(row[group][k],v,rel_tol=1e-10,abs_tol=1e-9) for k,v in expected.items()):
                    raise Failure(502,'误差复算不符，未把未经核对的结果写入报告。','internal_error')
            for key,n in row['metrics'].items():
                metrics.append(dict(key=key,definition_version=payload['evaluation_policy_version'],value=dict(state='known',value=n) if n is not None else dict(state='not_applicable',value=None,reason='zero_denominator'),unit='ratio' if key in ['WAPE','MASE'] else 'count',currency=None,numerator=None,denominator=None,window=evaluation_window,sources=provenance['inputs']))
            unknown=dict(state='unknown',value=None,reason='prediction_interval_not_calibrated')
            forecasts.append(dict(mode='future',engine=engine,model_version=row['future']['model_version'],backtest_model_version=row['backtest']['model_version'],backtest_training_end=payload['training_end'],training_end=timestamp(setup['future_training_end'],zone),holdout_start=payload['holdout_start'],backtest_metrics=metrics,points=[dict(time=timestamp(p['date'],zone),estimate=dict(state='known',value=p['estimate']),lower=unknown,upper=unknown) for p in row['future']['points']]))
            audit.append(row)
        ledger=self.service.artifact(db,workspace,encode(dict(profile=PROFILE,input=payload,setup=setup,engines=audit,event_calendar=value['future_protocol']['event_calendar'],backtest_event_calendar=value['protocol']['event_calendar'],gaps=GAPS)).encode(),'application/json',refs)
        report=self.store.put(db,workspace,'forecast_report',dict(window=window,sections=[dict(title='销量未来预测与独立历史回测',text='三模型各自保存独立回测和全完整历史重训版本。未来点估计、回测实测、周期基准、排除期间及事件可知时间见附件。',charts=[ledger],evidence=provenance['inputs'],gaps=GAPS)],source_versions=refs))
        result=dict(requirement_id='REQ-023',operation_id='forecastTrends',data=dict(forecasts=forecasts,report=report,provenance=provenance))
        self.contracts.definition('intelligence.schemas.json','forecastTrendsResult',result)
        return result,report['version']
