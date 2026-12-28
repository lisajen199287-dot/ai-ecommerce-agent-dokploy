"""Recoverable explicit operator edits, separate from the original generation job."""
import json
from fastapi import Request
from .reply_revisions import ReplyRevisions
from .store import Failure,digest,encode

def register_reply_revision_routes(app,http,generation):
    lib=ReplyRevisions(http.store,http.contracts,generation);store=http.store;root='/local/workspaces/{w}/support/reply-revisions';operation='reviseReplyFromAttempt'
    @app.post(root)
    async def save(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key')
        def guard(db,actor):
            lib.guard(db,actor,w,True);r=db.execute('SELECT reply FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,operation,key)).fetchone()
            if r:lib.read(db,actor,w,json.loads(r[0])['revision_version']['id'])
        _,v=store.command(http.token(request),w,operation,key,p,lambda db,actor:(200,lib.save(db,actor,w,p)),guard);return http.envelope(w,v)
    @app.post(root+'/commands:inspect')
    async def inspect(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or p['operation']!=operation or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原运营修订、提交标识和完整输入。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w);r=db.execute('SELECT reply,fingerprint FROM commands WHERE workspace=? AND actor=? AND operation=? AND key=?',(w,actor,operation,p['key'])).fetchone()
            if r:
                if r['fingerprint']!=digest(p['payload']):raise Failure(409,'原修订标识对应不同输入。','idempotency_conflict')
                v=json.loads(r['reply']);lib.read(db,actor,w,v['revision_version']['id']);return http.envelope(w,dict(state='recorded',value=v))
            v=lib.prepare(db,actor,w,p['payload'],False);stale=lib.gen.head(db,w,'revision',v['attempt']['version']['id'])!=p['payload']['expected_revision_version']
            try:lib.prepare(db,actor,w,p['payload'],True)
            except Failure as error:
                if error.status!=409:raise
                stale=True
            return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
    @app.get(root+'/results/{identifier}')
    def result(w:str,identifier:str,request:Request):
        http.query(request,[])
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
    @app.post(root+'/context:read')
    async def consume(w:str,request:Request):
        http.query(request,[]);p=await http.json_body(request)
        if not isinstance(p,dict) or set(p)!={'revision_version','conversation_version'}:raise Failure(422,'需实际运营修订版本和当前会话版本。')
        for ref in p.values():http.contracts.definition('common.schema.json','VersionRef',ref)
        with store.connection() as db:
            db.execute('BEGIN');return http.envelope(w,lib.consume(db,http.access(db,request,w),w,p['revision_version'],p['conversation_version']))
    @app.get(root)
    def listing(w:str,request:Request,limit:int=20,cursor:str|None=None):
        http.query(request,['limit','cursor'])
        if not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'运营修订分页无效。')
        with store.connection() as db:
            db.execute('BEGIN');actor=http.access(db,request,w);lib.guard(db,actor,w);refs=[json.loads(r[0])['version'] for r in db.execute("SELECT body FROM objects WHERE workspace=? AND kind='support_revised_reply' ORDER BY created DESC,id DESC",(w,))];page=store.page(db,actor,w,encode(dict(resource='reply-revisions',limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);return http.envelope(w,dict(page,items=[lib.read(db,actor,w,ref['id']) for ref in page['items']]))
    return lib
