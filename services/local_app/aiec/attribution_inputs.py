"""Typed product boundary for the unchanged WorkBuddy click attribution kernel."""
import re
from datetime import datetime
from .store import Failure
from . import attribution_kernel as kernel

METHODS=('first','last','last_nondirect','linear','any_channel')
TOUCH=('id','instance','personId','at','channel','campaignId','analysisConsent')
PURCHASE=('id','instance','personId','at','orderId','amountMinor','currency','kind','confirmed','analysisConsent')
COLUMNS={k:dict(personId='person_id',campaignId='campaign_id',analysisConsent='analysis_consent',orderId='order_id',amountMinor='amount_minor').get(k,k) for k in set(TOUCH+PURCHASE)}
WARNING='仅按明确声明的虚构点击/购买核对规则分配；不是平台原生归因、真实广告效果或因果增量。每渠道全额不可跨渠道加总；未知路径保留未归因。'
SAFE=2**53-1

def identifier(v):
    if v is not None and (not isinstance(v,str) or len(v.encode('utf-16-le',errors='surrogatepass'))//2>100 or any(0xD800<=ord(c)<=0xDFFF for c in v)):raise Failure(422,'标识须为不超过100个UTF16码元的字符串或未知；未截断或重写。')

def stamp(v):
    if not isinstance(v,str) or not v.isascii() or kernel.timestamp(v) is None:raise Failure(422,'日期须为带时区的ASCII RFC3339时间，最多毫秒精度。')
    return kernel.timestamp(v)

def validate_rule(d):
    keys={'name','currency','lookback_days','time_zone','as_of','confirmed_fictional_data'}
    if not isinstance(d,dict) or set(d)!=keys or not isinstance(d['name'],str) or not 1<=len(d['name'].strip())<=200 or d['currency'] not in kernel.CURRENCIES or type(d['lookback_days']) is not int or not 1<=d['lookback_days']<=90 or d['time_zone'] not in kernel.TIMEZONES or d['confirmed_fictional_data'] is not True:raise Failure(422,'需明确虚构资料声明、名称、币种、1至90天回看和可用时区。')
    stamp(d['as_of']);return d

def rows(dataset,kind):
    s=dataset['snapshot'];columns=TOUCH if kind=='click' else PURCHASE;limit=1000 if kind=='click' else 500
    if s['created_for']!='analytics' or s['state'] not in ['ready','partial'] or s['base_kind']!=('click' if kind=='click' else 'conversion') or not {COLUMNS[k] for k in columns}<={f['id'] for f in s['fields']}:raise Failure(422,'需analytics点击/转化快照，并按归因字段清单明确映射；不猜测同名身份或订单。')
    if len(dataset['records'])>limit:raise Failure(413,'点击最多1000条、购买最多500条；未截断。')
    result=[]
    for r in dataset['records']:
        cells={x['field_id']:x['cell'] for x in r['cells']};v={k:cells[COLUMNS[k]].get('value') if COLUMNS[k] in cells and cells[COLUMNS[k]]['state']=='known' else None for k in columns}
        # CSV-backed dataset cells retain lexical strings. Decode only the declared
        # canonical boolean / integer fields, never consumer IDs or money units.
        for key in ['analysisConsent']+(['confirmed'] if kind=='purchase' else []):
            if isinstance(v[key],str):
                if v[key] not in ['true','false']:raise Failure(422,'布尔字段仅接受true/false或未知，不推断许可。')
                v[key]=v[key]=='true'
        if kind=='purchase' and isinstance(v['amountMinor'],str):
            if not re.fullmatch(r'[0-9]{1,16}',v['amountMinor']):raise Failure(422,'金额字段须为ASCII非负整数最小单位，不换汇或猜测元/分。')
            v['amountMinor']=int(v['amountMinor'])
        for k in ['id','instance','personId','campaignId' if kind=='click' else 'orderId']:identifier(v[k])
        if v['at'] is not None:stamp(v['at'])
        if v['analysisConsent'] is not None and type(v['analysisConsent']) is not bool:raise Failure(422,'分析许可需显式布尔值或未知。')
        if kind=='purchase':
            n=v['amountMinor']
            if n is not None and (type(n) is not int or not 0<=n<=SAFE//(500*5)):raise Failure(422,'金额须为非负安全整数最小货币单位；最多500笔、5渠道全额总字段均不超JS安全整数范围。')
            if v['confirmed'] is not None and type(v['confirmed']) is not bool:raise Failure(422,'购买确认需显式布尔值或未知。')
            for k in ['currency','kind']:
                if v[k] is not None and not isinstance(v[k],str):raise Failure(422,'币种和交易种类需字符串或未知。')
        elif v['channel'] is not None and not isinstance(v['channel'],str):raise Failure(422,'点击渠道需字符串或未知。')
        result.append(v)
    return result

def compare(clicks,purchases,rule,window,methods,check=lambda:None):
    validate_rule(rule)
    if len(methods)<2 or len(methods)>5 or len(set(methods))!=len(methods) or any(m not in METHODS for m in methods):raise Failure(422,'请选择2至5种不同的现有点击规则；DDA尚未接入。')
    start,end=stamp(window['start']),stamp(window['end'])
    if start>=end or end-start>366*86400000 or window['time_zone']!=rule['time_zone']:raise Failure(422,'统计窗须起含止不含、最多366天且与固定口径时区一致。')
    if stamp(rule['as_of'])<end:raise Failure(422,'数据截至须覆盖统计窗；不把尚未观察期间当零。')
    source=dict(id='attribution-local-fixed',version=1,namespace='demo-consumers',asOf=rule['as_of'],origin='fictional_fixture',touches=rows(clicks,'click'),conversions=rows(purchases,'purchase'))
    if any(v['at'] is not None and stamp(v['at'])>stamp(rule['as_of']) for v in source['touches']+source['conversions']):raise Failure(422,'输入含数据截至之后的事件，未使用未来资料。')
    snapshots=[]
    for method in methods:
        check();query=dict(start=window['start'],end=window['end'],currency=rule['currency'],lookbackDays=str(rule['lookback_days']),timezone=rule['time_zone'],modelA=method,modelB=next(m for m in METHODS if m!=method))
        value=kernel.compare_attribution(source,query,'fixed-evaluation',1,rule['as_of'])
        if value['snapshot'] is None:raise Failure(422,value['error'])
        snapshots.append(value['snapshot'])
    first=snapshots[0];models=[s['models'][0] for s in snapshots]
    # Independent conservation gate; no rounded monetary arithmetic.
    for m in models:
        if m['conserves'] and m['attributedMinor']+m['unattributedMinor']!=first['baseMinor']:raise Failure(502,'规则分配未通过金额守恒核验，未发布部分结果。','internal_error')
        if any(type(c['amountMinor']) is not int or c['amountMinor']<0 for a in m['allocations'] for c in a['credits']):raise Failure(502,'分配金额格式错误，未发布。','internal_error')
    return dict(rows=first['rows'],models=models,baseCount=first['baseCount'],baseMinor=first['baseMinor'],duplicatesIgnored=first['duplicatesIgnored'],input=source,query={k:v for k,v in first['query'].items() if k not in ['modelA','modelB']},algorithm=kernel.ALGORITHM,warning=WARNING,declared_fictional=True,real_consumer_verified=False,neural_model=False)
