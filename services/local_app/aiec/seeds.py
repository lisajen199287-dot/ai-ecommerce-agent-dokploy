"""Versioned seed knowledge bases and bounded imports; no advertising grant."""
import json
import datetime
from pathlib import Path

from .access import PolicyAccess
from . import seed_csv
from .service import Service
from .store import Failure, digest, encode, now


def processing_definition():
    return dict(algorithm=seed_csv.ALGORITHM,
        source_sha256={name: digest(Path(__file__).with_name(name).read_bytes()) for name in ['seed_csv.py', 'seeds.py']})


class Seeds:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.service = Service(store, contracts)
        self.access = PolicyAccess(store)

    def initialize(self):
        with self.store.connection() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS seed_uploads(workspace TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS seed_artifacts(workspace TEXT NOT NULL,id TEXT NOT NULL,PRIMARY KEY(workspace,id));
                CREATE TABLE IF NOT EXISTS seed_attempts(workspace TEXT NOT NULL,job TEXT NOT NULL,body TEXT NOT NULL,PRIMARY KEY(workspace,job));
            ''')
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                w = workspace['id']
                key = 'seed_processor:' + w
                previous = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                ref = json.loads(previous[0]) if previous else None
                if not ref or self.store.object(db, w, ref['id'], 'seed_processor', ref)[0]['definition'] != processing_definition():
                    value = self.store.put(db, w, 'seed_processor', dict(definition=processing_definition(), created_at=now()))
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, encode(value['version'])))

    def guard(self, db, actor, w):
        return self.access.guard(db, actor, w, 'policy.read')['authority_version']

    def processor(self, db, w):
        row = db.execute('SELECT value FROM settings WHERE key=?', ('seed_processor:' + w,)).fetchone()
        if not row:
            raise Failure(503, '种子解析环境尚未登记。', 'capability_unverified')
        ref = json.loads(row[0])
        value, _ = self.store.object(db, w, ref['id'], 'seed_processor', ref)
        if value['definition'] != processing_definition():
            raise Failure(409, '种子解析实现已改变，请重新核对环境和输入。', 'version_conflict')
        return value

    def setup(self, db, actor, w):
        return dict(usage_policy_ref=self.guard(db, actor, w), processing_version=self.processor(db, w)['version'],
            format='UTF-8 CSV', maximum_bytes=1024 * 1024, maximum_rows=500,
            purpose='analytics', evaluation_only=True, advertising_eligibility='unverified')

    def lineage(self, db, actor, w, refs, seen=None):
        self.guard(db, actor, w)
        validated, seen = seen, set() if seen is None else set(seen)
        pending = list(refs)
        while pending:
            ref = pending.pop()
            key = encode(ref)
            if key in seen:
                continue
            if len(seen) >= 100:
                raise Failure(422, '种子来源链超过本地核对上限。')
            seen.add(key)
            value, content = self.store.object(db, w, ref['id'], version=ref)
            if content is not None and digest(content) != ref['sha256']:
                raise Failure(409, '种子附件的实际字节与固定摘要不同。', 'version_conflict')
            if content is not None:
                if value.get('download_state') != 'ready':
                    raise Failure(409, '种子依据附件当前不可读取。', 'version_conflict')
                if value.get('expires_at'):
                    try:
                        expires = datetime.datetime.fromisoformat(value['expires_at'])
                        if expires.tzinfo is None or expires <= datetime.datetime.now(datetime.timezone.utc):
                            raise ValueError('expired')
                    except (ValueError, TypeError):
                        raise Failure(409, '种子依据附件已到期或期限未核验。', 'version_conflict') from None
            if self.store.origin(db, w, ref['id']) not in ['fictional', 'vendor_sample', 'vendor_test_api', 'first_party', 'unverified_upload']:
                raise Failure(403, '当前种子、文件或依据来源不可用于本地分析。', 'policy_unconfirmed')
            pending.extend(value.get('source_versions', []))
            pending.extend(value.get('input_versions', []))
            pending.extend(i['version'] for i in value.get('provenance', {}).get('inputs', []))
            for name in ['usage_policy_ref', 'knowledge_base_version', 'mapping_version', 'processing_version']:
                if name in value:
                    pending.append(value[name])
            if 'file' in value:
                pending.append(value['file']['version'])
        if validated is not None:
            validated.update(seen)
        return seen

    def validate_base(self, db, actor, w, payload):
        self.contracts.definition('local-seeds.schema.json', 'KnowledgeBaseCreate', payload)
        authority = self.guard(db, actor, w)
        self.store.object(db, w, payload['usage_policy_ref']['id'], 'authority', payload['usage_policy_ref'])
        if authority != payload['usage_policy_ref']:
            raise Failure(409, '种子知识库的用途依据与当前本机配置不同。', 'version_conflict')
        if not payload['name'].strip() or not payload['consumer_namespace'].strip():
            raise Failure(422, '知识库名称和消费者命名空间不能为空。')
        try:
            for value in [payload['name'], payload['consumer_namespace'], *payload['identity_fields']]:
                if '\0' in value:
                    raise ValueError('NUL')
                value.encode('utf-8')
        except (ValueError, UnicodeError):
            raise Failure(422, '知识库资料不能含NUL或无效Unicode。') from None
        return authority

    def create_base(self, db, actor, w, payload):
        self.validate_base(db, actor, w, payload)
        value = self.store.put(db, w, 'seed_knowledge_base', dict(payload, created_at=now(),
            purpose='analytics', evaluation_only=True, advertising_eligibility='unverified'))
        self.contracts.definition('local-seeds.schema.json', 'KnowledgeBase', value)
        return value

    def base(self, db, actor, w, ref):
        self.lineage(db, actor, w, [ref])
        return self.store.object(db, w, ref['id'], 'seed_knowledge_base', ref)[0]

    def list_bases(self, db, actor, w, limit=20, cursor=None):
        self.guard(db, actor, w)
        ids = [r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='seed_knowledge_base' ORDER BY created DESC,id DESC", (w,))]
        snapshot = dict(id=w, revision=1, sha256=digest(ids))
        page = self.store.page(db, actor, w, encode(dict(scope='seed_knowledge_bases', limit=limit)), ids, snapshot, limit, cursor)
        page['items'] = [self.base(db, actor, w, self.store.object(db, w, identifier, 'seed_knowledge_base')[0]['version']) for identifier in page['items']]
        return page

    def upload(self, db, actor, w, content):
        self.guard(db, actor, w)
        seed_csv.validate_bytes(content)
        value = self.service.artifact(db, w, content, 'text/csv', origin=self.store.upload_origin(content))
        db.execute('INSERT INTO seed_uploads VALUES(?,?)', (w, value['version']['id']))
        db.execute('INSERT INTO seed_artifacts VALUES(?,?)', (w, value['version']['id']))
        return value

    def artifact_access(self, db, actor, w, value):
        if db.execute('SELECT 1 FROM seed_artifacts WHERE workspace=? AND id=?', (w, value['version']['id'])).fetchone():
            self.lineage(db, actor, w, [value['version']])

    def prepare(self, db, actor, w, payload):
        self.contracts.input('importSeeds', payload)
        if payload.get('calculation_mode', 'business') != 'evaluation' or payload.get('purpose', 'advertising') != 'analytics':
            raise Failure(403, '种子业务及广告用途尚未核验；请明确使用本机evaluation/analytics分析。', 'policy_unconfirmed')
        authority = self.guard(db, actor, w)
        self.store.object(db, w, payload['usage_policy_ref']['id'], 'authority', payload['usage_policy_ref'])
        if payload['usage_policy_ref'] != authority:
            raise Failure(409, '种子导入用途依据已改变。', 'version_conflict')
        kb = self.base(db, actor, w, payload['knowledge_base_version'])
        if kb['usage_policy_ref'] != authority:
            raise Failure(409, '目标知识库与导入的用途依据不同。', 'version_conflict')
        mapping = self.service.policy_ref(db, w, payload['mapping_version'], 'field_mapping')
        definition = mapping['definition']
        if definition['dataset_kind'] != 'consumer' or definition['identity_fields'] != kb['identity_fields']:
            raise Failure(422, '种子映射须为消费者类型，身份字段及顺序须与目标知识库一致。')
        if any(f['target']['type'] != 'identifier' for f in definition['fields'] if f['target']['id'] in kb['identity_fields']):
            raise Failure(422, '种子身份字段必须使用identifier类型。')
        file, content = self.store.object(db, w, payload['file']['version']['id'], 'artifact', payload['file']['version'])
        if file != payload['file'] or file['media_type'] != 'text/csv' or file['byte_length'] != len(content or b''):
            raise Failure(409, '文件引用与实际种子附件不同。', 'version_conflict')
        if not db.execute('SELECT 1 FROM seed_uploads WHERE workspace=? AND id=?', (w, file['version']['id'])).fetchone():
            raise Failure(422, '请以seed用途上传原始CSV，再提交导入。')
        processor = self.processor(db, w)
        if payload.get('processing_version', processor['version']) != processor['version']:
            raise Failure(409, '解析版本已改变，请核对后重新提交。', 'version_conflict')
        refs = [file['version'], payload['mapping_version'], authority, kb['version'], processor['version']]
        self.lineage(db, actor, w, refs)
        return dict(file=file, content=content, mapping=mapping, knowledge_base=kb, processor=processor, refs=refs)

    def begin(self, db, actor, w, job, payload):
        context = self.prepare(db, actor, w, payload)
        prior = db.execute('SELECT body FROM seed_attempts WHERE workspace=? AND job=?', (w, job)).fetchone()
        history = []
        if prior:
            old = json.loads(prior[0])
            history = old.get('previous_runs', []) + [{k: v for k, v in old.items() if k != 'previous_runs'}]
            if len(history) > 10:
                raise Failure(409, '种子任务恢复次数过多，请显式创建重试任务。', 'version_conflict')
        value = dict(job_id=job, input_versions=context['refs'], state='running', started_at=now(),
            report=None, previous_runs=history)
        db.execute('INSERT OR REPLACE INTO seed_attempts VALUES(?,?,?)', (w, job, encode(value)))
        return context

    def calculate(self, context, check):
        value = seed_csv.parse(context['content'], context['mapping']['definition'], check)
        value['input_versions'] = context['refs']
        return value

    def record(self, db, actor, w, job, payload, prepared):
        context = self.prepare(db, actor, w, payload)
        self.contracts.definition('local-seeds.schema.json', 'ParseReport', prepared)
        if context['refs'] != prepared['input_versions']:
            raise Failure(409, '种子解析依据已改变。', 'version_conflict')
        attempt = self.attempt(db, actor, w, job)
        report = self.service.artifact(db, w, encode(prepared).encode(), 'application/json',
            context['refs'], self.store.origin(db, w, context['file']['version']['id']))
        db.execute('INSERT INTO seed_artifacts VALUES(?,?)', (w, report['version']['id']))
        attempt['report'] = report
        db.execute('UPDATE seed_attempts SET body=? WHERE workspace=? AND job=?', (encode(attempt), w, job))

    def state(self, db, w, job, state):
        row = db.execute('SELECT body FROM seed_attempts WHERE workspace=? AND job=?', (w, job)).fetchone()
        if row:
            value = json.loads(row[0])
            value.update(state=state, finished_at=now())
            db.execute('UPDATE seed_attempts SET body=? WHERE workspace=? AND job=?', (encode(value), w, job))

    def attempt(self, db, actor, w, job):
        row = db.execute('SELECT body FROM seed_attempts WHERE workspace=? AND job=?', (w, job)).fetchone()
        if not row:
            raise Failure(404, '该种子任务尚无处理记录。', 'not_found')
        value = json.loads(row[0])
        self.lineage(db, actor, w, value['input_versions'])
        for run in [value, *value.get('previous_runs', [])]:
            if run.get('report'):
                self.lineage(db, actor, w, [run['report']['version']])
        return value

    def publish(self, db, actor, w, job, payload, prepared):
        context = self.prepare(db, actor, w, payload)
        attempt = self.attempt(db, actor, w, job)
        if context['refs'] != prepared['input_versions'] or not attempt['report']:
            raise Failure(409, '种子结果与固定解析依据不同。', 'version_conflict')
        _, report = self.store.object(db, w, attempt['report']['version']['id'], 'artifact', attempt['report']['version'])
        if json.loads(report) != prepared:
            raise Failure(409, '种子账本与待保存集合不同。', 'version_conflict')
        # Recompute the bounded deterministic parse while the publication transaction fixes
        # current access and inputs. A corrupt intermediate cannot create invented identities.
        expected = seed_csv.parse(context['content'], context['mapping']['definition'], lambda: None)
        expected['input_versions'] = context['refs']
        if prepared != expected:
            raise Failure(502, '种子处理记录与固定原文件的完整解析不同，未写入知识库。', 'internal_error')
        if not prepared['valid']:
            raise Failure(422, '没有有效种子，未写入知识库；可核对处理账本后重新提交。')
        provenance = self.service.provenance(db, w, context['refs'] + [attempt['report']['version']])
        provenance['gaps'] += ['种子有效仅表示标识可解析，不证明真实高价值、成交或广告用途许可。']
        kb = context['knowledge_base']
        value = self.store.put(db, w, 'seed_collection', dict(job_id=job, knowledge_base_version=kb['version'],
            consumer_namespace=kb['consumer_namespace'], identity_fields=kb['identity_fields'],
            file=context['file'], mapping_version=payload['mapping_version'], usage_policy_ref=payload['usage_policy_ref'],
            processing_version=context['processor']['version'], processing_definition=context['processor']['definition'],
            identities=prepared['identities'], exclusion_identities=prepared['exclusion_identities'],
            valid=prepared['valid'], duplicates=prepared['duplicates'], rejected=prepared['rejected'],
            validation_artifact=attempt['report'], input_versions=context['refs'], provenance=provenance,
            created_at=now(), evaluation_only=True, advertising_eligibility='unverified'),
            origin=self.store.origin(db, w, context['file']['version']['id']))
        result = dict(requirement_id='REQ-007', operation_id='importSeeds', data=dict(seed_version=value['version'],
            valid=prepared['valid'], duplicates=prepared['duplicates'], rejected=prepared['rejected'],
            error_artifact=attempt['report'], provenance=provenance))
        self.contracts.definition('marketing.schemas.json', 'importSeedsResult', result)
        self.state(db, w, job, 'succeeded')
        return result, value['version']

    def read(self, db, actor, w, identifier, seen=None):
        value = self.store.object(db, w, identifier, 'seed_collection')[0]
        self.lineage(db, actor, w, [value['version']], seen)
        return value

    def imports(self, db, actor, w, ref, limit=20, cursor=None):
        self.base(db, actor, w, ref)
        all_ids = [r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='seed_collection' AND json_extract(body,'$.knowledge_base_version.id')=? ORDER BY created DESC,id DESC", (w, ref['id']))]
        ids, cache, unavailable = [], set(), False
        for identifier in all_ids:
            try:
                self.read(db, actor, w, identifier, cache)
                ids.append(identifier)
            except Failure as error:
                if error.status not in [403, 404, 409]:
                    raise
                unavailable = True
        snapshot = dict(id=ref['id'], revision=1, sha256=digest(ids))
        page = self.store.page(db, actor, w, encode(dict(scope='seed_imports', knowledge_base=ref, limit=limit)), ids, snapshot, limit, cursor)
        items = []
        for identifier in page['items']:
            try:
                value = self.read(db, actor, w, identifier)
                items.append({k: v for k, v in value.items() if k in ['version', 'knowledge_base_version', 'created_at', 'valid', 'duplicates', 'rejected', 'consumer_namespace', 'evaluation_only', 'advertising_eligibility']})
            except Failure as error:
                if error.status not in [403, 404, 409]:
                    raise
                unavailable = True
        page.update(items=items, unavailable_history=unavailable)
        return page
