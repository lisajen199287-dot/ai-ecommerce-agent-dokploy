"""Original011 source-bound performance diagnosis and review-only neural advice."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .selling_points import LOCK,VERSIONS
from .text_transport import validate_receipt
from .launch_inputs import window
from .harvest_inputs import WARNING,PROMPT,validate_policy,parse,advice
from .harvest_metrics import diagnose,cohort
from .budget_compute import CURRENCIES
from .strategy_sources import StrategySources
from .strategy_revisions import StrategyRevisions


def definition():
 return dict(method='qwen3-fixed-harvest-diagnosis-selection-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['harvest.py','harvest_inputs.py','harvest_metrics.py','strategy_sources.py','text_transport.py','text_infer.py']},training=False,review_required=True,quality_state='unknown',selection='exact existing options;021 metrics separate from014 click credits;no generated factual prose or amounts')


class Harvest:
 operation='planHarvest';kind='harvest_result'
 def __init__(self,store,contracts):
  self.store,self.contracts=store,contracts;self.sources=StrategySources(store,contracts);self.revisions=StrategyRevisions(self,self.operation,'harvest_revision',['audience','bid','budget','creative'])
 def guard(self,db,actor,w,write=False):return self.sources.guard(db,actor,w,write)
 def object(self,db,actor,w,ref,kind=None):return self.sources.object(db,actor,w,ref,kind)
 def initialize(self):
  self.revisions.initialize()
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='harvest_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.sources.basis.object(db,w['id'],json.loads(row[0]),'harvest_model')[0]['definition']!=definition():
     value=self.store.put(db,w['id'],'harvest_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(value['version'])))
 def model(self,db,actor,w,ref,current=True,runtime=True):
  value=self.object(db,actor,w,ref,'harvest_model');head=db.execute('select value from settings where key=?',('harvest_model:'+w,)).fetchone()
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'效果模型定义的当前来源已不可用。','policy_unconfirmed')
  if current and (not head or json.loads(head[0])!=ref) or runtime and value['definition']!=definition():raise Failure(409,'效果模型已有新定义，请明确重载。','version_conflict')
  return value
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('harvest_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);row=db.execute("select value from settings where key='text_runtime'").fetchone()
  return dict(model_version=ref,model_name='Qwen3-1.7B / 固定效果诊断建议',enabled=bool(row and json.loads(row[0])['enabled']),warning=WARNING,currencies=CURRENCIES,source_kinds=['attribution_result','budget_plan','copy_source_review'],review_required=True,quality_state='unknown')
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input(self.operation,p);window(p['window']);ctx=self.sources.anchors(db,actor,w,p,'harvest_strategy',current);pd=ctx['policy']['definition'];validate_policy(pd);model=self.model(db,actor,w,p['model_version'],current,runtime);evidence=[];budgets=[];attributions=[];copy_refs=[]
  for ref in p['evidence_versions']:
   value=self.object(db,actor,w,ref);kind=db.execute('select kind from objects where workspace=? and id=?',(w,ref['id'])).fetchone()[0];evidence.append(dict(kind=kind,value=value))
   if kind=='budget_plan':budgets.append(ref)
   elif kind=='attribution_result':attributions.append(ref)
   elif kind=='copy_source_review':copy_refs.append(ref)
   else:raise Failure(422,'效果策略依据须为原021预算、014归因结果或016来源审核文案。')
  if len(budgets)!=1 or len(attributions)!=1 or pd['budget_version']!=budgets[0] or pd['attribution_version']!=attributions[0]:raise Failure(422,'请选择与政策绑定的唯一原预算及归因结果，不混合不同运行。')
  budget,bc=self.sources.budget(db,actor,w,budgets[0]);attribution,ac=self.sources.attribution(db,actor,w,attributions[0]);self.sources.harvest_scope(budget,attribution,p,pd);creatives,cc=self.sources.creatives(db,actor,w,ctx['product'],copy_refs,current)
  if current and not all([bc,ac,cc]):raise Failure(409,'归因、预算或创意来源已改版，请先核对后新生成。','version_conflict')
  diagnostic=diagnose(budget,pd);audience=cohort(ctx['profile'],attribution,pd,p['window']);gaps=[WARNING,'商品、市场、广告组/渠道及人群身份映射为运营声明，未核验真实平台身份或消费者广告用途。','021统计日覆盖不证明转化已完全回补；014归因与021平台表现各保留口径，不合成因果或净利润ROI。']+audience['gaps']
  if len(creatives)==1:gaps.append('未提供同商品来源审核文案，仅保留真实商品原题测试候选，不补造创意卖点。')
  for group in diagnostic:
   if group['ROAS']['state']=='unknown' or group['CPA']['state']=='unknown':gaps.append(group['id']+'：部分效果指标无定义或未知，保留原数值、分子/分母及原因。')
  if len(diagnostic)>30:raise Failure(413,'一次最多30个完整广告组诊断，未截取部分建议。')
  options=dict(audiences=audience['candidates'],bids=pd['bids'],budget_groups=[{k:v for k,v in g.items() if k in ['id','channel','ad_group','CPA','ROAS','labels','allocation','future_effect','measurement_basis']} for g in diagnostic],creatives=creatives)
  model_options=dict(options,audiences=[{k:v for k,v in u.items() if k in ['id','profile_record_id','intent_score_lower','intent_score_upper','intent_tag_observations','classification','intent_probability','advertising_eligible']}|dict(observed_touch_count=len(u['touches'])) for u in options['audiences']])
  text=encode(dict(objective='review_historical_performance_and_conversion_hypotheses',product=dict(version=ctx['product']['version'],product_id=ctx['product']['product_id'],title=ctx['product']['title']),profile_version=p['profile_version'],attribution_version=attributions[0],budget_version=budgets[0],window=p['window'],diagnostic=[{k:v for k,v in group.items() if k!='source_records'} for group in diagnostic],declared_policy=dict(version=ctx['policy']['version'],target_cpa_minor=pd['target_cpa_minor'],currency=pd['currency'],minimum_roas=pd['minimum_roas'],assumptions=pd['assumptions'],creative_test=pd['creative_test']),gaps=gaps,options=model_options))
  if len(text.encode())>24000:raise Failure(413,'完整效果模型上下文超过24KB，请明确更小来源范围；未截断。')
  if runtime and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机文本模型未配置，未改用手写诊断模板。','capability_unverified')
  ctx.update(payload=p,model=model,evidence=evidence,budget=budget,attribution=attribution,diagnostic=diagnostic,cohort=audience,options=options,gaps=gaps,text=text,current=ctx['current'] and all([bc,ac,cc]));return ctx
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')=? and json_extract(body,'$.state') in ('queued','running')",(w,self.operation)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个效果诊断任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):
  self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,self.operation,p,ctx['refs'])
 def calculate(self,ctx,transport,check):
  check();receipt=transport.run(ctx['text'],ctx['model']['definition'],check);return dict(receipt=receipt)
 def record_attempt(self,db,actor,w,job,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p,False,False)
  if ctx['refs']!=job['input_versions']:raise Failure(409,'失败回执与原固定输入不同。','version_conflict')
  raw=encode(prepared).encode()
  if len(raw)>65536:raise Failure(413,'失败模型原回执超过64KiB，未保存前缀。')
  return self.store.put(db,w,'harvest_attempt',dict(job_id=job['id'],prepared=prepared,model_input_sha256=digest(ctx['text'].encode()),source_versions=ctx['refs'],created_at=now(),state='failed_or_cancelled',receipt_validated=False))
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipt=prepared['receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options']);items=advice(selection,ctx)
  if db.execute('select count(*) from objects where workspace=? and kind=?',(w,self.kind)).fetchone()[0]>=2000:raise Failure(413,'效果方案最多2000版本，旧历史未删除。')
  analysis=dict(objective='historical_performance_review',diagnostics=ctx['diagnostic'],audience=ctx['cohort'],recommendations=items,selection=selection,gaps=ctx['gaps'],model_calls=1,review_required=True,quality_state='unknown',causal_effect=False,execution_state='not_submitted')
  performance=self.object(db,actor,w,ctx['budget']['payload']['performance_snapshot'],'dataset');ledger=dict(input=p,analysis=analysis,product=ctx['product'],profile=ctx['profile'],profile_quality=ctx['quality'],policy=ctx['policy'],source_evidence=ctx['evidence'],budget_performance_snapshot=performance,options=ctx['options'],model_input=ctx['text'],model_receipt=receipt,source_versions=ctx['refs']);raw=encode(ledger).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整效果诊断账本超过8MiB，整份未保存。')
  artifact=self.sources.service.artifact(db,w,raw,'application/json',ctx['refs']);provenance=self.sources.service.provenance(db,w,ctx['refs']);provenance['model_version']=p['model_version'];provenance['gaps']+=ctx['gaps'];strategy=self.store.put(db,w,'harvest_strategy',dict(objective='效果诊断与四类核对候选；未调价/改预算/投放',audience_version=p['profile_version'],recommendations=[v['title']+'：'+v['hypothesis'] for v in items],provenance=provenance,execution_state='not_submitted'));self.contracts.definition('common.schema.json','Strategy',strategy)
  result=dict(requirement_id='REQ-011',operation_id=self.operation,data=dict(strategy=strategy,provenance=provenance,ledger_artifact=artifact));self.contracts.definition('marketing.schemas.json','planHarvestResult',result);v=self.store.put(db,w,self.kind,dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=ledger,source_versions=ctx['refs']+[strategy['version'],artifact['version']],created_at=now(),review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  raw=self.store.object(db,w,identifier,self.kind)[0];v=self.object(db,actor,w,raw['version'],self.kind);ctx=self.prepare(db,actor,w,v['payload'],False,False);_,content=self.sources.basis.object(db,w,v['artifact']['version'],'artifact')
  if content!=encode(v['ledger']).encode() or v['ledger']['input']!=v['payload'] or v['ledger']['analysis']!=v['analysis'] or v['ledger']['model_input']!=ctx['text'] or v['ledger']['options']!=ctx['options'] or v['ledger']['source_versions']!=ctx['refs'] or v['result']['data']['ledger_artifact']!=v['artifact'] or self.object(db,actor,w,v['result']['data']['strategy']['version'],'harvest_strategy')!=v['result']['data']['strategy']:raise Failure(409,'效果方案与原完整账本、模型输入或候选不同。','version_conflict')
  receipt=v['ledger']['model_receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options'])
  if v['analysis']['selection']!=selection or v['analysis']['recommendations']!=advice(selection,ctx) or v['analysis']['diagnostics']!=ctx['diagnostic'] or v['analysis']['audience']!=ctx['cohort']:raise Failure(409,'诊断或建议与固定来源/模型回执不同。','version_conflict')
  head=db.execute('select value from settings where key=?',('harvest_model:'+w,)).fetchone();current=ctx['current'] and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,value=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=value['input_versions']:raise Failure(409,'效果任务与原固定输入不同。','version_conflict')
  if value['output_version']:
   report=self.read(db,actor,w,value['output_version']['id'])
   if report['version']!=value['output_version'] or report['result']!=json.loads(row['result']):raise Failure(409,'效果任务与固定结果不同。','version_conflict')
  return value
 def artifact_access(self,db,actor,w,artifact):
  for row in db.execute("select id from objects where workspace=? and kind=? and json_extract(body,'$.artifact.version.id')=?",(w,self.kind,artifact['version']['id'])):self.read(db,actor,w,row[0])
  for row in db.execute("select id from objects where workspace=? and kind='harvest_revision' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])):self.revisions.read(db,actor,w,row[0])

 def profile(self,db,actor,w,ref):return self.sources.profiles.profile(db,actor,w,ref)
 def revise(self,db,actor,w,identifier,p):return self.revisions.save(db,actor,w,identifier,p)
 def revision(self,db,actor,w,identifier):return self.revisions.read(db,actor,w,identifier)
