"""Original review analysis async command and local knowledge/result/history reads."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .reviews import Reviews
from .review_transport import ReviewEncoder
from .review_features import WARNING

def register_review_routes(app,http,python=None,assets=None):
    library=Reviews(http.store,http.contracts);library.initialize(ReviewEncoder(python,assets).configured());store=http.store
    @app.get('/local/workspaces/{w}/review-analysis/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read');head=db.execute('SELECT value FROM settings WHERE key=?',('review_model:'+w,)).fetchone();model=library.model(db,actor,w,json.loads(head[0]),False,False) if head else None;state=db.execute("SELECT value FROM settings WHERE key='review_runtime'").fetchone()
            return http.envelope(w,dict(model=model,enabled=bool(state and json.loads(state[0])['enabled']),can_write=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone()),maximum_reviews=100,warning=WARNING))
    @app.post('/local/workspaces/{w}/review-analysis/materials:bind')
    async def bind(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);op='bindReviewFields';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.dataset(db,actor,w,json.loads(row[0])['version'])
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,library.bind(db,actor,w,p)),guard);return http.envelope(w,v)
    @app.post('/local/workspaces/{w}/review-analysis/materials:derive')
    async def derive(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);op='deriveCollectedReviews';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.dataset(db,actor,w,json.loads(row[0])['version'])
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,library.collection(db,actor,w,p)),guard);return http.envelope(w,v)
    @app.post('/v1/workspaces/{w}/competitor-reviews:analyze')
    async def analyze(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'analyzeCompetitorReviews');op='analyzeCompetitorReviews';key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.access.guard(db,actor,w,'policy.prepare');row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.guard_job(db,actor,w,json.loads(row[0]))
            else:library.prepare(db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,library.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
    @app.get('/local/workspaces/{w}/review-analysis/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:return http.envelope(w,library.read(db,http.access(db,request,w),w,identifier))
    @app.post('/local/workspaces/{w}/review-analysis/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、标识及完整输入。')
        op=p['operation'];identifier=None
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if op=='analyzeCompetitorReviews':http.contracts.input(op,p['payload'])
            elif op=='bindReviewFields':
                if not isinstance(p['payload'],dict) or set(p['payload'])!={'source_version','fields','confirmed_review_scope'} or p['payload']['confirmed_review_scope'] is not True:raise Failure(422,'原字段绑定无效。')
                http.contracts.definition('common.schema.json','VersionRef',p['payload']['source_version'])
            elif op=='deriveCollectedReviews':
                if not isinstance(p['payload'],dict) or set(p['payload'])!={'source_version','confirmed_review_scope'} or p['payload']['confirmed_review_scope'] is not True:raise Failure(422,'评论资料原输入无效。')
                http.contracts.definition('common.schema.json','VersionRef',p['payload']['source_version'])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier)
                if job['operation_id']!='analyzeCompetitorReviews':raise Failure(404,'评论任务不可访问。','not_found')
            else:raise Failure(422,'此入口仅核对评论分析、评论资料及任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识已对应其他输入。','idempotency_conflict')
                v=json.loads(row['reply'])
                if op in ['deriveCollectedReviews','bindReviewFields']:library.dataset(db,actor,w,v['version'])
                elif op.startswith('cancelJob:'):
                    if v.get('job_id')!=identifier or v.get('workspace_id')!=w:raise Failure(409,'停止回执与原空间/任务不同。','version_conflict')
                    library.guard_job(db,actor,w,job)
                else:library.guard_job(db,actor,w,v)
                return http.envelope(w,dict(state='recorded',value=v))
            if op=='analyzeCompetitorReviews':
                library.prepare(db,actor,w,p['payload'],False,False);head=db.execute('SELECT value FROM settings WHERE key=?',('review_model:'+w,)).fetchone()
                if not head or json.loads(head[0])!=p['payload']['model_version']:return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            elif op=='bindReviewFields':library.object(db,actor,w,p['payload']['source_version'],'dataset')
            elif op=='deriveCollectedReviews':
                from .competitor_collections import CompetitorCollections
                source=CompetitorCollections(store,http.contracts).read(db,actor,w,p['payload']['source_version']['id'])
                if source['version']!=p['payload']['source_version']:raise Failure(409,'原采集版本不同。','version_conflict')
            elif job['revision']!=p['payload']['expected_revision']:return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
            return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/review-analysis/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in ['sources','materials','collections','jobs','results'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'评论资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);library.access.guard(db,actor,w,'policy.read')
            if resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='analyzeCompetitorReviews' ORDER BY created DESC,id DESC",(w,))]
            elif resource in ['materials','sources']:refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.base_kind')='competitor_review' ORDER BY created DESC,id DESC",(w,))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,'competitor_snapshot' if resource=='collections' else 'review_analysis'))]
            if resource=='materials':refs=[ref for ref in refs if set(['review_id','review_text','observed_at','source_url'])<=set(f['id'] for f in store.object(db,w,ref['id'],'dataset')[0]['snapshot']['fields'])]
            page=store.page(db,actor,w,encode(dict(resource='review-analysis:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='jobs':v=library.guard_job(db,actor,w,ref)
                elif resource=='results':v=library.read(db,actor,w,ref['id'])
                elif resource=='sources':
                    v=library.object(db,actor,w,ref,'dataset');v=dict(version=v['version'],snapshot=v['snapshot'])
                elif resource=='materials':v=library.dataset(db,actor,w,ref);v=dict(version=v['version'],snapshot=v['snapshot'])
                else:
                    from .competitor_collections import CompetitorCollections
                    v=CompetitorCollections(store,http.contracts).read(db,actor,w,ref['id'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return library
