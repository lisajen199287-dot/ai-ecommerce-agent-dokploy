"""Original032 fixed source-to-hypothesis local neural workflow."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .reviews import Reviews
from .selling_points import SellingPoints,LOCK,VERSIONS,text_content
from .supply_demand import SupplyDemand
from .text_transport import validate_receipt
from .differentiation_inputs import FIELDS,WARNING,PROMPT,case_rows,pain_rows,model_input,parse

def definition():
 return dict(method='qwen3-fixed-pain-case-development-hypothesis-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['differentiation.py','differentiation_inputs.py','text_transport.py','text_infer.py']},training=False,review_required=True,quality_state='unknown',selection='one model call per complete pain group and complete case snapshot;null case retains gap',maximum_pain_groups=20,maximum_cases=20)

class Differentiation:
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.reviews=Reviews(store,contracts);self.products=SellingPoints(store,contracts);self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='differentiation_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.basis.object(db,w['id'],json.loads(row[0]),'differentiation_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'differentiation_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,actor,w,ref,kind=None):self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
 def model(self,db,actor,w,ref,current=True,runtime=True):
  v=self.object(db,actor,w,ref,'differentiation_model')
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'差异化模型来源未核验。','policy_unconfirmed')
  row=db.execute('select value from settings where key=?',('differentiation_model:'+w,)).fetchone()
  if current and (not row or json.loads(row[0])!=ref):raise Failure(409,'差异化模型已更新，请明确重载。','version_conflict')
  if runtime and v['definition']!=definition():raise Failure(409,'固定模型实现已有变化，未自动换版。','version_conflict')
  return v
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('differentiation_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);r=db.execute("select value from settings where key='text_runtime'").fetchone();return dict(model_version=ref,enabled=bool(r and json.loads(r[0])['enabled']),model_name='Qwen3-1.7B / 痛点与案例开发假设',case_fields=FIELDS,warning=WARNING,review_required=True,quality_state='unknown')
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input('suggestDifferentiation',p);self.guard(db,actor,w)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','analytics')!='analytics' or p.get('confirmed_public_or_fictional') is not True:raise Failure(403,'需明确evaluation/analytics及允许本机保存的公开或虚构资料确认。','policy_unconfirmed')
  refs=[p[k] for k in ['pain_point_version','case_snapshot','product_version','model_version']];self.basis.lineage(db,actor,w,refs);model=self.model(db,actor,w,p['model_version'],current,runtime);review=self.reviews.read(db,actor,w,p['pain_point_version']['id'])
  if review['version']!=p['pain_point_version']:raise Failure(409,'评论痛点版本不符。','version_conflict')
  source=self.object(db,actor,w,p['case_snapshot'],'dataset');cases,excluded=case_rows(source);product=self.products.product(db,w,p['product_version']);head=self.products.head(db,w,product['product_id'])
  if current and head['latest_version']!=p['product_version']:raise Failure(409,'目标商品已改版，请核对当前版本。','version_conflict')
  details=None
  if product['details_artifact']:
   artifact,raw=self.basis.object(db,w,product['details_artifact']['version'],'artifact');details=text_content(raw)
  target=dict(version=product['version'],product_id=product['product_id'],title=product['title'],identity=product['identity'],details=details,source_url=product['source_url'],association='Development target only;not automatically associated with competitor reviews or case product.')
  pains=pain_rows(review);inputs=[model_input(target,pain,cases) for pain in pains] if cases else []
  if runtime and inputs and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机文本模型未配置，未改用模板建议。','capability_unverified')
  authority=self.guard(db,actor,w);refs=refs+[authority['authority_version']];return dict(refs=refs,model=model,review=review,cases=cases,excluded_cases=excluded,case_dataset=source,product=product,target=target,pains=pains,inputs=inputs)
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='suggestDifferentiation' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个差异化任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'suggestDifferentiation',p,ctx['refs'])
 def calculate(self,ctx,transport,check):
  receipts=[]
  for text in ctx['inputs']:
   check();receipt=transport.run(text,ctx['model']['definition'],check);validate_receipt(receipt,text,ctx['model']['definition']);parse(receipt['raw'],ctx['cases']);receipts.append(receipt)
  return dict(receipts=receipts,no_inference_reason=None if ctx['inputs'] else 'no_eligible_pain_or_case')
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipts=prepared.get('receipts')
  if not isinstance(receipts,list) or len(receipts)!=len(ctx['inputs']) or prepared.get('no_inference_reason')!=(None if ctx['inputs'] else 'no_eligible_pain_or_case'):raise Failure(502,'模型调用数/固定完整输入不符，未发布部分方向。','internal_error')
  directions=[];gaps=[WARNING,'痛点商品、案例商品和目标商品分别保留；没有独立身份关联就不声称来自目标商品或具可迁移性。']
  if not ctx['pains']:gaps.append('原分析没有有效痛点候选，未补造问题或建议。')
  if not ctx['cases']:gaps.append('案例快照没有可用案例，保留来源缺口，未补造引用或调用模型。')
  for pain,text,receipt in zip(ctx['pains'],ctx['inputs'],receipts):
   validate_receipt(receipt,text,ctx['model']['definition']);candidate=parse(receipt['raw'],ctx['cases'])
   if candidate is None:gaps.append(pain['model_id']+'：模型未选择相关案例，保留缺口。');continue
   case=next(c for c in ctx['cases'] if c['model_id']==candidate['case_id']);directions.append(dict(pain=pain,case=case,direction=candidate['direction'],product_version=p['product_version'],review_required=True,applicability='hypothesis_only;target_problem_and_case_transfer_unknown'))
  if db.execute("select count(*) from objects where workspace=? and kind='differentiation_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份差异化结果，历史未删除。')
  provenance=self.reviews.provenance(db,w,ctx['refs'],p['model_version']);provenance['model_version']=p['model_version'];provenance['gaps']+=gaps;analysis=dict(directions=directions,gaps=gaps,excluded_cases=ctx['excluded_cases'],pain_groups=ctx['pains'],case_rows=ctx['cases'],target=ctx['target'],review_required=True,quality_state='unknown',model_calls=len(receipts),neural_model=bool(receipts));body=dict(input=p,analysis=analysis,case_source_records=ctx['case_dataset']['records'],model_inputs=ctx['inputs'],model_receipts=receipts,source_versions=ctx['refs']);raw=encode(body).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整差异化账本超过8MiB，未保存前缀。')
  artifact=self.service.artifact(db,w,raw,'application/json',ctx['refs'])
  recommendations=[f"待验证开发假设〔{d['pain']['model_id']} / {d['case']['case_id']}〕："+d['direction'] for d in directions] or ['来源或关联缺口：暂无成对开发方向；请查看完整账本中的痛点、案例和未知原因。']
  strategy=self.store.put(db,w,'differentiation_strategy',dict(objective='基于固定竞品痛点与案例的目标商品开发假设；待人工与实际产品验证。',audience_version=None,recommendations=recommendations,provenance=provenance,execution_state='not_submitted'));self.contracts.definition('common.schema.json','Strategy',strategy)
  result=dict(requirement_id='REQ-032',operation_id='suggestDifferentiation',data=dict(strategy=strategy,case_refs=[p['case_snapshot']] if directions else [],provenance=provenance,ledger_artifact=artifact));self.contracts.definition('intelligence.schemas.json','suggestDifferentiationResult',result);v=self.store.put(db,w,'differentiation_result',dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=body,source_versions=ctx['refs']+[strategy['version'],artifact['version']],created_at=now(),review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'differentiation_result')[0];self.object(db,actor,w,v['version'],'differentiation_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);_,raw=self.basis.object(db,w,v['artifact']['version'],'artifact')
  if raw!=encode(v['ledger']).encode() or v['ledger']['analysis']!=v['analysis'] or v['ledger']['input']!=v['payload'] or v['ledger']['model_inputs']!=ctx['inputs'] or v['result']['data']['ledger_artifact']!=v['artifact'] or self.object(db,actor,w,v['result']['data']['strategy']['version'],'differentiation_strategy')!=v['result']['data']['strategy']:raise Failure(409,'差异化记录与完整账本不符。','version_conflict')
  current=self.products.head(db,w,ctx['product']['product_id'])['latest_version']==v['payload']['product_version'];head=db.execute('select value from settings where key=?',('differentiation_model:'+w,)).fetchone();current=current and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=current['input_versions']:raise Failure(409,'差异化任务固定输入不同。','version_conflict')
  if current['output_version']:
   v=self.read(db,actor,w,current['output_version']['id'])
   if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'任务与差异化固定结果不同。','version_conflict')
  return current
 def artifact_access(self,db,actor,w,v):
  for row in db.execute("select id from objects where workspace=? and kind='differentiation_result' and json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])):self.read(db,actor,w,row[0])
