"""Exact typed series computation shared by fixed dashboards and report windows."""
from decimal import Decimal, localcontext
import re
from .conditions import instant
from .store import Failure, digest, now
METHOD="typed-dataset-series-exact-v1"

def build_series(value,payload,records=None):
    snapshot=value['snapshot'];fields={f['id']:f for f in snapshot['fields']}
    if fields.get(payload['value_field'],{}).get('type') not in ['integer','decimal']:raise Failure(422,'指标值需为已明确转换的整数/十进制字段，请先完成数据标准化。')
    if payload['label_field'] not in fields or payload['unit_field'] and payload['unit_field'] not in fields:raise Failure(422,'标签或单位字段不在固定来源中。')
    rows=value['records'] if records is None else records
    if len(rows)>500:raise Failure(413,'单个图表最多500条原始记录，未截断或合并来源。')
    if any(not payload[k].strip() or any(ord(c)<32 for c in payload[k]) for k in ['name','unit','basis']):raise Failure(422,'名称、单位和口径说明需为可读非空文字。')
    points=[];is_time=fields[payload['label_field']]['type']=='timestamp';times=[]
    for record in rows:
        cells={v['field_id']:v['cell'] for v in record['cells']};label=cells[payload['label_field']];cell=cells[payload['value_field']]
        label_value=str(label['value']) if label['state']=='known' else '未知标签 / '+record['record_id']
        if len(label_value)>500:raise Failure(413,'单个图表标签超过500字符，原文未截断。')
        if payload['unit_field']:
            unit=cells[payload['unit_field']]
            if unit['state']!='known' or unit['value']!=payload['unit']:raise Failure(422,'单位字段未知或存在混合单位，不能合并为同一指标。')
        number=None;reason='来源值未知，未补0。'
        if cell['state']=='known':
            if cell['type'] not in ['integer','decimal'] or not isinstance(cell['value'],str) or len(cell['value'])>500 or not re.fullmatch(r'-?\d+(?:\.\d+)?',cell['value'],re.ASCII):raise Failure(422,'来源数值与明确类型不符，未隐式解析文本或浮点。')
            number=cell['value'];reason=None
        at=None
        if is_time and label['state']=='known':
            try:at=instant(label['value'])
            except ValueError:pass
        times.append(at);points.append(dict(record_id=record['record_id'],label=label_value,value=number,reason=reason))
    temporal=is_time and bool(points) and all(t is not None for t in times) and len(set(times))==len(times)
    if temporal:
        ordered=sorted(zip(times,points),key=lambda pair:pair[0]);times,points=[p[0] for p in ordered],[p[1] for p in ordered]
    if payload['aggregation']=='latest' and not temporal:raise Failure(422,'最新值需要完整且不重复的绝对时刻标签，未把原始行顺序当时间先后。')
    with localcontext() as ctx:
        ctx.prec=1200
        known=[Decimal(p['value']) for p in points if p['value'] is not None];subtotal=sum(known,Decimal(0)) if known else None
        aggregate=payload['aggregation'];summary=subtotal if aggregate=='sum' and len(known)==len(points) and points else Decimal(points[-1]['value']) if aggregate=='latest' and points and points[-1]['value'] is not None else Decimal(points[0]['value']) if aggregate=='none' and len(points)==1 and points[0]['value'] is not None else None
        low=min([Decimal(0),*known]);high=max([Decimal(0),*known]);span=high-low
        start=Decimal(times[0][0])+times[0][1] if temporal else Decimal(0);end=Decimal(times[-1][0])+times[-1][1] if temporal else Decimal(max(1,len(points)-1))
        for i,p in enumerate(points):
            x=Decimal(times[i][0])+times[i][1]-start if temporal else Decimal(i)
            p['geometry']=None if p['value'] is None else dict(x=float(x/(end-start)*1000) if end!=start else 500,y=float((Decimal(p['value'])-low)/span*1000) if span else 0,zero=float(-low/span*1000) if span else 0)
        summary=format(summary,'f') if summary is not None else None;subtotal=format(subtotal,'f') if subtotal is not None else None
    return dict(definition=payload,source_fingerprint=digest(value),points=points,known=len(known),total=len(points),summary=summary,known_subtotal=subtotal,axis_kind='time' if temporal else 'categories',line_available=temporal,line_unavailable_reason=None if temporal else '折线需完整且不重复的明确绝对时刻标签；未将分类/未知时间强作连续时间。',geometry_range=dict(minimum=format(low,'f'),maximum=format(high,'f')),unit_verified_from_source=bool(payload['unit_field']) and bool(rows),method=METHOD,created_at=now(),evaluation_only=True,business_confirmed=False)
