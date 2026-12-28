"""Observed consumer profiles from fixed tag facts and explicitly scoped behavior."""
import copy
from .conditions import instant
from .pipeline import known,unknown
from .standardization_sources import value_signature
from .store import Failure,encode

ALGORITHM='typed-observed-profile-v2'
MAX_CONSUMERS=500
MAX_EVENTS=5000
MAX_BYTES=8*1024*1024
DERIVED_FIELDS=[('behavior:observed_count','窗口内已确认事件数','integer'),('behavior:window_count','完整窗口事件数','integer'),('behavior:observed_types','已观察事件类型','string_list'),('behavior:last_observed_at','最后已确认事件时间','timestamp'),('behavior:window_last_at','完整窗口最后事件时间','timestamp'),('behavior:summary','事实摘要','text')]


def validate_profile_policy(policy):
    if policy.get('profile_mode') == 'members':
        fields = {field['id']: field for field in policy['tag_fields']}
        if not policy['consumer_namespace'].strip() or len(fields) != len(policy['tag_fields']):
            raise Failure(422, '用户来源名称不能为空，字段不能重复。')
        if not policy['tag_identity_fields'] or any(fields.get(k, {}).get('type') != 'identifier' for k in policy['tag_identity_fields']):
            raise Failure(422, '请选择用户资料中原有的用户标识。')
        return
    if not policy['consumer_namespace'].strip() or not policy['event_namespace'].strip():
        raise Failure(422,'明确消费者和事件的标识命名空间，不能用空白推断关联。')
    fields={f['id']:f for f in policy['tag_fields']};behavior={f['id']:f for f in policy['behavior_fields']}
    if len(fields)!=len(policy['tag_fields']) or len(behavior)!=len(policy['behavior_fields']):
        raise Failure(422,'画像规则的字段标识不能重复。')
    keys=policy['tag_identity_fields'];consumer=policy['behavior_consumer_fields'];events=policy['behavior_identity_fields']
    if len(keys)!=len(consumer):
        raise Failure(422,'行为消费者关联字段须逐项对应标签来源的共同唯一键。')
    for ids,definitions in [(keys,fields),(consumer,behavior),(events,behavior)]:
        if len(set(ids))!=len(ids) or any(key not in definitions or definitions[key]['type']!='identifier' for key in ids):
            raise Failure(422,'身份和关联字段须来自对应来源的原样标识字段，不能自动转换。')
    for name,kind in [('event_type_field','text'),('event_time_field','timestamp')]:
        if policy[name] not in behavior or behavior[policy[name]]['type']!=kind:
            raise Failure(422,'明确选择文字事件类型和已标准化的带偏移事件时间字段。')
    category=policy['event_category_field']
    if category is not None and (category not in behavior or behavior[category]['type']!='text'):
        raise Failure(422,'事件类目须为明确的文字字段，未知类目可留空。')
    if len(fields)+len(DERIVED_FIELDS)>200 or any(key in fields for key,_,_ in DERIVED_FIELDS):
        raise Failure(422,'画像总字段最多200列，来源不能占用behavior:画像计算字段。')
    try:
        start,end,asof=instant(policy['window']['start']),instant(policy['window']['end']),instant(policy['data_as_of'])
        if not start<end<=asof or end>(start[0]+366*86400,start[1]):
            raise ValueError('行为窗口须为正区间、最多366天，结束不得晚于行为资料截至。')
        coverage=policy['coverage']
        if coverage['state']!='unavailable':
            first,last=instant(coverage['start']),instant(coverage['end'])
            if not first<last<=asof:
                raise ValueError('覆盖起止须为正区间且不晚于行为资料截至。')
            if coverage['state']=='complete' and not(first<=start and last>=end):
                raise ValueError('声明完整覆盖时，覆盖范围须包含整个行为窗口。')
    except (ValueError,TypeError) as error:
        raise Failure(422,str(error)) from None


def cell_map(record):return {c['field_id']:c['cell'] for c in record['cells']}
def identity(cells,keys):return tuple(cells[k]['value'] for k in keys) if all(k in cells and cells[k]['state']=='known' for k in keys) else None
def signature(record):return encode([(c['field_id'],*value_signature(c['cell'])) for c in record['cells']])


