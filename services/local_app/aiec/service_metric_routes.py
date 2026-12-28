"""Original060 query plus fixed-definition/result review surfaces."""
import json
from fastapi import Request
from .store import Failure,encode,digest
from .service_metrics import ServiceMetrics

def register_service_metric_routes(app,http,support):
 lib=ServiceMetrics(http.store,http.contracts,support);lib.initialize();store=http.store
 @app.get('/local/workspaces/{w}/support/service-metrics/setup')
 def setup(w:str,request:Request):
  http.query(request,[])
  with store.transaction() as db:return http.envelope(w,lib.setup(db,http.access(db,request,w),w))
 @app.post('/local/workspaces/{w}/support/service-metrics/definitions')
 async def definition(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request);key=request.headers.get('Idempotency-Key');op='saveConversationMetricDefinition'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.definition_value(db,actor,w,json.loads(row[0])['version'])
   else:lib.prepare_definition(db,actor,w,p)
  _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.save_definition(db,actor,w,p)),guard);return http.envelope(w,v)
 @app.post('/v1/workspaces/{w}/metrics/conversations:query')
 async def query(w:str,request:Request):
  http.query(request,[]);p=await http.body(request,'queryConversationMetrics');key=request.headers.get('Idempotency-Key');op='queryConversationMetrics'
  def guard(db,actor):
   lib.guard(db,actor,w,True);row=db.execute('select reply from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,op,key)).fetchone()
   if row:lib.read(db,actor,w,json.loads(row[0])['data']['report_version']['id'])
   else:lib.prepare(db,actor,w,p)
  _,v=store.command(http.token(request),w,op,key,p,lambda db,actor:(200,lib.query(db,actor,w,p)),guard);return http.reply(op,200,w,v)
 @app.get('/local/workspaces/{w}/support/service-metrics/results/{identifier}')
 def result(w:str,identifier:str,request:Request):
  http.query(request,[])
  with store.transaction() as db:return http.envelope(w,lib.read(db,http.access(db,request,w),w,identifier))
 @app.post('/local/workspaces/{w}/support/service-metrics/commands:inspect')
 async def inspect(w:str,request:Request):
  http.query(request,[]);p=await http.json_body(request)
  if not isinstance(p,dict) or set(p)!={'operation','key','payload'} or p['operation'] not in ['queryConversationMetrics','saveConversationMetricDefinition'] or not isinstance(p['key'],str) or not 1<=len(p['key'])<=200:raise Failure(422,'需完整原统计/口径操作、标识和输入。')
  with store.transaction() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);row=db.execute('select reply,fingerprint from commands where workspace=? and actor=? and operation=? and key=?',(w,actor,p['operation'],p['key'])).fetchone()
   if row:
    if row['fingerprint']!=digest(p['payload']):raise Failure(409,'原标识对应不同输入。','idempotency_conflict')
    value=json.loads(row['reply'])
    if p['operation']=='queryConversationMetrics':lib.read(db,actor,w,value['data']['report_version']['id'])
    else:lib.definition_value(db,actor,w,value['version'])
    return http.envelope(w,dict(state='recorded',value=value))
   if p['operation']=='queryConversationMetrics':lib.prepare(db,actor,w,p['payload'])
   else:lib.prepare_definition(db,actor,w,p['payload'])
   return http.envelope(w,dict(state='not_recorded_retry_original',value=None))
 @app.get('/local/workspaces/{w}/support/service-metrics/{resource}')
 def listing(w:str,resource:str,request:Request,limit:int=20,cursor:str|None=None):
  http.query(request,['limit','cursor']);kinds=dict(definitions='support_service_metric_definition',results='support_service_metric_report',observations='dataset')
  if resource not in kinds or not 1<=limit<=100 or cursor is not None and len(cursor)>2000:raise Failure(422,'统计资源或分页无效。')
  with store.transaction() as db:
   actor=http.access(db,request,w);lib.guard(db,actor,w);refs=[json.loads(r[0])['version'] for r in db.execute('select body from objects where workspace=? and kind=? order by created desc,id desc',(w,kinds[resource]))]
   if resource=='observations':refs=[ref for ref in refs if (s:=store.object(db,w,ref['id'])[0]['snapshot']).get('base_kind')=='feedback' and {'connection_id','conversation_id','service_record'}<={f['id'] for f in s['fields']}]
   page=store.page(db,actor,w,encode(dict(resource='service_metrics:'+resource,limit=limit)),refs,dict(id=w,revision=1,sha256=digest(refs)),limit,cursor);items=[];unavailable=0
   for ref in page['items']:
    try:
     if resource=='results':v=lib.read(db,actor,w,ref['id'])
     elif resource=='definitions':v=lib.definition_value(db,actor,w,ref)
     else:lib.lineage(db,actor,w,[ref]);v=lib.object(db,w,ref,'dataset')[0]['snapshot']
     items.append(v)
    except Failure as e:
     if e.status not in [403,404,409,503]:raise
     unavailable+=1
   page['items']=items;page['unavailable_count']=unavailable;return http.envelope(w,page)
 return lib
