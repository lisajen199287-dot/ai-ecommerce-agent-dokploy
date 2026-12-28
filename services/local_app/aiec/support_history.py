"""Immutable local fixture archives and scoped, snapshot-bound history search."""
import json
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .conditions import instant
from .store import Failure, digest, encode, now
from .support_history_index import HistoryIndex


POLICIES = {
    'retention': dict(scope='local_fictional_support_fixture_only', retention='approved_persistent',
        maximum_archives=500, vendor_retention_verified=False),
    'access': dict(scope='current_workspace_support_operator', read_capability='support.read',
        archive_capability='support.draft', consumer_identity_verified=False),
}


class SupportHistory:
    def __init__(self, context):
        self.context = context
        self.store, self.contracts = context.store, context.contracts
        self.index = HistoryIndex()
        context.history = self

    def initialize(self):
        with self.store.connection() as db:
            self.index.initialize(db)
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                w = workspace['id']
                authority = self.context.access.authority(db, w)
                for name, definition in POLICIES.items():
                    key = self.key(w, name)
                    row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                    if row:
                        ref = json.loads(row[0])
                        value = self.store.object(db, w, ref['id'], 'support_history_' + name, ref)[0]
                        if value['definition'] == definition and value['input_versions'] == [authority]:
                            continue
                    value = self.store.put(db, w, 'support_history_' + name,
                        dict(definition=definition, input_versions=[authority], created_at=now()))
                    db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, encode(value['version'])))

    @staticmethod
    def key(w, name):
        return 'support_history_' + name + ':' + w

    def policy(self, db, actor, w, name, ref=None):
        self.context.guard(db, actor, w)
        row = db.execute('SELECT value FROM settings WHERE key=?', (self.key(w, name),)).fetchone()
        if not row:
            raise Failure(403, '当前空间没有明确的本机虚构会话归档依据。', 'policy_unconfirmed')
        current = json.loads(row[0])
        if ref is not None:
            self.store.object(db, w, ref['id'], 'support_history_' + name, ref)
        if ref is not None and current != ref:
            raise Failure(409, '归档保留或访问依据已改变，请重新核对。', 'version_conflict')
        value = self.store.object(db, w, current['id'], 'support_history_' + name, current)[0]
        if value['definition'] != POLICIES[name] or self.store.origin(db, w, current['id']) != 'first_party':
            raise Failure(403, '归档依据已撤回或不适用于本机虚构资料。', 'policy_unconfirmed')
        authority = self.context.access.authority(db, w)
        if value['input_versions'] != [authority]:
            raise Failure(409, '当前空间用途依据已改变，旧归档依据不能继续使用。', 'version_conflict')
        return current

    def fixture_connection(self, db, w, identifier):
        _, value = self.context.connection(db, w, identifier)
        definition = value['definition']
        if definition.get('fixture_only') is not True or definition.get('platform') != 'http' or definition.get('vendor_verified') is not False:
            raise Failure(403, '仅允许明确登记的本机虚构适配器；真实平台保留策略尚未核验。', 'policy_unconfirmed')
        return value

    def setup(self, db, actor, w):
        refs = {name + '_policy_ref': self.policy(db, actor, w, name) for name in POLICIES}
        connections = []
        for row in db.execute('SELECT id FROM support_connections WHERE workspace=? AND active=1 ORDER BY id', (w,)):
            try:
                value = self.fixture_connection(db, w, row[0])
                self.context.lineage(db, actor, w, [value['version']])
            except Failure as error:
                if error.status not in [403, 404, 409]:
                    raise
                continue
            connections.append(dict(id=row[0], account_id=value['definition']['account_id']))
        return dict(**refs, connections=connections, evaluation_only=True, maximum_archives=500, search_index=self.index.descriptor(),
            meaning='仅归档已登记本机虚构会话；保留原快照、原话和未核验消费者标识。真实平台存储许可另行核验。')

    def prepare(self, db, actor, w, payload):
        self.context.guard(db, actor, w, 'support.draft')
        retention = self.policy(db, actor, w, 'retention', payload['retention_policy_ref'])
        access = self.policy(db, actor, w, 'access', payload['access_policy_ref'])
        ref = payload['conversation_version']
        ctx = self.store.object(db, w, ref['id'], 'support_context', ref)[0]
        conversation, _ = self.context.read(db, actor, w, ctx['conversation_id'], ref['id'])
        self.fixture_connection(db, w, conversation['connection_id'])
        return ctx, conversation, retention, access

    def archive(self, db, actor, w, payload):
        ctx, conversation, retention, access = self.prepare(db, actor, w, payload)
        inputs = [ctx['version'], retention, access]
        for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_archive' ORDER BY created,id", (w,)):
            value = json.loads(row[0])
            if value['input_versions'] == inputs:
                self.read(db, actor, w, value['version']['id'])
                return self.result(db, w, value)
        count = db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_archive'", (w,)).fetchone()[0]
        if count >= 500:
            raise Failure(413, '本机500份归档上限；既有原话未删除，请缩小验证范围。')
        value = self.store.put(db, w, 'support_archive', dict(conversation_id=ctx['conversation_id'],
            connection_id=ctx['connection_id'], consumer_id=conversation['consumer_id'],
            context_version=ctx['version'], retention_policy_ref=retention, access_policy_ref=access,
            input_versions=inputs, archived_by=actor, archived_at=now(), evaluation_only=True), origin='unverified_upload')
        self.index.write(db, w, value, conversation)
        self.store.audit(db, actor, w, 'support.history_archived', value['version']['id'])
        return self.result(db, w, value)

    def result(self, db, w, archive):
        provenance = self.context.service.provenance(db, w, archive['input_versions'])
        provenance['gaps'].append('本机明确虚构会话的保留依据；消费者标识为本机分配，未证明真实身份或Zendesk存储许可。')
        return dict(requirement_id='REQ-042', operation_id='archiveConversation',
            data=dict(archive_version=archive['version'], provenance=provenance))

    def archive_context(self, db, actor, w, identifier, cache=None):
        self.context.guard(db, actor, w)
        archive = self.store.object(db, w, identifier, 'support_archive')[0]
        self.context.lineage(db, actor, w, [archive['version']], cache)
        self.policy(db, actor, w, 'retention', archive['retention_policy_ref'])
        self.policy(db, actor, w, 'access', archive['access_policy_ref'])
        self.fixture_connection(db, w, archive['connection_id'])
        context = self.store.object(db, w, archive['context_version']['id'], 'support_context', archive['context_version'])[0]
        if archive['consumer_id'] != context['consumer_id'] or archive['connection_id'] != context['connection_id'] or archive['conversation_id'] != context['conversation_id']:
            raise Failure(409, '归档所属会话或消费者标识与原固定版本不同。', 'version_conflict')
        return archive, context

    def read(self, db, actor, w, identifier):
        archive, _ = self.archive_context(db, actor, w, identifier)
        conversation, _ = self.context.read(db, actor, w, archive['conversation_id'], archive['context_version']['id'])
        counts = {name: sum(m['sender'] == name for m in conversation['messages'])
            for name in ['consumer', 'agent', 'assistant', 'system']}
        return dict(archive=archive, conversation=conversation, analysis=dict(message_count=len(conversation['messages']),
            sender_counts=counts, internal_messages=sum(m['visibility'] == 'internal' for m in conversation['messages']),
            semantic_analysis=False, consumer_identity_verified=False), evaluation_only=True)

    def matching(self, db, actor, w, payload):
        retention = self.policy(db, actor, w, 'retention', payload['retention_policy_ref'])
        connections = payload['connection_ids']
        if len(connections) != len(set(connections)):
            raise Failure(422, '客服实例有重复项。')
        for identifier in connections:
            value = self.fixture_connection(db, w, identifier)
            self.context.lineage(db, actor, w, [value['version']])
        window = payload['window']
        try:
            start, end = instant(window['start']), instant(window['end'])
        except (ValueError, TypeError):
            raise Failure(422, '历史查询需有效且偏移已知的绝对时刻；-00:00不能确定窗口。') from None
        if end <= start:
            raise Failure(422, '历史查询结束时刻需晚于开始。')
        try:
            ZoneInfo(window['time_zone'])
        except (ZoneInfoNotFoundError, ValueError):
            raise Failure(422, '历史查询时区不在IANA登记表中。') from None
        keyword = payload['keywords'] or ''
        if any(ord(c) < 32 for c in keyword):
            raise Failure(422, '关键词不能包含控制字符。')
        try:
            keyword.encode('utf-8')
        except UnicodeEncodeError:
            raise Failure(422, '关键词含无效Unicode字符。') from None
        ids = []
        for row in db.execute("SELECT id,body FROM objects WHERE workspace=? AND kind='support_archive' ORDER BY created DESC,id DESC", (w,)):
            archive = json.loads(row['body'])
            if archive['connection_id'] not in connections:
                continue
            archive, context = self.archive_context(db, actor, w, row['id'])
            head = self.index.ensure(db, w, archive,
                lambda: self.context.read(db, actor, w, context['conversation_id'], context['version']['id'])[0])
            if head['unknown_times']:
                raise Failure(422, '归档中有绝对发生时刻未知的原话，不能把它们静默分配或排除出查询窗口；原归档仍保留。')
            ids.append(row['id'])
        matches = self.index.matches(db, w, connections, window['start'], window['end'], keyword)
        ids = [identifier for identifier in ids if identifier in matches]
        return ids, retention

    def search(self, db, actor, w, payload):
        ids, retention = self.matching(db, actor, w, payload)
        connections, window, keyword = payload['connection_ids'], payload['window'], payload['keywords'] or ''
        scope = dict(operation='searchConversationHistory', connections=sorted(connections), window=window,
            keyword=keyword, retention=retention, limit=payload['page']['limit'])
        snapshot = dict(id=w, revision=1, sha256=digest(ids))
        page = self.store.page(db, actor, w, encode(scope), ids, snapshot,
            payload['page']['limit'], payload['page']['cursor'])
        # Cursor entries are frozen; every referenced archive is revalidated, including revoked sources.
        items = [self.read(db, actor, w, identifier)['conversation'] for identifier in page['items']]
        result = dict(requirement_id='REQ-059', operation_id='searchConversationHistory', data=dict(items=items, page=page['page']))
        self.contracts.definition('support.schemas.json', 'searchConversationHistoryResult', result)
        return result
