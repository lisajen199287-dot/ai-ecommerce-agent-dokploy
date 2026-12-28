"""Original emotion detection/tracking operations and protected local review surfaces."""
import json
from fastapi import Request
from .store import Failure,digest,encode
from .emotions import Emotions,definition
from .emotion_trajectories import EmotionTrajectories,definition as trajectory_definition
from .emotion_transport import EmotionEncoder
from .emotion_spec import WARNING

def register_emotion_routes(app,http,support,python=None,assets=None):
    enabled=EmotionEncoder(python,assets).configured();det=Emotions(http.store,http.contracts,support);det.initialize(enabled);track=EmotionTrajectories(http.store,http.contracts,support);track.initialize(enabled);store=http.store
    def library(op):
        if op=='detectEmotion':return det
        if op=='trackEmotionChange':return track
        raise Failure(404,'情绪任务不可访问。','not_found')
    def prepare(lib,db,actor,w,p,current=True,runtime=True):return lib.prepare(db,actor,w,p,current,runtime) if lib is det else lib.prepare(db,actor,w,p,current)
    @app.get('/local/workspaces/{w}/support/emotions/setup')
    def setup(w:str,request:Request):
        http.query(request,[])
        with store.transaction() as db:
            actor=http.access(db,request,w);det.guard(db,actor,w);head=db.execute('SELECT value FROM settings WHERE key=?',('emotion_model:'+w,)).fetchone();state=db.execute("SELECT value FROM settings WHERE key='emotion_runtime'").fetchone();can=bool(db.execute("SELECT 1 FROM support_permissions WHERE actor=? AND workspace=? AND capability='support.draft' AND active=1",(actor,w)).fetchone()) and bool(db.execute("SELECT 1 FROM policy_permissions WHERE actor=? AND workspace=? AND capability='policy.prepare' AND active=1",(actor,w)).fetchone());return http.envelope(w,dict(model=det.model(db,actor,w,json.loads(head[0]),False,False) if head else None,enabled=bool(state and json.loads(state[0])['enabled']),can_write=can,engines=dict(detection=definition(),trajectory=trajectory_definition()),warning=WARNING))
    @app.put('/local/workspaces/{w}/support/emotions/{kind}/policies/{identifier}')
    async def save(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[]);det.engine(kind);p=await http.json_body(request);op='saveEmotionPolicy:'+kind+':'+identifier;key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            det.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:det.policy(db,actor,w,kind,json.loads(row[0])['version'],False,False)
        _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,det.save_policy(db,actor,w,kind,identifier,p)),guard);return http.envelope(w,v)
    @app.get('/local/workspaces/{w}/support/emotions/{kind}/policies/{identifier}')
    def policy(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[]);det.engine(kind)
        with store.transaction() as db:
            actor=http.access(db,request,w);ref=det.head(db,w,kind,identifier)
            if not ref:raise Failure(404,'情绪策略不可访问。','not_found')
            return http.envelope(w,det.policy(db,actor,w,kind,ref,False,False))
    @app.post('/v1/workspaces/{w}/conversations/emotion:detect')
    @app.post('/v1/workspaces/{w}/conversations/emotion:track')
    async def operation(w:str,request:Request):
        http.query(request,[]);op='detectEmotion' if request.url.path.endswith(':detect') else 'trackEmotionChange';lib=library(op);p=await http.body(request,op);key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);row=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,key)).fetchone()
            if row:lib.guard_job(db,actor,w,json.loads(row[0]))
            else:prepare(lib,db,actor,w,p)
        status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
    @app.get('/local/workspaces/{w}/support/emotions/{kind}/results/{identifier}')
    def result(w:str,kind:str,identifier:str,request:Request):
        http.query(request,[]);lib=det if kind=='detection' else track if kind=='trajectory' else None
        if lib is None:raise Failure(404,'情绪结果不可访问。','not_found')
        with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post('/local/workspaces/{w}/support/emotions/{kind}/context:read')
    async def consume(w:str,kind:str,request:Request):
        http.query(request,[]);lib=det if kind=='detection' else track if kind=='trajectory' else None
        if lib is None:raise Failure(404,'情绪服务依据不可访问。','not_found')
        p=await http.json_body(request);key='emotion_version' if lib is det else 'trajectory_version'
        if not isinstance(p,dict) or set(p)!={key,'conversation_version'}:raise Failure(422,'需完整情绪或轨迹结果及当前上下文版本。')
        for ref in p.values():http.contracts.definition('common.schema.json','VersionRef',ref)
        with store.transaction() as db:return http.envelope(w,lib.consume(db,http.access(db,request,w),w,p[key],p['conversation_version']))
    @app.post('/local/workspaces/{w}/support/emotions/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原情绪操作、标识和完整输入。')
        op=p['operation'];lib=None;kind=None;identifier=None
        with store.transaction() as db:
            actor=http.access(db,request,w);det.guard(db,actor,w)
            if op in ['detectEmotion','trackEmotionChange']:lib=library(op);http.contracts.input(op,p['payload'])
            elif op.startswith('saveEmotionPolicy:'):
                parts=op.split(':')
                if len(parts)!=3:raise Failure(422,'策略操作无效。')
                _,kind,identifier=parts;det.engine(kind);http.contracts.definition('common.schema.json','Id',identifier)
                if not isinstance(p['payload'],dict) or set(p['payload'])!={'expected_version','name','active','confirmed_local_processing'}:raise Failure(422,'策略原输入不完整。')
            elif op.startswith(('cancelJob:','retryJob:')):
                name,identifier=op.split(':',1);http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier);lib=library(job['operation_id'])
            else:raise Failure(422,'只核对情绪、轨迹、策略与原任务控制。')
            row=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,op,p['key'])).fetchone()
            if row:
                if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
                v=json.loads(row['reply'])
                if kind:det.policy(db,actor,w,kind,v['version'],False,False)
                elif op.startswith('cancelJob:'):
                    if v.get('job_id')!=identifier or v.get('workspace_id')!=w:raise Failure(409,'停止回执与原任务/空间不同。','version_conflict')
                    lib.guard_job(db,actor,w,job)
                else:lib.guard_job(db,actor,w,v)
                return http.envelope(w,dict(state='recorded',value=v))
            stale=False
            if op in ['detectEmotion','trackEmotionChange']:
                prepare(lib,db,actor,w,p['payload'],False,False)
                try:prepare(lib,db,actor,w,p['payload'],True,False)
                except Failure as error:
                    if error.status!=409:raise
                    stale=True
            elif kind:stale=det.head(db,w,kind,identifier)!=p['payload']['expected_version']
            else:stale=job['revision']!=p['payload']['expected_revision']
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get('/local/workspaces/{w}/support/emotions/{resource}')
    def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor']);resources=['contexts','detection-policies','trajectory-policies','detection-jobs','trajectory-jobs','detections','trajectories']
        if resource not in resources or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'情绪资源或分页无效。')
        with store.transaction() as db:
            actor=http.access(db,request,w);det.guard(db,actor,w);lib=track if resource in ['trajectory-jobs','trajectories'] else det
            if resource=='contexts':refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM support_heads WHERE workspace=? ORDER BY conversation,connection',(w,))]
            elif resource.endswith('-policies'):refs=[json.loads(r[0]) for r in db.execute('SELECT ref FROM emotion_policy_heads WHERE workspace=? AND kind=? ORDER BY id',(w,resource.split('-')[0]))]
            elif resource.endswith('-jobs'):refs=[json.loads(r[0]) for r in db.execute("SELECT body FROM jobs WHERE workspace=? AND json_extract(body,'$.operation_id')=? ORDER BY created DESC,id DESC",(w,'detectEmotion' if lib is det else 'trackEmotionChange'))]
            else:refs=[json.loads(r[0])['version'] for r in db.execute('SELECT body FROM objects WHERE workspace=? AND kind=? ORDER BY created DESC,id DESC',(w,'support_emotion_result' if lib is det else 'support_emotion_trajectory_result'))]
            page=store.page(db,actor,w,encode(dict(resource='emotion:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[]
            for ref in page['items']:
                if resource=='contexts':
                    ctx,conversation=det.context(db,actor,w,ref,False);v=dict(conversation,conversation_id=ctx['conversation_id'],transcript_version=ctx['transcript_version'])
                elif resource.endswith('-policies'):v=det.policy(db,actor,w,resource.split('-')[0],ref,False,False)
                elif resource.endswith('-jobs'):v=lib.guard_job(db,actor,w,ref)
                else:v=lib.read(db,actor,w,ref['id'])
                items.append(v)
            page['items']=items;return http.envelope(w,page)
    return det,track
