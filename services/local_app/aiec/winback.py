"""Original013 cutoff-safe potential churn and three-category review workflow."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .selling_points import LOCK,VERSIONS
from .text_transport import validate_receipt
from .launch_inputs import window
from .winback_inputs import WARNING,PROMPT,validate_policy,parse,options,recommendations
from .winback_behavior import observations,features,FIELDS as BEHAVIOR_FIELDS
from .winback_evaluation import evaluate,FIELDS as LABEL_FIELDS
from .winback_sources import WinbackSources
from .strategy_revisions import StrategyRevisions

def definition():
 return dict(method='qwen3-fixed-cutoff-winback-selection-v2',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['winback.py','winback_inputs.py','winback_behavior.py','winback_evaluation.py','winback_sources.py','strategy_sources.py','text_transport.py','text_infer.py','repurchase_orders.py']},training=False,review_required=True,quality_state='unknown',selection='finite cohort/followup/channel priorities;complete recency-rule cohort unchanged;independent labels excluded from model context')

class Winback:
 operation='planWinback';kind='winback_result'
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.sources=WinbackSources(store,contracts);self.revisions=StrategyRevisions(self,self.operation,'winback_revision',['cohort','followup','premises'])
 def guard(self,db,actor,w,write=False):return self.sources.guard(db,actor,w,write)
 def object(self,db,actor,w,ref,kind=None):return self.sources.object(db,actor,w,ref,kind)
 def initialize(self):
  self.revisions.initialize()
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='winback_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.sources.basis.object(db,w['id'],json.loads(row[0]),'winback_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'winback_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def model(self,db,actor,w,ref,current=True,runtime=True):
  v=self.object(db,actor,w,ref,'winback_model');head=db.execute('select value from settings where key=?',('winback_model:'+w,)).fetchone()
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'召回模型来源已撤回。','policy_unconfirmed')
  if current and (not head or json.loads(head[0])!=ref) or runtime and v['definition']!=definition():raise Failure(409,'召回模型定义已有变化，请明确重载。','version_conflict')
  return v
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('winback_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);row=db.execute("select value from settings where key='text_runtime'").fetchone();return dict(model_version=ref,enabled=bool(row and json.loads(row[0])['enabled']),model_name='Qwen3-1.7B / 固定截点流失召回建议',warning=WARNING,behavior_fields=BEHAVIOR_FIELDS,label_fields=LABEL_FIELDS,source_kinds=['behavior_dataset','feedback_labels'],review_required=True,quality_state='unknown')
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input(self.operation,p);window(p['window']);ctx=self.sources.anchors(db,actor,w,p,'winback_strategy',current);pd=ctx['policy']['definition'];validate_policy(pd);model=self.model(db,actor,w,p['model_version'],current,runtime);inputs=self.sources.inputs(db,actor,w,p,pd);observed=observations(inputs['behavior'],pd,p['window']);cohort=features(observed,ctx['profile'],pd);choices=options(cohort,pd);quality=evaluate(inputs['labels'],pd,p['window'],cohort);mapped={r['profile_record_id'] for r in pd['consumer_bindings']};unmapped=[r['record_id'] for r in ctx['profile']['records'] if r['record_id'] not in mapped];gaps=[WARNING,'身份/营销同意与渠道就绪为明确虚构声明，不授予真实消费者用途或发送权限。','留出标签仅单列规则诊断；未训练、调参或验证概率模型、真实召回效果。']
  if unmapped:gaps.append('部分画像记录没有显式行为身份映射，保持未知。')
  if not observed['source_complete']:gaps.append('行为覆盖不完整/未知，未将无记录推成长期未活跃。')
  if quality['excluded']:gaps.append('部分标签不满足独立分区/确认/观察期/时间或已知规则条件，排除明细保留。')
  for category in ['cohort','followup','channel']:
   if not choices[category]:gaps.append(category+'没有合格来源候选，未补造对象或执行条件。')
  # Neither label values, holdout metrics, post-cutoff exclusions, raw profile
  # attributes nor later observations are included in neural features.
  model_input=dict(objective='potential_churn_review_priorities',target_product=dict(product_id=ctx['product']['product_id'],version=ctx['product']['version'],title=ctx['product']['title']),profile_version=p['profile_version'],window=p['window'],namespace=pd['behavior_namespace'],rule=dict(inactive_days=pd['inactive_days'],priority_days=pd['priority_days'],activity_kinds=pd['activity_kinds'],coverage=pd['behavior_coverage'],coverage_note=pd['coverage_note']),options=choices,warning=WARNING)
  if model['definition']['method']=='qwen3-fixed-cutoff-winback-selection-v2':model_input['selection_contract']={k+'_ids':dict(allowed_ids=[v['id'] for v in values],minimum=1 if values else 0,maximum=min(5,len(values))) for k,values in choices.items()}
  text=encode(model_input)
  if len(text.encode())>24000:raise Failure(413,'完整召回模型上下文超过24KB，请明确更小来源范围；未截断。')
  if runtime and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机文本模型未配置，未改用手写召回模板。','capability_unverified')
  ctx['quality_original']=ctx['quality'];ctx.update(payload=p,model=model,behavior=inputs['behavior'],labels=inputs['labels'],producers=inputs['producers'],observations=observed,cohort=cohort,unmapped_profiles=unmapped,quality=quality,options=choices,gaps=gaps,text=text);return ctx
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')=? and json_extract(body,'$.state') in ('queued','running')",(w,self.operation)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个召回任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,self.operation,p,ctx['refs'])
 def calculate(self,ctx,transport,check):check();return dict(receipt=transport.run(ctx['text'],ctx['model']['definition'],check))
 def record_attempt(self,db,actor,w,job,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p,False,False)
  if ctx['refs']!=job['input_versions']:raise Failure(409,'召回失败回执与原固定输入不同。','version_conflict')
  if len(encode(prepared).encode())>65536:raise Failure(413,'召回失败原回执超过64KiB，未保存前缀。')
  return self.store.put(db,w,'winback_attempt',dict(job_id=job['id'],prepared=prepared,model_input_sha256=digest(ctx['text'].encode()),source_versions=ctx['refs'],created_at=now(),state='failed_or_cancelled',receipt_validated=False))
 def analysis(self,ctx,selection):return dict(observations=ctx['observations'],cohort=ctx['cohort'],unmapped_profiles=ctx['unmapped_profiles'],independent_holdout=ctx['quality'],recommendations=recommendations(selection,ctx),selection=selection,gaps=ctx['gaps'],model_calls=1,review_required=True,quality_state='unknown',causal_effect=False,execution_state='not_submitted')
 def ledger_basis(self,ctx):return dict(input=ctx['payload'],product=ctx['product'],profile=ctx['profile'],profile_quality=ctx['quality_original'],policy=ctx['policy'],behavior=ctx['behavior'],independent_labels=ctx['labels'],source_producers=ctx['producers'],options=ctx['options'],model_input=ctx['text'],source_versions=ctx['refs'])
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipt=prepared['receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options']);analysis=self.analysis(ctx,selection);ledger=dict(self.ledger_basis(ctx),analysis=analysis,model_receipt=receipt);raw=encode(ledger).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整召回账本超过8MiB，整份未保存。')
  if db.execute('select count(*) from objects where workspace=? and kind=?',(w,self.kind)).fetchone()[0]>=2000:raise Failure(413,'召回方案最多2000版本，原历史未删除。')
  artifact=self.sources.service.artifact(db,w,raw,'application/json',ctx['refs']);provenance=self.sources.service.provenance(db,w,ctx['refs']);provenance['model_version']=p['model_version'];provenance['gaps']+=ctx['gaps'];strategy=self.store.put(db,w,'winback_strategy',dict(objective='潜在流失名单与三类待核对建议；未联系消费者',audience_version=p['profile_version'],recommendations=[v['title']+'：'+v['hypothesis'] for v in analysis['recommendations']],provenance=provenance,execution_state='not_submitted'));self.contracts.definition('common.schema.json','Strategy',strategy);result=dict(requirement_id='REQ-013',operation_id=self.operation,data=dict(strategy=strategy,provenance=provenance,ledger_artifact=artifact));self.contracts.definition('marketing.schemas.json','planWinbackResult',result);v=self.store.put(db,w,self.kind,dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=ledger,source_versions=ctx['refs']+[strategy['version'],artifact['version']],created_at=now(),review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  raw=self.store.object(db,w,identifier,self.kind)[0];v=self.object(db,actor,w,raw['version'],self.kind);ctx=self.prepare(db,actor,w,v['payload'],False,False);_,content=self.sources.basis.object(db,w,v['artifact']['version'],'artifact');expected=self.ledger_basis(ctx)
  if content!=encode(v['ledger']).encode() or any(v['ledger'].get(k)!=value for k,value in expected.items()) or v['ledger']['analysis']!=v['analysis'] or v['result']['data']['ledger_artifact']!=v['artifact'] or self.object(db,actor,w,v['result']['data']['strategy']['version'],'winback_strategy')!=v['result']['data']['strategy']:raise Failure(409,'召回方案与完整账本、原生产者或固定来源不同。','version_conflict')
  receipt=v['ledger']['model_receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options'])
  if v['analysis']!=self.analysis(ctx,selection):raise Failure(409,'召回建议与原回执或固定观察不同。','version_conflict')
  head=db.execute('select value from settings where key=?',('winback_model:'+w,)).fetchone();current=ctx['current'] and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,value=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=value['input_versions']:raise Failure(409,'召回任务与原固定输入不同。','version_conflict')
  if value['output_version']:
   result=self.read(db,actor,w,value['output_version']['id'])
   if result['version']!=value['output_version'] or result['result']!=json.loads(row['result']):raise Failure(409,'召回任务与固定结果不同。','version_conflict')
  return value
 def artifact_access(self,db,actor,w,value):
  for row in db.execute("select id from objects where workspace=? and kind=? and json_extract(body,'$.artifact.version.id')=?",(w,self.kind,value['version']['id'])):self.read(db,actor,w,row[0])
  for row in db.execute("select id from objects where workspace=? and kind='winback_revision' and json_extract(body,'$.artifact.version.id')=?",(w,value['version']['id'])):self.revision(db,actor,w,row[0])
 def profile(self,db,actor,w,ref):return self.sources.profiles.profile(db,actor,w,ref)
 def revise(self,db,actor,w,identifier,p):
  if self.read(db,actor,w,identifier)['applicability']!='current':raise Failure(409,'原召回方案已有新来源/窗口或模型，历史只读；请先核对当前方案。','version_conflict')
  return self.revisions.save(db,actor,w,identifier,p)
 def revision(self,db,actor,w,identifier):return self.revisions.read(db,actor,w,identifier)
