"""Version-bound consumer tag rules, evidence and atomic publication."""
import copy
import json
from .conditions import instant, operand, combine, evaluate, validate_rule_fields, validate_rule_set

from .pipeline import known, unknown
from .standardization_sources import value_signature
from .store import Failure, digest, encode

ALGORITHM = 'typed-cell-tag-rules-v2'
MAX_RECORDS = 500
MAX_EVALUATIONS = 200000
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024
MAX_INPUT_BYTES = 8 * 1024 * 1024


def validate_tag_policy(definition):
    tags = definition['tags']
    if len({t['key'] for t in tags}) != len(tags) or any(not t['key'].strip() or not t['label'].strip() for t in tags):
        raise Failure(422, '标签标识不能重复，标识和名称不能只有空白。')
    for tag in tags:
        validate_rule_set(tag['conditions'])


def validate_conditions(policy, fields):
    for tag in policy['tags']:
        validate_rule_fields(tag['conditions'], fields)


class Tagging:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts

    def execution(self, db, workspace, payload):
        if payload['purpose'] != 'analytics' or payload['calculation_mode'] != 'evaluation':
            raise Failure(403, '标签规则当前仅允许本地analytics/evaluation试算。', 'policy_unconfirmed')
        refs = payload['profile_input_versions']
        if len({r['id'] for r in refs}) != len(refs):
            raise Failure(422, '不能重复引用同一消费者版本。')
        sources, input_bytes, input_records = [], 0, 0
        for ref in refs:
            source = self.store.object(db, workspace, ref['id'], 'dataset', ref)[0]
            input_bytes += len(encode(source['records']).encode())
            input_records += len(source['records'])
            if input_bytes > MAX_INPUT_BYTES or input_records > MAX_RECORDS:
                raise Failure(422, '本地标签输入最多500条、8MiB规范记录；请明确拆分版本，没有截断。')
            sources.append(source)
        for source in sources:
            snapshot = source['snapshot']
            if snapshot['kind'] != 'standardized' or snapshot['base_kind'] != 'consumer' or snapshot['state'] == 'quarantined':
                raise Failure(422, '请先将消费者资料标准化，再选择可用的固定版本。')
        first = sources[0]['snapshot']
        if any(s['snapshot']['mapping_version'] != first['mapping_version'] or s['snapshot']['fields'] != first['fields'] for s in sources):
            raise Failure(422, '合并输入须使用同一字段映射、类型和共同唯一键口径；不能猜测跨来源身份。')
        mapping, _ = self.store.object(db, workspace, first['mapping_version']['id'], 'policy', first['mapping_version'])
        keys = mapping['definition']['identity_fields']
        if not keys or any(next(f for f in first['fields'] if f['id'] == k)['type'] != 'identifier' for k in keys):
            raise Failure(422, '消费者来源需要已保存且原样保留的共同唯一键。')
        policy, _ = self.store.object(db, workspace, payload['tag_rule_version']['id'], 'policy', payload['tag_rule_version'])
        if policy['definition']['kind'] != 'tagging':
            raise Failure(422, '标签规则版本类型不匹配。')
        validate_tag_policy(policy['definition'])
        validate_conditions(policy['definition'], first['fields'])
        count = sum(len(s['records']) for s in sources)
        conditions = sum(len(g['conditions']) for t in policy['definition']['tags'] for g in t['conditions']['groups'])
        if count > MAX_RECORDS or count * conditions > MAX_EVALUATIONS:
            raise Failure(422, '本地标签试算最多500条输入、200000次条件求值；请明确拆分固定版本，没有截断执行。')
        return dict(sources=sources, policy=policy, identity_fields=keys)

    def prepare(self, db, workspace, payload):
        self.execution(db, workspace, payload)
        return payload['profile_input_versions'] + [payload['tag_rule_version']]

    def calculate(self, execution, check):
        sources, policy, keys = execution['sources'], execution['policy'], execution['identity_fields']
        groups, rejected, duplicate_count = {}, [], 0
        for source in sources:
            for record in source['records']:
                check()
                cells = {c['field_id']: c['cell'] for c in record['cells']}
                reference = dict(source_version=source['version'], record_id=record['record_id'], source_position=record['source_position'])
                if any(cells[k]['state'] != 'known' for k in keys):
                    rejected.append(dict(reason='共同唯一键缺失，不能确定消费者身份。', sources=[reference], original_record=record))
                    continue
                identity = tuple(cells[k]['value'] for k in keys)
                groups.setdefault(identity, []).append((record, reference))
        fields = copy.deepcopy(sources[0]['snapshot']['fields'])
        ids = {f['id'] for f in fields}; tag_fields = {}
        for index, tag in enumerate(policy['definition']['tags']):
            identifier = 'tag:' + tag['key']
            if len(identifier) > 100 or identifier in ids:
                identifier = 'tag:' + digest(tag['key'])
            while identifier in ids:
                identifier = 'tag:' + digest(identifier)
            ids.add(identifier); tag_fields[tag['key']] = identifier
            fields.append(dict(id=identifier, label=tag['label'], type='boolean', required=False, sensitivity='ordinary'))
        records, evidence, unknown_count, evidence_bytes = [], [], 0, 0
        for identity, entries in groups.items():
            check()
            distinct = {encode([(c['field_id'], *value_signature(c['cell'])) for c in r['cells']]) for r, _ in entries}
            if len(distinct) != 1:
                rejected.append(dict(reason='同一消费者身份存在冲突事实，整组隔离；没有任挑一份。', identity=list(identity), sources=[ref for _, ref in entries], original_records=[r for r, _ in entries]))
                continue
            duplicate_count += len(entries) - 1
            original = copy.deepcopy(entries[0][0]); cells = {c['field_id']: c['cell'] for c in original['cells']}
            outcomes = []
            for tag in policy['definition']['tags']:
                check(); group_values, details = [], []
                for group in tag['conditions']['groups']:
                    conditions = []
                    for rule in group['conditions']:
                        cell = cells[rule['field']]; value, reason = evaluate(rule, cell)
                        detail=dict(condition=rule, observed=cell, value=value, reason=reason)
                        evidence_bytes += len(encode(detail).encode())
                        if evidence_bytes > MAX_EVIDENCE_BYTES:
                            raise Failure(422, '标签逐条件依据超过本地8MiB上限，整次未发布；请明确拆分资料或规则。')
                        conditions.append(detail)
                    value = combine([c['value'] for c in conditions], group['combine'])
                    details.append(dict(combine=group['combine'], value=value, conditions=conditions));group_values.append(value)
                value = combine(group_values, tag['conditions']['combine'])
                cell = unknown('boolean', '部分条件缺少可判定依据，按三值逻辑保留未知。') if value is None else known('boolean', value, 'calculated', policy['version'])
                original['cells'].append(dict(field_id=tag_fields[tag['key']], cell=cell))
                outcomes.append(dict(key=tag['key'], label=tag['label'], field_id=tag_fields[tag['key']], value=value, combine=tag['conditions']['combine'], groups=details))
            original['record_id'] = str(len(records) + 1)
            original['source_position'] = '消费者来源组 ' + str(len(records) + 1)
            records.append(original); unknown_count += any(t['value'] is None for t in outcomes)
            evidence.append(dict(record_id=original['record_id'], identity=list(identity), sources=[ref for _, ref in entries], tags=outcomes))
        quality = dict(algorithm=ALGORITHM, model_version=None, input_versions=[s['version'] for s in sources], input_snapshots=[{k:s['snapshot'][k] for k in ['version','name','state','input_count','accepted_count','rejected_count']} for s in sources], rule_version=policy['version'], input_record_count=sum(len(s['records']) for s in sources), processed=len(records), unknown=unknown_count, duplicates_ignored=duplicate_count, rejected_record_count=sum(len(r['sources']) for r in rejected), rejected=rejected, rows=evidence)
        if len(encode(quality).encode()) > MAX_EVIDENCE_BYTES:
            raise Failure(422, '标签逐条件依据超过本地8MiB上限，整次未发布；请明确拆分资料或规则。')
        return dict(fields=fields, records=records, quality=quality)

    def publish(self, db, workspace, payload, prepared):
        from .service import Service
        execution = self.execution(db, workspace, payload)
        service = Service(self.store, self.contracts)
        refs = payload['profile_input_versions'] + [payload['tag_rule_version']]
        provenance = service.provenance(db, workspace, refs, payload['tag_rule_version'])
        provenance['gaps'].append('显式类型化规则；未调用标签模型或授予广告许可。')
        quality = prepared['quality']
        artifact = service.artifact(db, workspace, encode(quality).encode(), 'application/json', refs)
        snapshot = dict(workspace_id=workspace, name=execution['sources'][0]['snapshot']['name'][:185] + ' / 消费者标签', kind='tagged_consumer', base_kind='consumer', state='partial' if quality['unknown'] or quality['rejected_record_count'] or any(s['state']=='partial' for s in quality['input_snapshots']) else 'ready', mapping_version=execution['sources'][0]['snapshot']['mapping_version'], fields=prepared['fields'], input_count=dict(state='known',value=quality['input_record_count']), accepted_count=dict(state='known',value=quality['processed']), rejected_count=dict(state='known',value=quality['rejected_record_count']), quality_artifact=artifact, input_versions=refs, provenance=provenance, created_for='analytics', evaluation_only=True)
        wrapper = self.store.put(db, workspace, 'dataset', dict(snapshot=snapshot, records=prepared['records']), origin=self.store.origin(db,workspace,refs[0]['id']))
        snapshot['version'] = wrapper['version'];wrapper['snapshot'] = snapshot
        self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot)
        for record in prepared['records']:
            self.contracts.definition('resources.schema.json','DatasetRecord',record)
        db.execute('UPDATE objects SET body=? WHERE id=?',(encode(wrapper),wrapper['version']['id']))
        result = dict(requirement_id='REQ-003',operation_id='calculateTags',data=dict(tag_snapshot=wrapper['version'],processed=quality['processed'],unknown=quality['unknown'],provenance=provenance))
        self.contracts.definition('marketing.schemas.json','calculateTagsResult',result)
        return result, wrapper['version']
