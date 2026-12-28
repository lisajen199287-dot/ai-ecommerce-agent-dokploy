"""Original057 fixed collaboration cohort, independent labels and full ledger."""
from datetime import datetime
from pathlib import Path
import copy,json
from .store import Failure,encode,digest,now
from .service_metrics import unique
from .service_metric_inputs import aggregate,timestamp,text

WARNING='本机协同流程与声明型测试观测统计；准确率须独立标注。未证明真实消费者解决率、满意度或渠道送达，未作模型质量或性能验收。关闭不算解决；草稿、内部备注和未知送达不算公开回复。'
def definition():return dict(method='fixed_collaboration_cohort_v1',adapter_sha256=digest(Path(__file__).read_bytes()),accuracy='agreement_with_independent_declared_labels;unknown_if_any_label_missing',outcomes='explicit_declared_observations_only',efficiency='first_confirmed_public_reply_and_local_first_accept_delay',cohort='first_public_consumer_message_in_half_open_window;outcomes_as_of_report',neural_model=False,real_consumer_effect_verified=False)
def instant(v):return datetime.fromisoformat(timestamp(v,False).replace('Z','+00:00'))

class CollaborationMetrics:
 def __init__(self,store,contracts,base,handoffs):self.store,self.contracts,self.base,self.handoffs=store,contracts,base,handoffs;self.service=base.service
 def guard(self,db,actor,w,write=False):return self.base.guard(db,actor,w,write)
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='collaboration_metrics_engine:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.base.object(db,w['id'],json.loads(row[0]),'support_collaboration_metric_engine')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'support_collaboration_metric_engine',dict(definition=definition(),source_versions=[self.base.access.authority(db,w['id'])],created_at=now()));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def engine(self,db,w):return json.loads(db.execute('select value from settings where key=?',('collaboration_metrics_engine:'+w,)).fetchone()[0])
 def heads(self,db,w,ids):return [json.loads(r['ref']) for r in db.execute("select h.ref,o.body from support_handoff_heads h join objects o on o.id=json_extract(h.ref,'$.id') where h.workspace=? order by h.id",(w,)) if json.loads(r['body'])['connection_id'] in ids]
 def handoff(self,db,actor,w,ref):
  v=self.handoffs.object(db,actor,w,ref,'support_handoff');view=self.handoffs.read(db,actor,w,v['handoff_id'],ref)
  if v['history']!=view['history']:raise Failure(409,'转接历史与固定版本不同。','version_conflict')
  return v
 def labels(self,db,actor,w,d):
  if d['review_snapshot'] is None:return {}
  source=self.base.object(db,w,d['review_snapshot'],'dataset')[0];s=source['snapshot'];required={'connection_id','conversation_id','handoff_review'}
  if s['base_kind']!='feedback' or s['created_for']!='analytics' or s['state'] not in ['ready','partial'] or not required<={f['id'] for f in s['fields']} or len(source['records'])>500:raise Failure(422,'独立标注需analytics反馈快照及实例、会话、handoff_review字段，最多500行。')
  contexts={}
  for ref in d['base_definition']['context_versions']:
   ctx=self.base.object(db,w,ref,'support_context')[0];contexts[(ctx['connection_id'],ctx['conversation_id'])]=ref
  labels={}
  for row in source['records']:
   cells={c['field_id']:c['cell'] for c in row['cells']}
   if any(k not in cells or cells[k]['state']!='known' or not isinstance(cells[k].get('value'),str) for k in required):raise Failure(422,'标注字段未知或类型不符，未跳过。')
   key=(cells['connection_id']['value'],cells['conversation_id']['value']);raw=cells['handoff_review']['value'];text(raw,10000)
   def pairs(values):
    if len({k for k,_ in values})!=len(values):raise ValueError('duplicate keys')
    return dict(values)
   try:v=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError('nonfinite')))
   except (ValueError,TypeError):raise Failure(422,'独立标注需有限数字的标准JSON。')
   if not isinstance(v,dict) or set(v)!={'context_version','expected_need_human','observed_at','note'} or v['expected_need_human'] is not None and type(v['expected_need_human']) is not bool:raise Failure(422,'标注需固定上下文、独立预期布尔/未知、时刻和说明。')
   text(v['note'],2000)
   if not v['note'].strip():raise Failure(422,'填写独立人工标注依据，不能复用本次时机判断作为正确性证明。')
   self.contracts.definition('common.schema.json','VersionRef',v['context_version']);timestamp(v['observed_at'],False)
   if key not in contexts:raise Failure(404,'标注不属于固定会话。','not_found')
   if v['context_version']!=contexts[key]:raise Failure(409,'独立标注对应其他消息/状态版本。','version_conflict')
   if key in labels:raise Failure(422,'每个实例会话仅一条标注，重复未猜选。')
   labels[key]=dict(v,source_record_id=row['record_id'],review_source=d['review_snapshot'])
  return labels
 def definition_value(self,db,actor,w,ref,current=False):
  self.base.lineage(db,actor,w,[ref]);v=self.base.object(db,w,ref,'support_collaboration_metric_definition')[0];base=self.base.definition_value(db,actor,w,v['service_definition_version'],current)
  if current and (v['engine']!=definition() or v['engine_version']!=self.engine(db,w)):raise Failure(409,'协同统计实现已变，请明确保存新口径。','version_conflict')
  if current and self.base.connections(db,actor,w,base['connection_ids'])!=base['connection_versions']:raise Failure(409,'实例连接已有新版本，未复用旧口径。','version_conflict')
  if current and set(map(encode,self.heads(db,w,base['connection_ids'])))!=set(map(encode,v['handoff_versions'])):raise Failure(409,'转接记录已有新版本，未将新结果混入旧口径。','version_conflict')
  for item in v['handoff_versions']:self.handoff(db,actor,w,item)
  d=dict(v,base_definition=base);self.labels(db,actor,w,d);return d
 def prepare_definition(self,db,actor,w,p):
  self.guard(db,actor,w,True)
  if not isinstance(p,dict) or set(p)!={'name','service_definition_version','review_snapshot','accuracy_basis','confirmed_evaluation'} or p['confirmed_evaluation'] is not True or p['accuracy_basis'] not in ['requested','confirmed']:raise Failure(422,'需完整统计口径、独立标注来源及明确本机测试声明。')
  text(p['name'],200)
  if not p['name'].strip():raise Failure(422,'填写口径名称。')
  self.contracts.definition('common.schema.json','VersionRef',p['service_definition_version'])
  if p['review_snapshot'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['review_snapshot'])
  base=self.base.definition_value(db,actor,w,p['service_definition_version'],True)
  self.base.prepare(db,actor,w,dict(window=dict(start='2000-01-01T00:00:00Z',end='2100-01-01T00:00:00Z',time_zone='UTC',market='definition_validation'),connection_ids=base['connection_ids'],definition_version=base['version'],calculation_mode='evaluation',purpose='analytics'))
  heads=self.heads(db,w,base['connection_ids']);refs=unique([base['version']]+base['source_versions']+heads+[self.engine(db,w)]+([p['review_snapshot']] if p['review_snapshot'] else []))
  if len(refs)>100:raise Failure(413,'完整协同来源超过原接口100项，未截断。')
  self.base.lineage(db,actor,w,refs)
  for ref in heads:self.handoff(db,actor,w,ref)
  value=dict(p,handoff_versions=heads,engine_version=self.engine(db,w),engine=definition(),source_versions=refs,base_definition=base);self.labels(db,actor,w,value);value.pop('base_definition');return value
 def save_definition(self,db,actor,w,p):
  value=self.prepare_definition(db,actor,w,p)
  if db.execute("select count(*) from objects where workspace=? and kind='support_collaboration_metric_definition'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份协同口径。')
  return self.store.put(db,w,'support_collaboration_metric_definition',dict(value,created_at=now(),created_by=actor,evaluation_only=True))
 def prepare(self,db,actor,w,p,current=True):
  self.contracts.input('queryCollaborationMetrics',p);self.guard(db,actor,w)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'协同统计需明确evaluation/analytics。','policy_unconfirmed')
  d=self.definition_value(db,actor,w,p['definition_version'],current);ctx=self.base.prepare(db,actor,w,dict(p,definition_version=d['service_definition_version']),current);records=copy.deepcopy(ctx['records']);covered=set()
  if d['base_definition']['mode']=='declared_fixture':
   source=self.base.object(db,w,d['base_definition']['observation_snapshot'],'dataset')[0]
   for row in source['records']:
    cells={c['field_id']:c['cell'] for c in row['cells']};covered.add((cells['connection_id']['value'],cells['conversation_id']['value']))
  for r in records:
   if (r['channel'],r['conversationId']) not in covered:r.update(initialStatus='unknown',statuses=[],ratings=[])
  refs=unique([d['version']]+d['source_versions'])
  if len(refs)>100:raise Failure(413,'协同完整来源超过100项，未截断。')
  return dict(definition=d,records=records,exclusions=ctx['exclusions'],refs=refs,labels=self.labels(db,actor,w,d))
 def analysis(self,db,actor,w,p,ctx,at):
  d=ctx['definition'];analysis=aggregate(ctx['records'],p['window'],at,d['base_definition']['mode']);handoffs={}
  for ref in d['handoff_versions']:
   v=self.handoff(db,actor,w,ref);handoffs[(v['connection_id'],v['conversation_id'])]=v
  ledger=[];correct=unknown=requested=confirmed=0;durations=[]
  for row in analysis['snapshot']['rows']:
   r=row['record'];key=(r['channel'],r['conversationId']);h=handoffs.get(key);label=ctx['labels'].get(key);events=[e for e in h['history'] if instant(e['at'])<=instant(at)] if h else [];req=next((e for e in events if e['command']=='request'),None);accept=next((e for e in events if e['command']=='accept'),None);actual=bool(req) if d['accuracy_basis']=='requested' else bool(accept);expected=label['expected_need_human'] if label and instant(label['observed_at'])<=instant(at) else None;delay=(instant(accept['at'])-instant(req['at'])).total_seconds() if req and accept else None
   if delay is not None and delay<0:raise Failure(409,'接管时间早于请求，未计入负耗时。','version_conflict')
   eligible=row['cohort'];agreement=None if expected is None else actual==expected
   if eligible:
    requested+=bool(req);confirmed+=bool(accept);unknown+=expected is None;correct+=agreement is True
    if delay is not None:durations.append(delay)
   ledger.append(dict(connection_id=key[0],conversation_id=key[1],cohort=eligible,admission=row['admission'],handoff_version=h['version'] if h else None,history=events,receipt=h['receipt'] if h else None,independent_review=label,expected_need_human=expected,actual_need_human=actual,agreement=agreement,accuracy_reason='缺少有效独立标注' if expected is None else '声明型独立标注与固定本机'+d['accuracy_basis']+'记录比对',accept_delay_seconds=delay,accept_delay_reason='本机首次请求到首次确认' if delay is not None else '缺少完整本机请求/确认时刻；不补零'))
  n=analysis['snapshot']['metrics']['volume'];analysis.update(collaboration=dict(rows=ledger,accuracy_basis=d['accuracy_basis'],correct=correct,unknown=unknown,denominator=n,accuracy=correct/n if n and not unknown else None,requested=requested,confirmed=confirmed,accept_delay_samples=len(durations),accept_delay_total_seconds=sum(durations),accept_delay_mean_seconds=sum(durations)/len(durations) if durations else None),declared_observations=d['base_definition']['mode']=='declared_fixture',warning=WARNING,source_exclusions=ctx['exclusions']);return analysis
 def metrics(self,db,w,p,ctx,analysis,at):
  values=self.base.metrics(db,w,p,ctx,analysis,at);c=analysis['collaboration'];sources=values[0]['sources']
  for key,value,unit,num,den,reason in [('handoff_accuracy',c['accuracy'],'ratio',None if c['unknown'] else c['correct'],c['denominator'],'无队列或有缺失/未知独立标注'),('handoff_requested_count',c['requested'],'count',c['requested'],c['denominator'],''),('handoff_confirmed_count',c['confirmed'],'count',c['confirmed'],c['denominator'],''),('handoff_accept_mean_seconds',c['accept_delay_mean_seconds'],'seconds',c['accept_delay_total_seconds'],c['accept_delay_samples'],'没有完整本机请求与确认时刻')]:
   values.append(dict(key=key,definition_version=p['definition_version'],value=dict(state='known',value=value) if value is not None else dict(state='unknown',value=None,reason=reason),unit=unit,currency=None,numerator=num,denominator=den,window=p['window'],sources=sources))
  for value in values:self.contracts.definition('common.schema.json','Metric',value)
  return values
 def result(self,v):return dict(requirement_id='REQ-057',operation_id='queryCollaborationMetrics',data=dict(metrics=v['metrics'],source_versions=v['source_versions'],report_version=v['version'],ledger_artifact=v['artifact']))
 def query(self,db,actor,w,p):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);at=now();analysis=self.analysis(db,actor,w,p,ctx,at);metrics=self.metrics(db,w,p,ctx,analysis,at);body=dict(input=p,analysis=analysis,metrics=metrics,source_versions=ctx['refs'],as_of=at,engine=definition());raw=encode(body).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整协同账本超过8MiB，未保存前缀。')
  if db.execute("select count(*) from objects where workspace=? and kind='support_collaboration_metric_report'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份协同结果。')
  artifact=self.service.artifact(db,w,raw,'application/json',ctx['refs']);v=self.store.put(db,w,'support_collaboration_metric_report',dict(payload=p,analysis=analysis,metrics=metrics,source_versions=ctx['refs'],as_of=at,engine=definition(),artifact=artifact,created_at=at,created_by=actor,evaluation_only=True,real_consumer_effect_verified=False));result=self.result(v);self.contracts.definition('support.schemas.json','queryCollaborationMetricsResult',result);return result
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'support_collaboration_metric_report')[0];self.base.lineage(db,actor,w,[v['version'],v['artifact']['version']]);self.prepare(db,actor,w,v['payload'],False);artifact,raw=self.base.object(db,w,v['artifact']['version'],'artifact');expected=dict(input=v['payload'],analysis=v['analysis'],metrics=v['metrics'],source_versions=v['source_versions'],as_of=v['as_of'],engine=v['engine'])
  if artifact!=v['artifact'] or raw!=encode(expected).encode():raise Failure(409,'协同结果与完整固定账本不同。','version_conflict')
  current=True
  try:self.prepare(db,actor,w,v['payload'])
  except Failure as e:
   if e.status!=409:raise
   current=False
  return dict(v,result=self.result(v),applicability='current' if current else 'historical',warning=WARNING)
 def artifact_access(self,db,actor,w,artifact):
  for row in db.execute("select id from objects where workspace=? and kind='support_collaboration_metric_report' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])):self.read(db,actor,w,row[0])
