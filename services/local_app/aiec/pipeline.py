"""Pure CSV and standardization work. Inputs remain immutable; changes are explicit."""
import copy
import csv
import io
import re
from decimal import Decimal, InvalidOperation
from rfc3339_validator import validate_rfc3339

from .store import Failure

MAX_BYTES = 1024 * 1024
MAX_ROWS = 500


def parse_csv(content, maximum, *, row_limit=MAX_ROWS):
    if len(content) > MAX_BYTES:
        raise Failure(413, '本地数据文件最多1MB。')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise Failure(422, '需要UTF-8编码的CSV。')
    if '\0' in text:
        raise Failure(422, 'CSV不能包含空字节。')
    try:
        rows = [row for row in csv.reader(io.StringIO(text, newline=''), strict=True)
                if any(value.strip() for value in row)]
    except csv.Error:
        raise Failure(422, 'CSV引号或分隔格式有误。')
    if not rows:
        raise Failure(422, 'CSV没有有效表头。')
    headers = [value.strip() for value in rows[0]]
    if not 1 <= len(headers) <= 40 or any(not h or len(h) > 200 for h in headers) or len(set(headers)) != len(headers):
        raise Failure(422, 'CSV需要1至40个不重复且非空的表头。')
    if len(rows) - 1 > min(maximum, row_limit):
        raise Failure(422, f'CSV超过请求记录限额或本地{row_limit}条上限；没有截断导入。')
    if any(len(row) != len(headers) or any(len(v) > 10000 for v in row) for row in rows[1:]):
        raise Failure(422, 'CSV存在列数不一致或单元格超过10000字符的记录。')
    return headers, rows[1:]


def validate_policy(definition):
    if definition['kind']=='harvest_strategy':
        from .harvest_inputs import validate_policy as validate_harvest_policy
        validate_harvest_policy(definition);return
    if definition['kind']=='repurchase_strategy':
        from .repurchase_inputs import validate_policy as validate_repurchase_policy
        validate_repurchase_policy(definition);return
    if definition['kind']=='winback_strategy':
        from .winback_inputs import validate_policy as validate_winback_policy
        validate_winback_policy(definition);return
    if definition['kind']=='launch_strategy':
        from .launch_inputs import validate_policy as validate_launch_policy
        validate_launch_policy(definition);return
    if definition['kind']=='concept_baseline':
        from .concept_codec import validate_dictionary
        validate_dictionary(definition);return
    if definition['kind'] in ['budget_constraints','budget_allocation']:
        from .budget_compute import validate_constraints,validate_policy as validate_budget_policy
        (validate_constraints if definition['kind']=='budget_constraints' else validate_budget_policy)(definition)
    elif definition['kind'] == 'review_dictionary':
        from .copy_review import validate_dictionary
        validate_dictionary(definition)
    elif definition['kind'] == 'profile':
        from .profile_compute import validate_profile_policy
        validate_profile_policy(definition)
    elif definition['kind'] == 'tagging':
        from .tagging import validate_tag_policy
        validate_tag_policy(definition)
    elif definition['kind'] == 'field_mapping':
        fields = definition['fields']
        ids = [field['target']['id'] for field in fields]
        if any(f['target']['type'] not in ['text', 'identifier'] for f in fields):
            raise Failure(422, '原始CSV使用text/identifier保留原值；数值和时间转换在标准化规则中明确配置。')
        if len(set(ids)) != len(ids) or len({f['source_field'] for f in fields}) != len(fields):
            raise Failure(422, '映射来源列和目标字段不能重复。')
        if any(key not in ids for key in definition['identity_fields']):
            raise Failure(422, '身份字段必须存在于映射中。')
        if any(f['target']['type'] != 'identifier' for f in fields if f['target']['id'] in definition['identity_fields']):
            raise Failure(422, '身份字段必须使用identifier类型。')
    elif definition['kind'] == 'standardization':
        from .imputation import validate
        validate(definition)
        operations = [(item['field_id'], item['operation']) for item in definition['transformations']]
        if len(set(operations)) != len(operations):
            raise Failure(422, '相同字段的同一种转换不能重复。')
        if len({i['field_id'] for i in definition['imputations']}) != len(definition['imputations']):
            raise Failure(422, '同一字段只能有一个填补规则。')
    else:
        raise Failure(422, '本地支持字段映射、标准化和标签规则；其他规则尚未实现。')


def unknown(kind, reason='来源未提供有效值。'):
    return dict(type=kind, state='unknown', value=None, reason=reason)


def known(kind, value, derivation='observed', rule=None):
    return dict(type=kind, state='known', value=value, derivation=derivation,
                rule_version=rule, model_version=None)


def register(content, mapping, maximum, check):
    headers, rows = parse_csv(content, maximum)
    definitions = mapping['definition']['fields']
    if any(field['source_field'] not in headers for field in definitions):
        raise Failure(422, '字段映射引用了CSV中不存在的列。')
    fields = [dict(field['target'], sensitivity='ordinary') for field in definitions]
    records = []
    for index, row in enumerate(rows):
        check()
        cells = []
        for field in definitions:
            target = field['target']
            value = row[headers.index(field['source_field'])]
            if target['type'] == 'identifier' and len(value) > 256:
                raise Failure(422, '身份字段超过256字符。')
            cell = known(target['type'], value) if value != '' else unknown(target['type'])
            cells.append(dict(field_id=target['id'], cell=cell))
        records.append(dict(record_id=str(index + 1), external=None,
                            source_position=f'CSV record {index + 1}', cells=cells))
    return dict(fields=fields, records=records, changes=[], input_count=len(rows),
                rejected_count=0, merged_count=0)


