"""Original asynchronous meaning operation and guarded local review surfaces."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .meanings import Meanings
from .meaning_transport import MeaningEncoder
from .meaning_features import WARNING

def register_meaning_routes(app,http,support,python=None,assets=None):
    lib=Meanings(http.store,http.contracts,support);lib.initialize(MeaningEncoder(python,assets).configured());store=http.store
    @app.get('/local/workspaces/{w}/support/meanings/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w);head=db.execute('SELECT value FROM settings WHERE key=?',('meaning_model:'+w,)).fetchone();state=db.execute("SELECT value FROM settings WHERE key='meaning_runtime'").fetchone();can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone())
            return http.envelope(w,dict(model=lib.model(db,actor,w,json.loads(head[0]),False,False) if head else None,enabled=bool(state and json.loads(state[0])['enabled']),can_write=can,warning=WARNING))
    @app.post('/v1/workspaces/{w}/conversations/meaning:resolve')
    async def resolve(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'resolveConversationMeaning');key=request.headers.get('Idempotency-Key');op='resolveConversationMeaning'
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.guard_job(db,actor,w,json.loads(row[0]))
            else:lib.prepare(db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
    @app.get('/local/workspaces/{w}/support/meanings/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post('/local/workspaces/{w}/support/meanings/context:read')
    async def consume(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'meaning_version','conversation_version'}:raise Failure(422,'需原语义及当前上下文固定版本。')
        for ref in p.values():http.contracts.definition('common.schema.json','VersionRef',ref)
        with store.transaction() as db:return http.envelope(w,lib.consume(db,http.access(db,request,w),w,p['meaning_version'],p['conversation_version']))
    @app.post('/local/workspaces/{w}/support/meanings/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需完整原操作、标识和输入。')
        op=p['operation']
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if op=='resolveConversationMeaning':http.contracts.input(op,p['payload'])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier)
                if job['operation_id']!='resolveConversationMeaning':raise Failure(404,'语义任务不可访问。','not_found')
            else:raise Failure(422,'只核对语义解析与其任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
                v=json.loads(row['reply'])
                if op.startswith('cancelJob:'):
                    if v.get('job_id')!=identifier or v.get('workspace_id')!=w:raise Failure(409,'停止回执与原空间或任务不同。','version_conflict')
                    lib.guard_job(db,actor,w,job)
                else:lib.guard_job(db,actor,w,v)
                return http.envelope(w,dict(state='recorded',value=v))
            if op=='resolveConversationMeaning':
                lib.prepare(db,actor,w,p['payload'],False,False);stale=False
                try:lib.prepare(db,actor,w,p['payload'],True,False)
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            else:stale=job['revision']!=p['payload']['expected_revision']
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/support/meanings/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        kinds=dict(intents='support_intent_classification',entities='entity_extraction_result',results='support_meaning_result')
        if resource not in ['contexts','jobs',*kinds] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'语义资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY conversation,connection',(w,))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='resolveConversationMeaning' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,kinds[resource]))]
            page=store.page(db,actor,w,encode(dict(resource='meaning:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='contexts':
                    ctx,conversation=lib.context(db,actor,w,ref,False);v=dict(conversation,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                elif resource=='intents':v=lib.intents.read(db,actor,w,ref['id'])
                elif resource=='entities':
                    v=lib.entities.read(db,actor,w,ref['id']);ctx=lib.object(db,actor,w,v['payload']['conversation_version'],'support_context');v=dict(v,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                elif resource=='jobs':v=lib.guard_job(db,actor,w,ref)
                else:v=lib.read(db,actor,w,ref['id'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return lib
