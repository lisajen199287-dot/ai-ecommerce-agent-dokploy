"""Maintained, immutable consumer/tag knowledge imported from computed facts."""
import json
import uuid
from datetime import datetime, timezone
from .access import PolicyAccess
from .service import Service
from .store import Failure, digest, encode, now, uid
from .tagging import validate_tag_policy


class TagKnowledge:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.access, self.service = PolicyAccess(store), Service(store, contracts)

    def initialize(self):
        with self.store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS tag_knowledge_heads(workspace TEXT NOT NULL,id TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,id))')

    def guard(self, db, actor, w, write=False):
        return self.access.guard(db, actor, w, 'policy.prepare' if write else 'policy.read')

    def lineage(self, db, w, refs):
        self.access.authority(db, w)
        pending, seen = list(refs), set()
        while pending:
            ref = pending.pop()
            if encode(ref) in seen:
                continue
            if len(seen) >= 200:
                raise Failure(422, '标签知识来源链超过本机核对上限。')
            seen.add(encode(ref))
            value, content = self.store.object(db, w, ref['id'], version=ref)
            if self.store.origin(db, w, ref['id']) not in ['fictional','vendor_sample','vendor_test_api','first_party','unverified_upload']:
                raise Failure(403, '标签知识或上游资料当前不可用于本机分析。', 'policy_unconfirmed')
            if content is not None:
                if digest(content) != ref['sha256'] or value.get('download_state') != 'ready':
                    raise Failure(409, '知识来源附件摘要或可读状态不同。', 'version_conflict')
                if value.get('expires_at'):
                    try:
                        expires = datetime.fromisoformat(value['expires_at'])
                        if expires.tzinfo is None or expires <= datetime.now(timezone.utc):
                            raise ValueError()
                    except (ValueError, TypeError):
                        raise Failure(403, '标签知识来源附件已到期或期限无效。', 'policy_unconfirmed') from None
            else:
                canonical = {k:v for k,v in value.items() if k != 'version'}
                if 'snapshot' in value:
                    canonical['snapshot'] = {k:v for k,v in value['snapshot'].items() if k != 'version'}
                if digest(canonical) != ref['sha256']:
                    raise Failure(409, '标签知识来源内容摘要不同。', 'version_conflict')
            pending.extend(value.get('source_versions', []))
            pending.extend(value.get('input_versions', []))
            pending.extend(x['version'] for x in value.get('provenance', {}).get('inputs', []))
            if 'snapshot' in value:
                snapshot = value['snapshot']
                if snapshot['state'] == 'quarantined':
                    raise Failure(403, '隔离资料不能用于标签知识。', 'policy_unconfirmed')
                pending.extend(snapshot['input_versions'])
                pending.extend([snapshot['mapping_version'], snapshot['quality_artifact']['version']])

    def source(self, db, w, ref):
        self.lineage(db, w, [ref])
        value, _ = self.store.object(db, w, ref['id'], 'dataset', ref)
        snapshot = value['snapshot']
        if snapshot['kind'] != 'tagged_consumer' or snapshot['base_kind'] != 'consumer':
            raise Failure(422, '请导入已计算的消费者标签固定版本。')
        if len(value['records']) > 500 or len(encode(value).encode()) > 8*1024*1024:
            raise Failure(422, '本机标签知识每版最多500条、8MiB，没有截断导入。')
        rule_ref = snapshot['provenance']['rule_version']
        rule = self.service.policy_ref(db, w, rule_ref, 'tagging')
        validate_tag_policy(rule['definition'])
        _, content = self.store.object(db, w, snapshot['quality_artifact']['version']['id'], 'artifact', snapshot['quality_artifact']['version'])
        try:
            quality = json.loads(content)
            if quality['algorithm'] not in ['typed-cell-tag-rules-v1','typed-cell-tag-rules-v2']:
                raise ValueError()
        except (ValueError, TypeError, KeyError):
            raise Failure(422, '标签知识需要可核对的逐标签计算依据。') from None
        definitions = rule['definition']['tags']
        fields = snapshot['fields'][-len(definitions):]
        if len(fields) != len(definitions) or any(f['type'] != 'boolean' or f['label'] != t['label'] for f,t in zip(fields,definitions)):
            raise Failure(409, '标签字段与固定规则不对应。', 'version_conflict')
        catalogue = []
        for definition, field in zip(definitions, fields):
            counts = dict(matched=0, unmatched=0, unknown=0)
            for record in value['records']:
                cell = next(c['cell'] for c in record['cells'] if c['field_id'] == field['id'])
                counts['unknown' if cell['state'] != 'known' else 'matched' if cell['value'] else 'unmatched'] += 1
            catalogue.append(dict(key=definition['key'], label=definition['label'], field_id=field['id'], conditions=definition['conditions'], counts=counts))
        mapping = self.service.policy_ref(db, w, snapshot['mapping_version'], 'field_mapping')
        return value, rule, catalogue, mapping['definition']['identity_fields']

    def head(self, db, w, identifier):
        row = db.execute('SELECT body FROM tag_knowledge_heads WHERE workspace=? AND id=?', (w,identifier)).fetchone()
        if not row:
            raise Failure(404, '标签知识库不可访问。', 'not_found')
        head = json.loads(row[0])
        if digest({k:v for k,v in head.items() if k != 'version'}) != head['version']['sha256']:
            raise Failure(409, '标签知识库维护记录摘要不同。', 'version_conflict')
        return head

    @staticmethod
    def stamp(head, old=None):
        head['version'] = dict(id=old['version']['id'] if old else uid(), revision=old['version']['revision']+1 if old else 1, sha256=digest(head))
        return head

    def write(self, db, actor, w, identifier, payload):
        self.guard(db, actor, w, True)
        self.contracts.definition('local-tag-knowledge.schema.json', 'Write', payload)
        try:
            if str(uuid.UUID(identifier)) != identifier or not payload['name'].strip():
                raise ValueError()
        except (ValueError, AttributeError):
            raise Failure(422, '知识库需要有效标识和非空名称。') from None
        if any('\0' in payload[k] for k in ['name','description']):
            raise Failure(422, '知识库名称和说明不能含NUL。')
        row = db.execute('SELECT 1 FROM tag_knowledge_heads WHERE workspace=? AND id=?',(w,identifier)).fetchone()
        head = self.head(db,w,identifier) if row else None
        if (head['current_version'] if head else None) != payload['expected_version'] or head and head['archived']:
            raise Failure(409, '知识库已有新版本或已归档，请刷新后核对。', 'version_conflict')
        source, rule, catalogue, keys = self.source(db,w,payload['snapshot_version'])
        refs = [source['version'],rule['version']]
        value = self.store.put(db,w,'tag_knowledge',dict(knowledge_id=identifier,name=payload['name'].strip(),description=payload['description'],snapshot_version=source['version'],tag_rule_version=rule['version'],catalogue=catalogue,identity_fields=keys,consumer_count=len(source['records']),source_versions=refs,provenance=self.service.provenance(db,w,refs,rule['version']),created_at=now(),created_by=actor,evaluation_only=True,purpose='analytics'),origin=self.store.origin(db,w,source['version']['id']),revision=head['current_version']['revision']+1 if head else 1)
        updated = self.stamp(dict(id=identifier,current_version=value['version'],archived=False),head)
        db.execute('INSERT OR REPLACE INTO tag_knowledge_heads VALUES(?,?,?)',(w,identifier,encode(updated)))
        return dict(knowledge=value,head=updated)

    def read(self, db, w, ref, current=False):
        value, _ = self.store.object(db,w,ref['id'],'tag_knowledge',ref)
        self.lineage(db,w,[ref])
        head = self.head(db,w,value['knowledge_id'])
        if current and (head['archived'] or head['current_version'] != ref):
            raise Failure(409, '标签知识已维护为新版本或已归档，请明确选择当前版本。', 'version_conflict')
        return dict(knowledge=value,head=head)

    def listing(self, db, actor, w, limit, cursor):
        self.guard(db,actor,w)
        refs = [json.loads(r[0])['current_version'] for r in db.execute('SELECT body FROM tag_knowledge_heads WHERE workspace=? ORDER BY id',(w,))]
        page = self.store.page(db,actor,w,'tag_knowledge',refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor)
        page['items'] = [self.read(db,w,ref) for ref in page['items']]
        return page

    def maintain(self, db, actor, w, identifier, payload):
        self.guard(db,actor,w,True)
        self.contracts.definition('local-tag-knowledge.schema.json','Maintain',payload)
        old = self.head(db,w,identifier)
        if old['version'] != payload['expected_head']:
            raise Failure(409, '知识库维护状态已改变，请刷新后核对。', 'version_conflict')
        self.read(db,w,old['current_version'])
        updated = self.stamp(dict(id=identifier,current_version=old['current_version'],archived=payload['archived']),old)
        db.execute('UPDATE tag_knowledge_heads SET body=? WHERE workspace=? AND id=?',(encode(updated),w,identifier))
        return dict(knowledge=self.read(db,w,old['current_version'])['knowledge'],head=updated)

    def retrieve(self, db, actor, w, ref, query, limit, cursor):
        self.guard(db,actor,w)
        value = self.read(db,w,ref,current=True)['knowledge']
        source, _, _, _ = self.source(db,w,value['snapshot_version'])
        text = query.strip().casefold()
        catalogue = [tag for tag in value['catalogue'] if text in (tag['key']+' '+tag['label']).casefold()]
        fields = {tag['field_id'] for tag in catalogue}
        items = [dict(record=row,tags=[dict(key=tag['key'],label=tag['label'],cell=next(c['cell'] for c in row['cells'] if c['field_id']==tag['field_id'])) for tag in catalogue]) for row in source['records'] if not text or fields]
        page = self.store.page(db,actor,w,encode(dict(resource='tag_knowledge_retrieval',version=ref,query=query,limit=limit)),items,ref,limit,cursor)
        return dict(knowledge_version=ref,catalogue=catalogue,identity_fields=value['identity_fields'],provenance=value['provenance'],**page)

    def profile_source(self, db, w, ref, tag_versions):
        value = self.read(db,w,ref,current=True)['knowledge']
        if tag_versions != [value['snapshot_version']]:
            raise Failure(422, '画像标签输入须与所选知识库固定导入版本完全一致。')
        return value

    def guard_dependencies(self, db, actor, w, refs):
        if not db.execute("SELECT 1 FROM objects WHERE workspace=? AND kind='tag_knowledge' LIMIT 1",(w,)).fetchone():
            return
        pending, seen = list(refs), set()
        while pending:
            ref = pending.pop()
            if encode(ref) in seen:continue
            seen.add(encode(ref))
            row=db.execute('SELECT kind,body FROM objects WHERE workspace=? AND id=?',(w,ref['id'])).fetchone()
            if not row:continue
            if row['kind']=='tag_knowledge':
                self.guard(db,actor,w);self.read(db,w,ref)
                continue
            value=json.loads(row['body'])
            pending.extend(value.get('source_versions',[]))
            pending.extend(value.get('input_versions',[]))
            pending.extend(x['version'] for x in value.get('provenance',{}).get('inputs',[]))
            if 'snapshot' in value:pending.extend(value['snapshot']['input_versions'])
