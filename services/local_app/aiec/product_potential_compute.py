"""Exact four-dimension research score from declared, immutable observations."""
from fractions import Fraction
import re
from .conditions import instant
from .store import Failure
from .supply_demand_compute import readable, count

METHOD = 'observed-four-dimension-potential-v1'
COLUMNS = ('record_id','segment','label','category','market','time_zone','window_start',
           'window_end','observed_at','coverage','unit','value','previous_value',
           'previous_start','previous_end')
DIMENSIONS = ('trend','competition','supply','cost')
WARNING = '按固定观测和已声明权重计算的新品研究分，不是爆款概率或收益保证；来源覆盖、产品归类与业务效果仍待核实。'

def decimal(value, label, positive=False):
    if not isinstance(value,str) or not re.fullmatch(r'(?:0|[1-9][0-9]{0,29})(?:\.[0-9]{1,6})?',value,re.ASCII):
        raise Failure(422,label+'需为明确非负十进制字符串，最多30位整数及6位小数。')
    n=Fraction(value)
    if positive and n<=0:raise Failure(422,label+'须大于0。')
    return n

def policy_definition(p):
    keys={'name','weights','listing_cap','lead_days_cap','margin_target_percent','maximum_age_seconds','active','expected_version','confirmed_assumptions'}
    if not isinstance(p,dict) or set(p)!=keys or p['confirmed_assumptions'] is not True or type(p['active']) is not bool:
        raise Failure(422,'请明确评分名称、四维权重、上界、有效期和本机假设。')
    readable(p['name'],200,'评分名称')
    weights=p['weights']
    if not isinstance(weights,dict) or set(weights)!=set(DIMENSIONS) or any(type(v) is not int or not 1<=v<=100 for v in weights.values()) or sum(weights.values())!=100:
        raise Failure(422,'四维权重须为正整数且合计100，缺失时不重分权重。')
    if count(p['listing_cap'],'商品数上界')<=0:raise Failure(422,'商品数上界须大于0。')
    if decimal(p['lead_days_cap'],'交期上界',True)>730 or decimal(p['margin_target_percent'],'目标利润率百分数',True)>100:
        raise Failure(422,'交期上界至多730天，目标利润率至多100%。')
    if type(p['maximum_age_seconds']) is not int or not 1<=p['maximum_age_seconds']<=2592000:
        raise Failure(422,'观测有效期需为1秒至30天。')

def clamp(n):return max(Fraction(0),min(Fraction(100),n))
def exact(n):return None if n is None else dict(numerator=str(n.numerator),denominator=str(n.denominator))

