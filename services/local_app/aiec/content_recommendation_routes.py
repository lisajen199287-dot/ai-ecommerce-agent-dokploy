"""Local preparation and the original recommendProducts asynchronous endpoint."""
import json
from fastapi import Request
from .content_features import WARNING
from .content_recommendations import ContentRecommendations
from .content_transport import ContentEncoder
from .store import Failure,digest,encode

def register_content_recommendation_routes(app,http,python=None,assets=None):
    library=ContentRecommendations(http.store,http.contracts);library.initialize(ContentEncoder(python,assets).configured());store=http.store
    @app.get('/local/workspaces/{w}/content-recommendations/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read');r=db.execute('SELECT value FROM settings WHERE key=?',('content_model:'+w,)).fetchone();model=library.model(db,actor,w,json.loads(r[0]),runtime=False) if r else None
            can=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone());state=db.execute("SELECT value FROM settings WHERE key='content_runtime'").fetchone()
            return http.envelope(w,dict(model=model,enabled=bool(state and json.loads(state[0])['enabled']),can_write=can,maximum_products=30,warning=WARNING))
    @app.put('/local/workspaces/{w}/content-recommendations/{kind}/{identifier}')
    async def save(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        if kind not in ['catalogs','schemes']:raise Failure(404,'准备类型不存在。','not_found')
        name='catalog' if kind=='catalogs' else 'scheme';p=await http.json_body(request);op='saveRecommendation:'+name+':'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.version(db,actor,w,json.loads(row[0])['version'],name,False)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,library.save(db,actor,w,name,identifier,p)),guard);return http.envelope(w,v)
    @app.get('/local/workspaces/{w}/content-recommendations/{kind}/{identifier}')
    def read(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w)
            if kind=='results':v=library.read(db,actor,w,identifier)
            elif kind in ['catalogs','schemes']:
                name='catalog' if kind=='catalogs' else 'scheme';ref=library.head(db,w,name,identifier)
                if ref is None:raise Failure(404,'推荐准备不存在。','not_found')
                v=library.version(db,actor,w,ref,name,False)
            else:raise Failure(404,'推荐资源不存在。','not_found')
            return http.envelope(w,v)
    @app.post('/v1/workspaces/{w}/recommendations')
    async def recommend(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'recommendProducts');key=request.headers.get('Idempotency-Key');op='recommendProducts'
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.guard_job(db,actor,w,json.loads(row[0]))
            else:library.prepare(db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,library.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
    @app.post('/local/workspaces/{w}/content-recommendations/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、标识及完整输入。')
        op=p['operation']
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if op=='recommendProducts':http.contracts.input(op,p['payload'])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,current=store.job(db,w,identifier)
                if current['operation_id']!='recommendProducts':raise Failure(404,'推荐任务不可访问。','not_found')
            elif op.startswith('saveRecommendation:'):
                parts=op.split(':')
                if len(parts)!=3 or parts[1] not in ['catalog','scheme'] or not isinstance(p['payload'],dict):raise Failure(422,'准备操作或输入无效。')
                http.contracts.definition('common.schema.json','Id',parts[2])
            else:raise Failure(422,'此入口只核对推荐及其任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识已对应其他输入。','idempotency_conflict')
                value=json.loads(row['reply'])
                if op.startswith('saveRecommendation:'):library.version(db,actor,w,value['version'],parts[1],False)
                elif op.startswith('cancelJob:'):
                    if value.get('job_id')!=identifier or value.get('workspace_id')!=w:raise Failure(409,'停止回执与原任务或空间不同。','version_conflict')
                    library.guard_job(db,actor,w,current)
                else:library.guard_job(db,actor,w,value)
                return http.envelope(w,dict(state='recorded',value=value))
            if op=='recommendProducts':
                ctx=library.prepare(db,actor,w,p['payload'],False,False)
                if any(library.head(db,w,k,ctx[k]['logical_id'])!=ctx[k]['version'] or not ctx[k]['definition']['active'] for k in ['catalog','scheme']):return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            elif op.startswith('saveRecommendation:'):
                if library.head(db,w,parts[1],parts[2])!=p['payload'].get('expected_version'):return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            elif current['revision']!=p['payload']['expected_revision']:return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/content-recommendations/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in ['catalogs','schemes','jobs','results','products','images','profiles'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'推荐资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if resource in ['catalogs','schemes']:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM recommendation_heads WHERE workspace=? AND kind=? ORDER BY id',(w,'catalog' if resource=='catalogs' else 'scheme'))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='recommendProducts' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='products':refs=[json.loads(r[0])['latest_version'] for r in db.execute('SELECT body FROM product_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource=='images':refs=[json.loads(r[0])['artifact']['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='image_source' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='profiles':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.kind')='profile' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='recommendation_result' ORDER BY created DESC,id DESC",(w,))]
            page=store.page(db,actor,w,encode(dict(resource='content-recommendations:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource in ['catalogs','schemes']:v=library.version(db,actor,w,ref,'catalog' if resource=='catalogs' else 'scheme',False)
                elif resource=='jobs':v=library.guard_job(db,actor,w,ref)
                elif resource=='results':v=library.read(db,actor,w,ref['id'])
                elif resource=='products':
                    v=library.products.product(db,w,ref);library.basis.lineage(db,actor,w,[v['source_version']])
                elif resource=='images':library.object(db,actor,w,ref,'artifact');v=library.images.source(db,w,ref)[2]
                else:
                    full=library.object(db,actor,w,ref,'dataset');v=dict(version=full['version'],snapshot=full['snapshot'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return library
