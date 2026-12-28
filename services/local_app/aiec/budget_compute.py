"""Exact bounded historical-efficiency allocation; no prediction or channel mutation."""
from datetime import date,timedelta
from decimal import Decimal,localcontext
from fractions import Fraction
from itertools import groupby
import re
from zoneinfo import ZoneInfo,ZoneInfoNotFoundError

from .profit import CURRENCIES
from .store import Failure,encode

GOALS={'conversion_value':'conversion_value_amount','conversions':'conversions','clicks':'clicks'}
FIELDS=['platform','account_id','ad_group_id','date','currency','cost_amount','cost_micros','clicks','conversions','conversion_value_amount','report_timezone','report_date_basis','attribution_model','conversion_action']
METRICS=['cost_amount','clicks','conversions','conversion_value_amount']
ALGORITHM='exact-historical-efficiency-capped-equal-ties-v1'


def invalid(message):raise Failure(422,message)


def window(value):
    try:
        start,end=date.fromisoformat(value['start']),date.fromisoformat(value['end']);ZoneInfo(value['time_zone'])
        if start.isoformat()!=value['start'] or end.isoformat()!=value['end'] or not 0<=(end-start).days<366:raise ValueError()
    except (ValueError,KeyError,TypeError,ZoneInfoNotFoundError):invalid('预算期间或统计窗须为完整ISO日期、有效时区，起止有序且最多366天。')
    return start,end


def number(value,field,nonnegative=True,integer=False):
    if type(value) is int:value=str(value)
    if not isinstance(value,str) or len(value)>40 or not re.fullmatch(r'-?[0-9]+(?:\.[0-9]+)?',value):invalid('表现字段'+field+'不是有界十进制原值，请先修正或明确标准化。')
    n=Decimal(value)
    if nonnegative and n<0 or integer and n!=n.to_integral_value():invalid('表现字段'+field+'含负数或非整数计数。')
    return n


def units(amount_value,currency):
    if amount_value['currency']!=currency:invalid('预算总额、上下限和表现资料须同币种；没有自动换汇。')
    value=number(amount_value['amount'],'预算金额');scale=CURRENCIES[currency]
    with localcontext() as c:
        c.prec=100;scaled=value*10**scale
        if scaled!=scaled.to_integral_value():invalid('预算金额超出该币种分位；请明确修正，没有舍入输入。')
        if len(money(int(scaled),currency)['amount'])>40:invalid('预算金额按币种分位展开后超过40字符范围，请缩小本次金额。')
    return int(scaled)


def money(value,currency):
    scale=CURRENCIES[currency];whole,part=divmod(value,10**scale)
    return dict(amount=str(whole)+(('.'+str(part).zfill(scale)) if scale else ''),currency=currency)


def key(ref):return ref['platform'],ref['account_id'],ref['external_id']


def validate_constraints(value):
    if value['currency'] not in CURRENCIES:invalid('当前没有此币种的固定分位口径。')
    window(value['window']);seen=set()
    if not 1<=len(value['groups'])<=500:invalid('一次预算建议需要1至500个明确广告组。')
    for group in value['groups']:
        ref=group['ad_group']
        if ref['resource_type']!='ad_group' or any(not ref[k].strip() or '\0' in ref[k] for k in ['platform','account_id','external_id']):invalid('预算对象需要完整广告组身份，不能把campaign当作ad_group。')
        identity=key(ref)
        if identity in seen:invalid('约束中存在重复广告组身份。')
        seen.add(identity)
        minimum,maximum=[units(group[k],value['currency']) for k in ['minimum','maximum']]
        if minimum>maximum:invalid('广告组预算下限不能高于上限。')


def validate_policy(value):
    if value['objective'] not in GOALS:invalid('请选择已定义的转化价值、转化次数或点击量目标，未猜测自由文字目标。')
    window(value['reporting_window']);fields=value['fields']
    if set(fields)!=set(FIELDS) or any(not isinstance(v,str) or not v.strip() for k,v in fields.items() if k!='cost_micros' or v is not None):invalid('表现字段绑定不完整或含空字段。')
    bound=[v for v in fields.values() if v is not None]
    if len(set(bound))!=len(bound):invalid('不同表现含义不能绑定同一来源字段。')
    if value['report_date_basis'] not in ['interaction_date','conversion_date'] or any(not value[k].strip() for k in ['attribution_model','conversion_action']):invalid('请明确报告日期、归因和转化事件口径。')
    if value['unknown_behavior'] not in ['reserve_minimum','withhold_plan'] or value['assumption']!='constant_historical_efficiency' or value['tie_break']!='capped_equal_share_stable_ref' or value['zero_efficiency']!='reserve_unallocated':invalid('预算假设、未知处理或同效率分配口径尚未支持。')


