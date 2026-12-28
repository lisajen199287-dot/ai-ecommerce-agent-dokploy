"""Original014 operation and fixed local review surfaces."""
import json
from fastapi import Request
from .store import Failure,encode,digest
from .attribution import Attribution

def register_attribution_routes(app,http):
 lib=Attribution(http.store,http.contracts);lib.initialize();store=http.store
 @app.get('/local/workspaces/{w}/attribution/setup')
 def setup(w:str,request:Request):
  http.query(request,[])
  with store.transaction() as db:return http.envelope(w,lib.setup(db,http.access(db,request,w),w))
 @app.post('/local/workspaces/{w}/attribution/rules')
 async def rule(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');op='saveAttributionRule'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.object(db,actor,w,json.loads(row[0])['version'],'attribution_rule')
  _,value=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_rule(db,actor,w,p)),guard);return http.envelope(w,value)
 @app.post('/v1/workspaces/{w}/attribution:compare')
 async def compare(w:str,request:Request):
  http.query(request,[]);p=await http.body(request,'compareAttribution');key=request.headers.get('Idempotency-Key');op='compareAttribution'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.guard_job(db,actor,w,json.loads(row[0]))
   else:lib.prepare(db,actor,w,p)
  _,value=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,202,w,value)
 @app.get('/local/workspaces/{w}/attribution/results/{identifier}')
 def result(w:str,identifier:str,request:Request):
  http.query(request,[])
  with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
 @app.post('/local/workspaces/{w}/attribution/commands:inspect')
 async def inspect(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request)
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or p['operation'] not in ['compareAttribution','saveAttributionRule'] or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原操作、幂等键及完整输入。')
  with store.transaction() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,p['operation'],p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原键对应其他输入。','idempotency_conflict')
    v=json.loads(row['reply'])
    if p['operation']=='compareAttribution':lib.guard_job(db,actor,w,v)
    else:lib.object(db,actor,w,v['version'],'attribution_rule')
    return http.envelope(w,dict(state='recorded',value=v))
   if p['operation']=='compareAttribution':lib.prepare(db,actor,w,p['payload'])
   else:
    from .attribution_inputs import validate_rule
    validate_rule(p['payload'])
   return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
 @app.get('/local/workspaces/{w}/attribution/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
  http.query(request,['limit','cursor']);kinds=dict(clicks='dataset',purchases='dataset',rules='attribution_rule',results='attribution_result')
  if resource not in [*kinds,'jobs'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'归因资源或分页无效。')
  with store.transaction() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if resource=='jobs':refs=[json.loads(r[0]) for r in db.execute("select body from jobs where workspace=? and json_extract(body,'$.operation_id')='compareAttribution' order by created desc,id desc",(w,))]
   else:
    refs=[json.loads(r[0])['version'] for r in db.execute('select body from objects where workspace=? and kind=? order by created desc,id desc',(w,kinds[resource]))]
    if resource in ['clicks','purchases']:refs=[r for r in refs if store.object(db,w,r['id'])[0]['snapshot']['base_kind']==('click' if resource=='clicks' else 'conversion')]
   page=store.page(db,actor,w,encode(dict(resource='attribution:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[];unavailable=0
   for ref in page['items']:
    try:
     if resource=='jobs':v=lib.guard_job(db,actor,w,ref)
     elif resource=='results':v=lib.read(db,actor,w,ref['id'])
     else:
      v=lib.object(db,actor,w,ref,kinds[resource])
      if resource in ['clicks','purchases']:v=dict(v['snapshot'],version=ref)
     items.append(v)
    except Failure as error:
     if error.status not in [403,404,409,503]:raise
     unavailable+=1
   page['items']=items;page['unavailable_count']=unavailable;return http.envelope(w,page)
 return lib
