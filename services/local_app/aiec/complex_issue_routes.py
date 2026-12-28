"""Original053 asynchronous operation and fixed input/candidate review surfaces."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .complex_issues import ComplexIssues
from .complex_issue_spec import WARNING

def register_complex_issue_routes(app,http,support):
    lib=ComplexIssues(http.store,http.contracts);lib.initialize();store=http.store
    @app.get('/local/workspaces/{w}/support/complex-issues/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('complex_issue_model:'+w,)).fetchone()[0]);can=bool(db.execute("select 1 from support_permissions where actor=? and workspace=? and capability='support.draft' and active=1",(actor,w)).fetchone()) and bool(db.execute("select 1 from policy_permissions where actor=? and workspace=? and capability='policy.prepare' and active=1",(actor,w)).fetchone());return http.envelope(w,dict(model=lib.model(db,actor,w,ref),can_write=can,warning=WARNING,automatic_handoff=False))
    @app.put('/local/workspaces/{w}/support/complex-issues/policies/{identifier}')
    async def policy(w:str,identifier:str,request:Request):
        http.query(request,[]);http.contracts.definition('common.schema.json','Id',identifier);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');op='complexIssuePolicy:'+identifier
        def guard(db,actor):
            lib.guard(db,actor,w,True)
            row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
            if row:
                old=json.loads(row[0]);lib.policy(db,actor,w,old['version']);lib.parents(db,actor,w,p)
        status,value=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_policy(db,actor,w,identifier,p)),guard);return http.envelope(w,value)
    @app.post('/v1/workspaces/{w}/handoffs/complexity:detect')
    async def detect(w:str,request:Request):
        http.query(request,[]);p=await http.body(request,'detectComplexIssue');key=request.headers.get('Idempotency-Key');op='detectComplexIssue'
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
            if row:lib.guard_job(db,actor,w,json.loads(row[0]))
            else:lib.prepare(db,actor,w,p)
        status,value=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,status,w,value)
    @app.get('/local/workspaces/{w}/support/complex-issues/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post('/local/workspaces/{w}/support/complex-issues/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需完整原操作、标识和输入。')
        op=p['operation']
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w);job=None
            if op=='detectComplexIssue':http.contracts.input(op,p['payload'])
            elif op.startswith('complexIssuePolicy:'):http.contracts.definition('common.schema.json','Id',op.split(':',1)[1])
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier)
                if job['operation_id']!='detectComplexIssue':raise Failure(404,'复杂问题任务不可访问。','not_found')
            else:raise Failure(422,'只核对复杂问题识别、策略及其任务控制。')
            row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
                value=json.loads(row['reply'])
                if op.startswith('complexIssuePolicy:'):lib.policy(db,actor,w,value['version'],False)
                elif op.startswith('cancelJob:'):lib.guard_job(db,actor,w,job)
                else:lib.guard_job(db,actor,w,value)
                return http.envelope(w,dict(state='recorded',value=value))
            if op=='detectComplexIssue':lib.prepare(db,actor,w,p['payload'],False)
            elif job:lib.guard_job(db,actor,w,job)
            return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/support/complex-issues/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor']);kinds=dict(meanings='support_meaning_result',emotions='support_emotion_result',policies='support_complex_issue_policy',results='support_complex_issue_result',histories='dataset')
        if resource not in ['contexts','jobs',*kinds] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'复杂问题资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);lib.guard(db,actor,w)
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('select ref from support_heads where workspace=? order by conversation,connection',(w,))]
            elif resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("select body from jobs where workspace=? and json_extract(body,'$.operation_id')='detectComplexIssue' order by created desc,id desc",(w,))]
            else:
                refs=[json.loads(r[0])['version'] for r in db.execute('select body from objects where workspace=? and kind=? order by created desc,id desc',(w,kinds[resource]))]
                if resource=='histories':refs=[json.loads(r[0])['version'] for r in db.execute("select body from objects where workspace=? and kind='dataset' and json_extract(body,'$.snapshot.kind')='event' and json_extract(body,'$.snapshot.created_for')='analytics' order by created desc,id desc",(w,))]
            page=store.page(db,actor,w,encode(dict(resource='complex:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            unavailable=0
            for ref in page['items']:
                try:
                    if resource=='contexts':ctx,conversation=lib.meanings.context(db,actor,w,ref,False);v=dict(conversation,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                    elif resource=='meanings':v=lib.meanings.read(db,actor,w,ref['id'])
                    elif resource=='emotions':v=lib.emotions.read(db,actor,w,ref['id'])
                    elif resource=='policies':v=lib.policy(db,actor,w,ref,False)
                    elif resource=='results':v=lib.read(db,actor,w,ref['id'])
                    elif resource=='jobs':v=lib.guard_job(db,actor,w,ref)
                    else:v=lib.object(db,actor,w,ref,'dataset')['snapshot']
                    items.append(v)
                except Failure as error:
                    if error.status not in [403,404,409,503]:raise
                    unavailable+=1
            page['items']=items;page['unavailable_count']=unavailable;return http.envelope(w,page)
    return lib