def transformed(cell, operation, rule):
    if cell['state'] == 'unknown':
        return cell
    value = cell['value']
    if not isinstance(value, str):
        raise Failure(422, '转换只能作用于可兼容的文本、标识或数值字段。')
    kind = cell['type']
    if operation in ['trim', 'casefold', 'uppercase']:
        if kind not in ['text', 'identifier']:
            raise Failure(422, '文本转换不能作用于数值字段。')
        value = {'trim': str.strip, 'casefold': str.casefold, 'uppercase': str.upper}[operation](value)
    elif operation == 'parse_decimal':
        raw = value.strip()
        if not re.fullmatch(r'[+-]?[0-9]+(?:\.[0-9]+)?', raw) or len(raw) > 100:
            raise ValueError('不是明确的十进制文本；未猜测千分位或币种。')
        try:
            value = format(Decimal(raw), 'f')
        except InvalidOperation:
            raise ValueError('十进制转换失败。')
        if value.startswith('+'):
            value = value[1:]
        if Decimal(value) == 0:
            value = value.lstrip('-')
        kind = 'decimal'
    elif operation == 'parse_timestamp':
        if not validate_rfc3339(value.upper()):
            raise ValueError('时间须为有效RFC3339日期、秒及Z或±HH:MM偏移；未猜测时区或接受偏移秒。')
        # Keep arbitrary source fractional precision and -00:00's unknown local offset.
        # datetime.fromisoformat silently drops digits beyond microseconds.
        normalized=value.upper()
        kind, value = 'timestamp', normalized[:-1]+'+00:00' if normalized.endswith('Z') else normalized
    if value == '':
        return unknown(kind, '文本规范后为空；未自动填0。')
    if kind == cell['type'] and value == cell['value']:
        return cell
    return known(kind, value, 'normalized', rule)


def standardize(sources, policy, check, references=None):
    from .standardization_sources import validate,rows,summaries,value_signature
    validate(sources)
    source = sources[0]
    definition, rule = policy['definition'], policy['version']
    fields = copy.deepcopy(source['snapshot']['fields'])
    ids = {f['id'] for f in fields}
    operations = definition['transformations']
    identity = {f['id'] for f in fields if f['type'] == 'identifier'}
    if any(key not in ids for key in definition['duplicate_keys']):
        raise Failure(422, '去重键不在来源字段中。')
    if any(t['field_id'] not in ids or t['field_id'] in identity for t in operations):
        raise Failure(422, '转换字段不存在或属于不可自动改写的身份字段。')
    if any(i['field_id'] not in ids or i['field_id'] in identity for i in definition['imputations']):
        raise Failure(422, '填补字段不存在或属于不可推断的身份字段。')
    for field in fields:
        for op in operations:
            if op['field_id'] == field['id'] and op['operation'] in ['parse_decimal', 'parse_timestamp']:
                field['type'] = 'decimal' if op['operation'] == 'parse_decimal' else 'timestamp'
    types = {f['id']: f['type'] for f in fields}
    labels = {f['id']: f['label'] for f in fields}
    work=[]
    for original,identifier,origin in rows(sources):
        check()
        record = copy.deepcopy(original)
        record['record_id']=identifier
        if len(sources)>1:record['source_position']=f"Dataset {origin['source_version']['id']} record {origin['source_record_id']}"
        before = copy.deepcopy(original['cells'])
        cells = {item['field_id']: item['cell'] for item in record['cells']}
        reasons = []
        for item in operations:
            key = item['field_id']
            try:
                cells[key] = transformed(cells[key], item['operation'], rule)
            except ValueError as error:
                reasons.append(labels[key]+': '+str(error))
        for key in cells:
            if cells[key]['state'] == 'unknown':
                cells[key]['type'] = types[key]
        if any(cells[key]['state']=='unknown' for key in definition['duplicate_keys']):reasons.append('去重身份不完整。')
        work.append(dict(record=record,before=before,cells=cells,reasons=reasons,imputations=[],origin=origin))
    from .imputation import apply
    apply(work,fields,definition,rule,references or {},check)
    changes,candidates=[],[]
    for row in work:
        record,before,cells,reasons=(row[k] for k in ['record','before','cells','reasons'])
        if definition['unresolved_missing'] == 'reject_record' and any(c['state'] == 'unknown' for c in cells.values()):
            reasons.append('规则要求拒绝仍有缺失值的记录。')
        record['cells'] = [dict(field_id=f['id'], cell=cells[f['id']]) for f in fields]
        ledger = dict(record_id=record['record_id'], before=before, after=record['cells'],
                      disposition='rejected' if reasons else 'retained', reasons=reasons,**row['origin'])
        if row['imputations']:ledger['imputations']=row['imputations']
        changes.append(ledger)
        if not reasons:
            key = tuple(value_signature(cells[k]) for k in definition['duplicate_keys'])
            candidates.append((key, record, ledger))
    groups = {}
    for key, record, ledger in candidates:
        groups.setdefault(key, []).append((record, ledger))
    output, merged = [], 0
    for rows in groups.values():
        # Compare values, not derivation labels: equivalent normalized/raw values merge.
        signatures = {tuple((v['field_id'],*value_signature(v['cell'])) for v in r['cells']) for r, _ in rows}
        if len(signatures) > 1:
            for _, ledger in rows:
                ledger.update(disposition='rejected', reasons=['同一去重键存在冲突值，整组保留核对。'])
        else:
            output.append(rows[0][0])
            for _, ledger in rows[1:]:
                ledger.update(disposition='merged', reasons=['同键记录的规范值相同；十进制与已知时刻按精确含义比较。'])
                merged += 1
    rejected = sum(c['disposition'] == 'rejected' for c in changes)
    return dict(fields=fields, records=output, changes=changes, input_count=len(work),
                rejected_count=rejected, merged_count=merged,source_snapshots=summaries(sources))
