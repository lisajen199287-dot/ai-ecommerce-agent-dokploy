"""Feedback identity, immutable reply observations and exact evaluation denominators."""
import json
from fractions import Fraction
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from .conditions import instant
from .store import Failure, digest, encode, now

RATINGS = ['positive', 'negative', 'unrated']
MAX_FEEDBACK = 5000


class ReplyEvaluation:
    def __init__(self, context):
        self.context = context
        self.store, self.contracts = context.store, context.contracts

    def initialize(self):
        with self.store.connection() as db:
            db.execute('CREATE TABLE IF NOT EXISTS support_evaluation_events(workspace TEXT,event TEXT,fingerprint TEXT NOT NULL,feedback TEXT NOT NULL,PRIMARY KEY(workspace,event))')

    def guard(self, db, actor, w, write=False):
        self.context.guard(db, actor, w, 'support.draft' if write else 'support.read')

    def fixed(self, db, actor, w, ref, kind):
        self.contracts.definition('common.schema.json', 'VersionRef', ref)
        self.guard(db, actor, w)
        value, _ = self.store.object(db, w, ref['id'], kind, ref)
        self.context.lineage(db, actor, w, [ref])
        return value

    def source_reply(self, db, actor, w, payload):
        self.guard(db, actor, w, True)
        if not isinstance(payload, dict) or set(payload) != {'context_version', 'message_id'}:
            raise Failure(422, '选择固定会话与一条公开答复原话。')
        self.contracts.definition('common.schema.json', 'VersionRef', payload['context_version'])
        self.contracts.definition('common.schema.json', 'Id', payload['message_id'])
        ctx = self.fixed(db, actor, w, payload['context_version'], 'support_context')
        conversation, _ = self.context.read(db, actor, w, ctx['conversation_id'], ctx['version']['id'])
        message = next((m for m in conversation['messages'] if m['id'] == payload['message_id']), None)
        if not message or message['sender'] not in ['assistant', 'agent'] or message['visibility'] != 'public':
            raise Failure(422, '评估依据须为已接入的公开助手/人工答复；消费者消息与内部备注不能作为答复。')
        if not message['text'].strip():
            raise Failure(422, '该答复没有可评估原文。')
        return ctx, message

    def observe(self, db, actor, w, payload):
        ctx, message = self.source_reply(db, actor, w, payload)
        old = db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_evaluation_reply' AND json_extract(body,'$.source_message.id')=?", (w, message['id'])).fetchone()
        if old:
            return self.reply(db, actor, w, json.loads(old[0])['version'])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_evaluation_reply'", (w,)).fetchone()[0] >= 2000:
            raise Failure(413, '本机最多2000份答复依据；未删除历史。')
        return self.store.put(db, w, 'support_evaluation_reply', dict(context_version=ctx['version'],
            conversation_id=ctx['conversation_id'], connection_id=ctx['connection_id'], consumer_id=ctx['consumer_id'],
            source_message=message, input_versions=[ctx['version'], message['source']['version']],
            created_at=now(), created_by=actor, evaluation_only=True, model_generation_verified=False,
            delivery_verified=False, meaning='接入快照中的公开原话；非本系统模型生成或送达证明。'), origin='unverified_upload')

    def reply(self, db, actor, w, ref):
        value = self.fixed(db, actor, w, ref, 'support_evaluation_reply')
        ctx = self.fixed(db, actor, w, value['context_version'], 'support_context')
        conversation, _ = self.context.read(db, actor, w, ctx['conversation_id'], ctx['version']['id'])
        if value.get('revised_reply_version') is not None:
            from .reply_revisions import ReplyRevisions
            lib=ReplyRevisions(self.store,self.contracts);revision=lib.read(db,actor,w,value['revised_reply_version']['id'])
            if revision['version']!=value['revised_reply_version'] or revision['revision_input']['conversation_version']!=value['context_version'] or revision['conversation_id']!=value['conversation_id'] or value['source_message'] is not None or value.get('model_generation_verified') is not False or value.get('actual_model_response_verified') is not True or lib.gen.head(db,w,'revision_evaluation',revision['version']['id'])!=ref:raise Failure(409,'运营修订评估依据与原模型响应和修订版本不同。','version_conflict')
            self.context.connection(db,w,value['connection_id'])
            return dict(value,source_message=dict(id=revision['reply']['version']['id'],text=revision['reply']['text'],sender='operator_revision',visibility='draft',occurred_at=revision['created_at']),source_kind='operator_revised_undelivered_draft')
        if value.get('generated_reply_version') is not None:
            from .reply_generation import ReplyGeneration
            lib=ReplyGeneration(self.store,self.contracts,self.context);generated=lib.read(db,actor,w,value['generated_reply_version']['id'])
            if generated['version']!=value['generated_reply_version'] or generated['payload']['conversation_version']!=value['context_version'] or generated['conversation_id']!=value['conversation_id'] or value['source_message'] is not None or value.get('model_generation_verified') is not True or value.get('delivery_verified') is not False or lib.head(db,w,'evaluation',generated['version']['id'])!=ref:raise Failure(409,'模型草稿评估依据与原生成结果不同。','version_conflict')
            self.context.connection(db,w,value['connection_id'])
            return dict(value,source_message=dict(id=generated['reply']['version']['id'],text=generated['reply']['text'],sender='model_draft',visibility='draft',occurred_at=generated['created_at']),source_kind='generated_undelivered_draft')
        original = next((m for m in conversation['messages'] if m['id'] == value['source_message']['id']), None)
        if original != value['source_message'] or original['sender'] not in ['assistant', 'agent'] or original['visibility'] != 'public':
            raise Failure(409, '答复依据与固定原话不同。', 'version_conflict')
        self.context.connection(db, w, value['connection_id'])
        return value

    def prepare(self, db, actor, w, payload):
        self.contracts.input('recordReplyFeedback', payload)
        reply = self.reply(db, actor, w, payload['reply_version'])
        if payload['context_message_id'] is not None:
            message = self.store.object(db, w, payload['context_message_id'], 'support_raw_message')[0]
            self.context.lineage(db, actor, w, [message['version']])
            if message['conversation_id'] != reply['conversation_id'] or message['connection_id'] != reply['connection_id']:
                raise Failure(422, '反馈消息不属于该答复的会话及实例。')
        return reply

    def signed_context(self, db, w, payload, config):
        binding = next((b for b in config['bindings'] if b['workspace_id'] == w), None)
        actual = db.execute('SELECT org FROM workspaces WHERE id=?', (w,)).fetchone()
        if not binding or not actual or actual[0] != binding['organization_id']:
            raise Failure(403, '反馈适配器未绑定当前经营空间。', 'forbidden')
        actor = self.store.context(db)['actor']
        reply = self.prepare(db, actor, w, payload)
        if reply.get('generated_reply_version') is not None or reply.get('revised_reply_version') is not None:raise Failure(403,'未发送的模型草稿仅可运营复核，不能登记为消费者满意度。','forbidden')
        if reply['connection_id'] != binding['connection_id'] or payload['context_message_id'] is None:
            raise Failure(403, '消费者反馈需同一实例的明确来源消息。', 'forbidden')
        message = self.store.object(db, w, payload['context_message_id'], 'support_raw_message')[0]
        p = message['payload']
        if p['sender'] != 'consumer' or p['visibility'] != 'public' or p['external']['account_id'] != binding['account_id'] or payload['comment'] != p['text']:
            raise Failure(403, '反馈须引用同实例消费者公开原话，评论不能改写。', 'forbidden')
        # A current signed fixture observation confirms transport, not a real consumer.
        self.context.guard(db, actor, w, 'support.ingest_fixture')
        _, connection = self.context.connection(db, w, binding['connection_id'])
        if connection['definition'].get('adapter_id') != config['adapter_id'] or connection['definition'].get('fixture_only') is not True:
            raise Failure(403, '反馈来源不是当前登记的本机虚构适配器。', 'forbidden')
        if instant(p['occurred_at']) < instant(reply['source_message']['occurred_at']):
            raise Failure(422, '反馈发生早于被评价答复，未归入满意度。')
        return actor, reply, message

    def record(self, db, actor, w, payload, relevance='unrated', signed=None):
        reply = self.prepare(db, actor, w, payload)
        if relevance not in RATINGS:
            raise Failure(422, '相关性须为正向、负向或未评分。')
        if signed:
            config, message, raw = signed
            role = 'consumer'
            principal = 'fixture:' + config['adapter_id'] + ':' + message['payload']['external_actor_id']
            observed_at = message['payload']['occurred_at']
            event = message['version']['id']
            old = db.execute('SELECT * FROM support_evaluation_events WHERE workspace=? AND event=?', (w, event)).fetchone()
            if old:
                if old['fingerprint'] != digest(payload):
                    raise Failure(409, '同一反馈来源事件已绑定其他内容或答复。', 'idempotency_conflict')
                ref = self.store.object(db, w, old['feedback'], 'support_evaluation_feedback')[0]['version']
                return self.result(self.feedback(db, actor, w, ref)['feedback'])
            refs = [reply['version'], message['version'], self.context.access.authority(db, w)]
            source_type, origin = 'signed_local_fixture_consumer', 'unverified_upload'
        else:
            self.guard(db, actor, w, True)
            role, principal, observed_at = 'reviewer', actor, now()
            refs = [reply['version'], self.context.access.authority(db, w)]
            source_type, origin = 'operator_review', 'first_party'
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_evaluation_feedback'", (w,)).fetchone()[0] >= MAX_FEEDBACK:
            raise Failure(413, '本机最多5000条反馈版本，未截断或删除。')
        sequence = db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_evaluation_source' AND json_extract(body,'$.principal')=? AND json_extract(body,'$.reply_version.id')=?", (w, principal, reply['version']['id'])).fetchone()[0] + 1
        source = self.store.put(db, w, 'support_evaluation_source', dict(reply_version=reply['version'],
            source_type=source_type, principal=principal, role=role, quality=payload['rating'] if role == 'reviewer' else 'unrated',
            relevance=relevance if role == 'reviewer' else 'unrated', observed_at=observed_at, created_at=now(),
            context_message_id=payload['context_message_id'], sequence=sequence, input_versions=refs,
            consumer_identity_verified=False, vendor_verified=False, fixture_only=role == 'consumer',
            request_sha256=digest(raw) if signed else None), origin=origin, revision=sequence)
        ref = dict(id=source['version']['id'], version=source['version'], origin=origin, evidence_type='api_response',
            external=None, observed_at=source['created_at'], retention='approved_persistent', policy_ref=self.context.access.authority(db, w))
        feedback = self.store.put(db, w, 'support_evaluation_feedback', dict(reply_version=reply['version'], actor=role,
            rating=payload['rating'], comment=payload['comment'], source=ref), origin=origin, revision=sequence)
        self.contracts.definition('common.schema.json', 'Feedback', feedback)
        if signed:
            db.execute('INSERT INTO support_evaluation_events VALUES(?,?,?,?)', (w, event, digest(payload), feedback['version']['id']))
        self.store.audit(db, principal, w, 'support.reply_feedback_recorded', feedback['version']['id'])
        return self.result(feedback)

    @staticmethod
    def result(feedback):
        return dict(requirement_id='REQ-050', operation_id='recordReplyFeedback', data=dict(feedback=feedback))

    def feedback(self, db, actor, w, ref):
        f = self.fixed(db, actor, w, ref, 'support_evaluation_feedback')
        self.contracts.definition('common.schema.json', 'Feedback', f)
        source = self.fixed(db, actor, w, f['source']['version'], 'support_evaluation_source')
        reply = self.reply(db, actor, w, f['reply_version'])
        if source['reply_version'] != reply['version'] or source['role'] != f['actor']:
            raise Failure(409, '反馈来源与答复引用不一致。', 'version_conflict')
        return dict(feedback=f, source=source, reply=reply)

    def improve(self, db, actor, w, payload):
        self.guard(db, actor, w, True)
        if not isinstance(payload, dict) or set(payload) != {'feedback_version', 'reason', 'action'}:
            raise Failure(422, '改进计划需固定反馈、问题及具体行动。')
        for field in ['reason', 'action']:
            if not isinstance(payload[field], str) or not payload[field].strip() or len(payload[field]) > 2000 or '\0' in payload[field]:
                raise Failure(422, '问题与行动需为1至2000字符。')
        self.feedback(db, actor, w, payload['feedback_version'])
        if db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_evaluation_improvement'", (w,)).fetchone()[0] >= 500:
            raise Failure(413, '本机最多500份改进计划，既有记录保留。')
        value = self.store.put(db, w, 'support_evaluation_improvement', dict(payload, owner=actor, state='planned',
            input_versions=[payload['feedback_version']], created_at=now(), meaning='已登记待办；未自动训练、发消息或证明效果提升。'))
        self.store.audit(db, actor, w, 'support.reply_improvement_planned', value['version']['id'])
        return value

    def improvement(self, db, actor, w, ref):
        value = self.fixed(db, actor, w, ref, 'support_evaluation_improvement')
        self.feedback(db, actor, w, value['feedback_version'])
        return value

    def listing(self, db, actor, w, kind, limit, cursor):
        self.guard(db, actor, w)
        readers = dict(replies=self.reply, feedback=self.feedback, improvements=self.improvement)
        kinds = dict(replies='support_evaluation_reply', feedback='support_evaluation_feedback', improvements='support_evaluation_improvement')
        refs, unavailable = [], 0
        for row in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC', (w, kinds[kind])):
            ref = json.loads(row[0])['version']
            try:
                readers[kind](db, actor, w, ref)
            except Failure as error:
                if error.status not in [403, 404, 409]:
                    raise
                unavailable += 1
                continue
            refs.append(ref)
        page = self.store.page(db, actor, w, encode(dict(resource='reply_evaluation', kind=kind, limit=limit)), refs,
            dict(id=w, revision=1, sha256=digest(refs)), limit, cursor)
        page['items'] = [readers[kind](db, actor, w, ref) for ref in page['items']]
        page['unavailable_count'] = unavailable
        return page

    def summary(self, db, actor, w, payload):
        self.guard(db, actor, w)
        if not isinstance(payload, dict) or set(payload) != {'window'}:
            raise Failure(422, '统计需明确时间窗口；使用反馈发生时间。')
        window = payload['window']
        self.contracts.definition('common.schema.json', 'Window', window)
        if window['market'] != 'unverified_local_support':
            raise Failure(422, '本机客服反馈尚无市场归属，仅可查询明确的未核验本机范围。')
        try:
            ZoneInfo(window['time_zone'])
            start, end = instant(window['start']), instant(window['end'])
            if start >= end:
                raise ValueError()
        except (ValueError, TypeError, ZoneInfoNotFoundError):
            raise Failure(422, '统计需有效IANA时区及开始早于结束的窗口。') from None
        groups, ledger, unknown_time, unavailable = {}, [], 0, 0
        for row in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_evaluation_feedback' ORDER BY created,id", (w,)):
            ref = json.loads(row[0])['version']
            try:
                value = self.feedback(db, actor, w, ref)
            except Failure as error:
                if error.status not in [403, 404, 409]:
                    raise
                unavailable += 1
                continue
            f, source = value['feedback'], value['source']
            try:
                stamp = instant(source['observed_at'])
            except (ValueError, TypeError):
                unknown_time += 1
                ledger.append(dict(feedback_version=ref, included=False, reason='unknown_feedback_time'))
                continue
            if not start <= stamp < end:
                continue
            key = encode([source['role'], source['principal'], f['reply_version']])
            order = (stamp, source['sequence'] if f['actor'] == 'reviewer' else 0)
            groups.setdefault(key, []).append((order, value))
        selected = []
        for events in groups.values():
            latest = max(e[0] for e in events)
            current = [v for order, v in events if order == latest]
            ratings = {(v['feedback']['rating'], v['source']['quality'], v['source']['relevance']) for v in current}
            conflict = len(ratings) > 1
            selected.append(dict(role=current[0]['feedback']['actor'], conflict=conflict, versions=[v['feedback']['version'] for v in current],
                quality='unrated' if conflict else current[0]['source']['quality'],
                relevance='unrated' if conflict else current[0]['source']['relevance'],
                satisfaction='unrated' if conflict or current[0]['feedback']['actor'] != 'consumer' else current[0]['feedback']['rating']))
            for order, value in events:
                ledger.append(dict(feedback_version=value['feedback']['version'], included=order == latest and not conflict,
                    reason='conflicting_same_time' if order == latest and conflict else 'current_in_window' if order == latest else 'superseded_in_window'))
        def metric(field, role):
            values = [v[field] for v in selected if v['role'] == role]
            rated = [v for v in values if v != 'unrated']
            numerator, denominator = rated.count('positive'), len(rated)
            return dict(state=('partial' if unavailable or unknown_time else 'observed') if denominator else 'unknown',
                positive=numerator, rated=denominator, unrated=len(values)-denominator,
                ratio=str(Fraction(numerator, denominator)) if denominator else None,
                percent=round(numerator * 100 / denominator, 2) if denominator else None)
        return dict(window=window, quality=metric('quality', 'reviewer'), relevance=metric('relevance', 'reviewer'),
            satisfaction=metric('satisfaction', 'consumer'), groups=selected, ledger=ledger,
            unknown_time=unknown_time, unavailable_count=unavailable, feedback_versions_in_window=sum(len(v) for v in groups.values()),
            meaning='窗口内按答复及反馈主体取最新事件；消费者按来源时间，同刻冲突保持未知；运营复核不计满意度。',
            consumer_identity_verified=False, vendor_verified=False, scope='local_evaluation_only', market_filter_verified=False)
