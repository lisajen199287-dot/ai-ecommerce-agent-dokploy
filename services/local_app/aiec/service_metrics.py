"""Original060 synchronous metrics over fixed, source-bound service records."""
from pathlib import Path
from datetime import datetime,timezone
import copy,json
from .store import Failure,digest,encode,now
from .service import Service
from .access import PolicyAccess
from .service_metric_inputs import aggregate,declared_record,timestamp,WARNING


def definition():return dict(method='fixed_service_cohort_v1',kernel_owner='WorkBuddy',kernel_sha256=digest(Path(__file__).with_name('service_metrics_kernel.py').read_bytes()),adapter_sha256={p:digest(Path(__file__).with_name(p).read_bytes()) for p in ['service_metrics.py','service_metric_inputs.py']},component_full_input_parity_accepted=False,neural_model=False,scope='local_evaluation_only',time_precision='milliseconds',maximum_records=500)
def unique(refs):return list({encode(v):v for v in refs}.values())

class ServiceMetrics:
 def __init__(self,store,contracts,support):self.store,self.contracts,self.support=store,contracts,support;self.access=PolicyAccess(store);self.service=Service(store,contracts)
 def guard(self,db,actor,w,write=False):self.support.guard(db,actor,w);return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,w,ref,kind=None):
  v,content=self.store.object(db,w,ref['id'],kind,ref);body=copy.deepcopy(v);body.pop('version')
  if 'snapshot' in body:body['snapshot'].pop('version',None)
  if digest(content if content is not None else body)!=ref['sha256']:raise Failure(409,'统计固定依据内容与摘要不同。','version_conflict')
  if self.store.origin(db,w,ref['id']) not in ['first_party','fictional','unverified_upload','vendor_sample','vendor_test_api']:raise Failure(403,'统计依据来源已撤回。','policy_unconfirmed')
  if content is not None and (v.get('byte_length')!=len(content) or v.get('download_state')!='ready' or v.get('expires_at') and datetime.fromisoformat(v['expires_at'])<=datetime.now(timezone.utc)):raise Failure(409,'统计附件不可用或过期。','version_conflict')
  return v,content
 def lineage(self,db,actor,w,refs):
  self.guard(db,actor,w);pending=list(refs);seen=set()
  while pending:
   ref=pending.pop();key=encode(ref)
   if key in seen:continue
   if len(seen)>=16384:raise Failure(413,'统计完整来源超过16384固定引用；未截断。')
   seen.add(key);v,_=self.object(db,w,ref);pending+=v.get('source_versions',[])+v.get('input_versions',[])
   if 'snapshot' in v:
    if v['snapshot']['state']=='quarantined':raise Failure(403,'隔离资料不能用于统计。','policy_unconfirmed')
    pending+=v['snapshot']['input_versions']
   pending+=[x['version'] for x in v.get('provenance',{}).get('inputs',[])]
   if v.get('conversation_id') and v.get('transcript_version') and v.get('observations') is not None:self.support.read(db,actor,w,v['conversation_id'],v['version']['id'])
  return seen
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='service_metrics_engine:'+w['id'];r=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not r or self.store.object(db,w['id'],json.loads(r[0])['id'],'support_service_metric_engine')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'support_service_metric_engine',dict(definition=definition(),source_versions=[self.access.authority(db,w['id'])],created_at=now()));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def engine(self,db,w):return json.loads(db.execute('select value from settings where key=?',('service_metrics_engine:'+w,)).fetchone()[0])
 def setup(self,db,actor,w):
  self.guard(db,actor,w);connections=[]
  for row in db.execute('select id from support_connections where workspace=? and active=1 order by id',(w,)):
   _,v=self.support.connection(db,w,row[0]);self.lineage(db,actor,w,[v['version']]);connections.append(dict(id=row[0],version=v['version'],name=v['definition'].get('account_id',row[0])))
  return dict(engine_version=self.engine(db,w),connections=connections,warning=WARNING,observation_fields=['connection_id','conversation_id','service_record'],observation_kind='feedback',maximum_records=500,evaluation_only=True)
 def connections(self,db,actor,w,ids):
  if not isinstance(ids,list) or not 1<=len(ids)<=100 or len(set(ids))!=len(ids):raise Failure(422,'请选择1至100个不同的已连接实例。')
  values=[]
  for identifier in ids:
   self.contracts.definition('common.schema.json','Id',identifier);_,v=self.support.connection(db,w,identifier);values.append(v['version'])
  self.lineage(db,actor,w,values);return values
 def contexts(self,db,w,ids):
  refs=[json.loads(row['ref']) for row in db.execute('select ref,connection from support_heads where workspace=? order by connection,conversation',(w,)) if row['connection'] in ids]
  if len(refs)>50:raise Failure(413,'本机一次最多50份完整会话上下文，未截断。')
  return refs
 def native_record(self,conversation,event=None):
  messages=[];excluded=[]
  for m in conversation['messages']:
   if m['sender']=='consumer' and m['visibility']!='public':excluded.append(dict(id=m['id'],reason='非公开顾客消息不作队列起点'));continue
   actor=m['sender'] if m['sender'] in ['consumer','assistant','human'] else 'unknown_agent';messages.append(dict(id=m['id'],actor=actor,visibility=m['visibility'] if m['visibility'] in ['public','internal'] else 'unknown',delivery='confirmed' if actor=='consumer' else 'unknown',at=timestamp(m['occurred_at']),text=m['text']))
  statuses=[]
  if event and event['source']=='operator_review' and event['command'] in ['start','update_topic','resolve','close','reopen']:
   statuses=[dict(id=event['version']['id'],version=event['version']['revision'],at=timestamp(event['recorded_at']),status='resolved' if event['command'] in ['resolve','close'] else 'open',note='本机人工状态标记：'+event['command']+'；不等于真实消费者解决效果')]
  return dict(id=conversation['version']['id'],channel=conversation['connection_id'],subject=conversation['topic'],conversationId=None,source='workspace_demo',initialStatus='unknown',messages=messages,statuses=statuses,ratings=[]),excluded
 def records(self,db,actor,w,d):
  contexts={};native=[];exclusions=[]
  for ref in d['context_versions']:
   ctx=self.object(db,w,ref,'support_context')[0];conversation,_=self.support.read(db,actor,w,ctx['conversation_id'],ref['id']);contexts[(ctx['connection_id'],ctx['conversation_id'])]=(ctx,conversation)
   event=self.support.lifecycle.event(db,actor,w,conversation['latest_transition']) if conversation.get('latest_transition') and self.support.lifecycle else None
   r,excluded=self.native_record(conversation,event);r.update(id=ctx['conversation_id'],conversationId=ctx['conversation_id']);native.append(r);exclusions.extend(excluded)
  if d['mode']=='native':return native,exclusions
  source=self.object(db,w,d['observation_snapshot'],'dataset')[0];s=source['snapshot'];required={'connection_id','conversation_id','service_record'}
  if s['base_kind']!='feedback' or s['created_for']!='analytics' or s['state'] not in ['ready','partial'] or not required<={f['id'] for f in s['fields']} or len(source['records'])>500:raise Failure(422,'声明观测需analytics反馈快照和三项固定字段，最多500行。')
  records=[];covered=set()
  for row in source['records']:
   cells={c['field_id']:c['cell'] for c in row['cells']}
   if any(k not in cells or cells[k]['state']!='known' or not isinstance(cells[k].get('value'),str) for k in required):raise Failure(422,'声明观测的实例、会话和JSON必须明确，未跳过未知行。')
   key=(cells['connection_id']['value'],cells['conversation_id']['value'])
   if key not in contexts:raise Failure(404,'观测不属于固定已选实例/会话。','not_found')
   _,conv=contexts[key];r=declared_record(cells['service_record']['value'])
   if r['channel']!=key[0] or r['id']!=key[1] or r['conversationId']!=key[1] or len(r['messages'])!=len(conv['messages']):raise Failure(409,'声明观测没有绑定完整原会话和消息范围。','version_conflict')
   for m,original in zip(r['messages'],conv['messages']):
    actor=original['sender'] if original['sender'] in ['consumer','assistant','human'] else 'unknown_agent';visibility=original['visibility'] if original['visibility'] in ['public','internal'] else 'unknown'
    if (m['id'],m['actor'],m['visibility'],m['at'],m['text'])!=(original['id'],actor,visibility,timestamp(original['occurred_at']),original['text']):raise Failure(409,'观测不能改写原消息、角色、可见范围、顺序或时间。','version_conflict')
   records.append(r);covered.add(key)
  # A partial observation file must not silently remove native conversations.
  for r in native:
   if (r['channel'],r['conversationId']) not in covered:records.append(dict(r,source='fictional_fixture'))
  if len(records)>500:raise Failure(413,'观测和未覆盖原会话合计超过500条，未截断。')
  return records,exclusions
 def definition_value(self,db,actor,w,ref,current=False):
  self.lineage(db,actor,w,[ref]);v=self.object(db,w,ref,'support_service_metric_definition')[0]
  if current and (v['engine']!=definition() or v['engine_version']!=self.engine(db,w)):raise Failure(409,'统计实现已有新版本，口径未自动升级。','version_conflict')
  return v
 def prepare_definition(self,db,actor,w,p):
  self.guard(db,actor,w,True);keys={'name','mode','connection_ids','observation_snapshot','confirmed_evaluation'}
  if not isinstance(p,dict) or set(p)!=keys or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or p['mode'] not in ['native','declared_fixture'] or p['confirmed_evaluation'] is not True:raise Failure(422,'需完整本机统计口径、来源模式和明确测试声明。')
  refs=self.connections(db,actor,w,p['connection_ids']);contexts=self.contexts(db,w,p['connection_ids'])
  if (p['mode']=='native')!=(p['observation_snapshot'] is None):raise Failure(422,'原生模式不附加声明观测；声明模式需明确反馈快照。')
  if p['observation_snapshot'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['observation_snapshot']);refs.append(p['observation_snapshot'])
  d=dict(p,context_versions=contexts,connection_versions=refs[:len(p['connection_ids'])],engine_version=self.engine(db,w),engine=definition());refs=unique(refs+contexts+[d['engine_version'],self.access.authority(db,w)]);self.lineage(db,actor,w,refs);self.records(db,actor,w,d);d['source_versions']=refs;return d
 def save_definition(self,db,actor,w,p):
  d=self.prepare_definition(db,actor,w,p)
  if db.execute("select count(*) from objects where workspace=? and kind='support_service_metric_definition'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份统计口径。')
  return self.store.put(db,w,'support_service_metric_definition',dict(d,created_at=now(),created_by=actor,evaluation_only=True))
 def prepare(self,db,actor,w,p,current=True):
  self.contracts.input('queryConversationMetrics',p);self.guard(db,actor,w)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'统计需明确本机evaluation/analytics；未确认真实服务效果或生产用途。','policy_unconfirmed')
  d=self.definition_value(db,actor,w,p['definition_version'],current);self.connections(db,actor,w,p['connection_ids'])
  if not set(p['connection_ids'])<=set(d['connection_ids']):raise Failure(409,'查询实例超出固定定义。','version_conflict')
  current_refs=self.contexts(db,w,p['connection_ids']);fixed=[]
  for ref in d['context_versions']:
   ctx=self.object(db,w,ref,'support_context')[0]
   if ctx['connection_id'] in p['connection_ids']:fixed.append(ref)
  if current and set(map(encode,current_refs))!=set(map(encode,fixed)):raise Failure(409,'实例会话或消息已有新版本，请明确保存新口径后查询。','version_conflict')
  records,exclusions=self.records(db,actor,w,d);records=[r for r in records if r['channel'] in p['connection_ids']];refs=unique([d['version']]+d['source_versions'])
  if len(refs)>100:raise Failure(413,'统计来源超过原接口100项引用，未截断。')
  return dict(definition=d,records=records,exclusions=exclusions,refs=refs)
 def metrics(self,db,w,p,ctx,analysis,as_of):
  m=analysis['snapshot']['metrics'];sources=self.service.provenance(db,w,ctx['refs'],p['definition_version'])['inputs'];items=[]
  specs=[('conversation_volume',m['volume'],'count',m['volume'],m['volume'],'无可用会话'),('resolution_rate',m['resolutionRate'],'ratio',None if m['unknownStatus'] else m['resolved'],m['volume'],'队列为空或包含未知解决状态'),('first_response_mean_seconds',m['responseMeanSeconds'],'seconds',m['responseTotalSeconds'],m['responseSamples'],'没有时间明确且已确认公开回复的样本'),('first_response_median_seconds',m['responseMedianSeconds'],'seconds',None,m['responseSamples'],'没有可用首响应样本'),('satisfaction_rate',m['csat'],'ratio',None if m['ratingUnknown'] else m['positive'],None if m['ratingUnknown'] else m['rated'],'缺少有效消费者反馈或有未知最新评价')]
  for key,value,unit,numerator,denominator,reason in specs:items.append(dict(key=key,definition_version=p['definition_version'],value=dict(state='unknown',value=None,reason=reason) if value is None else dict(state='known',value=value),unit=unit,currency=None,numerator=numerator,denominator=denominator,window=p['window'],sources=sources))
  for item in items:self.contracts.definition('common.schema.json','Metric',item)
  return items
 def result(self,v):return dict(requirement_id='REQ-060',operation_id='queryConversationMetrics',data=dict(metrics=v['metrics'],source_versions=v['source_versions'],report_version=v['version'],ledger_artifact=v['artifact']))
 def query(self,db,actor,w,p):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);as_of=now();analysis=aggregate(ctx['records'],p['window'],as_of,ctx['definition']['mode']);analysis.update(declared_observations=ctx['definition']['mode']=='declared_fixture',source_exclusions=ctx['exclusions']);metrics=self.metrics(db,w,p,ctx,analysis,as_of);source_versions=ctx['refs'];body=dict(input=p,analysis=analysis,metrics=metrics,source_versions=source_versions,as_of=as_of,engine=definition());raw=encode(body).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整统计账本超过8MiB，未发布前缀。')
  if db.execute("select count(*) from objects where workspace=? and kind='support_service_metric_report'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份固定统计结果。')
  artifact=self.service.artifact(db,w,raw,'application/json',source_versions);v=self.store.put(db,w,'support_service_metric_report',dict(payload=p,analysis=analysis,metrics=metrics,source_versions=source_versions,artifact=artifact,as_of=as_of,engine=definition(),real_consumer_effect_verified=False,created_at=now(),created_by=actor,evaluation_only=True));result=self.result(v);self.contracts.definition('support.schemas.json','queryConversationMetricsResult',result);return result
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'support_service_metric_report')[0];self.lineage(db,actor,w,[v['version'],v['artifact']['version']]);self.prepare(db,actor,w,v['payload'],False);artifact,raw=self.object(db,w,v['artifact']['version'],'artifact');expected=dict(input=v['payload'],analysis=v['analysis'],metrics=v['metrics'],source_versions=v['source_versions'],as_of=v['as_of'],engine=v['engine'])
  if artifact!=v['artifact'] or json.loads(raw)!=expected:raise Failure(409,'统计记录与完整固定账本不同。','version_conflict')
  current=True
  try:self.prepare(db,actor,w,v['payload'])
  except Failure as e:
   if e.status!=409:raise
   current=False
  return dict(v,result=self.result(v),applicability='current' if current else 'historical',warning=WARNING)
 def artifact_access(self,db,actor,w,artifact):
  for row in db.execute("select id from objects where workspace=? and kind='support_service_metric_report' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,row[0])
