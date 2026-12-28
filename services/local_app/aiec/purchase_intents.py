"""Original054: source-bound follow-up candidates from actual original044/045 outputs."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .complex_issues import ComplexIssues,unique
from .service_metrics import ServiceMetrics
from .purchase_intent_spec import assess,terms,DEFAULT_TERMS,WARNING
from .support_state import projection,public_fields


def definition():return dict(method='fixed_model_purchase_and_explicit_literal_review_v1',source_sha256={p:digest(Path(__file__).with_name(p).read_bytes()) for p in ['purchase_intents.py','purchase_intent_spec.py']},neural_model=False,new_neural_inference=False,automatic_contact=False,calibrated_probability=False)
class PurchaseIntents:
 def __init__(self,store,contracts):
  self.store,self.contracts=store,contracts;self.parents_lib=ComplexIssues(store,contracts);self.meanings=self.parents_lib.meanings;self.support=self.meanings.support;self.service=self.support.service;self.basis=ServiceMetrics(store,contracts,self.support)
 def guard(self,db,actor,w,write=False):return self.meanings.guard(db,actor,w,write)
 def object(self,db,actor,w,ref,kind):return self.meanings.object(db,actor,w,ref,kind)
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='purchase_intent_model:'+w['id'];r=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not r or self.store.object(db,w['id'],json.loads(r[0])['id'],'support_purchase_intent_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'support_purchase_intent_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def model(self,db,actor,w,ref,current=True):
  v=self.object(db,actor,w,ref,'support_purchase_intent_model')
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'购买判定实现来源未核验。','policy_unconfirmed')
  r=db.execute('select value from settings where key=?',('purchase_intent_model:'+w,)).fetchone()
  if current and (not r or json.loads(r[0])!=ref or v['definition']!=definition()):raise Failure(409,'购买跟进规则实现已有新版本，未替换旧依据。','version_conflict')
  return v
 def head(self,db,w,identifier):
  r=db.execute('select value from settings where key=?',('purchase_intent_policy:'+w+':'+identifier,)).fetchone();return json.loads(r[0]) if r else None
 def policy(self,db,actor,w,ref,current=True):
  v=self.object(db,actor,w,ref,'support_purchase_intent_policy')
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'购买策略来源未核验。','policy_unconfirmed')
  self.model(db,actor,w,v['model_version'],current)
  if current and (self.head(db,w,v['policy_id'])!=ref or not v['definition']['active'] or v['engine']!=definition()):raise Failure(409,'跟进策略已改版或暂停。','version_conflict')
  return v
 def profile(self,db,actor,w,ref,field,conversation):
  self.basis.lineage(db,actor,w,[ref]);v=self.basis.object(db,w,ref,'dataset')[0];s=v['snapshot']
  if s['kind']!='profile' or s['base_kind']!='consumer' or s['created_for']!='analytics' or s['state'] not in ['ready','partial'] or len(v['records'])>500:raise Failure(422,'需原004的analytics消费者画像快照，最多500条完整记录。')
  self.contracts.definition('resources.schema.json','DatasetSnapshot',s);self.contracts.dataset_records(v['records'])
  if field not in {f['id'] for f in s['fields']}:raise Failure(422,'明确选择实际画像身份字段，不推断身份映射。')
  if s.get('quality_artifact'):self.basis.lineage(db,actor,w,[s['quality_artifact']['version']])
  rows=[];unknown=[]
  for r in v['records']:
   cell=next((x['cell'] for x in r['cells'] if x['field_id']==field),None)
   if not cell or cell['state']!='known' or not isinstance(cell.get('value'),str):unknown.append(r['record_id']);continue
   if cell['value']==conversation['consumer_id']:rows.append(r)
  state='known_in_declared_scope' if len(rows)==1 and not unknown else 'ambiguous' if len(rows)>1 else 'unknown'
  return dict(version=ref,identity_field=field,state=state,matched_rows=rows,unknown_identity_record_ids=unknown,consumer_id=conversation['consumer_id'],real_identity_verified=False,reason='仅按明确字段和本机会话消费者标识逐字匹配；未匹配或不明不当低意向。')
 def parents(self,db,actor,w,p,field,current=True):
  ctx,conversation=self.meanings.context(db,actor,w,p['conversation_version'],current);m=self.meanings.read(db,actor,w,p['meaning_version']['id'])
  if m['version']!=p['meaning_version']:raise Failure(409,'原语义结果固定摘要不同。','version_conflict')
  parent,_=self.meanings.context(db,actor,w,m['payload']['conversation_version'],False)
  if any(parent[k]!=ctx[k] for k in ['connection_id','conversation_id','transcript_version']):raise Failure(409,'语义结果与原完整会话不同，不能拼接。','version_conflict')
  if current and m['applicability']=='historical':raise Failure(409,'原模型语义结果已是历史版本。','version_conflict')
  self.parents_lib.ledger(db,actor,w,m,'meaning',current);profile=self.profile(db,actor,w,p['profile_version'],field,conversation);latest=next((v for v in reversed(conversation['messages']) if v['sender']=='consumer' and v['visibility']=='public'),None)
  if not latest or m['analysis']['latest_message_id']!=latest['id']:raise Failure(409,'语义不是最新顾客公开原话。','version_conflict')
  return dict(context=ctx,conversation=conversation,meaning=m,profile=profile,latest=latest,messages=[{k:v[k] for k in ['id','text','sender','visibility']} for v in conversation['messages']],state=public_fields(projection(ctx)))
 def save_policy(self,db,actor,w,identifier,p):
  authority=self.guard(db,actor,w,True);self.contracts.definition('common.schema.json','Id',identifier);keys={'expected_version','name','active','conversation_version','meaning_version','profile_version','profile_identity_field','purchase_terms','confirmed_local_processing','confirmed_profile_scope'}
  if not isinstance(p,dict) or set(p)!=keys or not isinstance(p['name'],str) or not 1<=len(p['name'].strip())<=200 or type(p['active']) is not bool or p['confirmed_local_processing'] is not True or p['confirmed_profile_scope'] is not True or not isinstance(p['profile_identity_field'],str):raise Failure(422,'需完整固定原话/语义/画像、明确规则和本机用途。')
  terms(p['purchase_terms'])
  for k in ['conversation_version','meaning_version','profile_version']:self.contracts.definition('common.schema.json','VersionRef',p[k])
  if p['expected_version'] is not None:self.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
  old=self.head(db,w,identifier)
  if old!=p['expected_version']:raise Failure(409,'购买策略已有新版本。','version_conflict')
  if old:self.policy(db,actor,w,old,False)
  self.parents(db,actor,w,p,p['profile_identity_field']);model=json.loads(db.execute('select value from settings where key=?',('purchase_intent_model:'+w,)).fetchone()[0]);self.model(db,actor,w,model)
  if db.execute("select count(*) from objects where workspace=? and kind='support_purchase_intent_policy'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份购买策略。')
  refs=unique([p[k] for k in ['conversation_version','meaning_version','profile_version']]+[model,authority['authority_version']]);v=self.store.put(db,w,'support_purchase_intent_policy',dict(policy_id=identifier,definition={k:v for k,v in p.items() if k!='expected_version'},model_version=model,engine=definition(),source_versions=refs,created_at=now(),evaluation_only=True),revision=old['revision']+1 if old else 1);db.execute('insert or replace into settings values(?,?)',('purchase_intent_policy:'+w+':'+identifier,encode(v['version'])));return v
 def prepare(self,db,actor,w,p,current=True):
  self.contracts.input('detectPurchaseIntent',p)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','customer_service')!='analytics':raise Failure(403,'购买跟进仅明确本机evaluation/analytics；不联系客户或发起转接。','policy_unconfirmed')
  authority=self.guard(db,actor,w);policy=self.policy(db,actor,w,p['policy_version'],current);d=policy['definition']
  if any(p[k]!=d[k] for k in ['conversation_version','meaning_version','profile_version']):raise Failure(409,'原四项输入与固定策略不同。','version_conflict')
  ctx=self.parents(db,actor,w,p,d['profile_identity_field'],current);return dict(ctx,policy=policy,model=self.model(db,actor,w,policy['model_version'],current),refs=[p[k] for k in ['conversation_version','meaning_version','profile_version','policy_version']]+[policy['model_version'],authority['authority_version']])
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='detectPurchaseIntent' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'每空间最多5项活动购买意图任务。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);self.capacity(db,w);return self.store.new_job(db,actor,w,'detectPurchaseIntent',p,ctx['refs'])
 def calculate(self,ctx,check):
  check();a=assess(ctx['messages'],ctx['meaning']['analysis']['intent_candidates'],ctx['meaning']['analysis']['frames'],ctx['policy']['definition']['purchase_terms']);a.update(profile=ctx['profile'],lifecycle=ctx['state'],upstream_meaning_model=ctx['meaning']['payload']['model_version'])
  if ctx['profile']['state']!='known_in_declared_scope':a['reasons'].append('画像身份未唯一关联；仅保留当前会话候选，不据此推断低意向、价值或营销许可。')
  if ctx['state']['lifecycle']=='closed':a.update(label='review_closed_conversation',follow_up_candidate=False);a['reasons'].append('当前固定会话已关闭，未自动安排后续联系。')
  check();return a
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
  if prepared!=self.calculate(ctx,lambda:None):raise Failure(409,'购买判定的固定依据或输出不同。','version_conflict')
  if db.execute("select count(*) from objects where workspace=? and kind='support_purchase_intent_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份购买候选。')
  latest=ctx['latest'];evidence=[dict(source=latest['source'],field='payload.text',position=x['position']) for x in prepared['literal_signals']+prepared['qualifiers']]
  if not evidence:evidence=[dict(source=latest['source'],field='payload.text',position=dict(start=0,end=len(latest['text'].encode('utf-16-le'))//2,offset_unit='utf16_code_unit'))]
  classification=dict(label=prepared['label'],confidence=dict(state='unknown',value=None,reason='模型候选与规则组合未按真实业务概率校准。'),evidence=evidence,model_version=ctx['model']['version'],review_required=True);provenance=self.support.provenance(db,w,ctx['context']);provenance.update(rule_version=p['policy_version'],model_version=ctx['model']['version']);provenance['gaps']+=[WARNING];result=dict(requirement_id='REQ-054',operation_id='detectPurchaseIntent',data=dict(intent=classification,follow_up_subject=ctx['conversation']['consumer_id'] if prepared['follow_up_candidate'] else None,provenance=provenance));self.contracts.definition('support.schemas.json','detectPurchaseIntentResult',result);ledger=self.service.artifact(db,w,encode(dict(input=p,analysis=prepared,source_versions=ctx['refs'],upstream_ledger=ctx['meaning']['artifact'])).encode(),'application/json',ctx['refs']);v=self.store.put(db,w,'support_purchase_intent_result',dict(payload=p,result=result,analysis=prepared,artifact=ledger,conversation_id=ctx['context']['conversation_id'],transcript_version=ctx['context']['transcript_version'],source_versions=ctx['refs']+[ledger['version']],engine=definition(),created_at=now(),evaluation_only=True,actual_contact=False));return result,v['version']
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'support_purchase_intent_result')[0];self.object(db,actor,w,v['version'],'support_purchase_intent_result');self.prepare(db,actor,w,v['payload'],False);self.basis.lineage(db,actor,w,[v['artifact']['version']]);artifact,raw=self.store.object(db,w,v['artifact']['version']['id'],'artifact',v['artifact']['version']);expected=dict(input=v['payload'],analysis=v['analysis'],source_versions=[r for r in v['source_versions'] if r!=v['artifact']['version']],upstream_ledger=self.meanings.read(db,actor,w,v['payload']['meaning_version']['id'])['artifact'])
  if artifact!=v['artifact'] or json.loads(raw)!=expected:raise Failure(409,'购买结果与完整账本不同。','version_conflict')
  current=v['engine']==definition()
  try:self.prepare(db,actor,w,v['payload'])
  except Failure as e:
   if e.status not in [409,503]:raise
   current=False
  return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
  if current['input_versions']!=ctx['refs']:raise Failure(409,'购买任务固定输入不同。','version_conflict')
  if current['output_version']:
   v=self.read(db,actor,w,current['output_version']['id'])
   if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'购买任务和结果不一致。','version_conflict')
  return current
 def artifact_access(self,db,actor,w,artifact):
  for r in db.execute("select id from objects where workspace=? and kind='support_purchase_intent_result' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,r[0])
