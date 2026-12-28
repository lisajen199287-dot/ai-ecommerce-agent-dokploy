"""Original049 native preparation and local explicit media/review/recovery surfaces."""
import base64
import json
from fastapi import Request

from .reply_delivery import ReplyDeliveries,signature
from .reply_delivery_spec import WARNING
from .speech_transport import PinnedSpeechProcess
from .store import Failure,digest,encode


def register_reply_delivery_routes(app,http,support,speech_python=None,speech_library=None,speech_data_dir=None):
    store=http.store;lib=ReplyDeliveries(store,http.contracts,support,PinnedSpeechProcess(speech_python,speech_library,speech_data_dir));lib.initialize(True);root='/local/workspaces/{w}/support/reply-delivery'
    def command(request,w,operation,p,action,guard=None,status=200):
        key=request.headers.get('Idempotency-Key')
        def check(db,actor):
            lib.guard(db,actor,w,not operation.startswith(('reviewReplyDelivery:','executeReplyDelivery:','controlReplyDelivery:')))
            if guard:guard(db,actor)
        _,v=store.command(http.token(request),w,operation,key,p,lambda db,actor:(status,action(db,actor)),check);return http.reply('prepareReplyDelivery',202,w,v) if status==202 else http.envelope(w,v)
    @app.get(root+'/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w);r=db.execute('SELECT value FROM settings WHERE key=?',('reply_delivery_render_model:'+w,)).fetchone();return http.envelope(w,dict(runtime=lib.runtime(db),model=lib.model(db,actor,w,json.loads(r[0]),False) if r else None,capabilities=lib.access.setup(db,actor,w)['capabilities'],engine=signature(),warning=WARNING,maximum_image_bytes=2*1024*1024,can_write=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone())))
    @app.post(root+'/connections/{identifier}:inspect-capabilities')
    async def capture(w:str,identifier:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',identifier);p=await http.json_body(request)
        if p!={'confirmed_owned_fixture':True}:raise Failure(422,'明确核对自有本机收件实例。')
        return command(request,w,'inspectReplyCapabilities:'+identifier,p,lambda db,actor:lib.capture_capabilities(db,actor,w,identifier,request.headers.get('Idempotency-Key')),lambda db,actor:lib.connection(db,actor,w,identifier))
    @app.post(root+'/media')
    async def media(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'metadata','content_base64'} or not isinstance(p['content_base64'],str) or len(p['content_base64'])>2800000:raise Failure(422,'需完整原图片、明确商品版本及参考用途。')
        try:raw=base64.b64decode(p['content_base64'],validate=True)
        except ValueError:raise Failure(422,'原图片编码无效。') from None
        return command(request,w,'importReplyMedia',p,lambda db,actor:lib.import_media(db,actor,w,p['metadata'],raw))
    @app.put(root+'/policies/{identifier}')
    async def policy(w:str,identifier:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',identifier);p=await http.json_body(request);return command(request,w,'saveReplyFallbackPolicy:'+identifier,p,lambda db,actor:lib.save_policy(db,actor,w,identifier,p))
    @app.post('/v1/workspaces/{w}/replies/{replyId}:prepare-delivery')
    async def prepare(w:str,replyId:str,request:Request):
        http.query(request,[]);p=await http.body(request,'prepareReplyDelivery')
        if replyId!=p['reply_version']['id']:raise Failure(409,'路径答复与固定输入版本不同。','version_conflict')
        def guard(db,actor):
            r=db.execute("SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation='prepareReplyDelivery' AND key=?",(w,actor,request.headers.get('Idempotency-Key'))).fetchone()
            if r:lib.guard_job(db,actor,w,json.loads(r[0]))
        return command(request,w,'prepareReplyDelivery',p,lambda db,actor:lib.submit(db,actor,w,p),guard,202)
    @app.get(root+'/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:db.execute('BEGIN');return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post(root+'/proposals/{identifier}:review')
    async def review(w:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);return command(request,w,'reviewReplyDelivery:'+identifier,p,lambda db,actor:lib.actions.review(db,actor,w,identifier,p),lambda db,actor:(lib.actions.guard(db,actor,w,'policy.review'),lib.actions.frozen(db,actor,w,identifier)))
    @app.post(root+'/proposals/{identifier}:execute')
    async def execute(w:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);return command(request,w,'executeReplyDelivery:'+identifier,p,lambda db,actor:lib.actions.execute(db,actor,w,identifier,p),lambda db,actor:(lib.actions.guard(db,actor,w,'policy.execute'),lib.actions.frozen(db,actor,w,identifier)))
    @app.get(root+'/executions/{identifier}')
    def execution(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:db.execute('BEGIN');return http.envelope(w,lib.actions.execution(db,http.access(db,request,w),w,identifier))
    @app.post(root+'/executions/{identifier}:control')
    async def control(w:str,identifier:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);return command(request,w,'controlReplyDelivery:'+identifier,p,lambda db,actor:lib.actions.control(db,actor,w,identifier,p),lambda db,actor:(lib.actions.guard(db,actor,w,'policy.execute'),lib.actions.execution(db,actor,w,identifier)))
    @app.post(root+'/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、标识和完整输入。')
        op=p['operation'];allowed=['saveReplyFallbackPolicy','inspectReplyCapabilities','reviewReplyDelivery','executeReplyDelivery','controlReplyDelivery','cancelJob','retryJob'];kind,_,identifier=op.partition(':')
        if op not in ['prepareReplyDelivery','importReplyMedia'] and kind not in allowed:raise Failure(422,'只能核对本多模态流程原操作。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w)
            if kind in allowed:
                http.contracts.definition('common.schema.json','Id',identifier)
                if kind in ['reviewReplyDelivery','executeReplyDelivery']:lib.actions.frozen(db,actor,w,identifier)
                elif kind=='controlReplyDelivery':lib.actions.execution(db,actor,w,identifier)
                elif kind=='inspectReplyCapabilities':lib.connection(db,actor,w,identifier)
                elif kind in ['cancelJob','retryJob']:
                    _,job=store.job(db,w,identifier)
                    if job['operation_id']!='prepareReplyDelivery':raise Failure(404,'不是本多模态准备任务。','not_found')
                    lib.guard_job(db,actor,w,job)
            r=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if r:
                if r['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
                v=json.loads(r['reply'])
                if op=='prepareReplyDelivery' or kind=='retryJob':lib.guard_job(db,actor,w,v)
                elif op=='importReplyMedia':lib.media(db,actor,w,v['version'])
                elif kind=='saveReplyFallbackPolicy':lib.policy(db,actor,w,v['version'],False)
                elif kind=='inspectReplyCapabilities':lib.capability(db,actor,w,v['version'],False)
                return http.envelope(w,dict(state='recorded',value=v))
            stale=False
            if op=='prepareReplyDelivery':
                lib.prepare(db,actor,w,p['payload'],False,False)
                try:lib.prepare(db,actor,w,p['payload'])
                except Failure as error:
                    if error.status not in [409,503]:raise
                    stale=True
            elif kind=='saveReplyFallbackPolicy':stale=lib.head(db,w,'policy',identifier)!=p['payload'].get('expected_version')
            elif kind=='controlReplyDelivery':stale=lib.actions.execution(db,actor,w,identifier)['delivery']['revision']!=p['payload'].get('expected_revision')
            elif kind in ['cancelJob','retryJob']:stale=job['revision']!=p['payload'].get('expected_revision')
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get(root+'/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor']);kinds=dict(media='support_reply_media',capabilities='support_reply_capability',results='support_reply_delivery_plan',attempts='support_reply_render_attempt',replies='reply_draft',profiles='dataset',products='canonical_product')
        if resource not in [*kinds,'connections','policies','jobs','executions'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'资源分页无效。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='connections':values=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_connections WHERE workspace=? AND active=1 ORDER BY id',(w,))]
            elif resource=='policies':values=[json.loads(r[0]) for r in db.execute("SELECT ref FROM reply_delivery_heads WHERE workspace=? AND kind='policy' ORDER BY id",(w,))]
            elif resource=='executions':values=[r[0] for r in db.execute('SELECT id FROM reply_delivery_executions WHERE workspace=? ORDER BY rowid DESC',(w,))]
            elif resource=='jobs':values=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='prepareReplyDelivery' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='replies':values=[json.loads(r[0])['reply']['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind IN ('support_generated_reply','support_revised_reply') ORDER BY created DESC,id DESC",(w,))]
            else:values=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,kinds[resource]))]
            page=store.page(db,actor,w,encode(dict(resource='reply-delivery:'+resource,limit=limit)),values,dict(id=w,revision=1,sha256=digest(values)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='connections':v=lib.connection(db,actor,w,lib.object(db,actor,w,ref,'support_connection')['definition']['connection_id'])
                elif resource=='policies':v=lib.policy(db,actor,w,ref,False)
                elif resource=='capabilities':v=lib.capability(db,actor,w,ref,False)
                elif resource=='media':v=lib.media(db,actor,w,ref)
                elif resource=='replies':v=lib.reply(db,actor,w,ref,False)
                elif resource=='results':v=lib.read(db,actor,w,ref['id'])
                elif resource=='jobs':v=lib.guard_job(db,actor,w,ref)
                elif resource=='executions':v=lib.actions.execution(db,actor,w,ref)
                elif resource=='products':v=lib.gen.quick.product(db,actor,w,ref,False)
                elif resource=='profiles':
                    data=lib.object(db,actor,w,ref,'dataset')
                    if data['snapshot']['kind']!='profile':continue
                    v=dict(version=ref,snapshot=data['snapshot'],record_count=len(data['records']))
                else:v=lib.object(db,actor,w,ref,kinds[resource]);lib.artifact_access(db,actor,w,v['artifact'])
                items.append(v)
            return http.envelope(w,dict(page,items=items))
    return lib
