"""Immutable corpus insights over original archives and existing semantic producers.

This does not compute the service KPIs owned by TKT-060. The window selects
archives; each chosen conversation's complete public transcript is analysed.
"""
import itertools
import json

from .conditions import instant
from .store import Failure, digest, encode, now

WARNING = '仅为已保存会话的模型候选汇总，未证明商品事实、身份、业务效果或服务执行权限。'
SCOPE = '时间和字面关键词需命中同一条归档消息；分析选中会话的完整公开原话，可能包含窗口外消息。每个实例/会话只取命中归档中最新生成的上下文；主题可多选，实体按类型和原文精确分组，不合并同义词。'


class HistoryAnalysis:
    def __init__(self, history, semantic):
        self.history, self.semantic = history, semantic
        self.support, self.store = history.context, history.store

    def precheck(self, db, actor, w, payload, key):
        self.support.guard(db, actor, w, 'support.draft')
        self.history.policy(db, actor, w, 'retention', payload['retention_policy_ref'])
        cached = db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',
            (w, actor, 'analyseConversationHistory', key)).fetchone()
        if cached:
            self.read(db, actor, w, json.loads(cached[0])['version']['id'])

    def create(self, db, actor, w, payload):
        ids, retention = self.history.matching(db, actor, w, payload)
        groups, archives, refs = {}, [], [retention, self.history.policy(db, actor, w, 'access')]
        for identifier in ids:
            archive, ctx = self.history.archive_context(db, actor, w, identifier)
            archives.append(archive)
            refs.append(archive['version'])
            key = (ctx['connection_id'], ctx['conversation_id'])
            rank = (instant(ctx['created_at']), ctx['version']['revision'], ctx['version']['id'])
            if key not in groups or rank > groups[key][0]:
                groups[key] = (rank, archive, ctx)
        if len(groups) > 50:
            raise Failure(413, '单份分析最多50个去重会话，请缩小查询范围；未生成部分报告。')
        conversations, topics, entities, pairs = [], {}, {}, {}
        pair_count = 0
        for key in sorted(groups):
            _, archive, ctx = groups[key]
            view = self.semantic.read(db, actor, w, ctx['conversation_id'], ctx['version']['id'])
            refs.extend(view['source_versions'].values())
            evidence = dict(archive_version=archive['version'], context_version=ctx['version'],
                connection_id=ctx['connection_id'], conversation_id=ctx['conversation_id'],
                consumer_id=ctx['consumer_id'])
            conversations.append(dict(**evidence, semantic=view))
            for label in sorted({t['label'] for t in view['topic_candidates']}):
                row = topics.setdefault(label, dict(label=label, evidence=[]))
                row['evidence'].append(dict(**evidence, mentions=[t for t in view['topic_candidates'] if t['label'] == label]))
            unique = sorted({(e['kind'], e['text']) for e in view['entities']})
            for kind, text in unique:
                row = entities.setdefault((kind, text), dict(kind=kind, text=text, evidence=[]))
                row['evidence'].append(dict(**evidence, mentions=[e for e in view['entities'] if (e['kind'], e['text']) == (kind, text)]))
            for left, right in itertools.combinations(unique, 2):
                pair_count += 1
                if pair_count > 25000:
                    raise Failure(413, '实体共现超过25000项核对上限，未生成部分报告。')
                row = pairs.setdefault((left, right), dict(left=dict(kind=left[0], text=left[1]),
                    right=dict(kind=right[0], text=right[1]), evidence=[]))
                row['evidence'].append(evidence)
        analyzed = sum(c['semantic']['meaning_version'] is not None for c in conversations)
        def facets(rows):
            return [dict(row, conversation_count=len(row['evidence']), analyzed_denominator=analyzed)
                for _, row in sorted(rows.items(), key=lambda item: (-len(item[1]['evidence']), item[0]))]
        selected = {c['archive_version']['id'] for c in conversations}
        analysis = dict(counts=dict(matched_archives=len(ids), selected_conversations=len(conversations),
            analyzed_conversations=analyzed, unknown_conversations=len(conversations)-analyzed),
            conversations=conversations, topics=facets(topics), entities=facets(entities), cooccurrences=facets(pairs),
            superseded_archives=[a['version'] for a in archives if a['version']['id'] not in selected],
            scope=SCOPE, unknown_meaning='未分析/当前分析不适用均不当作零主题；分母只包含有可用分析的选中会话。')
        # Keep the original references and exact analysis; reading never recomputes from new messages/models.
        unique_refs = list({encode(ref): ref for ref in refs}.values())
        content = encode(dict(query=payload, analysis=analysis, source_versions=unique_refs,
            verified_facts=False, evaluation_only=True, warning=WARNING)).encode()
        if len(content) > 8*1024*1024:
            raise Failure(413, '分析报告超过8MiB本机上限，未截断或生成部分报告。')
        artifact = self.support.service.artifact(db, w, content, 'application/json', unique_refs)
        value = self.store.put(db, w, 'support_history_analysis', dict(query=payload, analysis=analysis,
            artifact=artifact, input_versions=unique_refs+[artifact['version']], created_at=now(),
            created_by=actor, verified_facts=False, evaluation_only=True, warning=WARNING))
        self.store.audit(db, actor, w, 'support.history_analysed', value['version']['id'])
        return value

    def read(self, db, actor, w, identifier):
        value = self.store.object(db, w, identifier, 'support_history_analysis')[0]
        self.support.lineage(db, actor, w, [value['version']])
        # Validate instance binding and immutable archive identity, including omitted older revisions.
        for ref in value['input_versions']:
            kind = db.execute('SELECT kind FROM objects WHERE workspace=? AND id=?', (w, ref['id'])).fetchone()
            if kind and kind[0] == 'support_archive':
                self.history.archive_context(db, actor, w, ref['id'])
        return value

    def list(self, db, actor, w, limit, cursor):
        self.history.setup(db, actor, w)
        ids = [r[0] for r in db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_history_analysis' ORDER BY created DESC,id DESC", (w,))]
        scope = encode(dict(operation='support_history_analyses_v1', limit=limit))
        page = self.store.page(db, actor, w, scope, ids, dict(id=w, revision=1, sha256=digest(ids)), limit, cursor)
        values = [self.read(db, actor, w, identifier) for identifier in page['items']]
        page['items'] = [dict(version=v['version'], created_at=v['created_at'], query=v['query'], counts=v['analysis']['counts']) for v in values]
        return page

    def artifact_access(self, db, actor, w, artifact):
        ids = [r[0] for r in db.execute("""SELECT id FROM objects WHERE workspace=? AND kind='support_history_analysis'
            AND json_extract(body,'$.artifact.version.id')=?""", (w, artifact['version']['id']))]
        for identifier in ids:
            self.read(db, actor, w, identifier)
