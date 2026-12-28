"""Original extractEntities operation and local versioned candidate policy/results."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .entity_extractions import EntityExtractions,definition
from .entity_transport import EntityEncoder
from .entity_features import WARNING

def register_entity_extraction_routes(app,http,support,python=None,assets=None):
    lib=EntityExtractions(http.store,http.contracts,support);lib.initialize(EntityEncoder(python,assets).configured());store=http.store
    @app.get('/local/workspaces/{w}/support/entities/extraction/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w);head=db.execute('SELECT value FROM settings WHERE key=?',('entity_model:'+w,)).fetchone();state=db.execute("SELECT value FROM settings WHERE key='entity_runtime'").fetchone();can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone())
            return http.envelope(w,dict(model=lib.model(db,actor,w,json.loads(head[0]),False,False) if head else None,enabled=bool(state and json.loads(state[0])['enabled']),can_write=can,warning=WARNING))
    @app.put('/local/workspaces/{w}/support/entities/extraction/policies/{identifier}')
    async def save(w:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);op='saveEntityPolicy:'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.policy(db,actor,w,json.loads(row[0])['version'],False,False)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_policy(db,actor,w,identifier,p)),guard);return http.envelope(w,v)
    @app.get('/local/workspaces/{w}/support/entities/extraction/policies/{identifier}')
    def policy(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);ref=lib.head(db,w,identifier)
            if not ref:raise Failure(404,'实体策略不可访问。','not_found')
            return http.envelope(w,lib.policy(db,actor,w,ref,False,False))
    @app.post('/v1/workspaces/{w}/conversations/entities:extract')
    async def extract(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'extractEntities');op='extractEntities';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.guard_job(db,actor,w,json.loads(row[0]))
            else:lib.prepare(db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
    @app.get('/local/workspaces/{w}/support/entities/extraction/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post('/local/workspaces/{w}/support/entities/extraction/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、标识及完整输入。')
        op=p['operation'];identifier=None
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if op=='extractEntities':http.contracts.input(op,p['payload'])
            elif op.startswith('saveEntityPolicy:'):
                identifier=op.split(':',1)[1];http.contracts.definition('common.schema.json','Id',identifier)
                if not isinstance(p['payload'],dict) or set(p['payload'])!={'expected_version','name','active','catalog_version','confirmed_local_processing'}:raise Failure(422,'原策略输入不完整。')
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier)
                if job['operation_id']!='extractEntities':raise Failure(404,'实体任务不可访问。','not_found')
            else:raise Failure(422,'此入口仅核对实体提取及其策略/任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识已对应不同输入。','idempotency_conflict')
                v=json.loads(row['reply'])
                if op.startswith('saveEntityPolicy:'):lib.policy(db,actor,w,v['version'],False,False)
                elif op.startswith('cancelJob:'):
                    if v.get('job_id')!=identifier or v.get('workspace_id')!=w:raise Failure(409,'停止回执与原任务/空间不同。','version_conflict')
                    lib.guard_job(db,actor,w,job)
                else:lib.guard_job(db,actor,w,v)
                return http.envelope(w,dict(state='recorded',value=v))
            stale=False
            if op=='extractEntities':
                ctx=lib.prepare(db,actor,w,p['payload'],False,False);head=db.execute('SELECT ref FROM support_heads WHERE workspace=? AND connection=? AND conversation=?',(w,ctx['context']['connection_id'],ctx['context']['conversation_id'])).fetchone();model=db.execute('SELECT value FROM settings WHERE key=?',('entity_model:'+w,)).fetchone();stale=not head or json.loads(head[0])!=p['payload']['conversation_version'] or not model or json.loads(model[0])!=p['payload']['model_version'] or lib.head(db,w,ctx['policy']['policy_id'])!=p['payload']['evaluation_policy_version'] or not ctx['policy']['definition']['active'] or ctx['model']['definition']!=definition() or ctx['policy']['engine']!=definition()
                catalog=ctx['policy']['definition']['catalog_version']
                if catalog:
                    c=lib.catalogs.read(db,actor,w,catalog);latest=lib.catalogs.current(db,actor,w,c['catalog_id']);stale=stale or latest['version']!=catalog or not latest['active']
            elif op.startswith('saveEntityPolicy:'):stale=lib.head(db,w,identifier)!=p['payload']['expected_version']
            else:stale=job['revision']!=p['payload']['expected_revision']
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/support/entities/extraction/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in ['contexts','policies','catalogs','jobs','results'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'实体资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY conversation,connection',(w,))]
            elif resource=='policies':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM entity_extraction_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource=='catalogs':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM entity_catalog_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='extractEntities' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='entity_extraction_result' ORDER BY created DESC,id DESC",(w,))]
            page=store.page(db,actor,w,encode(dict(resource='entity-extraction:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='contexts':
                    ctx=lib.object(db,actor,w,ref,'support_context');v,_=support.read(db,actor,w,ctx['conversation_id'],ref['id'])
                elif resource=='policies':v=lib.policy(db,actor,w,ref,False,False)
                elif resource=='catalogs':v=lib.catalogs.read(db,actor,w,ref)
                elif resource=='jobs':v=lib.guard_job(db,actor,w,ref)
                else:v=lib.read(db,actor,w,ref['id'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return lib
