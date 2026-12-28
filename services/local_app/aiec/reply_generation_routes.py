"""Original asynchronous reply generation and guarded draft review surfaces."""
import json
from fastapi import Request
from .reply_generation import ReplyGeneration,definition
from .reply_generation_spec import WARNING
from .store import Failure,digest,encode

def register_reply_generation_routes(app,http,support):
    store=http.store;lib=ReplyGeneration(store,http.contracts,support)
    with store.connection() as db:
        r=db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone();enabled=bool(r and json.loads(r[0])['enabled'])
    lib.initialize(enabled);root='/local/workspaces/{w}/support/reply-generation'
    @app.get(root+'/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w);r=db.execute('SELECT value FROM settings WHERE key=?',('reply_generation_model:'+w,)).fetchone();state=db.execute("SELECT value FROM settings WHERE key='text_runtime'").fetchone();can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone());return http.envelope(w,dict(model=lib.model(db,actor,w,json.loads(r[0]),False,False) if r else None,enabled=bool(state and json.loads(state[0])['enabled']),can_write=can,engine=definition(),warning=WARNING))
    @app.put(root+'/policies/{identifier}')
    async def save(w:str,identifier:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',identifier);p=await http.json_body(request);op='saveReplyDataPolicy:'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);r=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if r:lib.policy(db,actor,w,json.loads(r[0])['version'],False)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_policy(db,actor,w,identifier,p)),guard);return http.envelope(w,v)
    @app.get(root+'/policies/{identifier}')
    def policy(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);v=store.object(db,w,identifier,'support_reply_data_policy')[0];return http.envelope(w,lib.policy(db,actor,w,v['version'],False))
    @app.post('/v1/workspaces/{w}/replies:generate')
    async def generate(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'generateReply');key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);r=db.execute("SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation='generateReply' AND key=?",(w,actor,key)).fetchone()
            if r:lib.guard_job(db,actor,w,json.loads(r[0]))
        _,v=store.command(http.token(request),w,'generateReply',key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply('generateReply',202,w,v)
    @app.get(root+'/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.get(root+'/attempts/{identifier}')
    def attempt(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);v=store.object(db,w,identifier,'support_reply_generation_attempt')[0];lib.object(db,actor,w,v['version'],'support_reply_generation_attempt');lib.response(db,actor,w,v);return http.envelope(w,v)
    @app.post(root+'/context:read')
    async def consume(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'reply_version','conversation_version'}:raise Failure(422,'需固定生成结果和当前会话版本。')
        for ref in p.values():http.contracts.definition('common.schema.json','VersionRef',ref)
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(w,lib.consume(db,http.access(db,request,w),w,p['reply_version'],p['conversation_version']))
    @app.post(root+'/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原生成操作、提交标识和完整输入。')
        op=p['operation'];identifier=None
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w)
            if op=='generateReply':http.contracts.input(op,p['payload'])
            elif op.startswith(('saveReplyDataPolicy:','cancelJob:','retryJob:')):
                kind,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier)
                if kind in ['cancelJob','retryJob']:
                    http.contracts.input(kind,p['payload']);_,job=store.job(db,w,identifier)
                    if job['operation_id']!='generateReply':raise Failure(404,'不是当前生成任务。','not_found')
                    lib.guard_job(db,actor,w,job)
                elif not isinstance(p['payload'],dict) or 'expected_version' not in p['payload']:raise Failure(422,'需完整原资料策略输入。')
            else:raise Failure(422,'只核对原生成、资料策略与任务控制。')
            r=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if r:
                if r['fingerprint']!=digest(p['payload']):raise Failure(409,'原提交标识对应不同输入。','idempotency_conflict')
                value=json.loads(r['reply'])
                if op.startswith('saveReplyDataPolicy:'):lib.policy(db,actor,w,value['version'],False)
                elif op.startswith('cancelJob:'):
                    if value.get('job_id')!=identifier or value.get('workspace_id')!=w:raise Failure(409,'取消回执与原任务不同。','version_conflict')
                else:lib.guard_job(db,actor,w,value)
                return http.envelope(w,dict(state='recorded',value=value))
            stale=False
            if op=='generateReply':
                lib.prepare(db,actor,w,p['payload'],False,False)
                try:lib.prepare(db,actor,w,p['payload'],True,False)
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            elif op.startswith('saveReplyDataPolicy:'):stale=lib.head(db,w,'policy',identifier)!=p['payload']['expected_version']
            else:stale=job['revision']!=p['payload']['expected_revision']
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get(root+'/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor']);resources=['contexts','profiles','meanings','emotions','trajectories','knowledge','products','policies','jobs','results','attempts']
        if resource not in resources or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'生成资源或分页无效。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY conversation,connection',(w,))]
            elif resource=='policies':refs=[json.loads(r[0]) for r in db.execute("SELECT ref FROM reply_generation_heads WHERE workspace=? AND kind='policy' ORDER BY id",(w,))]
            elif resource=='knowledge':refs=[json.loads(r[0]) for r in db.execute("SELECT ref FROM quick_reply_heads WHERE workspace=? AND kind='knowledge' ORDER BY id",(w,))]
            elif resource=='products':refs=[json.loads(r[0])['latest_version'] for r in db.execute('SELECT body FROM product_heads WHERE workspace=? ORDER BY id',(w,))]
            elif resource=='profiles':refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='dataset' AND json_extract(body,'$.snapshot.kind')='profile' ORDER BY created DESC,id DESC",(w,))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')='generateReply' ORDER BY created DESC,id DESC",(w,))]
            else:
                kind=dict(meanings='support_meaning_result',emotions='support_emotion_result',trajectories='support_emotion_trajectory_result',results='support_generated_reply',attempts='support_reply_generation_attempt')[resource];refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,kind))]
            page=store.page(db,actor,w,encode(dict(resource='reply-generation:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='contexts':ctx,conversation=lib.meanings.context(db,actor,w,ref,False);value=dict(conversation,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                elif resource=='policies':value=lib.policy(db,actor,w,ref,False)
                elif resource=='knowledge':value=lib.quick.version(db,actor,w,'knowledge',ref,False)
                elif resource=='products':value=lib.quick.product(db,actor,w,ref,True)
                elif resource=='profiles':
                    v=lib.object(db,actor,w,ref,'dataset');value=dict(version=ref,snapshot=v['snapshot'],record_count=len(v['records']))
                elif resource=='jobs':value=lib.guard_job(db,actor,w,ref)
                elif resource=='results':value=lib.read(db,actor,w,ref['id'])
                elif resource=='attempts':value=lib.object(db,actor,w,ref,'support_reply_generation_attempt');lib.response(db,actor,w,value)
                else:value=(lib.meanings if resource=='meanings' else lib.emotions if resource=='emotions' else lib.trajectories).read(db,actor,w,ref['id'])
                items.append(value)
            return http.envelope(w,dict(page,items=items))
    return lib
