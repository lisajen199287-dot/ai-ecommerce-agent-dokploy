"""Original056 command and owned local recipient/recovery surfaces."""
import json
from contextlib import contextmanager
from fastapi import Request
from .store import Failure,encode,digest
from .handoffs import Handoffs,WARNING

def register_handoff_routes(app,http,support):
 lib=Handoffs(http.store,http.contracts,support);lib.initialize();store=http.store;root='/local/workspaces/{w}/support/handoffs'
 @contextmanager
 def snapshot():
  with store.connection() as db:
   db.execute('BEGIN');yield db
 def recorded(db,actor,w,op,key):
  row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
  if row:
   v=json.loads(row[0]);kind=op.split(':',1)[0]
   if kind=='requestHandoff':ref=v['data']['handoff']['version'];obj=lib.object(db,actor,w,ref,'support_handoff');lib.read(db,actor,w,obj['handoff_id'],ref)
   elif kind=='controlHandoff':lib.read(db,actor,w,v['id'],v['version'])
   else:lib.support.draft(db,actor,w,v['version']['id'])
 def command(request,w,op,p,fn,original=False):
  key=request.headers.get('Idempotency-Key')
  def guard(db,actor):lib.guard(db,actor,w,True);recorded(db,actor,w,op,key)
  _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,fn(db,actor)),guard);return http.reply('requestHandoff',200,w,v) if original else http.envelope(w,v)
 @app.get(root+'/setup')
 def setup(w:str,request:Request):
  http.query(request,[])
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);can=bool(db.execute("select 1 from support_permissions where workspace=? and actor=? and capability='support.draft' and active=1",(w,actor)).fetchone()) and bool(db.execute("select 1 from support_state_permissions where workspace=? and actor=? and active=1",(w,actor)).fetchone()) and bool(db.execute("select 1 from policy_permissions where workspace=? and actor=? and capability='policy.review' and active=1",(w,actor)).fetchone()) and bool(db.execute("select 1 from policy_permissions where workspace=? and actor=? and capability='policy.prepare' and active=1",(w,actor)).fetchone());return http.envelope(w,dict(recipient_ref=actor,can_write=can,fixture_only=True,vendor_verified=False,warning=WARNING))
 @app.post('/v1/workspaces/{w}/conversations/{conversationId}/handoffs')
 async def request_handoff(w:str,conversationId:str,request:Request):
  http.query(request,[]);p=await http.body(request,'requestHandoff');return command(request,w,'requestHandoff:'+conversationId,p,lambda db,actor:lib.request(db,actor,w,conversationId,p),True)
 @app.get(root+'/records/{identifier}')
 def read(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
 @app.get(root+'/versions/{identifier}')
 def version(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:
   actor=http.access(db,request,w);v=store.object(db,w,identifier,'support_handoff')[0];return http.envelope(w,lib.read(db,actor,w,v['handoff_id'],v['version']))
 @app.post(root+'/records/{identifier}:control')
 async def control(w:str,identifier:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);return command(request,w,'controlHandoff:'+identifier,p,lambda db,actor:lib.control(db,actor,w,identifier,p,request.headers.get('Idempotency-Key')))
 @app.post(root+'/records/{identifier}/drafts')
 async def draft(w:str,identifier:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);return command(request,w,'saveHandoffDraft:'+identifier,p,lambda db,actor:lib.draft(db,actor,w,identifier,p))
 @app.post(root+'/commands:inspect')
 async def inspect(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request)
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原接续操作、标识及完整输入。')
  op=p['operation'];kind,_,identifier=op.partition(':')
  if kind not in ['requestHandoff','controlHandoff','saveHandoffDraft']:raise Failure(422,'仅核对本接续命令。')
  http.contracts.definition('common.schema.json','Id',identifier)
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if kind=='requestHandoff':http.contracts.input(kind,p['payload'])
   row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应输入不同。','idempotency_conflict')
    recorded(db,actor,w,op,p['key']);return http.envelope(w,dict(state='recorded',value=json.loads(row['reply'])))
   if kind=='requestHandoff':v,ctx=support.read(db,actor,w,identifier);stale=ctx['version']!=p['payload']['expected_conversation_version']
   else:view=lib.read(db,actor,w,identifier);stale=view['version']!=p['payload'].get('expected_version')
   return http.envelope(w,dict(state='not_recorded_stale_input' if stale else 'not_recorded_retry_original',value=None))
 @app.get(root+'/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
  http.query(request,['limit','cursor'])
  if resource not in ['decisions','records'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'接续资源或分页无效。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   refs=[json.loads(r[0])['version'] for r in db.execute("select body from objects where workspace=? and kind='support_handoff_timing_result' order by created desc,id desc",(w,))] if resource=='decisions' else [json.loads(r[0]) for r in db.execute('select ref from support_handoff_heads where workspace=? order by rowid desc',(w,))]
   page=store.page(db,actor,w,encode(dict(resource='handoffs:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[];unavailable=0
   for ref in page['items']:
    try:
     if resource=='decisions':v=lib.timing.read(db,actor,w,ref['id'])
     else:obj=lib.object(db,actor,w,ref,'support_handoff');v=lib.read(db,actor,w,obj['handoff_id'],ref)
     items.append(v)
    except Failure as e:
     if e.status not in [403,404,409,503]:raise
     unavailable+=1
   page['items']=items;page['unavailable_count']=unavailable;return http.envelope(w,page)
 return lib