def extract(dataset, product, role, asof, age, check):
    """Select one whole-window observation for the declared niche; never sum counts."""
    target=product['definition'];window=target['window'];a,z=instant(window['start']),instant(window['end'])
    if len(dataset['records'])>500:raise Failure(413,'单个评分来源最多500条，未截断。')
    selected=[];excluded=[]
    for i,row in enumerate(dataset['records']):
        if i%25==0:check()
        cells={v['field_id']:v['cell'] for v in row['cells']}
        data={k:cells.get(k,{}).get('value') if cells.get(k,{}).get('state')=='known' else None for k in COLUMNS}
        if any(data[k]!=v for k,v in [('segment',target['segment']),('category',target['category']),('market',window['market']),('time_zone',window['time_zone'])]):
            excluded.append(dict(record_id=row['record_id'],reason='outside_product_scope'));continue
        reasons=[]
        try:
            if instant(data['window_start'])!=a or instant(data['window_end'])!=z:
                excluded.append(dict(record_id=row['record_id'],reason='different_window'));continue
        except ValueError:reasons.append('invalid_window')
        if data['coverage']!='complete':reasons.append('coverage_not_complete')
        if data['unit']!={'trend':'searches','competition':'listings','supply':'days'}[role]:reasons.append('incompatible_unit')
        try:
            observed=instant(data['observed_at'])
            if observed<z or observed>asof or observed<(asof[0]-age,asof[1]):reasons.append('stale_future_or_early_observation')
        except ValueError:reasons.append('invalid_observation_time')
        raw=None;score=None;formula=None
        try:
            raw=Fraction(count(data['value'],'搜索量/商品数')) if role!='supply' else decimal(data['value'],'供应链交期')
            if role=='trend':
                previous=Fraction(count(data['previous_value'],'前期搜索量'))
                pa,pz=instant(data['previous_start']),instant(data['previous_end'])
                # Tuples retain nanoseconds; compare exact absolute durations.
                seconds=lambda t:Fraction(t[0])+Fraction(t[1])
                if pz!=a or pa>=pz or seconds(pz)-seconds(pa)!=seconds(z)-seconds(a):reasons.append('noncomparable_previous_window')
                if previous==0:reasons.append('zero_previous_baseline')
                if not reasons:score=clamp(50+(raw-previous)/previous*100)
                formula='clamp(50 + 100*(current-previous)/previous,0,100)'
            elif not reasons:score=raw
        except (Failure,ValueError):reasons.append('missing_or_invalid_values')
        selected.append(dict(record_id=row['record_id'],values=data,reasons=reasons,raw=raw,score=score,formula=formula))
    if len(selected)!=1:
        return dict(state='unknown',score=None,raw=None,reasons=['missing_product_observation' if not selected else 'duplicate_whole_window_observations'],records=[dict(record_id=v['record_id'],values=v['values'],reasons=v['reasons']) for v in selected],excluded=excluded)
    v=selected[0]
    return dict(state='known' if not v['reasons'] else 'unknown',score=v['score'],raw=v['raw'],reasons=v['reasons'],records=[dict(record_id=v['record_id'],values=v['values'],reasons=v['reasons'])],excluded=excluded)

def calculate(ctx,check):
    rule=ctx['policy']['definition'];p=ctx['product'];dimensions=[];gaps=[]
    for role in DIMENSIONS:
        weight=rule['weights'][role]
        if role=='cost':
            scenario=ctx['cost']['scenarios'][p['definition']['cost_scenario_index']]
            price=Fraction(scenario['input']['price']['amount']);profit=Fraction(scenario['result']['data']['profit']['amount'])
            score=clamp(100*(profit/price*100)/decimal(rule['margin_target_percent'],'目标利润率')) if price else None
            observation=dict(price=scenario['input']['price'],profit=scenario['result']['data']['profit'],scenario_name=scenario['name'])
            reasons=[] if price else ['zero_price_margin_undefined'];formula='clamp(100*(100*profit/price)/target_margin_percent,0,100)'
            raw=dict(price=str(price),profit=str(profit));exclusions=[]
        else:
            v=extract(ctx[role],p,role,ctx['as_of_instant'],rule['maximum_age_seconds'],check);score=v['score'];reasons=v['reasons'];observation=v['records'];exclusions=v['excluded'];raw=str(v['raw']) if v['raw'] is not None else None
            if role=='competition' and score is not None:score=clamp(100*(1-score/count(rule['listing_cap'],'商品数上界')))
            if role=='supply' and score is not None:score=clamp(100*(1-score/decimal(rule['lead_days_cap'],'交期上界')))
            formula={'trend':'clamp(50+100*(current-previous)/previous,0,100)','competition':'clamp(100*(1-listings/listing_cap),0,100)','supply':'clamp(100*(1-lead_days/lead_days_cap),0,100)'}[role]
        contribution=score*weight/100 if score is not None else None
        dimensions.append(dict(dimension=role,weight=weight,score=None if score is None else float(score),score_exact=exact(score),contribution=None if contribution is None else float(contribution),contribution_exact=exact(contribution),raw=raw,formula=formula,observations=observation,excluded=exclusions,reasons=reasons))
        gaps.extend(role+':'+reason for reason in reasons)
    complete=all(d['score_exact'] is not None for d in dimensions)
    total=sum((Fraction(int(d['contribution_exact']['numerator']),int(d['contribution_exact']['denominator'])) for d in dimensions),Fraction(0)) if complete else None
    return dict(method=METHOD,as_of=ctx['as_of'],product=p['definition'],dimensions=dimensions,score=None if total is None else float(total),score_exact=exact(total),gaps=gaps,missing_weights_redistributed=False,business_effect_verified=False)
