"""Reusable audience definitions and bounded, version-bound observed analysis."""
import copy
import json
from .conditions import validate_rule_set, validate_rule_fields, evaluate, combine
from .pipeline import unknown
from .store import Failure, encode, now
from .service import Service

MAX_RECORDS = 500
MAX_INPUT_BYTES = 8 * 1024 * 1024
MAX_EVIDENCE_BYTES = 8 * 1024 * 1024


def analysis_context(payload):
    mode, purpose = payload['calculation_mode'], payload['purpose']
    if mode == 'business' and purpose != 'advertising' or mode == 'evaluation' and purpose != 'analytics':
        raise Failure(403, '正式圈选固定为advertising；显式本地试算固定为analytics，不能以用途声明放宽。', 'policy_unconfirmed')
    if mode == 'business':
        raise Failure(403, '当前本机尚无可核验的广告来源用途和逐消费者许可；正式广告圈选未开放。请另行明确选择本地分析试算。', 'policy_unconfirmed')


class Audiences:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.service = Service(store, contracts)

    def source(self, db, workspace, ref):
        source, _ = self.store.object(db, workspace, ref['id'], 'dataset', ref)
        snapshot = source['snapshot']
        if snapshot['kind'] != 'profile' or snapshot['base_kind'] != 'consumer' or snapshot['state'] == 'quarantined':
            raise Failure(422, '先选择可用的消费者画像固定版本，不能把原始资料或标签直接当画像。')
        artifact = snapshot['quality_artifact']['version']
        _, content = self.store.object(db, workspace, artifact['id'], 'artifact', artifact)
        if len(source['records']) > MAX_RECORDS or len(encode(source['records']).encode()) + len(content) > MAX_INPUT_BYTES:
            raise Failure(422, '本地圈选最多500条画像输入，输入及上游依据合计8MiB；没有截断。')
        try:
            quality = json.loads(content)
        except (ValueError, TypeError):
            raise Failure(422, '画像依据不是可读取的固定JSON。') from None
        if quality.get('algorithm') not in ['typed-observed-profile-v1','typed-observed-profile-v2','member-profile-v1'] or not quality.get('consumer_namespace'):
            raise Failure(422, '当前生产者尚无可核对的消费者命名空间和画像依据。')
        mapping, _ = self.store.object(db, workspace, snapshot['mapping_version']['id'], 'policy', snapshot['mapping_version'])
        keys = mapping['definition']['identity_fields']
        fields = {f['id']:f for f in snapshot['fields']}
        if not keys or any(k not in fields or fields[k]['type'] != 'identifier' for k in keys):
            raise Failure(422, '画像需要原样保留的消费者共同唯一键。')
        for record in source['records']:
            ids = [c['field_id'] for c in record['cells']]
            if len(set(ids)) != len(ids) or any(c['field_id'] not in fields or c['cell']['type'] != fields[c['field_id']]['type'] for c in record['cells']):
                raise Failure(422, '画像记录字段与已保存的字段类型不一致。')
        return source, quality, keys

    def head(self, db, workspace, identifier):
        row = db.execute('SELECT body FROM audiences WHERE workspace=? AND id=?', (workspace, identifier)).fetchone()
        return json.loads(row['body']) if row else None

    def definition(self, db, workspace, ref, current=False):
        value, _ = self.store.object(db, workspace, ref['id'], 'audience_definition', ref)
        if current:
            head = self.head(db, workspace, value['audience_id'])
            if not head or head['version'] != ref:
                raise Failure(409, '受众规则已有新版本；先核对当前草稿和最新固定版本。', 'version_conflict')
        return value

    def save(self, db, actor, workspace, identifier, payload):
        analysis_context(payload)
        self.contracts.definition('common.schema.json', 'Id', identifier)
        if not identifier.strip() or len(identifier) > 200 or not payload['name'].strip():
            raise Failure(422, '受众标识和名称需要明确内容。')
        head = self.head(db, workspace, identifier)
        if (head['version'] if head else None) != payload['expected_version']:
            raise Failure(409, '规则版本已改变；首次保存须无旧版本，修改须引用最新版本。', 'version_conflict')
        if not head and db.execute('SELECT count(*) FROM audiences WHERE workspace=?', (workspace,)).fetchone()[0] >= 50:
            raise Failure(422, '每个本地经营空间最多50组受众规则。')
        source, quality, keys = self.source(db, workspace, payload['profile_version'])
        validate_rule_set(payload['rules']); validate_rule_fields(payload['rules'], source['snapshot']['fields'])
        value = self.store.put(db, workspace, 'audience_definition', dict(
            audience_id=identifier, sequence=head['sequence'] + 1 if head else 1,
            previous_version=head['version'] if head else None, name=payload['name'], rules=payload['rules'],
            profile_version=payload['profile_version'], fields=source['snapshot']['fields'],
            identity_fields=keys, consumer_namespace=quality['consumer_namespace'],
            calculation_mode='evaluation', purpose='analytics', evaluation_only=True,
            created_at=now(), created_by=actor))
        self.contracts.definition('resources.schema.json', 'AudienceDefinition', value)
        pointer = dict(version=value['version'], sequence=value['sequence'])
        db.execute('INSERT INTO audiences VALUES(?,?,?) ON CONFLICT(workspace,id) DO UPDATE SET body=excluded.body', (workspace, identifier, encode(pointer)))
        result = dict(audience_version=value['version'])
        self.contracts.definition('auxiliary.schemas.json', 'saveAudienceResult', result)
        return result

    def execution(self, db, workspace, payload, current=True):
        analysis_context(payload)
        rule = self.definition(db, workspace, payload['audience_version'], current)
        if rule['purpose'] != payload['purpose'] or rule['calculation_mode'] != payload['calculation_mode']:
            raise Failure(403, '圈选用途与固定规则上下文不一致，不能改用途重放。', 'policy_unconfirmed')
        source, quality, keys = self.source(db, workspace, rule['profile_version'])
        if rule['fields'] != source['snapshot']['fields'] or rule['identity_fields'] != keys or rule['consumer_namespace'] != quality['consumer_namespace']:
            raise Failure(409, '画像身份、命名空间或字段与规则保存时不同。', 'version_conflict')
        validate_rule_set(rule['rules']); validate_rule_fields(rule['rules'], rule['fields'])
        return rule, source, quality

    def preview(self, db, workspace, payload):
        rule, source, parent = self.execution(db, workspace, payload)
        keys = rule['identity_fields']; grouped = {}; rejected = []
        for record in source['records']:
            cells = {c['field_id']:c['cell'] for c in record['cells']}
            identity = tuple(cells[k]['value'] for k in keys) if all(k in cells and cells[k]['state'] == 'known' for k in keys) else None
            if identity is None:
                rejected.append(dict(identity=None, record_ids=[record['record_id']], reason='消费者共同唯一键缺失，没有生成身份。'))
            else:
                grouped.setdefault(identity, []).append(record)
        selected, rows, duplicates, rejected_records, evidence_bytes = [], [], 0, sum(len(r['record_ids']) for r in rejected), 0
        for identity, records in grouped.items():
            signature = lambda r:encode([(c['field_id'],c['cell']['type'],c['cell']['state'],c['cell']['value']) for c in r['cells']])
            if len({signature(r) for r in records}) > 1:
                rejected.append(dict(identity=list(identity), record_ids=[r['record_id'] for r in records], reason='同一消费者有冲突画像，整组未圈选。'))
                rejected_records += len(records); continue
            duplicates += len(records) - 1
            record = records[0]; cells = {c['field_id']:c['cell'] for c in record['cells']}; groups = []
            for group in rule['rules']['groups']:
                conditions = []
                for condition in group['conditions']:
                    field = next(f for f in rule['fields'] if f['id'] == condition['field'])
                    cell = cells.get(condition['field'], unknown(field['type'], '此画像没有该字段观察值。'))
                    truth, reason = evaluate(condition, cell)
                    conditions.append(dict(condition=condition, observed=cell, value=truth, reason=reason))
                groups.append(dict(combine=group['combine'], value=combine([c['value'] for c in conditions], group['combine']), conditions=conditions))
            truth = combine([g['value'] for g in groups], rule['rules']['combine'])
            entry = dict(identity=list(identity), record_id=record['record_id'], source_record_ids=[r['record_id'] for r in records], value=truth,
                disposition='matched' if truth is True else 'unmatched' if truth is False else 'unknown',
                combine=rule['rules']['combine'], groups=groups, advertising_eligibility='unverified')
            evidence_bytes += len(encode(entry).encode())
            if evidence_bytes > MAX_EVIDENCE_BYTES:
                raise Failure(422, '圈选逐条件依据超过本地8MiB，整次未发布，没有截断。')
            rows.append(entry)
            if truth is True:
                selected.append(copy.deepcopy(record))
        matched = len(selected); unknowns = sum(r['value'] is None for r in rows)
        quality = dict(algorithm='typed-audience-conditions-v1', audience_version=rule['version'], profile_version=rule['profile_version'],
            consumer_namespace=rule['consumer_namespace'], identity_fields=keys, profile_name=source['snapshot']['name'],
            profile_state=source['snapshot']['state'], profile_processed_at=parent['processed_at'], behavior_data_as_of=parent['behavior_data_as_of'],
            behavior_window=parent['window'], processed_at=now(), purpose='analytics', evaluation_only=True,
            input_count=len(source['records']), matched=matched, unknown=unknowns, unmatched=sum(r['value'] is False for r in rows),
            duplicates_ignored=duplicates, rejected_record_count=rejected_records, rejected=rejected, rows=rows,
            advertising_check=dict(state='not_performed', reason='仅执行分析条件；广告来源和逐消费者用途未核验，不能据此输出或投放。'))
        if len(encode(quality).encode()) > MAX_EVIDENCE_BYTES:
            raise Failure(422, '圈选依据超过本地8MiB，整次未发布。')
        refs = [rule['profile_version'], rule['version']]
        artifact = self.service.artifact(db, workspace, encode(quality).encode(), 'application/json', refs)
        provenance = self.service.provenance(db, workspace, refs, rule['version'])
        provenance['gaps'].append('条件命中仅代表固定画像中的分析结果；广告来源用途与逐消费者许可未核验。')
        snapshot = dict(workspace_id=workspace, name=rule['name'] + ' / 分析圈选', kind='audience', base_kind='consumer',
            state='partial' if unknowns or rejected or source['snapshot']['state']=='partial' else 'ready', mapping_version=source['snapshot']['mapping_version'],
            fields=source['snapshot']['fields'], input_count=dict(state='known',value=len(source['records'])),
            accepted_count=dict(state='known',value=matched), rejected_count=dict(state='known',value=rejected_records),
            quality_artifact=artifact, input_versions=refs, provenance=provenance, created_for='analytics', evaluation_only=True)
        wrapper = self.store.put(db, workspace, 'dataset', dict(snapshot=snapshot,records=selected), origin=self.store.origin(db,workspace,rule['profile_version']['id']))
        snapshot['version']=wrapper['version'];wrapper['snapshot']=snapshot
        self.contracts.definition('resources.schema.json','DatasetSnapshot',snapshot)
        for record in selected:self.contracts.definition('resources.schema.json','DatasetRecord',record)
        db.execute('UPDATE objects SET body=? WHERE id=?',(encode(wrapper),wrapper['version']['id']))
        unknown_ad = dict(state='unknown',value=None,reason='本次仅分析试算，尚未核验广告来源用途及逐消费者许可。')
        result=dict(requirement_id='REQ-005',operation_id='previewAudience',data=dict(matched=dict(state='known',value=matched),unknown=dict(state='known',value=unknowns),
            consent_excluded=unknown_ad,eligible=unknown_ad,preview_snapshot=wrapper['version'],provenance=provenance))
        self.contracts.definition('marketing.schemas.json','previewAudienceResult',result)
        return result