def calculate_profiles(execution,check,processed_at):
    policy = execution['policy']['definition']
    rule = execution['policy']['version']
    keys = policy['tag_identity_fields']
    members = policy.get('profile_mode') == 'members'
    if not members:
        consumer_fields = policy['behavior_consumer_fields']
        event_keys = policy['behavior_identity_fields']
        start,end,asof=instant(policy['window']['start']),instant(policy['window']['end']),instant(policy['data_as_of'])
    tags,failed,duplicate_consumers={},[],0
    for source in execution['tags']:
        for record in source['records']:
            check();who=identity(cell_map(record),keys);ref=dict(source_version=source['version'],record_id=record['record_id'],source_position=record['source_position'])
            if who is None:failed.append(dict(identity=None,reason='标签来源的消费者共同唯一键缺失。',sources=[ref],records=[record]));continue
            tags.setdefault(who,[]).append((record,ref))
    if len(tags)>MAX_CONSUMERS:raise Failure(422,'本地画像最多500个消费者，没有截断生成。')
    people={};sources_by_person={}
    for who,entries in tags.items():
        if len({signature(r) for r,_ in entries})>1:
            failed.append(dict(identity=list(who),reason='同一消费者的标签或事实有冲突，整组未生成画像。',sources=[ref for _,ref in entries],records=[r for r,_ in entries]));continue
        people[who]=copy.deepcopy(entries[0][0]);sources_by_person[who]=[ref for _,ref in entries];duplicate_consumers+=len(entries)-1
    if members:
        return member_profiles(execution, people, sources_by_person, failed, duplicate_consumers, processed_at, check)
    events={};source_issues=[];gaps={who:[] for who in people};global_gaps=[];orphans=[];outside=[];duplicate_events=0
    event_counts={who:[] for who in people};type_issues={who:[] for who in people}
    def scope(cells):
        cell=cells.get(policy['event_time_field'])
        if not cell or cell['state']!='known':return None
        try:
            value=instant(cell['value'])
            return None if value>asof else start<=value<end
        except ValueError:return None
    def mark(cells,issue,affects_count=True):
        who=identity(cells,consumer_fields)
        if who is None:
            if affects_count and scope(cells) is not False:global_gaps.append(issue)
            orphans.append(issue);return
        if who not in people:orphans.append(dict(issue,consumer_identity=list(who)));return
        if scope(cells) is False:outside.append(issue);return
        (gaps[who] if affects_count else type_issues[who]).append(issue)
    for source in execution['behaviors']:
        # Standardization may already have excluded malformed/conflicting source rows.
        for row in source['quality'].get('rows',[]):
            if row.get('disposition')!='rejected':continue
            cells={c['field_id']:c['cell'] for c in row['before']}
            issue=dict(source_version=source['version'],record_id=row['record_id'],reason='上游保留核对：'+'；'.join(row['reasons']))
            source_issues.append(issue);mark(cells,issue)
        for record in source['records']:
            check();cells=cell_map(record);key=identity(cells,event_keys);ref=dict(source_version=source['version'],record_id=record['record_id'],source_position=record['source_position'])
            if key is None:mark(cells,dict(ref,reason='事件共同唯一键缺失，不能确认或去重。'));continue
            events.setdefault((policy['event_namespace'],*key),[]).append((record,ref))
    for event,entries in events.items():
        check();distinct={signature(r) for r,_ in entries}
        if len(distinct)>1:
            issue=dict(event_identity=list(event),reason='事件共同唯一键有冲突版本，没有任挑一份。',sources=[ref for _,ref in entries])
            for record,_ in entries:mark(cell_map(record),issue)
            continue
        duplicate_events+=len(entries)-1;record=entries[0][0];cells=cell_map(record);who=identity(cells,consumer_fields);ref=entries[0][1]
        possible=scope(cells)
        if possible is False:outside.append(dict(ref,reason='事件在明确行为窗口之外，未计入。'));continue
        if possible is None:mark(cells,dict(ref,reason='事件时间缺失、偏移未知或晚于声明资料截至，不能确认是否计入。'));continue
        if who is None or who not in people:mark(cells,dict(ref,reason='未能关联到所选标签消费者。'));continue
        at=cells[policy['event_time_field']]['value'];event_type=cells[policy['event_type_field']];category=cells[policy['event_category_field']] if policy['event_category_field'] else None
        if event_type['state']!='known' or len(event_type['value'])>500:type_issues[who].append(dict(ref,reason='事件类型缺失或超过500字符；总事件仍有时间依据。'))
        event_counts[who].append(dict(event_identity=list(event),at=at,type=event_type['value'] if event_type['state']=='known' and len(event_type['value'])<=500 else None,category=category['value'] if category and category['state']=='known' else None,sources=[ref for _,ref in entries]))
    fields=copy.deepcopy(policy['tag_fields'])+[dict(id=key,label=label,type=kind,required=False,sensitivity='ordinary') for key,label,kind in DERIVED_FIELDS]
    records,rows,partial,bytes_used=[],[],False,0
    tag_ids=execution['tag_field_ids']
    for who,record in people.items():
        check();seen=event_counts[who];uncertain=gaps[who]+global_gaps;complete=policy['coverage']['state']=='complete' and not uncertain
        last=max(seen,key=lambda e:instant(e['at']))['at'] if seen else None;types=sorted({e['type'] for e in seen if e['type'] is not None})
        if len(types)>1000:raise Failure(422,'已观察事件类型超过1000种，整次未发布，没有截断。')
        cells=cell_map(record);matched=[f['label'] for f in policy['tag_fields'] if f['id'] in tag_ids and cells[f['id']]['state']=='known' and cells[f['id']]['value'] is True]
        unknown_tags=[f['label'] for f in policy['tag_fields'] if f['id'] in tag_ids and cells[f['id']]['state']=='unknown']
        summary='命中标签：'+('、'.join(matched) or '暂无明确命中')+'；未知标签：'+('、'.join(unknown_tags) or '无')+f'；窗口内已确认{len(seen)}条事件。'+('覆盖完整。' if complete else '覆盖或事件依据不完整，总量保留未知。')
        if len(summary)>10000:raise Failure(422,'画像事实摘要超过10000字符，整次未发布。')
        values=[known('integer',str(len(seen)),'calculated',rule),known('integer',str(len(seen)),'calculated',rule) if complete else unknown('integer','覆盖或时间/身份依据不完整；已确认数量只作下界，不补0。'),known('string_list',types,'calculated',rule),known('timestamp',last,'calculated',rule) if last else unknown('timestamp','窗口内没有可确认事件时刻。'),known('timestamp',last,'calculated',rule) if last and complete else unknown('timestamp','完整窗口的最后时刻不可用；没有事件或覆盖待核对。'),known('text',summary,'calculated',rule)]
        for (key,_,_),value in zip(DERIVED_FIELDS,values):record['cells'].append(dict(field_id=key,cell=value))
        record['record_id']=str(len(records)+1);record['source_position']='消费者画像 '+record['record_id'];records.append(record)
        row=dict(record_id=record['record_id'],identity=list(who),tag_sources=sources_by_person[who],observed_count=len(seen),complete=complete,events=seen,issues=uncertain,type_issues=type_issues[who],matched_tags=matched,unknown_tags=unknown_tags)
        bytes_used+=len(encode(row).encode())
        if bytes_used>MAX_BYTES:raise Failure(422,'画像依据超过本地8MiB预算，整次未发布。')
        rows.append(row);partial=partial or not complete or bool(unknown_tags) or bool(type_issues[who])
    quality=dict(algorithm=ALGORITHM,model_version=None,profile_rule_version=rule,consumer_namespace=policy['consumer_namespace'],event_namespace=policy['event_namespace'],window=policy['window'],behavior_data_as_of=policy['data_as_of'],processed_at=processed_at,coverage=policy['coverage'],input_versions=[s['version'] for s in execution['tags']+execution['behaviors']],tag_record_count=sum(len(s['records']) for s in execution['tags']),updated_count=len(records),failed_count=len(failed),rejected_record_count=sum(len(r['sources']) for r in failed),duplicates_ignored=duplicate_consumers,duplicate_events_ignored=duplicate_events,failed_consumers=failed,source_issues=source_issues,global_gaps=global_gaps,unmatched_events=orphans,excluded_events=outside,rows=rows)
    if len(encode(quality).encode())>MAX_BYTES:raise Failure(422,'画像依据超过本地8MiB预算，整次未发布。')
    partial=partial or bool(failed) or any(s['snapshot']['state']=='partial' for s in execution['tags'])
    return dict(fields=fields,records=records,quality=quality,partial=partial)


