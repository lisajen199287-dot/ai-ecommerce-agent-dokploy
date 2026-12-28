"""Original055: timing decisions from exact original053/054/047 producer versions."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .purchase_intents import PurchaseIntents
from .emotion_trajectories import EmotionTrajectories
from .support_state import projection,public_fields
from .handoff_timing_spec import decide,WARNING

INPUTS=['conversation_version','complexity_version','purchase_intent_version','emotion_trajectory_version']
def definition():return dict(method='fixed_source_candidate_timing_v1',source_sha256={p:digest(Path(__file__).with_name(p).read_bytes()) for p in ['handoff_timings.py','handoff_timing_spec.py']},neural_model=False,new_neural_inference=False,automatic_handoff=False)
class HandoffTimings:
 def __init__(self,store,contracts):
  self.store,self.contracts=store,contracts;self.purchase=PurchaseIntents(store,contracts);self.complex=self.purchase.parents_lib;self.meanings=self.purchase.meanings;self.support=self.purchase.support;self.service=self.purchase.service;self.basis=self.purchase.basis;self.trajectories=EmotionTrajectories(store,contracts,self.support)
 def guard(self,db,actor,w,write=False):return self.purchase.guard(db,actor,w,write)
 def object(self,db,actor,w,ref,kind):return self.purchase.object(db,actor,w,ref,kind)
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='handoff_timing_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.store.object(db,w['id'],json.loads(row[0])['id'],'support_handoff_timing_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'support_handoff_timing_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def model(self,db,actor,w,ref,current=True):
  v=self.object(db,actor,w,ref,'support_handoff_timing_model');row=db.execute('select value from settings where key=?',('handoff_timing_model:'+w,)).fetchone()
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'时机规则实现来源未核验。','policy_unconfirmed')
  if current and (not row or json.loads(row[0])!=ref or v['definition']!=definition()):raise Failure(409,'时机判断实现已有新版本。','version_conflict')
  return v
 def head(self,db,w,identifier):
  r=db.execute('select value from settings where key=?',('handoff_timing_policy:'+w+':'+identifier,)).fetchone();return json.loads(r[0]) if r else None
 def policy(self,db,actor,w,ref,current=True):
  v=self.object(db,actor,w,ref,'support_handoff_timing_policy');self.model(db,actor,w,v['model_version'],current)
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'时机策略来源未核验。','policy_unconfirmed')
  if current and (self.head(db,w,v['policy_id'])!=ref or not v['definition']['active'] or v['engine']!=definition()):raise Failure(409,'时机策略已改版或暂停。','version_conflict')
  return v
 def ledger(self,db,actor,w,value,expected):
  artifact=value['artifact'];self.basis.lineage(db,actor,w,[artifact['version']]);stored,raw=self.basis.object(db,w,artifact['version'],'artifact')
  if stored!=artifact or raw is None or not 0<len(raw)<=8*1024*1024:raise Failure(409,'完整上游账本缺失或超限。','version_conflict')
  try:body=json.loads(raw)
  except (ValueError,UnicodeError):raise Failure(409,'上游账本不是有效JSON。','version_conflict') from None
  if body!=expected:raise Failure(409,'上游账本与原固定输入、输出或来源不同。','version_conflict')
 def parents(self,db,actor,w,p,current=True):
  ctx,conversation=self.meanings.context(db,actor,w,p['conversation_version'],current);c=self.complex.read(db,actor,w,p['complexity_version']['id']);purchase=self.purchase.read(db,actor,w,p['purchase_intent_version']['id']);trajectory=self.trajectories.read(db,actor,w,p['emotion_trajectory_version']['id'])
  for key,v in [('complexity_version',c),('purchase_intent_version',purchase),('emotion_trajectory_version',trajectory)]:
   if p[key]!=v['version']:raise Failure(409,'上游结果固定摘要不同。','version_conflict')
   source,_=self.meanings.context(db,actor,w,v['payload']['conversation_version'],False)
   if any(source[k]!=ctx[k] for k in ['connection_id','conversation_id','transcript_version']):raise Failure(409,'复杂问题、购买意图和情绪轨迹不是同一实例/会话/完整原话。','version_conflict')
   if current and v['applicability']=='historical':raise Failure(409,'上游结果已是历史版本。','version_conflict')
  complex_ctx=self.complex.prepare(db,actor,w,c['payload'],current);trajectory_ctx=self.trajectories.prepare(db,actor,w,trajectory['payload'],current);purchase_ctx=self.purchase.prepare(db,actor,w,purchase['payload'],current)
  common=lambda v:dict(input=v['payload'],analysis=v['analysis'],source_versions=[r for r in v['source_versions'] if r!=v['artifact']['version']])
  self.ledger(db,actor,w,c,dict(common(c),upstream_ledgers=dict(meaning=complex_ctx['meaning']['artifact'],emotion=complex_ctx['emotion']['artifact'])));self.ledger(db,actor,w,trajectory,common(trajectory))
  if current and (self.complex.calculate(complex_ctx,lambda:None)!=c['analysis'] or self.trajectories.calculate(trajectory_ctx)!=trajectory['analysis'] or self.purchase.calculate(purchase_ctx,lambda:None)!=purchase['analysis']):raise Failure(409,'上游完整结果不能按原固定依据复核。','version_conflict')
  if not trajectory['analysis']['points']:raise Failure(422,'轨迹没有原模型情绪点，未补造。')
  if c['analysis']['latest_message_id']!=purchase['analysis']['latest_message_id'] or c['analysis']['latest_message_id']!=trajectory['analysis']['points'][-1]['point']['message_id']:raise Failure(409,'上游不是同一最新公开顾客消息。','version_conflict')
  return dict(context=ctx,conversation=conversation,complexity=c,purchase=purchase,trajectory=trajectory,state=public_fields(projection(ctx)))
 def save_policy(self,db,actor,w,identifier,p):
  authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys=set(INPUTS)|{'expected_version','name','active','minimum_consumer_turns','escalate_negative_review','confirmed_local_processing'}
  if not isinstance(p,dict) or set(p)!=keys or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or type(p['active']) is not bool or type(p['minimum_consumer_turns']) is not int or not 1<=p['minimum_consumer_turns']<=20 or type(p['escalate_negative_review']) is not bool or p['confirmed_local_processing'] is not True:raise Failure(422,'需完整四项来源、明确轮数阈值和本机复核用途。')
  for k in INPUTS:self.contracts.definition('common.schema.json','VersionRef',p[k])
  if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
  old=self.head(db,w,identifier)
  if old!=p['expected_version']:raise Failure(409,'时机策略已有新版本。','version_conflict')
  if old:self.policy(db,actor,w,old,False)
  self.parents(db,actor,w,p);model=json.loads(db.execute('select value from settings where key=?',('handoff_timing_model:'+w,)).fetchone()[0]);self.model(db,actor,w,model)
  if db.execute("select count(*) from objects where workspace=? and kind='support_handoff_timing_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份时机策略。')
  refs=[p[k] for k in INPUTS]+[model,authority['authority_version']];v=self.store.put(db,w,'support_handoff_timing_policy',dict(policy_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},model_version=model,source_versions=refs,engine=definition(),created_at=now(),evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('insert or replace into settings values(?,?)',('handoff_timing_policy:'+w+':'+identifier,encode(v['version'])));return v
 def prepare(self,db,actor,w,p,current=True):
  self.contracts.input('decideHandoffTiming',p)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'时机判断仅明确本机evaluation/analytics。','policy_unconfirmed')
  authority=self.guard(db,actor,w);policy=self.policy(db,actor,w,p['policy_version'],current)
  if any(p[k]!=policy['definition'][k] for k in INPUTS):raise Failure(409,'原五项输入与固定时机策略不同。','version_conflict')
  ctx=self.parents(db,actor,w,p,current);return dict(ctx,policy=policy,model=self.model(db,actor,w,policy['model_version'],current),refs=[p[k] for k in INPUTS]+[p['policy_version'],policy['model_version'],authority['authority_version']])
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='decideHandoffTiming' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'每空间最多5项活动时机任务。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);self.capacity(db,w);return self.store.new_job(db,actor,w,'decideHandoffTiming',p,ctx['refs'])
 def calculate(self,ctx,check):
  check();c=ctx['complexity']['analysis'];purchase=ctx['purchase']['analysis'];point=ctx['trajectory']['analysis']['points'][-1]['point'];turns=sum(m['sender']=='consumer' and m['visibility']=='public' for m in ctx['conversation']['messages']);d=ctx['policy']['definition'];a=decide(c['label'],c['factors']['human']['literal_state'],c['factors']['urgency']['literal_state'],purchase['follow_up_candidate'],point['emotion']['label'],turns,ctx['state']['ownership'],ctx['state']['lifecycle'],d['minimum_consumer_turns'],d['escalate_negative_review'],c['factors']['negative']['state']=='model_literal_conflict');a.update(latest_message_id=c['latest_message_id'],latest_quote=c['latest_quote'],upstream_versions={k:ctx[name]['version'] for k,name in [('complexity','complexity'),('purchase_intent','purchase'),('emotion_trajectory','trajectory')]},emotion_transitions=ctx['trajectory']['analysis']['transitions'],profile_association=purchase['profile']['state'],purchase_candidate_label=purchase['label']);check();return a
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
  if prepared!=self.calculate(ctx,lambda:None):raise Failure(409,'时机处理期间固定依据或判断不同。','version_conflict')
  if db.execute("select count(*) from objects where workspace=? and kind='support_handoff_timing_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份时机结果。')
  provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['policy_version'],model_version=ctx['model']['version']);provenance['gaps']+=[WARNING];result=dict(requirement_id='REQ-055',operation_id='decideHandoffTiming',data=dict(decision=prepared['decision'],reasons=prepared['reasons'],provenance=provenance));self.contracts.definition('support.schemas.json','decideHandoffTimingResult',result);upstream={k:ctx[k]['artifact'] for k in ['complexity','purchase','trajectory']};ledger=self.service.artifact(db,w,encode(dict(input=p,analysis=prepared,source_versions=ctx['refs'],upstream_ledgers=upstream)).encode(),'application/json',ctx['refs']);v=self.store.put(db,w,'support_handoff_timing_result',dict(payload=p,result=result,analysis=prepared,artifact=ledger,source_versions=ctx['refs']+[ledger['version']],conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],created_at=now(),engine=definition(),evaluation_only=True,actual_handoff=False));return result,v['version']
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'support_handoff_timing_result')[0];self.object(db,actor,w,v['version'],'support_handoff_timing_result');ctx=self.prepare(db,actor,w,v['payload'],False);self.ledger(db,actor,w,v,dict(input=v['payload'],analysis=v['analysis'],source_versions=ctx['refs'],upstream_ledgers={k:ctx[k]['artifact'] for k in ['complexity','purchase','trajectory']}));current=v['engine']==definition()
  try:self.prepare(db,actor,w,v['payload'])
  except Failure as e:
   if e.status not in [409,503]:raise
   current=False
  return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
  if current['input_versions']!=ctx['refs']:raise Failure(409,'时机任务固定输入不同。','version_conflict')
  if current['output_version']:
   v=self.read(db,actor,w,current['output_version']['id'])
   if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'任务与时机结果不同。','version_conflict')
  return current
 def artifact_access(self,db,actor,w,artifact):
  for row in db.execute("select id from objects where workspace=? and kind='support_handoff_timing_result' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,row[0])
