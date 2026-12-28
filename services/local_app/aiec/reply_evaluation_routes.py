"""Public feedback contract with separately authenticated fixture observations."""
import json
from .reply_evaluation import ReplyEvaluation, RATINGS
from .store import Failure, digest, encode
from fastapi import Request


def register_reply_evaluation_routes(app, context, http):
    lib = ReplyEvaluation(context)
    lib.initialize()
    store = http.store
    app.state.reply_evaluation = lib

    def mutation(request, workspace, operation, payload, action, validate):
        if len(request.headers.getlist('Idempotency-Key')) != 1:
            raise Failure(422, '需要唯一的原提交标识。')
        key = request.headers['Idempotency-Key']
        def before(db, actor):
            lib.guard(db, actor, workspace)
            row = db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?', (workspace, actor, operation, key)).fetchone()
            if row:
                result = json.loads(row[0])
                if operation in ['recordReplyFeedback', 'recordReplyReview']:
                    lib.feedback(db, actor, workspace, result['data']['feedback']['version'])
                elif operation == 'observeReplyForEvaluation':
                    lib.reply(db, actor, workspace, result['version'])
                else:
                    lib.improvement(db, actor, workspace, result['version'])
            else:
                lib.guard(db, actor, workspace, True)
                validate(db, actor)
        return store.command(http.token(request), workspace, operation, key, payload, lambda db, actor:(200, action(db, actor)), before)[1]

    @app.get('/local/workspaces/{workspace}/support/evaluation/setup')
    def setup(workspace: str, request: Request):
        http.query(request, [])
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db, request, workspace)
            lib.guard(db, actor, workspace)
            can_write = bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1", (actor, workspace)).fetchone())
            return http.envelope(workspace, dict(can_write=can_write, evaluation_only=True, native_operation='recordReplyFeedback',
                consumer_feedback='signed_local_fixture_only', consumer_identity_verified=False, vendor_verified=False,
                maximum_replies=2000, maximum_feedback=5000, maximum_improvements=500,
                meaning='运营复核与签名虚构消费者反馈分列；公开接入原话不证明模型生成或渠道送达。'))

    @app.post('/local/workspaces/{workspace}/support/evaluation/replies')
    async def observe(workspace: str, request: Request):
        http.query(request, [])
        p = await http.json_body(request)
        result = mutation(request, workspace, 'observeReplyForEvaluation', p,
            lambda db, actor:lib.observe(db, actor, workspace, p), lambda db, actor:lib.source_reply(db, actor, workspace, p))
        return http.envelope(workspace, result)

    @app.post('/v1/workspaces/{workspace}/reply-feedback')
    async def record(workspace: str, request: Request):
        http.query(request, [])
        raw = await request.body()
        p = await http.body(request, 'recordReplyFeedback')
        if request.headers.get('X-AIEC-Support-Adapter') is not None or request.headers.get('X-AIEC-Support-Signature') is not None:
            config = context.authenticate(request.url.path, request.method, raw, request.headers)
            if len(request.headers.getlist('Idempotency-Key')) != 1 or not 1 <= len(request.headers['Idempotency-Key']) <= 200:
                raise Failure(422, '签名反馈需唯一且不超过200字符的原标识。')
            key = request.headers['Idempotency-Key']
            with store.transaction() as db:
                actor, _, message = lib.signed_context(db, workspace, p, config)
                principal = 'fixture:' + config['adapter_id']
                old = db.execute('SELECT * FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?', (workspace, principal, 'recordReplyFeedback', key)).fetchone()
                if old:
                    if old['fingerprint'] != digest(p):
                        raise Failure(409, '同一签名提交标识对应的反馈已变化。', 'idempotency_conflict')
                    result = json.loads(old['reply'])
                    lib.feedback(db, actor, workspace, result['data']['feedback']['version'])
                else:
                    result = lib.record(db, actor, workspace, p, signed=(config, message, raw))
                    http.contracts.output('recordReplyFeedback', 200, http.envelope(workspace, result))
                    db.execute('INSERT INTO commands VALUES(?,?,?,?,?,?,?)', (workspace, principal, 'recordReplyFeedback', key, digest(p), 200, encode(result)))
            return http.reply('recordReplyFeedback', 200, workspace, result)
        result = mutation(request, workspace, 'recordReplyFeedback', p,
            lambda db, actor:lib.record(db, actor, workspace, p), lambda db, actor:lib.prepare(db, actor, workspace, p))
        return http.reply('recordReplyFeedback', 200, workspace, result)

    @app.post('/local/workspaces/{workspace}/support/evaluation/reviews')
    async def review(workspace: str, request: Request):
        http.query(request, [])
        p = await http.json_body(request)
        if not isinstance(p, dict) or set(p) != {'feedback', 'relevance'} or p['relevance'] not in RATINGS:
            raise Failure(422, '运营复核需原反馈内容及明确的相关性评分。')
        http.contracts.input('recordReplyFeedback', p['feedback'])
        result = mutation(request, workspace, 'recordReplyReview', p,
            lambda db, actor:lib.record(db, actor, workspace, p['feedback'], p['relevance']), lambda db, actor:lib.prepare(db, actor, workspace, p['feedback']))
        return http.reply('recordReplyFeedback', 200, workspace, result)

    @app.post('/local/workspaces/{workspace}/support/evaluation/improvements')
    async def improve(workspace: str, request: Request):
        http.query(request, [])
        p = await http.json_body(request)
        result = mutation(request, workspace, 'planReplyImprovement', p,
            lambda db, actor:lib.improve(db, actor, workspace, p), lambda db, actor:lib.feedback(db, actor, workspace, p['feedback_version']) if isinstance(p, dict) and 'feedback_version' in p else None)
        return http.envelope(workspace, result)

    @app.post('/local/workspaces/{workspace}/support/evaluation/summary')
    async def summary(workspace: str, request: Request):
        http.query(request, [])
        p = await http.json_body(request)
        with store.connection() as db:
            db.execute('BEGIN')
            return http.envelope(workspace, lib.summary(db, http.access(db, request, workspace), workspace, p))

    @app.get('/local/workspaces/{workspace}/support/evaluation/{kind}')
    def listing(workspace: str, kind: str, request: Request, limit: int=20, cursor: str | None=None):
        http.query(request, ['limit', 'cursor'])
        if kind not in ['replies', 'feedback', 'improvements']:
            raise Failure(404, '评估资源不可访问。', 'not_found')
        if not 1 <= limit <= 100 or cursor is not None and len(cursor) > 2000:
            raise Failure(422, '评估分页参数无效。')
        with store.transaction() as db:
            return http.envelope(workspace, lib.listing(db, http.access(db, request, workspace), workspace, kind, limit, cursor))

    @app.get('/local/workspaces/{workspace}/support/evaluation/{kind}/{identifier}')
    def read(workspace: str, kind: str, identifier: str, request: Request):
        http.query(request, [])
        readers = dict(replies=('support_evaluation_reply', lib.reply), feedback=('support_evaluation_feedback', lib.feedback), improvements=('support_evaluation_improvement', lib.improvement))
        if kind not in readers:
            raise Failure(404, '评估资源不可访问。', 'not_found')
        with store.connection() as db:
            db.execute('BEGIN')
            actor = http.access(db, request, workspace)
            lib.guard(db, actor, workspace)
            value = store.object(db, workspace, identifier, readers[kind][0])[0]
            return http.envelope(workspace, readers[kind][1](db, actor, workspace, value['version']))
    return lib