def _text(cells,field):
    cell=cells.get(field)
    if not cell or cell['state']!='known' or cell.get('derivation')=='imputed' or cell.get('model_version') is not None or not isinstance(cell['value'],str) or not cell['value'].strip():invalid('广告组身份或统计口径字段未知：'+field+'，不能定位或混合比较。')
    return cell['value']


def _capped_equal(groups,available,check):
    capacities={key(g['ad_group']):g['capacity'] for g in groups};granted={k:0 for k in capacities}
    while available:
        check();active=sorted(k for k in capacities if capacities[k]>granted[k])
        if not active:break
        share=available//len(active)
        if not share:
            for k in active[:available]:granted[k]+=1
            available=0;break
        for k in active:
            amount=min(share,capacities[k]-granted[k]);granted[k]+=amount;available-=amount
    return granted


def calculate(source,constraints,policy,total_budget,check=lambda:None):
    check();validate_constraints(constraints);validate_policy(policy);currency=constraints['currency'];total=units(total_budget,currency)
    start,end=window(policy['reporting_window']);allocation_start,_=window(constraints['window'])
    if end>=allocation_start:invalid('统计窗须在建议预算期间开始之前，不能把后续表现带入先前决策。')
    if policy['reporting_window']['time_zone']!=constraints['window']['time_zone']:invalid('统计窗和预算期间的时区须明确一致。')
    if source['snapshot']['base_kind']!='ad_performance' or source['snapshot']['state']!='ready':invalid('请使用可用且无上游隔离/拒绝记录的固定广告表现快照。')
    if len(source['records'])>500 or len(encode(source).encode())>8*1024*1024:invalid('本机预算输入最多500条、8MiB，未截断记录。')
    fields=policy['fields'];available={f['id'] for f in source['snapshot']['fields']}
    if not {f for f in fields.values() if f is not None}<=available:invalid('预算口径引用了快照中不存在的字段。')
    dates=[(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)];groups={};ignored=[]
    for index,group in enumerate(constraints['groups']):
        floor,ceiling=[units(group[k],currency) for k in ['minimum','maximum']]
        groups[key(group['ad_group'])]=dict(ad_group=group['ad_group'],minimum=floor,maximum=ceiling,capacity=ceiling-floor,rows=[],dates=set(),known={k:Decimal(0) for k in METRICS},unknown={k:[] for k in METRICS})
    floors=sum(g['minimum'] for g in groups.values())
    if floors>total:invalid('各广告组下限合计超过总预算，请修改约束；未偷偷降低下限。')
    with localcontext() as context:
        context.prec=100
        for index,row in enumerate(source['records']):
            if index%32==0:check()
            cells={x['field_id']:x['cell'] for x in row['cells']};identity=tuple(_text(cells,fields[k]) for k in ['platform','account_id','ad_group_id'])
            if identity not in groups:ignored.append(dict(record_id=row['record_id'],reason='not_selected_ad_group'));continue
            raw_date=_text(cells,fields['date'])
            try:day=date.fromisoformat(raw_date)
            except ValueError:invalid('表现日期不是完整ISO日历日期。')
            if day.isoformat()!=raw_date:invalid('表现日期需使用YYYY-MM-DD，不推断时区或截断时间戳。')
            if not start<=day<=end:ignored.append(dict(record_id=row['record_id'],reason='outside_statistics_window'));continue
            g=groups[identity]
            if raw_date in g['dates']:invalid('同一广告组同一天出现重复或额外分段，请先核对粒度，不能重复累计表现。')
            g['dates'].add(raw_date);g['rows'].append(dict(record_id=row['record_id'],source_position=row['source_position'],date=raw_date))
            expected=dict(currency=currency,report_timezone=policy['reporting_window']['time_zone'],report_date_basis=policy['report_date_basis'],attribution_model=policy['attribution_model'],conversion_action=policy['conversion_action'])
            for field,value in expected.items():
                if _text(cells,fields[field])!=value:invalid('同一建议的币种、报告时区/日期、归因和转化事件须一致：'+field+'。')
            observed={}
            for field in METRICS:
                cell=cells.get(fields[field])
                if not cell or cell['state']!='known' or cell.get('derivation')=='imputed' or cell.get('model_version') is not None:g['unknown'][field].append(row['record_id']);continue
                n=number(cell['value'],field,nonnegative=field!='conversion_value_amount',integer=field=='clicks');g['known'][field]+=n;observed[field]=n
            if fields['cost_micros'] is not None:
                cell=cells.get(fields['cost_micros'])
                if not cell or cell['state']!='known' or cell.get('derivation')=='imputed' or cell.get('model_version') is not None:g['unknown']['cost_amount'].append(row['record_id'])
                else:
                    micro=number(cell['value'],'cost_micros',integer=True)
                    if 'cost_amount' in observed and micro!=observed['cost_amount']*1000000:invalid('cost_micros与费用金额不一致，未自动选其中一个覆盖。')
        numerator=GOALS[policy['objective']];scored=[];evidence=[]
        for index,g in enumerate(groups.values()):
            if index%32==0:check()
            missing=[day for day in dates if day not in g['dates']];unknown=bool(missing or g['unknown']['cost_amount'] or g['unknown'][numerator] or g['known']['cost_amount']==0)
            score=None if unknown else Fraction(g['known'][numerator])/Fraction(g['known']['cost_amount']);g['score']=score;g['allocated']=g['minimum']
            if unknown and policy['unknown_behavior']=='withhold_plan':invalid('所选广告组缺少完整表现或单位费用产出无定义，当前口径要求保留输入并停止建议。')
            metrics={field:dict(state='unknown' if missing or g['unknown'][field] else 'known',value=None if missing or g['unknown'][field] else format(g['known'][field],'f'),known_sum=format(g['known'][field],'f'),unknown_records=list(dict.fromkeys(g['unknown'][field]))) for field in METRICS}
            efficiency=dict(state='unknown',value=None,reason='日覆盖/费用/目标指标未知，或费用为0；不能补0、无限放大或推断未来收益。') if unknown else dict(state='known',value=str(score),numerator=str(score.numerator),denominator=str(score.denominator))
            evidence.append(dict(ad_group=g['ad_group'],coverage=dict(state='incomplete' if missing else 'complete_rows',expected_days=len(dates),observed_days=len(g['dates']),missing_dates=missing),metrics=metrics,efficiency=efficiency,source_records=g['rows']))
            if score is not None and score>0 and g['capacity']:scored.append(g)
        remaining=total-floors
        # Under a constant historical marginal-rate assumption, exchange any unit
        # from a lower score to an available higher score to improve the objective.
        # Thus descending rate levels are optimal for the box/sum constraints.
        # Equal-rate allocations share available units with caps and stable ref ties.
        scored.sort(key=lambda g:(-g['score'],key(g['ad_group'])))
        for index,(_,level) in enumerate(groupby(scored,key=lambda g:g['score'])):
            if not remaining:break
            if index%16==0:check()
            level=list(level);amount=min(remaining,sum(g['capacity'] for g in level));grants=_capped_equal(level,amount,check)
            for g in level:g['allocated']+=grants[key(g['ad_group'])]
            remaining-=amount
    allocations=[]
    for group in constraints['groups']:
        g=groups[key(group['ad_group'])];rationale=('完整统计窗下的历史单位费用产出 '+str(g['score'])+'，按固定目标与上下限分配。' if g['score'] is not None else '表现不完整或单位费用产出无定义，仅保留明确下限，没有将未知当0。')+' 同效率按上限内均分，最小分位余数按完整广告组引用排序。历史效率不预测新增预算收益，仍需复核。'
        allocations.append(dict(ad_group=g['ad_group'],minimum=money(g['minimum'],currency),maximum=money(g['maximum'],currency),proposed=money(g['allocated'],currency),rationale=rationale))
    result=dict(allocations=allocations,unallocated=money(remaining,currency),evidence=dict(objective=policy['objective'],reporting_window=policy['reporting_window'],allocation_window=constraints['window'],groups=evidence,ignored_records=ignored,algorithm=ALGORITHM,assumption=policy['assumption'],review_required=True,quality_state='unknown',future_performance_verified=False))
    if len(encode(result).encode())>8*1024*1024:invalid('预算依据超过本机8MiB上限，未保存截断建议。')
    check();return result
