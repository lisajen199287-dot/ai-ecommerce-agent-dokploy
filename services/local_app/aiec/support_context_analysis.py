"""A read projection over existing source-bound intent/entity/meaning producers."""
import json

from .meanings import Meanings
from .store import Failure, digest


class ContextAnalysis:
    def __init__(self, support):
        self.support, self.store = support, support.store
        self.meanings = Meanings(support.store, support.contracts, support)

    def read(self, db, actor, workspace, conversation, version=None):
        public, context = self.support.read(db, actor, workspace, conversation, version)
        head = db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',
            (workspace, context['connection_id'], conversation)).fetchone()
        current = bool(head and json.loads(head[0]) == context['version'])
        turns = [dict(message_id=m['id'], role=m['sender'], text=m['text'], source_version=m['source']['version'])
            for m in public['messages'] if m['visibility'] == 'public']
        view = dict(state='not_analyzed', context_version=context['version'],
            transcript_version=context['transcript_version'], conversation_id=conversation,
            connection_id=context['connection_id'], current_context=current,
            current_use_allowed=False, public_turns=turns,
            excluded_nonpublic_messages=len(public['messages'])-len(turns),
            meaning_version=None, source_versions={}, entities=[], topic_candidates=[], relations=[],
            conditions=[], unresolved_slots=['此原话版本尚无可用的实体及语义联合分析，未用旧主题补齐。'],
            verified_facts=False, automatic_reply_allowed=False, evaluation_only=True,
            warning='语义主题、实体和指代仅为模型候选；不证明消费者身份、订单归属、商品事实或服务执行权限。')
        ids = [r[0] for r in db.execute("""SELECT id FROM objects WHERE workspace=? AND kind='support_meaning_result'
            AND json_extract(body,'$.conversation_id')=? AND json_extract(body,'$.transcript_version.id')=?
            ORDER BY created DESC,id DESC""", (workspace, conversation, context['transcript_version']['id']))]
        if len(ids) > 2000:
            raise Failure(413, '上下文语义结果超过2000项核对上限，未读取部分历史。')
        for identifier in ids:
            value = self.meanings.read(db, actor, workspace, identifier)
            # A state-only context version may change while its immutable public transcript stays fixed.
            if current and value['applicability'] == 'historical':
                view['state'] = 'analysis_not_current'
                view['unresolved_slots'] = ['该原话已有历史分析，但当前模型或策略已变化，未当作当前候选。']
                continue
            jobs = [r[0] for r in db.execute("""SELECT id FROM jobs WHERE workspace=?
                AND json_extract(body,'$.operation_id')='resolveConversationMeaning'
                AND json_extract(body,'$.state')='succeeded'
                AND json_extract(body,'$.output_version.id')=?""", (workspace, identifier))]
            if len(jobs) != 1:
                raise Failure(409, '语义结果缺少唯一成功生产任务，未用登记对象冒充分析。', 'version_conflict')
            _, job = self.store.job(db, workspace, jobs[0])
            self.meanings.guard_job(db, actor, workspace, job)
            payload = value['payload']
            if current:
                self.meanings.consume(db, actor, workspace, value['version'], context['version'])
            intent, entity, _ = self.meanings.parents(db, actor, workspace, payload, context, current)
            analysis = value['analysis']
            latest = next((m for m in turns if m['message_id'] == analysis['latest_message_id']), None)
            if latest is None or latest['role'] != 'consumer' or latest['text'] != analysis['latest_quote']:
                raise Failure(409, '语义引用与当前原话中的顾客消息不同。', 'version_conflict')
            topics = [dict(label=label, source='fixed_neural_intent_candidate',
                message_id=latest['message_id'], quote=latest['text'], intent_version=intent['version'])
                for label in analysis['intent_candidates']]
            view.update(state='current_candidates' if current else 'historical_candidates',
                current_use_allowed=current, meaning_version=value['version'],
                source_versions=dict(intent=intent['version'], entity=entity['version'], meaning=value['version']),
                entities=entity['analysis']['items'], topic_candidates=topics,
                relations=analysis['relations'], conditions=analysis['conditions'],
                unresolved_slots=analysis['unresolved_slots'],
                model_versions=dict(intent=intent['payload']['model_version'], entity=entity['payload']['model_version'],
                    meaning=payload['model_version']))
            break
        # This is a derived view hash, not a newly persisted context or an authorization grant.
        return dict(view, view_sha256=digest(view))
