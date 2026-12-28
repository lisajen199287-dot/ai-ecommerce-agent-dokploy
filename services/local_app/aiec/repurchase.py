"""Original012 source-bound repurchase hypotheses and immutable manual revisions."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .selling_points import LOCK,VERSIONS
from .text_transport import validate_receipt
from .launch_inputs import window
from .repurchase_inputs import WARNING,PROMPT,validate_policy,parse,recommendations
from .repurchase_orders import history,cycles,FIELDS
from .repurchase_opportunities import opportunities
from .repurchase_sources import RepurchaseSources
from .strategy_revisions import StrategyRevisions


def definition():
 return dict(method='qwen3-fixed-order-repurchase-selection-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['repurchase.py','repurchase_inputs.py','repurchase_orders.py','repurchase_opportunities.py','repurchase_sources.py','strategy_sources.py','text_transport.py','text_infer.py']},training=False,review_required=True,quality_state='unknown',selection='finite exact timing/crosssell/coupon candidates;original historical dates and policy terms unchanged')

class Repurchase:
 operation='planRepurchase';kind='repurchase_result'
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.sources=RepurchaseSources(store,contracts);self.revisions=StrategyRevisions(self,self.operation,'repurchase_revision',['timing','crosssell','coupon'])
 def guard(self,db,actor,w,write=False):return self.sources.guard(db,actor,w,write)
 def object(self,db,actor,w,ref,kind=None):return self.sources.object(db,actor,w,ref,kind)
 def initialize(self):
  self.revisions.initialize()
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='repurchase_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.sources.basis.object(db,w['id'],json.loads(row[0]),'repurchase_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'repurchase_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def model(self,db,actor,w,ref,current=True,runtime=True):
  v=self.object(db,actor,w,ref,'repurchase_model');head=db.execute('select value from settings where key=?',('repurchase_model:'+w,)).fetchone()
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'复购模型来源已撤回。','policy_unconfirmed')
  if current and (not head or json.loads(head[0])!=ref) or runtime and v['definition']!=definition():raise Failure(409,'复购模型定义已有变化，请明确重载。','version_conflict')
  return v
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('repurchase_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);row=db.execute("select value from settings where key='text_runtime'").fetchone();return dict(model_version=ref,enabled=bool(row and json.loads(row[0])['enabled']),model_name='Qwen3-1.7B / 固定订单复购建议',warning=WARNING,order_fields=FIELDS,source_kinds=['order_dataset','canonical_product'],review_required=True,quality_state='unknown')
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input(self.operation,p);window(p['window']);ctx=self.sources.anchors(db,actor,w,p,'repurchase_strategy',current);pd=ctx['policy']['definition'];validate_policy(pd);model=self.model(db,actor,w,p['model_version'],current,runtime);inputs=self.sources.inputs(db,actor,w,p,pd,ctx['product'],current);observed=history(inputs['order'],pd,p['window']);cycle=cycles(observed,ctx['profile'],pd,ctx['product']['product_id']);offers=opportunities(observed,cycle,pd,inputs['catalog'],ctx['product']['product_id']);gaps=[WARNING,'商品与订单原SKU、画像与订单消费者关联为运营明确声明，不证明真实平台身份或营销许可。','本方案观察截点是固定window.end，不把历史到期候选称为今天仍需补货。']+offers['gaps']
  if not observed['source_complete']:gaps.append('订单源为部分或覆盖未知，未按完整历史推测周期或个性化候选。')
  if len(pd['consumer_bindings'])<len(ctx['profile']['records']):gaps.append('部分画像没有显式订单身份映射，未按相同字面ID自动关联。')
  if any(not r['complete'] or r['unknown_tags'] for r in ctx['quality']['rows']):gaps.append('原画像部分行为/标签未知，完整质量依据保留；未补造偏好。')
  model_options={k:[{a:b for a,b in v.items() if a not in ['observed_order_ids','supporting_consumer_ids']} for v in values] for k,values in offers['options'].items()};text=encode(dict(objective='member_repurchase_review_hypotheses',target_product=dict(product_id=ctx['product']['product_id'],version=ctx['product']['version'],title=ctx['product']['title']),profile_version=p['profile_version'],order_version=pd['order_version'],window=p['window'],order_namespace=pd['order_namespace'],original_order_producer=inputs['order_producer'],observed_summary=dict(qualified_orders=len(observed['orders']),excluded_groups=len(observed['excluded']),duplicate_lines=len(observed['exact_duplicate_lines']),source_complete=observed['source_complete'],selected_profile_records=len(pd['consumer_bindings']),observed_cohort_target_buyers=len(offers['observed_target_buyers'])),policy=dict(version=p['policy_version'],assumptions=pd['assumptions'],coverage_note=pd['coverage_note'],currency=pd['currency']),options=model_options,gaps=gaps))
  if len(text.encode())>24000:raise Failure(413,'完整复购模型上下文超过24KB，请明确更小来源范围；未截断。')
  if runtime and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机文本模型未配置，未改用手写复购模板。','capability_unverified')
  ctx.update(payload=p,model=model,order=inputs['order'],order_producer=inputs['order_producer'],catalog=inputs['catalog'],evidence=inputs['evidence'],history=observed,cycles=cycle,offers=offers,options=offers['options'],gaps=gaps,text=text,current=ctx['current'] and inputs['current']);return ctx
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')=? and json_extract(body,'$.state') in ('queued','running')",(w,self.operation)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个复购任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,self.operation,p,ctx['refs'])
 def calculate(self,ctx,transport,check):check();return dict(receipt=transport.run(ctx['text'],ctx['model']['definition'],check))
 def record_attempt(self,db,actor,w,job,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p,False,False)
  if ctx['refs']!=job['input_versions']:raise Failure(409,'复购失败回执与原固定输入不同。','version_conflict')
  if len(encode(prepared).encode())>65536:raise Failure(413,'复购失败原回执超过64KiB，未保存前缀。')
  return self.store.put(db,w,'repurchase_attempt',dict(job_id=job['id'],prepared=prepared,model_input_sha256=digest(ctx['text'].encode()),source_versions=ctx['refs'],created_at=now(),state='failed_or_cancelled',receipt_validated=False))
 def analysis(self,ctx,selection):return dict(history=ctx['history'],cycles=ctx['cycles'],observed_cohort_pairs=ctx['offers']['observed_cohort_pairs'],unavailable=ctx['offers']['unavailable'],recommendations=recommendations(selection,ctx),selection=selection,gaps=ctx['gaps'],model_calls=1,review_required=True,quality_state='unknown',causal_effect=False,execution_state='not_submitted')
 def ledger_basis(self,ctx):return dict(input=ctx['payload'],product=ctx['product'],profile=ctx['profile'],profile_quality=ctx['quality'],policy=ctx['policy'],order=ctx['order'],order_producer=ctx['order_producer'],catalog=ctx['catalog'],evidence=ctx['evidence'],options=ctx['options'],model_input=ctx['text'],source_versions=ctx['refs'])
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipt=prepared['receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options']);analysis=self.analysis(ctx,selection);ledger=dict(self.ledger_basis(ctx),analysis=analysis,model_receipt=receipt);raw=encode(ledger).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整复购账本超过8MiB，整份未保存。')
  if db.execute('select count(*) from objects where workspace=? and kind=?',(w,self.kind)).fetchone()[0]>=2000:raise Failure(413,'复购方案最多2000版本，原历史未删除。')
  artifact=self.sources.service.artifact(db,w,raw,'application/json',ctx['refs']);provenance=self.sources.service.provenance(db,w,ctx['refs']);provenance['model_version']=p['model_version'];provenance['gaps']+=ctx['gaps'];strategy=self.store.put(db,w,'repurchase_strategy',dict(objective='会员复购三类待核对建议；未提醒、发券或营销',audience_version=p['profile_version'],recommendations=[v['title']+'：'+v['hypothesis'] for v in analysis['recommendations']],provenance=provenance,execution_state='not_submitted'));self.contracts.definition('common.schema.json','Strategy',strategy);result=dict(requirement_id='REQ-012',operation_id=self.operation,data=dict(strategy=strategy,provenance=provenance,ledger_artifact=artifact));self.contracts.definition('marketing.schemas.json','planRepurchaseResult',result);v=self.store.put(db,w,self.kind,dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=ledger,source_versions=ctx['refs']+[strategy['version'],artifact['version']],created_at=now(),review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  raw=self.store.object(db,w,identifier,self.kind)[0];v=self.object(db,actor,w,raw['version'],self.kind);ctx=self.prepare(db,actor,w,v['payload'],False,False);_,content=self.sources.basis.object(db,w,v['artifact']['version'],'artifact');expected=self.ledger_basis(ctx)
  if content!=encode(v['ledger']).encode() or any(v['ledger'].get(k)!=value for k,value in expected.items()) or v['ledger']['analysis']!=v['analysis'] or v['result']['data']['ledger_artifact']!=v['artifact'] or self.object(db,actor,w,v['result']['data']['strategy']['version'],'repurchase_strategy')!=v['result']['data']['strategy']:raise Failure(409,'复购方案与完整账本、原生产者或固定来源不同。','version_conflict')
  receipt=v['ledger']['model_receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options'])
  if v['analysis']!=self.analysis(ctx,selection):raise Failure(409,'复购建议与原回执或固定观察不同。','version_conflict')
  head=db.execute('select value from settings where key=?',('repurchase_model:'+w,)).fetchone();current=ctx['current'] and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,value=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=value['input_versions']:raise Failure(409,'复购任务与原固定输入不同。','version_conflict')
  if value['output_version']:
   result=self.read(db,actor,w,value['output_version']['id'])
   if result['version']!=value['output_version'] or result['result']!=json.loads(row['result']):raise Failure(409,'复购任务和固定结果不同。','version_conflict')
  return value
 def artifact_access(self,db,actor,w,value):
  for row in db.execute("select id from objects where workspace=? and kind=? and json_extract(body,'$.artifact.version.id')=?",(w,self.kind,value['version']['id'])):self.read(db,actor,w,row[0])
  for row in db.execute("select id from objects where workspace=? and kind='repurchase_revision' and json_extract(body,'$.artifact.version.id')=?",(w,value['version']['id'])):self.revision(db,actor,w,row[0])
 def profile(self,db,actor,w,ref):return self.sources.profiles.profile(db,actor,w,ref)
 def revise(self,db,actor,w,identifier,p):
  if self.read(db,actor,w,identifier)['applicability']!='current':raise Failure(409,'原复购方案已有新来源/窗口或模型，历史只读；请先核对当前方案。','version_conflict')
  return self.revisions.save(db,actor,w,identifier,p)
 def revision(self,db,actor,w,identifier):return self.revisions.read(db,actor,w,identifier)
