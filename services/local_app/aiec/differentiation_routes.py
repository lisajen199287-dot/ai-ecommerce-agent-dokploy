"""Original032 asynchronous command, fixed sources and recoverable readonly history."""
import json,base64,hmac,secrets,time
from contextlib import contextmanager
from fastapi import Request
from .store import Failure,encode,digest
from .differentiation import Differentiation
from .differentiation_inputs import case_rows

def register_differentiation_routes(app,http):
 lib=Differentiation(http.store,http.contracts);lib.initialize();store=http.store;root='/local/workspaces/{w}/differentiation'
 @contextmanager
 def snapshot():
  with store.connection() as db:db.execute('BEGIN');yield db
 secret=secrets.token_bytes(32)
 def page(db,actor,w,resource,refs,limit,cursor):
  epoch=db.execute('select revision from access_epochs where actor=? and workspace=?',(actor,w)).fetchone()
  if not epoch:raise Failure(409,'访问版本尚未核验，请重新连接。','version_conflict')
  scope=digest(dict(actor=actor,workspace=w,resource=resource,limit=limit,access_epoch=epoch[0],refs=refs));offset=0;expires=time.time()+1800
  if cursor:
   try:
    raw,sig=cursor.split('.')
    if not hmac.compare_digest(hmac.new(secret,raw.encode(),'sha256').hexdigest(),sig):raise ValueError('signature')
    value=json.loads(base64.urlsafe_b64decode(raw+'='*(-len(raw)%4)))
    if set(value)!={'scope','offset','expires'} or value['scope']!=scope or type(value['offset']) is not int or not 0<value['offset']<len(refs) or not isinstance(value['expires'],(int,float)) or value['expires']<=time.time():raise ValueError('scope or expiry')
    offset=value['offset'];expires=value['expires']
   except (ValueError,TypeError,UnicodeError):raise Failure(409,'分页已变化、过期或服务已重启，请刷新列表。','version_conflict')
  end=offset+limit;token=None
  if end<len(refs):
   raw=base64.urlsafe_b64encode(encode(dict(scope=scope,offset=end,expires=expires)).encode()).decode().rstrip('=');token=raw+'.'+hmac.new(secret,raw.encode(),'sha256').hexdigest()
  return dict(items=refs[offset:end],page=dict(next_cursor=token,has_more=token is not None,snapshot_version=dict(id=w,revision=1,sha256=digest(refs))))
 @app.get(root+'/setup')
 def setup(w:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,lib.setup(db,http.access(db,request,w),w))
 @app.post('/v1/workspaces/{w}/differentiation:suggest')
 async def suggest(w:str,request:Request):
  http.query(request,[]);p=await http.body(request,'suggestDifferentiation');key=request.headers.get('Idempotency-Key');op='suggestDifferentiation'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.guard_job(db,actor,w,json.loads(row[0]))
   else:lib.prepare(db,actor,w,p)
  status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(202,lib.submit(db,actor,w,p)),guard);return http.reply(op,status,w,v)
 @app.get(root+'/results/{identifier}')
 def result(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
 @app.post(root+'/commands:inspect')
 async def inspect(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request)
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原差异化操作、标识和完整输入。')
  op=p['operation'];name,_,identifier=op.partition(':')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if op=='suggestDifferentiation':http.contracts.input(op,p['payload'])
   elif name in ['retryJob','cancelJob']:
    http.contracts.definition('common.schema.json','Id',identifier);http.contracts.input(name,p['payload']);_,job=store.job(db,w,identifier)
    if job['operation_id']!='suggestDifferentiation':raise Failure(404,'差异化任务不可访问。','not_found')
    lib.guard_job(db,actor,w,job)
   else:raise Failure(422,'仅核对原差异化生成或其停止/重试。')
   row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应其他输入。','idempotency_conflict')
    value=json.loads(row['reply'])
    if name!='cancelJob':lib.guard_job(db,actor,w,value)
    return http.envelope(w,dict(state='recorded',value=value))
   if op=='suggestDifferentiation':
    lib.prepare(db,actor,w,p['payload'],False,False)
    try:lib.prepare(db,actor,w,p['payload'])
    except Failure as e:
     if e.status!=409:raise
     return http.envelope(w,dict(state='not_recorded_stale_input',value=None))
   return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
 @app.get(root+'/sources/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
  http.query(request,['limit','cursor']);kinds=dict(pains='review_analysis',cases='dataset',results='differentiation_result')
  if resource not in [*kinds,'products','jobs'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'差异化资源或分页无效。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if resource=='products':refs=[json.loads(r[0])['latest_version'] for r in db.execute('select body from product_heads where workspace=? order by rowid desc',(w,))]
   elif resource=='jobs':refs=[dict(id=r[0],revision=json.loads(r[1])['revision']) for r in db.execute("select id,body from jobs where workspace=? and json_extract(body,'$.operation_id')='suggestDifferentiation' order by created desc,id desc",(w,))]
   else:refs=[json.loads(r[0])['version'] for r in db.execute('select body from objects where workspace=? and kind=? order by created desc,id desc',(w,kinds[resource]))]
   if resource=='cases':refs=[ref for ref in refs if store.object(db,w,ref['id'],'dataset')[0]['snapshot'].get('base_kind')=='case_study']
   result_page=page(db,actor,w,resource,refs,limit,cursor);items=[];unavailable=0
   for ref in result_page['items']:
    try:
     if resource=='products':v=lib.products.product(db,w,ref);lib.basis.lineage(db,actor,w,[ref])
     elif resource=='pains':v=lib.reviews.read(db,actor,w,ref['id']);v={k:x for k,x in v.items() if k in ['version','created_at','payload','analysis','applicability','warning']}
     elif resource=='cases':v=lib.object(db,actor,w,ref,'dataset');rows,excluded=case_rows(v);v=dict(v['snapshot'],eligible_cases=rows,excluded_cases=excluded)
     elif resource=='jobs':_,v=store.job(db,w,ref['id']);lib.guard_job(db,actor,w,v)
     else:v=lib.read(db,actor,w,ref['id'])
     items.append(v)
    except Failure as e:
     if e.status not in [403,404,409,422,503]:raise
     unavailable+=1
   result_page['items']=items;result_page['unavailable_count']=unavailable;return http.envelope(w,result_page)
 return lib
