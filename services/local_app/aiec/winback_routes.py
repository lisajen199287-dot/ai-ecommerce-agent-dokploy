"""Original012 asynchronous command, fixed sources and recoverable readonly history."""
import json,base64,hmac,secrets,time
from contextlib import contextmanager
from fastapi import Request
from .store import Failure,encode,digest
from .winback import Winback
from .selling_points import SellingPoints

def register_winback_routes(app,http):
 lib=Winback(http.store,http.contracts);lib.initialize();store=http.store;root='/local/workspaces/{w}/winback'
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
 @app.post('/v1/workspaces/{w}/strategies/winback')
 async def suggest(w:str,request:Request):
  http.query(request,[]);p=await http.body(request,'planWinback');key=request.headers.get('Idempotency-Key');op='planWinback'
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
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or not isinstance(p['operation'],str) or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需原召回操作、标识和完整输入。')
  op=p['operation'];name,_,identifier=op.partition(':')
  if name not in ['planWinback','reviseWinback','createBusinessPolicy','reviseBusinessPolicy','retryJob','cancelJob']:raise Failure(422,'操作不属于召回方案闭环。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if name in ['reviseWinback','reviseBusinessPolicy','retryJob','cancelJob']:http.contracts.definition('common.schema.json','Id',identifier)
   if name in ['retryJob','cancelJob']:
    _,job=store.job(db,w,identifier)
    if job['operation_id']!='planWinback':raise Failure(404,'召回任务不可访问。','not_found')
    lib.guard_job(db,actor,w,job)
   elif name=='reviseWinback':lib.read(db,actor,w,identifier)
   elif name=='reviseBusinessPolicy':
    fixed=lib.sources.policies.read(db,w,identifier);pv=lib.object(db,actor,w,fixed['definition']['version'],'policy')
    if pv['definition']['kind']!='winback_strategy':raise Failure(422,'不是召回政策。')
   row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应其他输入。','idempotency_conflict')
    value=json.loads(row['reply'])
    if name=='reviseWinback':lib.revision(db,actor,w,value['version']['id'])
    elif name in ['createBusinessPolicy','reviseBusinessPolicy']:
     policy=lib.object(db,actor,w,value['definition']['version'],'policy')
     if policy['definition']['kind']!='winback_strategy':raise Failure(422,'不是召回政策。')
    elif name!='cancelJob':lib.guard_job(db,actor,w,value)
    return http.envelope(w,dict(state='recorded',value=value))
   try:
    if name=='planWinback':
     lib.prepare(db,actor,w,p['payload'],False,False);lib.prepare(db,actor,w,p['payload'])
    elif name in ['createBusinessPolicy','reviseBusinessPolicy']:
     http.contracts.input(name,p['payload'])
     if p['payload']['definition']['kind']!='winback_strategy':raise Failure(422,'不是召回政策。')
     if name=='reviseBusinessPolicy' and fixed['head']['latest_definition_version']!=p['payload']['expected_version']:raise Failure(409,'政策已有变化，请重载。','version_conflict')
   except Failure as e:
    if e.status not in [409,422]:raise
    return http.envelope(w,dict(state='not_recorded_invalid_or_stale_input',value=None))
   return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
 @app.post(root+'/results/{identifier}/revisions')
 async def revise(w:str,identifier:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);op='reviseWinback:'+identifier;key=request.headers.get('Idempotency-Key')
  def guard(db,actor):
   lib.guard(db,actor,w,True);lib.read(db,actor,w,identifier)
   old=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if old:lib.revision(db,actor,w,json.loads(old[0])['version']['id'])
  status,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.revise(db,actor,w,identifier,p)),guard);return http.envelope(w,v)
 @app.get(root+'/revisions/{identifier}')
 def revision(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,lib.revision(db,http.access(db,request,w),w,identifier))
 @app.get(root+'/attempts/{identifier}')
 def attempt(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:
   actor=http.access(db,request,w);value=store.object(db,w,identifier,'winback_attempt')[0];value=lib.object(db,actor,w,value['version'],'winback_attempt');_,job=store.job(db,w,value['job_id']);lib.guard_job(db,actor,w,job);return http.envelope(w,value)
 @app.get(root+'/inputs/{resource}/{identifier}')
 def source_detail(w:str,resource:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);raw=store.object(db,w,identifier)[0];ref=raw['version']
   if resource=='profiles':value,quality,current=lib.profile(db,actor,w,ref);value=dict(dataset=value,quality=quality,is_current=current)
   elif resource in ['behaviors','labels']:value,producer=lib.sources.dataset(db,actor,w,ref,'behavior' if resource=='behaviors' else 'feedback');value=dict(dataset=value,producer=producer)
   else:raise Failure(422,'仅查看所选画像、行为或独立标签的完整固定字段。')
   return http.envelope(w,value)
 @app.get(root+'/sources/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None,plan:str|None=None):
  http.query(request,['limit','cursor','plan']);kinds=dict(profiles='dataset',behaviors='dataset',labels='dataset',policies='policy',results='winback_result',revisions='winback_revision',attempts='winback_attempt')
  if resource not in [*kinds,'products','jobs'] or not 1<=limit<=100 or cursor is not None and len(cursor)>2000 or resource=='revisions' and not plan:raise Failure(422,'召回资源或分页无效。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w)
   if resource=='products':refs=[json.loads(r[0])['latest_version'] for r in db.execute('select body from product_heads where workspace=? order by rowid desc',(w,))]
   elif resource=='jobs':refs=[dict(id=r[0],revision=json.loads(r[1])['revision']) for r in db.execute("select id,body from jobs where workspace=? and json_extract(body,'$.operation_id')='planWinback' order by created desc,id desc",(w,))]
   else:refs=[json.loads(r[0]) for r in db.execute("select json_extract(body,'$.version') from objects where workspace=? and kind=? order by created desc,id desc",(w,kinds[resource]))]
   if resource in ['profiles','behaviors','labels','policies','revisions']:
    if resource=='revisions':lib.read(db,actor,w,plan);refs=[ref for ref in refs if store.object(db,w,ref['id'])[0]['plan_version']['id']==plan]
    else:
     container,key,value=('snapshot','kind','profile') if resource=='profiles' else ('snapshot','base_kind','behavior' if resource=='behaviors' else 'feedback') if resource in ['behaviors','labels'] else ('definition','kind','winback_strategy');refs=[ref for ref in refs if store.object(db,w,ref['id'])[0][container].get(key)==value]
   result_page=page(db,actor,w,resource+(':'+plan if plan else ''),refs,limit,cursor);items=[];unavailable=0
   for ref in result_page['items']:
    try:
     if resource=='products':value=lib.sources.products.product(db,w,ref);lib.sources.basis.lineage(db,actor,w,[ref])
     elif resource=='profiles':wrapper,_,current=lib.profile(db,actor,w,ref);value=dict(wrapper['snapshot'],is_current=current)
     elif resource in ['behaviors','labels']:raw,producer=lib.sources.dataset(db,actor,w,ref,'behavior' if resource=='behaviors' else 'feedback');value=dict(raw['snapshot'],producer=producer)
     elif resource=='jobs':_,value=store.job(db,w,ref['id']);lib.guard_job(db,actor,w,value)
     elif resource=='results':raw=lib.read(db,actor,w,ref['id']);value={k:raw[k] for k in ['version','created_at','applicability','payload']}
     elif resource=='revisions':value=lib.revision(db,actor,w,ref['id'])
     elif resource=='policies':value=dict(lib.object(db,actor,w,ref),policy_id=lib.sources.policies.fixed(db,w,ref['id'])['head']['policy_id'])
     elif resource=='attempts':value=lib.object(db,actor,w,ref,'winback_attempt');_,job=store.job(db,w,value['job_id']);lib.guard_job(db,actor,w,job)
     else:value=lib.object(db,actor,w,ref)
     items.append(value)
    except Failure as e:
     if e.status not in [403,404,409,422,503]:raise
     unavailable+=1
   result_page['items']=items;result_page['unavailable_count']=unavailable;return http.envelope(w,result_page)
 return lib
