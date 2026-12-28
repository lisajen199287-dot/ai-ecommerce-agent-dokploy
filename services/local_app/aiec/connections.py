"""Durable connection definitions and vendor evidence; credentials never enter public objects."""
import json
from pathlib import Path

from . import shopify, json_records, mysql_records
from .service import Service
from .store import Failure, digest, encode, now

CSV_PROFILE = 'csv_artifact_readonly'


class Connections:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.service = Service(store, contracts)

    def register_local(self, path, workspace=None):
        # Operator-only startup entry. There is intentionally no HTTP credential/path input.
        path = Path(path).absolute()
        values = shopify.credentials(path); values.clear()
        with self.store.transaction() as db:
            context = self.store.context(db)
            workspace = workspace or context['workspaces'][0]['id']
            if workspace != context['workspaces'][0]['id']:
                raise Failure(403, '当前开发店仅授权给指定本地测试经营空间。', 'forbidden')
            row = next((r for r in db.execute('SELECT * FROM credential_bindings WHERE workspace=?', (workspace,))
                if self.profile_name(db, workspace, r) == shopify.PROFILE), None)
            if row:
                if row['path'] != str(path):
                    raise Failure(409, '已登记的凭据位置不同，请先由管理员核对。', 'version_conflict')
                return
            authority = self.store.put(db, workspace, 'network_authority', dict(profile=shopify.PROFILE,
                domain=shopify.DOMAIN, api_path=shopify.API_PATH, scopes=['read_products'],
                environment='development', persistent_test_samples=True, local_approval='user-approved-shopify-readonly-20261030'))
            binding = self.store.put(db, workspace, 'credential_binding', dict(profile=shopify.PROFILE,
                account=shopify.DOMAIN, client_id=shopify.CLIENT_ID, authority=authority['version']))
            fields = [dict(source_field=name, target=dict(id=name, label=name,
                type='identifier' if name in ['store_id', 'product_id', 'variant_id', 'sku'] else 'text',
                required=name in ['store_id', 'product_id', 'variant_id'])) for name in shopify.FIELDS]
            mapping = self.service.policy(db, context['actor'], workspace, dict(name='Shopify商品规格原始字段',
                purpose='analytics', definition=dict(kind='field_mapping', dataset_kind='product', fields=fields,
                    identity_fields=['store_id', 'product_id', 'variant_id'])))['definition']['version']
            db.execute('INSERT INTO credential_bindings VALUES(?,?,?,?,?,1)',
                (binding['version']['id'], workspace, str(path), encode(authority['version']), encode(mapping)))
            self.store.audit(db, context['actor'], workspace, 'credential.register_local', binding['version']['id'])

    def profile_name(self, db, workspace, binding):
        return self.store.object(db, workspace, binding['id'], 'credential_binding')[0]['profile']

    def register_api_local(self, path, workspace=None):
        path = Path(path).absolute()
        private, public = json_records.profile(path); private.clear()
        self.register_records_local(path, public, json_records.PROFILE, 'http', workspace)

    def register_mysql_local(self, path, workspace=None):
        path = Path(path).absolute()
        private, public = mysql_records.profile(path); private.clear()
        self.register_records_local(path, public, mysql_records.PROFILE, 'mysql', workspace)

    def register_records_local(self, path, public, profile, platform, workspace):
        mapping = dict(kind='field_mapping', dataset_kind=public['dataset_kind'],
                       fields=public['fields'], identity_fields=public['identity_fields'])
        self.contracts.definition('resources.schema.json', 'FieldMapping', mapping)
        self.contracts.definition('common.schema.json', 'ExternalRef', public['account'])
        if public['account']['platform'] != platform:
            raise Failure(422, '来源账户平台与已登记的读取协议不一致。')
        from .pipeline import validate_policy
        validate_policy(mapping)
        if (not 1 <= len(public['fields']) <= 40 or any(not f['source_field'].strip()
                or f['source_field'] != f['source_field'].strip() or len(f['source_field']) > 200
                or any(ord(c) < 32 or ord(c) == 127 for c in f['source_field']) for f in public['fields'])):
            raise Failure(422, '来源需登记1至40个非空、有界且不重复的字段。')
        with self.store.transaction() as db:
            context = self.store.context(db);workspace = workspace or context['workspaces'][0]['id']
            if workspace != context['workspaces'][0]['id']:
                raise Failure(403, '当前本机来源仅登记到指定测试经营空间。', 'forbidden')
            for row in db.execute('SELECT * FROM credential_bindings WHERE workspace=?', (workspace,)):
                if row['path'] == str(path):
                    old = self.store.object(db, workspace, row['id'], 'credential_binding')[0]
                    if old.get('profile') != profile or old.get('configuration') != public:
                        raise Failure(409, '来源定义与已登记版本不同，请管理员核对。', 'version_conflict')
                    return
            if len(list(db.execute('SELECT id FROM credential_bindings WHERE workspace=?', (workspace,)))) >= 10:
                raise Failure(413, '当前经营空间最多登记10个本机来源。')
            authority = self.store.put(db, workspace, 'network_authority', dict(profile=profile,
                configuration=public, environment='test', local_approval='authorized-local-fictional-api-evaluation' if platform == 'http' else 'authorized-local-fictional-database-evaluation'))
            binding = self.store.put(db, workspace, 'credential_binding', dict(profile=profile,
                configuration=public, authority=authority['version']))
            rule = self.service.policy(db, context['actor'], workspace, dict(name=public['name'][:90]+'原始字段',
                purpose='analytics', definition=mapping))['definition']['version']
            db.execute('INSERT INTO credential_bindings VALUES(?,?,?,?,?,1)',
                (binding['version']['id'], workspace, str(path), encode(authority['version']), encode(rule)))
            self.store.audit(db, context['actor'], workspace, 'source.register_local', binding['version']['id'])

    def descriptor(self, db, workspace, binding, validate_current=True):
        name = self.profile_name(db, workspace, binding)
        if name == mysql_records.PROFILE:
            stored = self.store.object(db, workspace, binding['id'], 'credential_binding')[0]['configuration']
            if validate_current:
                private, current = mysql_records.profile(binding['path']);private.clear()
                if current != stored:
                    raise Failure(409, 'MySQL来源定义已改变，当前登记版本不可继续读取。', 'version_conflict')
            return dict(source=dict(kind='mysql', host=stored['host'], port=stored['port'], database=stored['database'],
                tables=[stored['table']], tls_required=True, network_policy_version=json.loads(binding['authority'])),
                account=stored['account'], scope='read_records', dataset_kind=stored['dataset_kind'], resource_key=stored['table'],
                profile=mysql_records.PROFILE, configuration=stored)
        if name == json_records.PROFILE:
            stored = self.store.object(db, workspace, binding['id'], 'credential_binding')[0]['configuration']
            if validate_current:
                private, current = json_records.profile(binding['path']);private.clear()
                if current != stored:
                    raise Failure(409, 'API来源定义已改变，当前登记版本不可继续读取。', 'version_conflict')
            return dict(source=dict(kind='api', base_url=stored['base_url'], resource_path=stored['resource_path'],
                method='GET', authentication=stored['authentication'], network_policy_version=json.loads(binding['authority'])),
                account=stored['account'], scope='read_records', dataset_kind=stored['dataset_kind'], resource_key='records',
                profile=json_records.PROFILE, configuration=stored)
        if name != shopify.PROFILE:
            raise Failure(403, '来源类型未受当前实现支持。', 'forbidden')
        return dict(source=dict(kind='api', profile=shopify.PROFILE, base_url='https://' + shopify.DOMAIN,
            resource_path=shopify.API_PATH, method='POST', authentication='credential_binding',
            network_policy_version=json.loads(binding['authority'])),
            account=dict(platform='shopify', account_id=shopify.DOMAIN, resource_type='shop', external_id=shopify.SHOP_ID),
            scope='read_products', dataset_kind='product', resource_key='products', profile=shopify.PROFILE)

    def binding(self, db, workspace, identifier):
        row = db.execute('SELECT * FROM credential_bindings WHERE id=? AND workspace=? AND active=1',
                         (identifier, workspace)).fetchone()
        if not row:
            raise Failure(404, '授权资料不可访问。', 'not_found')
        return row

    def get(self, db, workspace, identifier):
        row = db.execute('SELECT * FROM connections WHERE id=? AND workspace=?', (identifier, workspace)).fetchone()
        if not row:
            raise Failure(404, '渠道连接不可访问。', 'not_found')
        return row, json.loads(row['body'])

    def definition(self, db, workspace, row):
        ref = json.loads(row['definition'])
        return self.store.object(db, workspace, ref['id'], 'connection_definition', ref)[0]

    def configure(self, db, workspace, identifier, payload):
        if payload['connector'] == 'csv':
            descriptor = self.csv_descriptor(db, workspace, payload)
        elif payload['connector'] in ['api', 'mysql']:
            binding = self.binding(db, workspace, payload['credential_binding_id'])
            descriptor = self.descriptor(db, workspace, binding)
            if payload['connector'] != descriptor['source']['kind'] or payload['source'] != descriptor['source'] or payload['account'] != descriptor['account']:
                raise Failure(403, '连接目标或读取方式不在已登记范围内。', 'forbidden')
        else:
            raise Failure(422, '当前支持已登记MySQL、API及固定CSV文件。')
        if payload['mapping_version'] is None:
            raise Failure(422, '请先选择商品字段映射。')
        policy = self.service.policy_ref(db, workspace, payload['mapping_version'], 'field_mapping')
        if policy['definition']['dataset_kind'] != descriptor['dataset_kind']:
            raise Failure(422, '来源资料类型与字段映射不一致。')
        if descriptor['profile'] in [json_records.PROFILE, mysql_records.PROFILE] and any(f['source_field'] not in
                [v['source_field'] for v in descriptor['configuration']['fields']] for f in policy['definition']['fields']):
            raise Failure(422, '字段映射引用了来源未登记的字段。')
        existing = db.execute('SELECT * FROM connections WHERE id=? AND workspace=?', (identifier, workspace)).fetchone()
        if existing:
            if payload['expected_version'] != json.loads(existing['definition']):
                raise Failure(409, '连接定义已改变，请刷新后保存。', 'version_conflict')
            revision = json.loads(existing['body'])['revision'] + 1
        else:
            if db.execute('SELECT 1 FROM connections WHERE id=?', (identifier,)).fetchone():
                raise Failure(404, '渠道连接不可访问。', 'not_found')
            if payload['expected_version'] is not None:
                raise Failure(409, '新连接不能引用旧定义。', 'version_conflict')
            revision = 1
        definition = self.store.put(db, workspace, 'connection_definition',
                                    {k: v for k, v in payload.items() if k != 'expected_version'})
        body = dict(id=identifier, workspace_id=workspace, external_account=descriptor['account'], environment='test',
            phase='authorized_unverified', granted_scopes=[descriptor['scope']], capabilities=[], last_success_at=None, revision=revision)
        db.execute('INSERT INTO connections VALUES(?,?,?,?,null,null) ON CONFLICT(id) DO UPDATE SET '
            'definition=excluded.definition,body=excluded.body,verified_definition=null,last_dataset=null',
            (identifier, workspace, encode(definition['version']), encode(body)))
        self.contracts.definition('common.schema.json', 'Connection', body)
        return dict(requirement_id='REQ-001', operation_id='configureConnection',
                    data=dict(connection=body, mapping_version=payload['mapping_version']))

    def csv_descriptor(self, db, workspace, definition, validate_current=True):
        source = definition['source']
        if definition['account'] is not None or definition['credential_binding_id'] is not None:
            raise Failure(422, 'CSV固定文件不使用渠道账户或认证绑定。')
        if source['encoding'] != 'utf-8' or source['delimiter'] != ',' or source['header'] is not True:
            raise Failure(422, '当前CSV连接需要UTF-8、逗号分隔和表头；未自动猜测格式。')
        file = source['file'];artifact, content = self.store.object(db, workspace, file['version']['id'], 'artifact', file['version'])
        if any(artifact.get(k) != v for k, v in file.items()) or artifact['media_type'] != 'text/csv' or content is None:
            raise Failure(409, 'CSV文件描述与固定文件不一致。', 'version_conflict')
        if len(content) != file['byte_length'] or digest(content) != file['version']['sha256']:
            raise Failure(409, 'CSV文件字节与固定摘要不一致。', 'version_conflict')
        if artifact['download_state'] != 'ready' or artifact['expires_at'] is not None:
            raise Failure(409, 'CSV文件当前不可读取，请重新核对来源。', 'source_stale')
        origin = self.store.origin(db, workspace, artifact['version']['id'])
        if validate_current and origin == 'production_api':
            raise Failure(403, '当前CSV连接仅用于本地测试，生产用途尚未核验。', 'policy_unconfirmed')
        if definition['mapping_version'] is None:
            raise Failure(422, '请先保存CSV字段映射。')
        mapping = self.service.policy_ref(db, workspace, definition['mapping_version'], 'field_mapping')['definition']
        return dict(profile=CSV_PROFILE, source=source, scope='read_uploaded_records', dataset_kind=mapping['dataset_kind'],
            resource_key='records', account=dict(platform='csv', account_id=workspace, resource_type='uploaded_file', external_id=artifact['version']['id']),
            artifact=artifact, content=content, origin=origin)

    def connection_descriptor(self, db, workspace, definition):
        if definition['connector'] == 'csv':
            return self.csv_descriptor(db, workspace, definition)
        return self.descriptor(db, workspace, self.binding(db, workspace, definition['credential_binding_id']))

    def prepare(self, db, workspace, operation, payload, active=True):
        source = payload if operation == 'testConnection' else payload['source']
        row, connection = self.get(db, workspace, source['connection_id'])
        if source['expected_connection_revision'] != connection['revision']:
            raise Failure(409, '渠道连接修订已变化，请刷新后重新提交。', 'version_conflict')
        definition = self.definition(db, workspace, row)
        descriptor = self.connection_descriptor(db, workspace, definition)
        if operation == 'testConnection':
            if payload['required_capabilities'] != [descriptor['scope']]:
                raise Failure(403, '本次能力不在来源已登记的读取范围内。', 'forbidden')
        else:
            if row['verified_definition'] != row['definition']:
                raise Failure(403, '当前连接定义尚未验证读取。', 'policy_unconfirmed')
            if payload['dataset_kind'] != descriptor['dataset_kind'] or source['resource_key'] != descriptor['resource_key'] or source['window'] is not None:
                raise Failure(422, '来源类型、资源或读取窗口与已登记范围不一致。')
            if payload['mapping_version'] != definition['mapping_version'] or not 1 <= payload['maximum_records'] <= 500:
                raise Failure(422, '映射或读取上限与当前本地连接不符。')
        if active:
            for task in db.execute('SELECT input,body FROM jobs WHERE workspace=?', (workspace,)):
                job = json.loads(task['body']); value = json.loads(task['input'])
                cid = value.get('connection_id') or value.get('source', {}).get('connection_id')
                if cid == connection['id'] and job['state'] in ['queued', 'running']:
                    raise Failure(409, '该连接已有读取任务，请查看或停止原任务。', 'version_conflict')
        if descriptor['profile'] == CSV_PROFILE:
            return [json.loads(row['definition']), descriptor['artifact']['version'], definition['mapping_version']]
        binding = self.binding(db, workspace, definition['credential_binding_id'])
        return [json.loads(row['definition']), dict(self.store.object(db, workspace, binding['id'], 'credential_binding')[0]['version']),
                json.loads(binding['authority']), definition['mapping_version']]

    def execution(self, db, workspace, operation, payload):
        refs = self.prepare(db, workspace, operation, payload, active=False)
        source = payload if operation == 'testConnection' else payload['source']
        row, _ = self.get(db, workspace, source['connection_id'])
        definition = self.definition(db, workspace, row)
        if definition['connector'] == 'csv':
            return None, definition['mapping_version'], refs, self.csv_descriptor(db, workspace, definition)
        binding = self.binding(db, workspace, definition['credential_binding_id'])
        return binding['path'], definition['mapping_version'], refs, self.descriptor(db, workspace, binding)

    def retry_payload(self, db, workspace, job, payload):
        source = payload if job['operation_id'] == 'testConnection' else payload['source']
        row, current = self.get(db, workspace, source['connection_id'])
        if json.loads(row['definition']) != job['input_versions'][0]:
            raise Failure(409, '原任务的连接定义已改变，请基于新定义重新提交。', 'version_conflict')
        source['expected_connection_revision'] = current['revision']
        return payload

    def observe(self, db, workspace, content, media_type, authority, observed_at, sources=(), descriptor=None):
        mysql = descriptor and descriptor['profile'] == mysql_records.PROFILE
        generic = descriptor and descriptor['profile'] in [json_records.PROFILE, mysql_records.PROFILE]
        value = self.service.artifact(db, workspace, content, media_type, sources, origin='fictional' if generic else 'vendor_test_api')
        external = dict(descriptor['account'], resource_type='table', external_id=descriptor['source']['database']+'.'+descriptor['resource_key']) if mysql else dict(descriptor['account'], resource_type='record_collection', external_id=descriptor['source']['resource_path']) if generic else dict(
            platform='shopify', account_id=shopify.DOMAIN, resource_type='product_collection', external_id=shopify.API_PATH)
        metadata = dict(evidence_type='database_read' if mysql else 'api_response', external=external, observed_at=observed_at,
            retention='approved_persistent', policy_ref=authority)
        db.execute('INSERT INTO source_observations VALUES(?,?)', (value['version']['id'], encode(metadata)))
        return value

    def publish(self, db, workspace, operation, payload, observation):
        source = payload if operation == 'testConnection' else payload['source']
        row, current = self.get(db, workspace, source['connection_id'])
        self.prepare(db, workspace, operation, payload, active=False)
        definition = self.definition(db, workspace, row)
        descriptor = self.connection_descriptor(db, workspace, definition)
        csv_source = descriptor['profile'] == CSV_PROFILE
        if csv_source:
            file = descriptor['artifact']['version']
            raw = self.service.artifact(db, workspace, observation['csv'], 'text/csv', [file], origin=descriptor['origin'])
            authority = self.service.provenance(db, workspace, [file])['inputs'][0]['policy_ref']
            metadata = dict(evidence_type='file_read', external=descriptor['account'], observed_at=observation['observed_at'],
                            retention='approved_persistent', policy_ref=authority)
            db.execute('INSERT INTO source_observations VALUES(?,?)', (raw['version']['id'], encode(metadata)))
        else:
            binding = self.binding(db, workspace, definition['credential_binding_id'])
            raw = self.observe(db, workspace, encode(observation['raw']).encode(), 'application/json',
                               json.loads(binding['authority']), observation['observed_at'], descriptor=descriptor)
        evidence = self.service.provenance(db, workspace, [raw['version']])['inputs'][0]
        current.update(phase='verified', capabilities=[dict(name=descriptor['scope'], state='verified',
            verified_at=observation['observed_at'], evidence=evidence,
            limitations=['仅验证固定上传文件可读；保留原来源分类，不证明渠道授权或生产用途。'] if csv_source else ['明确虚构的本机MySQL测试表；TLS只读快照，不代表生产来源或写入能力。'] if descriptor['profile'] == mysql_records.PROFILE else ['明确虚构的本机测试来源；固定HTTPS记录读取，不代表生产渠道事实。'] if descriptor['profile'] == json_records.PROFILE
                else ['开发店测试样品；商品与规格只读。', '库存、订单、客户和生产同步不在当前能力内。'])],
            last_success_at=observation['observed_at'], revision=current['revision'] + 1)
        self.contracts.definition('common.schema.json', 'Connection', current)
        db.execute('UPDATE connections SET body=?,verified_definition=definition WHERE id=?', (encode(current), current['id']))
        refs = [raw['version']]
        if operation == 'registerDataset' and not csv_source:
            export = self.observe(db, workspace, observation['csv'], 'text/csv', json.loads(binding['authority']),
                                  observation['observed_at'], [raw['version']], descriptor=descriptor)
            refs.append(export['version'])
        return current, refs

    def failed(self, db, workspace, operation, payload):
        source = payload if operation == 'testConnection' else payload['source']
        row, current = self.get(db, workspace, source['connection_id'])
        if current['revision'] != source['expected_connection_revision']:
            return
        current.update(phase='failed', capabilities=[], revision=current['revision'] + 1)
        db.execute('UPDATE connections SET body=? WHERE id=?', (encode(current), current['id']))

    def setup(self, db, workspace):
        binding = next((r for r in db.execute('SELECT * FROM credential_bindings WHERE workspace=? AND active=1', (workspace,))
            if self.profile_name(db, workspace, r) == shopify.PROFILE), None)
        if not binding:
            return dict(enabled=False, connection=None, latest_dataset=None, active_job=None, latest_job=None, profile=None)
        row = self.latest_connection(db, workspace, binding['id'])
        body = json.loads(row['body']) if row else None
        definition = self.definition(db, workspace, row) if row else None
        profile = dict(name='Shopify开发店商品', connector='api',
            account=dict(platform='shopify', account_id=shopify.DOMAIN, resource_type='shop', external_id=shopify.SHOP_ID),
            credential_binding_id=binding['id'], mapping_version=json.loads(binding['mapping']),
            expected_version=definition['version'] if definition else None,
            source=dict(kind='api', profile=shopify.PROFILE, base_url='https://' + shopify.DOMAIN,
                resource_path=shopify.API_PATH, method='POST', authentication='credential_binding',
                network_policy_version=json.loads(binding['authority'])))
        if definition:
            profile.update({k: definition[k] for k in ['name', 'mapping_version']})
        active = None
        latest_job = None
        if body:
            for task in db.execute('SELECT body,input FROM jobs WHERE workspace=? ORDER BY created DESC,id DESC', (workspace,)):
                job, payload = json.loads(task['body']), json.loads(task['input'])
                cid = payload.get('connection_id') or payload.get('source', {}).get('connection_id')
                if cid == body['id']:
                    latest_job = job
                    active = job if job['state'] in ['queued', 'running'] else None
                    break
        latest = None
        if row and row['last_dataset']:
            value, _ = self.store.object(db, workspace, row['last_dataset'], 'dataset')
            latest = dict(version=value['version'], count=value['snapshot']['accepted_count']['value'], name=value['snapshot']['name'],
                          observed_at=value['snapshot']['provenance']['inputs'][0]['observed_at'])
        return dict(enabled=True, profile=profile, connection=body, active_job=active, latest_job=latest_job, latest_dataset=latest)

    def latest_connection(self, db, workspace, binding_id):
        return next((r for r in db.execute('SELECT * FROM connections WHERE workspace=? ORDER BY rowid DESC', (workspace,))
            if self.definition(db, workspace, r)['credential_binding_id'] == binding_id), None)

    def api_setup(self, db, workspace):
        items = []
        for binding in db.execute('SELECT * FROM credential_bindings WHERE workspace=? AND active=1', (workspace,)):
            if self.profile_name(db, workspace, binding) not in [json_records.PROFILE, mysql_records.PROFILE]:
                continue
            descriptor = self.descriptor(db, workspace, binding, validate_current=False)
            row = self.latest_connection(db, workspace, binding['id'])
            body = json.loads(row['body']) if row else None
            definition = self.definition(db, workspace, row) if row else None
            profile = dict(name=descriptor['configuration']['name'], connector=descriptor['source']['kind'], account=descriptor['account'],
                credential_binding_id=binding['id'], mapping_version=json.loads(binding['mapping']),
                expected_version=definition['version'] if definition else None, source=descriptor['source'])
            if definition:
                profile.update({k: definition[k] for k in ['name', 'mapping_version']})
            mapping = self.service.policy_ref(db, workspace, profile['mapping_version'], 'field_mapping')['definition']
            latest_job = None
            if body:
                for task in db.execute('SELECT body,input FROM jobs WHERE workspace=? ORDER BY created DESC,id DESC', (workspace,)):
                    job, payload = json.loads(task['body']), json.loads(task['input'])
                    if (payload.get('connection_id') or payload.get('source', {}).get('connection_id')) == body['id']:
                        latest_job = job;break
            latest = None
            if row and row['last_dataset']:
                value, _ = self.store.object(db, workspace, row['last_dataset'], 'dataset')
                latest = dict(version=value['version'], count=value['snapshot']['accepted_count']['value'], name=value['snapshot']['name'],
                    observed_at=value['snapshot']['provenance']['inputs'][0]['observed_at'])
            items.append(dict(id=binding['id'], enabled=True, profile=profile, connection=body, dataset_kind=descriptor['dataset_kind'], resource_key=descriptor['resource_key'],
                active_job=latest_job if latest_job and latest_job['state'] in ['queued','running'] else None,
                latest_job=latest_job, latest_dataset=latest, fields=mapping['fields'], identity_fields=mapping['identity_fields']))
        for row in db.execute('SELECT * FROM connections WHERE workspace=? ORDER BY rowid DESC', (workspace,)):
            definition = self.definition(db, workspace, row)
            if definition['connector'] != 'csv':
                continue
            descriptor = self.csv_descriptor(db, workspace, definition, validate_current=False)
            mapping = self.service.policy_ref(db, workspace, definition['mapping_version'], 'field_mapping')['definition']
            body = json.loads(row['body']);latest_job = None;latest = None
            for task in db.execute('SELECT body,input FROM jobs WHERE workspace=? ORDER BY created DESC,id DESC', (workspace,)):
                payload = json.loads(task['input'])
                if (payload.get('connection_id') or payload.get('source', {}).get('connection_id')) == body['id']:
                    latest_job = json.loads(task['body']);break
            if row['last_dataset']:
                value, _ = self.store.object(db, workspace, row['last_dataset'], 'dataset')
                latest = dict(version=value['version'], count=value['snapshot']['accepted_count']['value'], name=value['snapshot']['name'],
                              observed_at=value['snapshot']['provenance']['inputs'][0]['observed_at'])
            profile = {k: definition[k] for k in ['name','connector','account','credential_binding_id','mapping_version','source']}
            profile['expected_version'] = definition['version']
            items.append(dict(id=body['id'], enabled=True, profile=profile, connection=body, dataset_kind=descriptor['dataset_kind'], origin=descriptor['origin'],
                active_job=latest_job if latest_job and latest_job['state'] in ['queued','running'] else None,
                latest_job=latest_job, latest_dataset=latest, fields=mapping['fields'], identity_fields=mapping['identity_fields']))
        return dict(items=items)
