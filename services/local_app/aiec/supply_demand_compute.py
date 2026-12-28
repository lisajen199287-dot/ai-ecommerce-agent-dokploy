"""Observed-count demand/competition model; no inferred search or listing counts."""
from fractions import Fraction
import re
import uuid
from .conditions import instant
from .store import Failure

METHOD='observed-search-listing-threshold-model-v1'
FIELDS=('segment','label','category','market','time_zone','window_start','window_end','observed_at','count','unit','coverage')
MAX_RECORDS=500
MAX_SEGMENTS=250

def readable(v,limit,label):
    if not isinstance(v,str) or not v.strip() or len(v)>limit or any(ord(c)<32 for c in v):raise Failure(422,label+'需要有界非空文字。')
    try:v.encode('utf-8')
    except UnicodeError:raise Failure(422,label+'包含无效Unicode。') from None
    return v

def count(v,label):
    if not isinstance(v,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,29})',v,re.ASCII):raise Failure(422,label+'需要0至30位的非负整数字符串。')
    return int(v)

def validate_definition(p):
    keys={'name','category','demand_fields','supply_fields','minimum_searches','maximum_listings','maximum_age_seconds','active','confirmed_assumptions','expected_version'}
    if not isinstance(p,dict) or set(p)!=keys or p['confirmed_assumptions'] is not True or type(p['active']) is not bool:raise Failure(422,'供需算法需明确字段、阈值、有效期、启停及试算假设确认。')
    readable(p['name'],200,'算法名称');readable(p['category'],200,'品类范围')
    if count(p['minimum_searches'],'高需求阈值')<=0 or count(p['maximum_listings'],'低竞争阈值')<=0:raise Failure(422,'需求与供给阈值均须大于0；供给实际观测可为0。')
    if type(p['maximum_age_seconds']) is not int or not 1<=p['maximum_age_seconds']<=2592000:raise Failure(422,'来源观测有效期需为1秒至30天。')
    for kind in ['demand_fields','supply_fields']:
        fields=p[kind]
        if not isinstance(fields,dict) or set(fields)!=set(FIELDS) or any(not isinstance(v,str) for v in fields.values()) or len(set(fields.values()))!=len(FIELDS):raise Failure(422,'需求与供给各需明确且不重复的11个语义字段。')
        for v in fields.values():readable(v,100,'字段标识')

def resolve(source,mapping,payload,category,unit,asof,max_age,check):
    """Each segment is one provider-declared whole-window count, never a row sum."""
    fields={f['id']:f for f in source['snapshot']['fields']}
    if not set(mapping.values())<=set(fields):raise Failure(422,'供需字段不在所选固定快照中。')
    if fields[mapping['count']]['type']!='integer':raise Failure(422,'搜索量/商品数需先明确标准化为整数，不隐式解析文本、十进制或布尔。')
    for name in ['window_start','window_end','observed_at']:
        if fields[mapping[name]]['type']!='timestamp':raise Failure(422,'窗口与观测时间需先明确标准化为带偏移时刻。')
    if len(source['records'])>MAX_RECORDS:raise Failure(413,'每个供需快照最多500条记录，未截断。')
    window=payload['window'];start,end=instant(window['start']),instant(window['end']);grouped={};excluded=[]
    for index,r in enumerate(source['records']):
        if index%25==0:check()
        cells={c['field_id']:c['cell'] for c in r['cells']}
        values={k:cells.get(f,{}).get('value') if cells.get(f,{}).get('state')=='known' else None for k,f in mapping.items()}
        segment=values['segment'];reason=None
        if any(cells.get(mapping[k],{}).get('type')!=fields[mapping[k]]['type'] for k in ['count','window_start','window_end','observed_at']):reason='cell_type_mismatch'
        if not isinstance(segment,str) or not segment.strip() or len(segment)>200:
            excluded.append(dict(record_id=r['record_id'],segment=segment,reason='unknown_or_invalid_segment'));continue
        if any(values[k]!=v for k,v in [('category',category),('market',window['market']),('time_zone',window['time_zone'])]):
            excluded.append(dict(record_id=r['record_id'],segment=segment,reason='outside_declared_category_market_or_timezone'));continue
        try:a,z=instant(values['window_start']),instant(values['window_end'])
        except ValueError:
            reason='unknown_or_invalid_statistical_window';a=z=None
        if reason is None and (a!=start or z!=end):
            excluded.append(dict(record_id=r['record_id'],segment=segment,reason='different_statistical_window_not_summed'));continue
        if values['unit']!=unit:reason='unknown_or_incompatible_unit'
        if values['coverage']!='complete':reason='coverage_not_declared_complete'
        if not isinstance(values['label'],str) or not values['label'].strip() or len(values['label'])>500:reason='unknown_or_invalid_segment_label'
        try:
            observed=instant(values['observed_at'])
            if observed<end or observed>asof or observed<(asof[0]-max_age,asof[1]):reason='observation_before_window_end_future_or_expired'
        except ValueError:reason='unknown_or_invalid_observation_time'
        try:n=count(values['count'],'来源观测计数')
        except Failure:n=None;reason='unknown_or_invalid_count'
        grouped.setdefault(segment,[]).append(dict(segment=segment,label=values['label'],count=values['count'],number=n,record_id=r['record_id'],reason=reason,observed_at=values['observed_at'],coverage=values['coverage'],unit=values['unit']))
    result={}
    for segment,rows in grouped.items():
        if len(rows)>1:
            result[segment]=dict(segment=segment,label=rows[0]['label'],number=None,count=None,reason='duplicate_whole_window_segment_records',record_ids=[r['record_id'] for r in rows],candidates=rows)
        else:result[segment]=dict(rows[0],record_ids=[rows[0]['record_id']])
    return result,excluded

