"""Original057 synchronous collaboration report and deferred review snapshots."""
import json,base64,hmac,secrets,time
from fastapi import Request
from .store import Failure,encode,digest
from contextlib import contextmanager
from .collaboration_metrics import CollaborationMetrics,WARNING

def register_collaboration_metric_routes(app,http,base,handoffs):
 lib=CollaborationMetrics(http.store,http.contracts,base,handoffs);lib.initialize();store=http.store
 @contextmanager
 def snapshot():
  with store.connection() as db:
   db.execute('BEGIN');yield db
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
 @app.get('/local/workspaces/{w}/support/collaboration-metrics/setup')
 def setup(w:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,dict(base.setup(db,http.access(db,request,w),w),warning=WARNING,review_fields=['connection_id','conversation_id','handoff_review']))
 @app.post('/local/workspaces/{w}/support/collaboration-metrics/definitions')
 async def definition(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');op='saveCollaborationMetricDefinition'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.definition_value(db,actor,w,json.loads(row[0])['version'])
   else:lib.prepare_definition(db,actor,w,p)
  _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_definition(db,actor,w,p)),guard);return http.envelope(w,v)
 @app.post('/v1/workspaces/{w}/metrics/collaboration:query')
 async def query(w:str,request:Request):
  http.query(request,[]);p=await http.body(request,'queryCollaborationMetrics');key=request.headers.get('Idempotency-Key');op='queryCollaborationMetrics'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.read(db,actor,w,json.loads(row[0])['data']['report_version']['id'])
   else:lib.prepare(db,actor,w,p)
  _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.query(db,actor,w,p)),guard);return http.reply(op,200,w,v)
 @app.get('/local/workspaces/{w}/support/collaboration-metrics/results/{identifier}')
 def result(w:str,identifier:str,request:Request):
  http.query(request,[])
  with snapshot() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
 @app.post('/local/workspaces/{w}/support/collaboration-metrics/commands:inspect')
 async def inspect(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request)
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or p['operation'] not in ['queryCollaborationMetrics','saveCollaborationMetricDefinition'] or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需完整原统计/口径操作、标识和输入。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,p['operation'],p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
    value=json.loads(row['reply'])
    if p['operation']=='queryCollaborationMetrics':lib.read(db,actor,w,value['data']['report_version']['id'])
    else:lib.definition_value(db,actor,w,value['version'])
    return http.envelope(w,dict(state='recorded',value=value))
   if p['operation']=='queryCollaborationMetrics':lib.prepare(db,actor,w,p['payload'])
   else:lib.prepare_definition(db,actor,w,p['payload'])
   return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
 @app.get('/local/workspaces/{w}/support/collaboration-metrics/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
  http.query(request,['limit','cursor']);kinds={'definitions':'support_collaboration_metric_definition','results':'support_collaboration_metric_report','base-definitions':'support_service_metric_definition','reviews':'dataset'}
  if resource not in kinds or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'统计资源或分页无效。')
  with snapshot() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);refs=[json.loads(r[0])['version'] for r in db.execute('select body from objects where workspace=? and kind=? order by created desc,id desc',(w,kinds[resource]))]
   if resource=='reviews':refs=[ref for ref in refs if (s:=store.object(db,w,ref['id'])[0]['snapshot']).get('base_kind')=='feedback' and {'connection_id','conversation_id','handoff_review'}<={f['id'] for f in s['fields']}]
   result_page=page(db,actor,w,resource,refs,limit,cursor);items=[];unavailable=0
   for ref in result_page['items']:
    try:
     if resource=='results':v=lib.read(db,actor,w,ref['id'])
     elif resource=='definitions':v=lib.definition_value(db,actor,w,ref)
     elif resource=='base-definitions':v=base.definition_value(db,actor,w,ref)
     else:base.lineage(db,actor,w,[ref]);v=base.object(db,w,ref,'dataset')[0]['snapshot']
     items.append(v)
    except Failure as e:
     if e.status not in [403,404,409,503]:raise
     unavailable+=1
   result_page['items']=items;result_page['unavailable_count']=unavailable;return http.envelope(w,result_page)
 return lib
