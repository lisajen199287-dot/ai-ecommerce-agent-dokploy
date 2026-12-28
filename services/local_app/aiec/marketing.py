"""Original029 asynchronous, evidence-bound marketing brief generation."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .reviews import Reviews
from .competitor_monitors import CompetitorMonitors
from .selling_points import LOCK,VERSIONS
from .supply_demand import SupplyDemand
from .text_transport import validate_receipt
from .marketing_inputs import KINDS,FIELDS,TRAFFIC,WARNING,PATTERNS,PROMPT,window,rows,parse,supported_patterns

def definition():
 return dict(method='qwen3-evidence-bound-marketing-patterns-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['marketing.py','marketing_inputs.py','text_transport.py','text_infer.py']},training=False,review_required=True,quality_state='unknown',maximum_evidence=30,maximum_context_bytes=24000,selection='strict pattern enums and exact fixed source IDs;no generated free factual prose')

class Marketing:
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.reviews=Reviews(store,contracts);self.monitors=CompetitorMonitors(store,contracts);self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    key='marketing_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.basis.object(db,w['id'],json.loads(row[0]),'marketing_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'marketing_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,actor,w,ref,kind=None):self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
 def model(self,db,actor,w,ref,current=True,runtime=True):
  v=self.object(db,actor,w,ref,'marketing_model')
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'营销模型来源未核验。','policy_unconfirmed')
  row=db.execute('select value from settings where key=?',('marketing_model:'+w,)).fetchone()
  if current and (not row or json.loads(row[0])!=ref):raise Failure(409,'营销模型已更新，请明确重载。','version_conflict')
  if runtime and v['definition']!=definition():raise Failure(409,'固定营销模型实现已变化，未自动换版。','version_conflict')
  return v
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('marketing_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);r=db.execute("select value from settings where key='text_runtime'").fetchone();return dict(model_version=ref,enabled=bool(r and json.loads(r[0])['enabled']),model_name='Qwen3-1.7B / 固定营销证据解释',source_fields=FIELDS,traffic_fields=TRAFFIC,warning=WARNING,review_required=True,quality_state='unknown')
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input('reverseMarketingStrategy',p);self.guard(db,actor,w);window(p['window'])
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','analytics')!='analytics' or p.get('confirmed_public_or_fictional') is not True:raise Failure(403,'需明确evaluation/analytics及允许本机保存的公开或虚构资料确认。','policy_unconfirmed')
  if not p.get('model_version'):raise Failure(422,'请明确固定营销模型版本。')
  refs=[p[k] for k in ['competitor_version','review_analysis_version','model_version']]+[p[k+'_snapshot'] for k in ['ad','creator','traffic'] if p[k+'_snapshot'] is not None];self.basis.lineage(db,actor,w,refs);model=self.model(db,actor,w,p['model_version'],current,runtime);monitor=self.monitors.read(db,actor,w,p['competitor_version']);configuration=monitor['configuration']
  if current and not monitor['is_current']:raise Failure(409,'竞品目标配置已有新版本，请先核对来源关联。','version_conflict')
  review=self.reviews.read(db,actor,w,p['review_analysis_version']['id'])
  if review['version']!=p['review_analysis_version']:raise Failure(409,'固定评论分析版本不符。','version_conflict')
  sources=[]
  for category,key in [('ads','ad_snapshot'),('creators','creator_snapshot'),('traffic','traffic_snapshot')]:
   if p[key] is None:sources.append(dict(category=category,state='missing',rows=[],excluded=[],traffic=None,source_version=None,raw_records=[],reason='本次未提供此类资料；未知不按0。'))
   else:sources.append(rows(self.object(db,actor,w,p[key],'dataset'),category,configuration['monitor_id'],p['window']))
  evidence=[v for s in sources for v in s['rows']]
  if len(evidence)>30:raise Failure(413,'本机一次最多30条完整合格营销观察，请明确准备更小来源；未截取前缀。')
  review_window=review['payload']['window'];same_window=review_window['market']==p['window']['market'] and window(review_window)==window(p['window']);same_target=bool(configuration['target_url'] and review['analysis']['records'] and all(r.get('source_url')==configuration['target_url'] for r in review['analysis']['records']))
  review_scope=dict(state='available' if same_window and same_target else 'excluded',same_window=same_window,same_target=same_target,reason=None if same_window and same_target else '评论目标URL或市场/窗口未与本次竞品配置明确一致；不拼为同一活动或商品依据。',version=review['version'],window=review_window,analysis=review['analysis'])
  target=dict(version=p['competitor_version'],monitor_id=configuration['monitor_id'],target_url=configuration['target_url'],external_store=configuration['external_store'],association='operator_declared_target;not platform authenticated business identity')
  text=encode(dict(target=target,window=p['window'],window_meaning='ads/creators use observation time,not proof of current campaign delivery;traffic has exact separate statistical window',evidence=evidence,review_scope=dict(state=review_scope['state'],reason=review_scope['reason'],original_analysis=review['analysis'] if same_window and same_target else None),allowed_patterns=supported_patterns(evidence))) if evidence else None
  if text and len(text.encode())>24000:raise Failure(413,'完整营销模型上下文超过24KB，请明确准备更小来源；未截断。')
  if runtime and text and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机文本模型未配置，未使用模板冒充分析。','capability_unverified')
  authority=self.guard(db,actor,w);return dict(refs=refs+[authority['authority_version']],model=model,monitor=monitor,review=review,review_scope=review_scope,target=target,sources=sources,evidence=evidence,text=text)
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='reverseMarketingStrategy' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个营销分析任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'reverseMarketingStrategy',p,ctx['refs'])
 def calculate(self,ctx,transport,check):
  if ctx['text'] is None:return dict(receipt=None,no_inference_reason='no_eligible_marketing_evidence')
  check();receipt=transport.run(ctx['text'],ctx['model']['definition'],check);validate_receipt(receipt,ctx['text'],ctx['model']['definition']);parse(receipt['raw'],ctx['evidence']);return dict(receipt=receipt,no_inference_reason=None)
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipt=prepared.get('receipt');insights=[];rejected=[];normalizations=[]
  if ctx['text'] is None:
   if receipt is not None or prepared.get('no_inference_reason')!='no_eligible_marketing_evidence':raise Failure(502,'无资料分支模型记录不符。','internal_error')
  else:
   if prepared.get('no_inference_reason') is not None:raise Failure(502,'营销模型完整记录不符。','internal_error')
   validate_receipt(receipt,ctx['text'],ctx['model']['definition'])
   selected=parse(receipt['raw'],ctx['evidence']);rejected=selected['rejected_insights'];normalizations=selected['reference_normalizations']
   for item in selected['insights']:
    title,text,_=PATTERNS[item['pattern']];insights.append(dict(item,title=title,text=text,state='hypothesis',review_required=True))
  if db.execute("select count(*) from objects where workspace=? and kind='marketing_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份营销简报，历史未删除。')
  gaps=[WARNING,'广告/达人采用资料观测窗口，不证明当前仍投放；流量统计窗口和覆盖分母单独核对。','来源为原资料声明，身份映射/合作和效果未获独立业务认证。']
  for s in ctx['sources']:
   if s['state']=='missing':gaps.append(s['category']+'：无合格当前资料，未按0或猜测补齐。')
   if s['excluded']:gaps.append(s['category']+'：'+str(len(s['excluded']))+'条不合格记录保留排除原因，未送模型。')
  if ctx['review_scope']['state']=='excluded':gaps.append(ctx['review_scope']['reason'])
  if rejected:gaps.append(str(len(rejected))+'项模型跨来源解释缺共同活动依据，已单列未采用；有效解释与原返回分别保留。')
  if not insights:gaps.append('模型未选择有支撑的营销解释，未用模板补造核心打法。')
  analysis=dict(target=ctx['target'],window=p['window'],sources=ctx['sources'],review_scope=ctx['review_scope'],insights=insights,rejected_insights=rejected,reference_normalizations=normalizations,gaps=gaps,model_calls=int(receipt is not None),review_required=True,quality_state='unknown');ledger=dict(input=p,analysis=analysis,model_input=ctx['text'],model_receipt=receipt,source_versions=ctx['refs']);raw=encode(ledger).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整营销账本超过8MiB，未保存前缀。')
  artifact=self.service.artifact(db,w,raw,'application/json',ctx['refs']);provenance=self.reviews.provenance(db,w,ctx['refs'],p['model_version']);provenance['model_version']=p['model_version'];provenance['gaps']+=gaps
  sections=[dict(title=i['title']+'（待验证解释）',text=i['text']+' 引用：'+', '.join(i['refs']),charts=[],evidence=provenance['inputs'],gaps=['效果、付费、业务身份仍未知。']) for i in insights] or [dict(title='资料与解释缺口',text='暂无有支撑的营销解释；完整来源、排除项和未知在固定账本。',charts=[],evidence=provenance['inputs'],gaps=gaps)]
  report=self.store.put(db,w,'marketing_brief',dict(window=p['window'],sections=sections,source_versions=ctx['refs']));self.contracts.definition('common.schema.json','Report',report);result=dict(requirement_id='REQ-029',operation_id='reverseMarketingStrategy',data=dict(report=report,provenance=provenance,ledger_artifact=artifact));self.contracts.definition('intelligence.schemas.json','reverseMarketingStrategyResult',result)
  v=self.store.put(db,w,'marketing_result',dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=ledger,source_versions=ctx['refs']+[report['version'],artifact['version']],created_at=now(),review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'marketing_result')[0];self.object(db,actor,w,v['version'],'marketing_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);_,raw=self.basis.object(db,w,v['artifact']['version'],'artifact')
  if raw!=encode(v['ledger']).encode() or v['ledger']['analysis']!=v['analysis'] or v['ledger']['input']!=v['payload'] or v['ledger']['model_input']!=ctx['text'] or v['result']['data']['ledger_artifact']!=v['artifact'] or self.object(db,actor,w,v['result']['data']['report']['version'],'marketing_brief')!=v['result']['data']['report']:raise Failure(409,'营销简报与完整账本不符。','version_conflict')
  head=db.execute('select value from settings where key=?',('marketing_model:'+w,)).fetchone();current=ctx['monitor']['is_current'] and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=current['input_versions']:raise Failure(409,'营销任务固定输入不同。','version_conflict')
  if current['output_version']:
   v=self.read(db,actor,w,current['output_version']['id'])
   if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'营销任务与固定结果不同。','version_conflict')
  return current
 def artifact_access(self,db,actor,w,v):
  for row in db.execute("select id from objects where workspace=? and kind='marketing_result' and json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])):self.read(db,actor,w,row[0])