def calculate(context,check):
    p=context['payload'];rule=context['algorithm']['definition'];asof=context['as_of_instant'];demand,de=resolve(context['demand'],rule['demand_fields'],p,rule['category'],'searches',asof,rule['maximum_age_seconds'],check);supply,se=resolve(context['supply'],rule['supply_fields'],p,rule['category'],'listings',asof,rule['maximum_age_seconds'],check)
    segments=sorted(set(demand)|set(supply))
    if len(segments)>MAX_SEGMENTS:raise Failure(413,'同一分析最多250个细分市场，未截断。')
    minimum=count(rule['minimum_searches'],'需求阈值');maximum=count(rule['maximum_listings'],'供给阈值');rows=[]
    for index,key in enumerate(segments):
        if index%25==0:check()
        d,s=demand.get(key),supply.get(key);reasons=[]
        if d is None:reasons.append('missing_demand_segment')
        elif d['reason']:reasons.append('demand:'+d['reason'])
        if s is None:reasons.append('missing_supply_segment')
        elif s['reason']:reasons.append('supply:'+s['reason'])
        if d and s and d['label']!=s['label']:reasons.append('segment_label_conflict')
        score=None;exact=None;qualifies=False
        if not reasons:
            score_fraction=100*min(Fraction(d['number'],minimum),1)*Fraction(maximum,maximum+s['number'])
            exact=dict(numerator=str(score_fraction.numerator),denominator=str(score_fraction.denominator))
            score=float(score_fraction);qualifies=d['number']>=minimum and s['number']<=maximum
            if d['number']<minimum:reasons.append('below_minimum_searches')
            if s['number']>maximum:reasons.append('above_maximum_listings')
        rows.append(dict(subject_id=str(uuid.uuid5(uuid.NAMESPACE_URL,'aiec:supply-demand:'+context['workspace']+':'+p['window']['market']+':'+rule['category']+':'+key)),segment=key,label=(d or s)['label'],demand=d,supply=s,score=score,score_exact=exact,qualifies=qualifies,state='unscorable' if score is None else 'recommended' if qualifies else 'not_recommended',reasons=reasons))
    # Ranking compares exact rational scores; floats are only bounded display values.
    rows.sort(key=lambda r:(r['score_exact'] is None,-Fraction(int(r['score_exact']['numerator']),int(r['score_exact']['denominator'])) if r['score_exact'] else Fraction(0),r['segment']))
    return dict(method=METHOD,rows=rows,excluded=dict(demand=de,supply=se),as_of=context['as_of'],formula='100 * min(searches/minimum_searches,1) * maximum_listings/(maximum_listings+listings)',recommendation='searches>=minimum_searches AND listings<=maximum_listings AND both same window/unit/scope and declared complete',forecast_use='traceable_context_only; sales forecasts never converted to searches or product counts',observed_search_unit='searches',observed_supply_unit='listings',business_effect_verified=False)
