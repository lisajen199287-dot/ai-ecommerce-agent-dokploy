"""Original052 operator records, immutable comparisons and native asynchronous job."""
import json
from fastapi import Request
from .recommendation_updates import RecommendationUpdates,signature,WARNING
from .store import Failure,digest,encode


def register_recommendation_update_routes(app,http):
    library=RecommendationUpdates(http.store,http.contracts);library.initialize();store=http.store
    resources={'feedback':'feedback','events':'event','feedback-snapshots':'feedback_snapshot','behavior-snapshots':'behavior_snapshot','candidates':'candidate','policies':'policy','results':'result'}

    def read_value(db,actor,w,resource,ref):
        if resource=='jobs':return library.guard_job(db,actor,w,ref)
        if resource=='baselines':return library.baseline(db,actor,w,ref)['value']
        if resource=='results':return library.read(db,actor,w,ref['id'])
        return library.object(db,actor,w,ref,'recommendation_update_'+resources[resource])

    @app.get('/local/workspaces/{w}/recommendation-updates/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.guard(db,actor,w)
            can=bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone())
            return http.envelope(w,dict(can_write=can,engine=signature(),warning=WARNING,maximum_products=30,activation_mode='report_only',new_model_inference=False,real_consumer_effect=False))

    @app.get('/local/workspaces/{w}/recommendation-updates/records/{identifier}')
    def record(w:str,identifier:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',identifier)
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.guard(db,actor,w);row=db.execute('SELECT kind,body FROM objects WHERE workspace=? AND id=?',(w,identifier)).fetchone()
            if not row or row['kind'] not in {'recommendation_update_'+v for v in resources.values()}:raise Failure(404,'推荐评估固定记录不可访问。','not_found')
            value=json.loads(row['body']);return http.envelope(w,library.read(db,actor,w,identifier) if row['kind']=='recommendation_update_result' else library.object(db,actor,w,value['version'],row['kind']))

    @app.get('/local/workspaces/{w}/recommendation-updates/baselines/{identifier}')
    def baseline(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);value=library.content.read(db,actor,w,identifier);ctx=library.baseline(db,actor,w,value['version'])
            # Internal original-image bytes are never serialized as a preparation response.
            entries=[{k:v for k,v in e.items() if k!='image'} for e in ctx['context']['entries']]
            heads=[library.head(db,w,'feedback',identifier+':'+product) for product in ctx['universe']];feedback=[library.object(db,actor,w,ref,'recommendation_update_feedback') for ref in heads if ref is not None]
            return http.envelope(w,dict(baseline=value,entries=entries,feedback_heads=feedback,universe_product_ids=ctx['universe'],preference_parts=ctx['context']['preference_parts'],warning=WARNING))

    def output_guard(db,actor,w,op,value):
        library.guard(db,actor,w)
        if op=='evaluateRecommendationUpdate' or op.startswith('retryJob:'):library.guard_job(db,actor,w,value)
        elif op.startswith('cancelJob:'):
            identifier=op.split(':',1)[1];_,job=store.job(db,w,identifier)
            if job['operation_id']!='evaluateRecommendationUpdate' or value.get('job_id')!=identifier or value.get('workspace_id')!=w:raise Failure(409,'控制回执与推荐评估任务不同。','version_conflict')
            library.guard_job(db,actor,w,job)
        else:library.object(db,actor,w,value['version'],'recommendation_update_'+op.split(':')[1])

    @app.post('/local/workspaces/{w}/recommendation-updates/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200 or not isinstance(p['payload'],dict):raise Failure(422,'需原操作、标识及完整输入。')
        op=p['operation'];parts=op.split(':')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.guard(db,actor,w)
            if op=='evaluateRecommendationUpdate':http.contracts.input(op,p['payload'])
            elif len(parts)==2 and parts[0] in ['cancelJob','retryJob']:
                http.contracts.definition('common.schema.json','Id',parts[1]);http.contracts.input(parts[0],p['payload']);_,job=store.job(db,w,parts[1])
                if job['operation_id']!='evaluateRecommendationUpdate':raise Failure(404,'不是推荐评估任务。','not_found')
            elif len(parts)==2 and parts[0]=='recordRecommendationUpdate' and parts[1] in ['feedback','event','feedback_snapshot','behavior_snapshot']:pass
            elif len(parts)==3 and parts[0]=='saveRecommendationUpdate' and parts[1] in ['candidate','policy']:http.contracts.definition('common.schema.json','Id',parts[2])
            else:raise Failure(422,'仅核对原推荐评估流程及其控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应其他输入。','idempotency_conflict')
                value=json.loads(row['reply']);output_guard(db,actor,w,op,value);return http.envelope(w,dict(state='recorded',value=value))
            stale=False
            if op=='evaluateRecommendationUpdate':
                try:library.prepare(db,actor,w,p['payload'])
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            elif parts[0]=='saveRecommendationUpdate':stale=library.head(db,w,parts[1],parts[2])!=p['payload'].get('expected_version')
            elif parts[0] in ['cancelJob','retryJob']:stale=job['revision']!=p['payload']['expected_revision']
            elif parts[1]=='feedback':
                baseline=p['payload'].get('baseline_version');http.contracts.definition('common.schema.json','VersionRef',baseline);library.baseline(db,actor,w,baseline);http.contracts.definition('common.schema.json','Id',p['payload'].get('product_id'));stale=library.head(db,w,'feedback',baseline['id']+':'+p['payload']['product_id'])!=p['payload'].get('expected_version')
            else:
                baseline=p['payload'].get('baseline_version');library.baseline(db,actor,w,baseline)
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))

    @app.post('/local/workspaces/{w}/recommendation-updates/{resource}')
    async def capture(w:str,resource:str,request:Request):
        http.query(request,[])
        if resource not in ['feedback','events','feedback-snapshots','behavior-snapshots']:raise Failure(404,'记录类型不存在。','not_found')
        p=await http.json_body(request);op='recordRecommendationUpdate:'+resources[resource];key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:output_guard(db,actor,w,op,json.loads(row[0]))
        def save(db,actor):
            if resource=='feedback':v=library.feedback(db,actor,w,p)
            elif resource=='events':v=library.event(db,actor,w,p)
            else:v=library.snapshot(db,actor,w,'feedback' if resource=='feedback-snapshots' else 'behavior',p)
            return 200,v
        _,value=store.command(http.token(request),w,op,key,p,save,guard);return http.envelope(w,value)

    @app.put('/local/workspaces/{w}/recommendation-updates/{resource}/{identifier}')
    async def save(w:str,resource:str,identifier:str,request:Request):
        http.query(request,[])
        if resource not in ['candidates','policies']:raise Failure(404,'策略类型不存在。','not_found')
        http.contracts.definition('common.schema.json','Id',identifier);p=await http.json_body(request);op='saveRecommendationUpdate:'+resources[resource]+':'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            library.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:output_guard(db,actor,w,op,json.loads(row[0]))
        _,value=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,(library.save_candidate if resource=='candidates' else library.save_policy)(db,actor,w,identifier,p)),guard);return http.envelope(w,value)

    @app.get('/local/workspaces/{w}/recommendation-updates/{resource}/{identifier}')
    def detail(w:str,resource:str,identifier:str,request:Request):
        http.query(request,[])
        if resource not in resources:raise Failure(404,'评估资源不存在。','not_found')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.guard(db,actor,w)
            if resource in ['candidates','policies']:
                ref=library.head(db,w,resources[resource],identifier)
                if ref is None:raise Failure(404,'策略不存在。','not_found')
            else:ref=store.object(db,w,identifier,'recommendation_update_'+resources[resource])[0]['version']
            return http.envelope(w,read_value(db,actor,w,resource,ref))

    @app.get('/local/workspaces/{w}/recommendation-updates/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if resource not in set(resources)|{'jobs','baselines'} or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'资源或分页无效。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);library.guard(db,actor,w)
            if resource in ['candidates','policies']:refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM recommendation_update_heads WHERE workspace=? AND kind=? ORDER BY id',(w,resources[resource]))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='evaluateRecommendationUpdate' ORDER BY created DESC,id DESC",(w,))]
            else:
                kind='recommendation_result' if resource=='baselines' else 'recommendation_update_'+resources[resource];refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,kind))]
            page=store.page(db,actor,w,encode(dict(resource='recommendation-updates:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);page['items']=[read_value(db,actor,w,resource,v) for v in page['items']];db.commit();return http.envelope(w,page)

    @app.post('/v1/workspaces/{w}/recommendations/updates:evaluate')
    async def evaluate(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'evaluateRecommendationUpdate');key=request.headers.get('Idempotency-Key');op='evaluateRecommendationUpdate'
        def guard(db,actor):
            library.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:library.guard_job(db,actor,w,json.loads(row[0]))
            else:library.prepare(db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,library.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)

    return library
