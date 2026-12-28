"""Original read-only quick-reply query and recoverable business-service entry."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .quick_replies import QuickReplies,definition,WARNING
from .quick_reply_presets import starters

def register_quick_reply_routes(app,http,support):
    lib=QuickReplies(http.store,http.contracts,support);lib.initialize();store=http.store;root='/local/workspaces/{w}/support/quick-replies'
    def edit_operation(op):
        parts=op.split(':')
        if len(parts)!=3 or parts[0]!='saveQuickReply' or parts[1] not in ['rule','knowledge']:raise Failure(422,'快捷准备操作无效。')
        http.contracts.definition('common.schema.json','Id',parts[2]);return parts[1],parts[2]
    @app.get(root+'/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,w);lib.guard(db,actor,w);can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone());return http.envelope(w,dict(can_write=can,engine=definition(),starters=starters(),warning=WARNING))
    @app.put(root+'/{kind}/versions/{identifier}')
    async def save(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);op='saveQuickReply:'+kind+':'+identifier;edit_operation(op);key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.version(db,actor,w,kind,json.loads(row[0])['version'],False)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save(db,actor,w,kind,identifier,p)),guard);return http.envelope(w,v)
    @app.get(root+'/{kind}/versions/{identifier}')
    def version(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,w);v,_=store.object(db,w,identifier,'support_quick_reply_'+kind);return http.envelope(w,lib.version(db,actor,w,kind,v['version'],False))
    @app.post('/v1/workspaces/{w}/quick-replies:suggest')
    async def suggest(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'suggestQuickReplies')
        with store.connection() as db:
            db.execute('BEGIN')
            return http.reply('suggestQuickReplies',200,w,lib.suggest(db,http.access(db,request,w),w,p))
    @app.post(root+'/options:enter')
    async def enter(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);op='useQuickReply';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.guard_reply(db,actor,w,json.loads(row[0]))
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.enter(db,actor,w,p)),guard);return http.envelope(w,v)
    @app.get(root+'/drafts/{conversation}')
    def draft(w:str,conversation:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',conversation)
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,w);lib.guard(db,actor,w);lib.support.read(db,actor,w,conversation);ref=lib.head(db,w,'draft',conversation);v=lib.read(db,actor,w,'service',ref['id']) if ref else None
            if v and v['conversation_id']!=conversation:raise Failure(409,'草稿会话绑定不同。','version_conflict')
            return http.envelope(w,dict(version=ref,service=v))
    @app.get(root+'/{kind}/records/{identifier}')
    def record(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN')
            return http.envelope(w,lib.read(db,http.access(db,request,w),w,kind,identifier))
    @app.post(root+'/services/context:read')
    async def service_context(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'service_version'}:raise Failure(422,'需原业务服务输入版本。')
        with store.connection() as db:
            db.execute('BEGIN')
            return http.envelope(w,lib.service_context(db,http.access(db,request,w),w,p['service_version']))
    @app.post(root+'/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原快捷操作、标识和完整输入。')
        op=p['operation'];kind=identifier=None
        if op!='useQuickReply':kind,identifier=edit_operation(op)
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,w);lib.guard(db,actor,w);row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同快捷输入。','idempotency_conflict')
                v=json.loads(row['reply'])
                if kind:lib.version(db,actor,w,kind,v['version'],False)
                else:lib.guard_reply(db,actor,w,v)
                return http.envelope(w,dict(state='recorded',value=v))
            stale=False;payload=p['payload']
            if kind:
                try:lib.save(db,actor,w,kind,identifier,payload,True)
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            else:
                if not isinstance(payload,dict) or set(payload)!={'query','query_sha256','option_id','confirmed_text','expected_draft_version'} or payload['confirmed_text'] is not True:raise Failure(422,'原业务入口输入不完整。')
                lib.prepare(db,actor,w,payload['query'],False)
                try:
                    ctx=lib.prepare(db,actor,w,payload['query']);r,_=lib.calculate(db,w,ctx);option=next((x for x in r['data']['options'] if x['id']==payload['option_id']),None)
                    stale=digest(r)!=payload['query_sha256'] or option is None or option['registered_workflow_id']=='support.draft.review' and lib.head(db,w,'draft',ctx['context']['conversation_id'])!=payload['expected_draft_version']
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get(root+'/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor']);resources=['contexts','meanings','rules','knowledge','products','uses','services']
        if resource not in resources or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'快捷资源或分页无效。')
        with store.connection() as db:
            db.execute('BEGIN')
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY conversation,connection',(w,))]
            elif resource=='products':refs=[json.loads(r[0])['latest_version'] for r in db.execute('SELECT body FROM product_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource in ['rules','knowledge']:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM quick_reply_heads WHERE workspace=? AND kind=? ORDER BY id',(w,'rule' if resource=='rules' else 'knowledge'))]
            else:
                kind='support_meaning_result' if resource=='meanings' else 'support_quick_reply_use' if resource=='uses' else 'support_quick_reply_service';refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,kind))]
            page=store.page(db,actor,w,encode(dict(resource='quick-reply:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='contexts':ctx,conversation=lib.meanings.context(db,actor,w,ref,False);v=dict(conversation,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                elif resource=='meanings':v=lib.meanings.read(db,actor,w,ref['id'])
                elif resource=='products':v=lib.product(db,actor,w,ref,True)
                elif resource in ['rules','knowledge']:v=lib.version(db,actor,w,'rule' if resource=='rules' else 'knowledge',ref,False)
                else:v=lib.read(db,actor,w,'use' if resource=='uses' else 'service',ref['id'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return lib
