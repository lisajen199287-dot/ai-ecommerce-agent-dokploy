"""Support HTTP routes over the context service and shared local protocol."""
from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from .store import Failure


def register_support_routes(app,support_context,http):
    store,contracts=http.store,http.contracts
    token,envelope,reply=http.token,http.envelope,http.reply
    json_body,body,access=http.json_body,http.body,http.access
    profit_query=http.query
    support_adapter_profile=support_context.profile_file
    from .support_lifecycle import SupportLifecycle
    lifecycle=SupportLifecycle(support_context);lifecycle.initialize()
    app.state.support_lifecycle=lifecycle
    from .support_history import SupportHistory
    history=SupportHistory(support_context);history.initialize()
    app.state.support_history=history
    from .entity_catalog_routes import register_entity_catalog_routes
    app.state.entity_catalogs=register_entity_catalog_routes(app,support_context,http)
    from .reply_evaluation_routes import register_reply_evaluation_routes
    register_reply_evaluation_routes(app,support_context,http)
    from .support_context_analysis import ContextAnalysis
    context_analysis=ContextAnalysis(support_context)

    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}/semantic-context')
    def semantic_context(workspace:str,conversation:str,request:Request,context_version:str|None=None):
        profit_query(request,['context_version'])
        if context_version is not None:contracts.definition('common.schema.json','Id',context_version)
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,context_analysis.read(db,actor,workspace,conversation,context_version))

    from .support_history_analysis import HistoryAnalysis
    history_analysis=HistoryAnalysis(history,context_analysis)
    app.state.support_history_analysis=history_analysis

    @app.post('/local/workspaces/{workspace}/support/history/analyses')
    async def history_analyse(workspace:str,request:Request):
        profit_query(request,[]);payload=await json_body(request)
        contracts.definition('local-history-analysis.schema.json','Create',payload)
        key=request.headers.get('Idempotency-Key')
        status,value=store.command(token(request),workspace,'analyseConversationHistory',key,payload,
            lambda db,actor:(200,history_analysis.create(db,actor,workspace,payload)),
            lambda db,actor:history_analysis.precheck(db,actor,workspace,payload,key))
        return envelope(workspace,value)

    @app.get('/local/workspaces/{workspace}/support/history/analyses')
    def history_analyses(workspace:str,request:Request,limit:int=10,cursor:str|None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=50 or cursor is not None and len(cursor)>2000:raise Failure(422,'历史分析分页参数无效。')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,history_analysis.list(db,actor,workspace,limit,cursor))

    @app.get('/local/workspaces/{workspace}/support/history/analyses/{identifier}')
    def history_analysis_read(workspace:str,identifier:str,request:Request):
        profit_query(request,[]);contracts.definition('common.schema.json','Id',identifier)
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,history_analysis.read(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/support/history/setup')
    def history_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,history.setup(db,actor,workspace))

    @app.post('/v1/workspaces/{workspace}/conversation-history:archive')
    async def history_archive(workspace: str,request: Request):
        profit_query(request,[]);payload=await body(request,'archiveConversation')
        key=request.headers.get('Idempotency-Key')
        def precheck(db,actor):
            history.prepare(db,actor,workspace,payload)
            cached=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',
                (workspace,actor,'archiveConversation',key)).fetchone()
            if cached:
                import json
                history.read(db,actor,workspace,json.loads(cached[0])['data']['archive_version']['id'])
        status,value=store.command(token(request),workspace,'archiveConversation',key,payload,
            lambda db,actor:(200,history.archive(db,actor,workspace,payload)),
            precheck)
        return reply('archiveConversation',status,workspace,value)

    @app.post('/v1/workspaces/{workspace}/conversation-history:search')
    async def history_search(workspace: str,request: Request):
        profit_query(request,[]);payload=await body(request,'searchConversationHistory')
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return reply('searchConversationHistory',200,workspace,history.search(db,actor,workspace,payload))

    @app.get('/local/workspaces/{workspace}/support/history/archives/{identifier}')
    def history_read(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,history.read(db,actor,workspace,identifier))

    @app.get('/local/workspaces/{workspace}/support/history/contexts/{identifier}')
    def history_context(workspace: str,identifier: str,request: Request):
        profit_query(request,[]);contracts.definition('common.schema.json','Id',identifier)
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);support_context.guard(db,actor,workspace)
            row=db.execute("SELECT id FROM objects WHERE workspace=? AND kind='support_archive' AND json_extract(body,'$.context_version.id')=? ORDER BY created DESC,id DESC LIMIT 1",(workspace,identifier)).fetchone()
            if not row:raise Failure(404,'当前空间没有此固定上下文的可访问归档。','not_found')
            return envelope(workspace,history.read(db,actor,workspace,row[0]))

    @app.get('/local/workspaces/{workspace}/support/setup')
    def support_setup(workspace: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,support_context.setup(db,actor,workspace))


    @app.post('/v1/workspaces/{workspace}/conversations/{conversation}/messages:ingest')
    async def support_ingest(workspace: str,conversation: str,request: Request):
        profit_query(request,[])
        raw=await request.body();config=support_context.authenticate(request.url.path,request.method,raw,request.headers)
        payload=await body(request,'ingestConversationMessages')
        with store.transaction() as db:value=support_context.ingest(db,workspace,conversation,payload,request.headers.get('Idempotency-Key'),config,raw)
        return reply('ingestConversationMessages',200,workspace,value)


    @app.post('/local/workspaces/{workspace}/support/fixtures/ingest')
    async def support_fixture_ingest(workspace: str,request: Request):
        from .support_adapter import AdapterClient
        profit_query(request,[]);payload=await json_body(request);session_token=token(request)
        if len(request.headers.getlist('Idempotency-Key'))!=1:raise Failure(422,'需要唯一的原接入标识。')
        key=request.headers['Idempotency-Key']
        def relay():
            with store.connection() as db:
                db.execute('BEGIN');actor=store.actor(db,session_token)
                config=support_context.fixture_input(db,actor,workspace,payload,key)
            # No SQLite writer transaction is held across either loopback HTTP hop.
            result=AdapterClient(support_adapter_profile).request(workspace,payload['conversation_id'],payload['ingestion'],key,config)
            with store.connection() as db:
                db.execute('BEGIN');actor=store.actor(db,session_token)
                current=support_context.fixture_input(db,actor,workspace,payload,key)
                if current!=config:raise Failure(409,'本机适配器登记已改变，先核对原接入结果。','version_conflict')
                if result['state']=='received':
                    contracts.output('ingestConversationMessages',200,envelope(workspace,result['result']))
                    public=result['result']['data']['conversation']
                    value,_=support_context.read(db,actor,workspace,payload['conversation_id'],public['version']['id'])
                    if value!=public:raise Failure(409,'接入回执与当前可核验固定版本不同。','version_conflict')
            return result
        return envelope(workspace,await run_in_threadpool(relay))


    @app.get('/local/workspaces/{workspace}/support/conversations')
    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}/history')
    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}/drafts')
    def support_list(workspace: str,request: Request,conversation: str | None=None,limit: int=20,cursor: str | None=None):
        profit_query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'客服分页参数无效。')
        kind=request.url.path.rsplit('/',1)[1]
        with store.transaction() as db:
            actor=access(db,request,workspace)
            return envelope(workspace,support_context.listing(db,actor,workspace,kind,limit,cursor,conversation))


    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}/versions/{version}')
    def support_version(workspace: str,conversation: str,version: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);value,ctx=support_context.read(db,actor,workspace,conversation,version)
            return envelope(workspace,dict(conversation=value,context=ctx,evaluation_only=True))


    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}')
    def support_current_version(workspace: str,conversation: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace);value,ctx=support_context.read(db,actor,workspace,conversation)
            return envelope(workspace,dict(conversation=value,context=ctx,evaluation_only=True))


    @app.post('/local/workspaces/{workspace}/support/drafts')
    async def support_save_draft(workspace: str,request: Request):
        profit_query(request,[]);payload=await json_body(request)
        status,value=store.command(token(request),workspace,'createSupportLocalDraft',request.headers.get('Idempotency-Key'),payload,
            lambda db,actor:(200,support_context.create_draft(db,actor,workspace,payload)),lambda db,actor:support_context.draft_input(db,actor,workspace,payload))
        return JSONResponse(envelope(workspace,value),status)


    @app.get('/local/workspaces/{workspace}/support/drafts/{identifier}')
    def support_read_draft(workspace: str,identifier: str,request: Request):
        profit_query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=access(db,request,workspace)
            return envelope(workspace,support_context.draft(db,actor,workspace,identifier))



    @app.post('/v1/workspaces/{workspace}/conversations/{conversation}:transition')
    async def support_transition(workspace: str,conversation: str,request: Request):
        profit_query(request,[]);payload=await body(request,'transitionConversation')
        if len(request.headers.getlist('Idempotency-Key'))!=1:raise Failure(422,'需要唯一的原状态操作标识。')
        with store.transaction() as db:
            actor=access(db,request,workspace);value=lifecycle.transition(db,actor,workspace,conversation,payload,request.headers['Idempotency-Key'])
        return reply('transitionConversation',200,workspace,value)

    @app.get('/v1/workspaces/{workspace}/conversations/{conversation}/transitions')
    def support_transition_history(workspace: str,conversation: str,request: Request,version: int | None=None,limit: int=20,cursor: str | None=None):
        profit_query(request,['version','limit','cursor'])
        with store.transaction() as db:
            actor=access(db,request,workspace);value=lifecycle.history(db,actor,workspace,conversation,version,limit,cursor)
            return reply('listConversationTransitions',200,workspace,value)

    @app.get('/local/workspaces/{workspace}/support/conversations/{conversation}/service-context')
    def support_service_context(workspace: str,conversation: str,request: Request,context_version: str | None=None):
        profit_query(request,['context_version'])
        with store.transaction() as db:
            actor=access(db,request,workspace);value=lifecycle.service_context(db,actor,workspace,conversation,context_version)
            return envelope(workspace,value)

    @app.post('/local/workspaces/{workspace}/support/conversations/{conversation}/state-commands:stop')
    async def support_stop_transition(workspace: str,conversation: str,request: Request):
        profit_query(request,[]);payload=await json_body(request)
        if not isinstance(payload,dict) or set(payload)!={'submission_key','payload'}:raise Failure(422,'核对原状态操作内容和标识。')
        with store.transaction() as db:
            actor=access(db,request,workspace);value=lifecycle.stop(db,actor,workspace,conversation,payload['submission_key'],payload['payload'])
            return envelope(workspace,value)