def member_profiles(execution, people, sources_by_person, failed, duplicates, processed_at, check):
    """Keep the typed member facts and computed tags. Absent event data is not a zero count."""
    policy = execution['policy']['definition']
    tag_fields = [field for field in policy['tag_fields'] if field['id'] in execution['tag_field_ids']]
    records, rows = [], []
    for who, record in people.items():
        check()
        cells = cell_map(record)
        matched, missing = [], []
        for field in tag_fields:
            cell = cells[field['id']]
            if cell['state'] != 'known':
                missing.append(field['label'])
            elif cell['value'] is True:
                matched.append(field['label'])
        record['record_id'] = str(len(records) + 1)
        record['source_position'] = '会员画像 ' + record['record_id']
        records.append(record)
        rows.append(dict(record_id=record['record_id'], identity=list(who), tag_sources=sources_by_person[who],
                         matched_tags=matched, unknown_tags=missing, events=[], issues=[], type_issues=[],
                         observed_count=None, complete=False))
    tags = execution['tags']
    quality = dict(algorithm='member-profile-v1', model_version=None, processed_at=processed_at,
                   profile_rule_version=execution['policy']['version'], consumer_namespace=policy['consumer_namespace'],
                   coverage=dict(state='unavailable', start=None, end=None), window=None, behavior_data_as_of=None,
                   input_versions=[s['version'] for s in tags], tag_record_count=sum(len(s['records']) for s in tags),
                   updated_count=len(records), failed_count=len(failed), failed_consumers=failed, rows=rows,
                   rejected_record_count=sum(len(r['sources']) for r in failed), duplicates_ignored=duplicates,
                   duplicate_events_ignored=0, source_issues=[], global_gaps=[], unmatched_events=[], excluded_events=[])
    if len(encode(quality).encode()) > MAX_BYTES:
        raise Failure(422, '本次画像数据量过大，请分批生成。')
    partial = bool(failed) or any(row['unknown_tags'] for row in rows) or any(s['snapshot']['state']=='partial' for s in tags)
    return dict(fields=copy.deepcopy(policy['tag_fields']), records=records, quality=quality, partial=partial)
