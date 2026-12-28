"""Existing product/profile/copy/attribution/budget producers behind fixed reads."""
import json
from datetime import date,datetime,time,timedelta
from zoneinfo import ZoneInfo
from .store import Failure,encode
from .conditions import instant
from .supply_demand import SupplyDemand
from .selling_points import SellingPoints
from .launch import Launch
from .policies import Policies
from .budget import Budget
from .attribution import Attribution
from .copy_generation import CopyGeneration
from .copy_source_review import CopySourceReviews


class StrategySources:
 def __init__(self,store,contracts):
  self.store,self.contracts=store,contracts;self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service;self.products=SellingPoints(store,contracts);self.profiles=Launch(store,contracts);self.policies=Policies(store,contracts)
 def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,actor,w,ref,kind=None):self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
 def anchors(self,db,actor,w,p,policy_kind,current=True):
  authority=self.guard(db,actor,w)
  if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics' or p.get('confirmed_public_or_fictional') is not True:raise Failure(403,'需明确本机evaluation/analytics及公开或虚构资料确认。','policy_unconfirmed')
  if not p.get('model_version'):raise Failure(422,'请明确固定策略模型版本。')
  if len({v['id'] for v in p['evidence_versions']})!=len(p['evidence_versions']):raise Failure(422,'同一依据不能重复选择。')
  refs=[p[k] for k in ['product_version','profile_version','policy_version','model_version']]+p['evidence_versions'];self.basis.lineage(db,actor,w,refs)
  product=self.products.product(db,w,p['product_version']);pc=self.products.head(db,w,product['product_id'])['latest_version']==p['product_version'];profile,quality,uc=self.profiles.profile(db,actor,w,p['profile_version']);policy=self.object(db,actor,w,p['policy_version'],'policy')
  if policy['definition']['kind']!=policy_kind:raise Failure(422,'所选政策与策略类型不同。')
  d=policy['definition']
  if d['product_version']!=p['product_version'] or d['profile_version']!=p['profile_version'] or d['window']!=p['window']:raise Failure(422,'政策固定商品、人群或窗口与请求不同。')
  sc=self.policies.fixed(db,w,p['policy_version']['id'])['head']['latest_definition_version']==p['policy_version']
  if current and not all([pc,uc,sc]):raise Failure(409,'商品、人群或政策已有新版本，请核对后重新生成。','version_conflict')
  return dict(product=product,profile=profile,quality=quality,policy=policy,current=all([pc,uc,sc]),refs=refs+[authority['authority_version']])
 def successful(self,db,w,ref,operation,result):
  row=db.execute("select body,input,result from jobs where workspace=? and json_extract(body,'$.operation_id')=? and json_extract(body,'$.output_version.id')=?",(w,operation,ref['id'])).fetchone()
  if not row or json.loads(row['body'])['state']!='succeeded' or json.loads(row['body'])['output_version']!=ref or not row['result'] or json.loads(row['result'])!=result:raise Failure(409,'依据缺少对应原生产者的固定成功任务与结果。','version_conflict')
  return json.loads(row['input'])
 def budget(self,db,actor,w,ref):
  raw=self.object(db,actor,w,ref,'budget_plan');lib=Budget(self.store,self.contracts);v=lib.read(db,actor,w,ref['id']);p=self.successful(db,w,ref,'allocateBudget',raw['result'])
  if p!=raw['payload']:raise Failure(409,'原预算任务与方案输入不同。','version_conflict')
  refs=lib.refs(p);self.basis.lineage(db,actor,w,refs);artifact,content=self.basis.object(db,w,raw['artifact']['version'],'artifact')
  if artifact!=raw['artifact'] or content!=encode({k:x for k,x in raw.items() if k not in ['version','artifact']}).encode():raise Failure(409,'原预算完整账本与固定方案不同。','version_conflict')
  return raw,v['applicability']['state']=='fixed_inputs_unchanged'
 def attribution(self,db,actor,w,ref):
  raw=self.object(db,actor,w,ref,'attribution_result');lib=Attribution(self.store,self.contracts);v=lib.read(db,actor,w,ref['id']);p=self.successful(db,w,ref,'compareAttribution',raw['result'])
  if p!=raw['payload']:raise Failure(409,'原归因任务与固定输入不同。','version_conflict')
  refs=[p['click_snapshot'],p['conversion_snapshot'],*p['models'],p['dedup_rule_version']];self.basis.lineage(db,actor,w,refs);return raw,v['applicability']=='current'
 def creatives(self,db,actor,w,product,refs,current=True):
  items=[dict(id='C1',kind='literal_product_title',text=product['title'],source_version=product['version'],review_required=True,facts_verified=False)];all_current=True;reviews=CopySourceReviews(CopyGeneration(self.store,self.contracts));facts=lambda v:{k:x for k,x in v.items() if k not in ['version','selling_points_version','selling_points','created_at']}
  for ref in refs:
   self.basis.lineage(db,actor,w,[ref]);review=reviews.read(db,w,ref['id'])
   if review['version']!=ref or review['state']!='reviewed_for_local_draft':raise Failure(409,'创意需固定且已完成逐句来源审核的本机草稿版本。','version_conflict')
   ctx=reviews.basis(db,w,review['copy_version']['id']);original=dict(ctx['product'],details_artifact=ctx['source']['details_artifact'])
   if facts(original)!=facts(product):raise Failure(422,'创意审核与目标商品固定身份、标题、来源或审核详情不同。')
   all_current=all_current and reviews.head(db,w,review['copy_version']['id'])==ref
   if current and not all_current:raise Failure(409,'创意来源审核已有新版本。','version_conflict')
   copy=ctx['copy'];items.append(dict(id='C'+str(len(items)+1),kind='source_reviewed_draft',text={k:copy[k] for k in ['headline','body','cta'] if k in copy},source_version=ref,copy_version=copy['version'],original_product_version=review['product_version'],target_product_version=product['version'],reviewed_details_artifact=ctx['source']['details_artifact']['version'],review_required=True,facts_verified=False,association='exact original product facts and reviewed details;canonical attachment versions distinct'))
  if len(items)>20:raise Failure(413,'一次最多20份完整创意候选，未截断。')
  return items,all_current
 @staticmethod
 def harvest_scope(budget,attribution,p,policy):
  a=attribution['payload']['window'];b=budget['evidence']['reporting_window'];scope=p['window']
  if (instant(a['start']),instant(a['end']),a['time_zone'],a['market'])!=(instant(scope['start']),instant(scope['end']),scope['time_zone'],scope['market']):raise Failure(422,'归因观察窗口、时区或市场不同，不合并为当前诊断。')
  zone=ZoneInfo(b['time_zone']);start=datetime.combine(date.fromisoformat(b['start']),time.min,tzinfo=zone);end=datetime.combine(date.fromisoformat(b['end'])+timedelta(days=1),time.min,tzinfo=zone)
  if b['time_zone']!=scope['time_zone'] or (instant(start.isoformat()),instant(end.isoformat()))!=(instant(scope['start']),instant(scope['end'])):raise Failure(422,'预算包含末日的统计日期须对应同一经营时区的完整起含止不含窗口。')
  if attribution['analysis']['query']['currency']!=policy['currency']:raise Failure(422,'归因与表现币种选择不同，请先核对原口径；未进行跨币种合并。')
  currencies={v['proposed']['currency'] for v in budget['result']['data']['allocations']}|{budget['result']['data']['unallocated']['currency'],budget['payload']['total_budget']['currency']}
  if currencies!={policy['currency']}:raise Failure(422,'政策与预算须同一明确币种；不换汇或混合加总。')
