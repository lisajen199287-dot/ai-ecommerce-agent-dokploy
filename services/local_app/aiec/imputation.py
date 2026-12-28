"""Deterministic typed fills with fixed reference and original-donor evidence."""
from collections import defaultdict
from decimal import Decimal, localcontext
from fractions import Fraction
from .conditions import instant
from .store import Failure
from .standardization_sources import value_signature


def validate(definition):
    targets={item['field_id'] for item in definition['imputations']}
    for item in definition['imputations']:
        if item['method']=='forward_fill':
            partitions=item['partition_fields']
            if len(set(partitions))!=len(partitions) or item['order_field'] in partitions:
                raise Failure(422,'前向填补的分区字段不能重复，时间字段不能同时作为分区。')
            if targets & set([*partitions,item['order_field']]):
                raise Failure(422,'分区和排序字段不可同时被填补，不能用推断出的身份或时间串联记录。')


def exact_median(values):
    values=sorted(Fraction(Decimal(v)) for v in values)
    if not values:return None
    middle=len(values)//2
    value=values[middle] if len(values)%2 else (values[middle-1]+values[middle])/2
    with localcontext() as ctx:
        ctx.prec=len(str(abs(value.numerator)))+len(str(value.denominator))+3
        result=format(Decimal(value.numerator)/Decimal(value.denominator),'f')
    if len(result)>100:raise Failure(422,'精确中位数超出当前十进制字段100字符上限，未舍入或截断。')
    return result


def apply(work,fields,definition,rule,references,check):
    from .pipeline import known
    types={f['id']:f['type'] for f in fields}
    eligible=None
    for item in sorted(definition['imputations'],key=lambda i:i['method']=='forward_fill'):
        key,method=item['field_id'],item['method']
        if method=='constant':
            if item['value']['type']!=types[key]:raise Failure(422,'填补值类型与转换后的字段类型不一致。')
            for row in work:
                check()
                if not row['reasons'] and row['cells'][key]['state']=='unknown':
                    row['cells'][key]=known(types[key],item['value']['value'],'imputed',rule)
                    row['imputations'].append(dict(field_id=key,method=method,state='filled',value=item['value']))
        elif method=='median':
            if types[key]!='decimal':raise Failure(422,'中位数目标需为明确的十进制字段；请先配置十进制转换。')
            reference=references[item['reference_snapshot']['id']];ref_field=next((f for f in reference['snapshot']['fields'] if f['id']==key),None)
            if not ref_field or ref_field['type']!='decimal':raise Failure(422,'中位数参考快照需含同一十进制字段；不猜测文字或单位。')
            values=[]
            for record in reference['records']:
                check();cell=next(c['cell'] for c in record['cells'] if c['field_id']==key)
                if cell['state']=='known':values.append(cell['value'])
            value=exact_median(values)
            for row in work:
                check()
                if row['reasons'] or row['cells'][key]['state']!='unknown':continue
                evidence=dict(field_id=key,method=method,reference_snapshot=item['reference_snapshot'],known_count=len(values),unknown_count=len(reference['records'])-len(values),state='unresolved' if value is None else 'filled')
                if value is None:evidence['reason']='参考快照没有已知数值，保留未知。'
                else:
                    row['cells'][key]=known('decimal',value,'imputed',rule);evidence['value']=value
                row['imputations'].append(evidence)
        elif method=='forward_fill':
            if eligible is None:
                duplicate_groups=defaultdict(list)
                for row in work:
                    if not row['reasons']:duplicate_groups[tuple(value_signature(row['cells'][k]) for k in definition['duplicate_keys'])].append(row)
                ambiguous=set()
                for rows in duplicate_groups.values():
                    if len({tuple((k,*value_signature(c)) for k,c in r['cells'].items()) for r in rows})>1:ambiguous.update(id(r) for r in rows)
                eligible={id(r) for r in work if not r['reasons'] and id(r) not in ambiguous and (definition['unresolved_missing']!='reject_record' or all(c['state']=='known' for c in r['cells'].values()))}
            forward(work,types,item,rule,check,known,eligible)


def forward(work,types,item,rule,check,known,eligible):
    key,partitions,order=item['field_id'],item['partition_fields'],item['order_field']
    if order not in types or types[order]!='timestamp' or any(k not in types for k in partitions):
        raise Failure(422,'前向填补需要存在的分区字段及已明确转换的时间字段。')
    if any(types[k] not in ['identifier','text','decimal','integer','timestamp','boolean'] for k in partitions):raise Failure(422,'前向填补的分区字段须为明确的标量，不能使用列表或复合对象。')
    groups=defaultdict(list)
    for row in work:
        check()
        if row['reasons']:continue
        cells=row['cells'];reason=None
        if any(cells[k]['state']!='known' for k in partitions):reason='分区字段未知，未跨分区借值。'
        if cells[order]['state']!='known':reason='排序时间未知，无法判断前后。'
        try:
            stamp=instant(cells[order]['value']) if reason is None else None
        except ValueError:reason='排序时间的偏移未知，无法判断前后。'
        if reason:
            if cells[key]['state']=='unknown':row['imputations'].append(dict(field_id=key,method='forward_fill',state='unresolved',reason=reason))
            continue
        partition=tuple((cells[k]['type'],cells[k]['value']) for k in partitions)
        point=Fraction(stamp[0])+Fraction(stamp[1]);groups[partition].append((point,row))
    for partition,rows in groups.items():
        grouped=defaultdict(list)
        for at,row in rows:grouped[at].append(row)
        anchor=None;absence='没有严格早于当前记录的已知值。'
        for at,same_time in sorted(grouped.items()):
            check()
            # Capture observations before filling this time group. Filled rows do
            # not become fresh anchors and cannot extend maximum_gap_seconds.
            original_observed=[r for r in same_time if r['cells'][key]['state']=='known']
            observed=[r for r in original_observed if id(r) in eligible]
            signatures={value_signature(r['cells'][key]) for r in observed}
            for row in same_time:
                if row['cells'][key]['state']=='known':continue
                evidence=dict(field_id=key,method='forward_fill',state='unresolved',partition_fields=partitions,order_field=order,maximum_gap_seconds=item['maximum_gap_seconds'])
                if anchor is None:evidence['reason']=absence
                elif at-anchor['at']>item['maximum_gap_seconds']:evidence['reason']='最近原值超过最大时间间隔，未用本次填补值续接。'
                else:
                    row['cells'][key]=known(types[key],anchor['cell']['value'],'imputed',rule)
                    evidence.update(state='filled',donor_record_ids=anchor['record_ids'],donor_time=anchor['time'],target_time=row['cells'][order]['value'],value=anchor['cell']['value'])
                row['imputations'].append(evidence)
            if len(observed)!=len(original_observed):
                anchor=None;absence='最近原值所属记录尚未通过去重或完整性核对，未作为填补依据。'
            elif len(signatures)>1:
                anchor=None;absence='最近同刻原值存在冲突，未猜测先后或选取其中一条。'
            elif observed:
                first=min(observed,key=lambda r:r['record']['record_id'])
                anchor=dict(at=at,cell=dict(first['cells'][key]),time=first['cells'][order]['value'],record_ids=sorted(r['record']['record_id'] for r in observed))
