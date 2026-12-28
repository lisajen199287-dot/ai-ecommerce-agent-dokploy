"""Original010 immutable, source-bound launch plans and separate human revisions."""
from pathlib import Path
import json
from .store import Failure,digest,encode,now
from .supply_demand import SupplyDemand
from .selling_points import LOCK,VERSIONS
from .policies import Policies
from .text_transport import validate_receipt
from .launch_inputs import readable,WARNING,FIELDS,PROMPT,window,validate_policy,market_rows,profile_summary,parse,recommendations

def definition():
 return dict(method='qwen3-fixed-launch-experiment-selection-v1',lock=LOCK,runtime_versions=VERSIONS,prompt=PROMPT,source_sha256={n:digest(Path(__file__).with_name(n).read_bytes()) for n in ['launch.py','launch_inputs.py','text_transport.py','text_infer.py']},training=False,review_required=True,quality_state='unknown',selection='exact finite policy/material IDs;no generated prices or factual prose')

class Launch:
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.basis=SupplyDemand(store,contracts);self.access=self.basis.access;self.service=self.basis.service
 def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,actor,w,ref,kind=None):self.basis.lineage(db,actor,w,[ref]);return self.basis.object(db,w,ref,kind)[0]
 def initialize(self):
  with self.store.transaction() as db:
   db.execute('CREATE TABLE IF NOT EXISTS launch_revision_heads(workspace TEXT NOT NULL,plan TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(workspace,plan))')
   for w in self.store.context(db)['workspaces']:
    key='launch_model:'+w['id'];row=db.execute('select value from settings where key=?',(key,)).fetchone()
    if not row or self.basis.object(db,w['id'],json.loads(row[0]),'launch_model')[0]['definition']!=definition():
     v=self.store.put(db,w['id'],'launch_model',dict(definition=definition(),created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def model(self,db,actor,w,ref,current=True,runtime=True):
  v=self.object(db,actor,w,ref,'launch_model');row=db.execute('select value from settings where key=?',('launch_model:'+w,)).fetchone()
  if self.store.origin(db,w,ref['id'])!='first_party':raise Failure(403,'新品模型来源已撤回。','policy_unconfirmed')
  if current and (not row or json.loads(row[0])!=ref) or runtime and v['definition']!=definition():raise Failure(409,'新品模型已有变化，请明确重载。','version_conflict')
  return v
 def setup(self,db,actor,w):
  self.guard(db,actor,w);ref=json.loads(db.execute('select value from settings where key=?',('launch_model:'+w,)).fetchone()[0]);self.model(db,actor,w,ref);r=db.execute("select value from settings where key='text_runtime'").fetchone();return dict(model_version=ref,enabled=bool(r and json.loads(r[0])['enabled']),model_name='Qwen3-1.7B / 新品曝光与互动试验',source_fields=FIELDS,warning=WARNING,review_required=True,quality_state='unknown')
 def profile(self,db,actor,w,ref):
  v=self.object(db,actor,w,ref,'dataset');s=v['snapshot']
  if s['kind']!='profile' or s['base_kind']!='consumer' or s['state'] not in ['ready','partial'] or s['created_for']!='analytics':raise Failure(422,'请选择原消费者画像生产者的可用分析版本。')
  row=db.execute("select input,body,result from jobs where workspace=? and json_extract(body,'$.operation_id')='refreshProfiles' and json_extract(body,'$.output_version.id')=?",(w,ref['id'])).fetchone()
  if not row or json.loads(row['body'])['state']!='succeeded' or json.loads(row['body'])['output_version']!=ref or not row['result'] or json.loads(row['result'])['data']['profile_snapshot']!=ref:raise Failure(409,'画像缺少原004成功任务与固定输出。','version_conflict')
  _,raw=self.basis.object(db,w,s['quality_artifact']['version'],'artifact');quality=json.loads(raw)
  if quality.get('algorithm')!='typed-observed-profile-v2' or quality['updated_count']!=len(v['records']) or [r['record_id'] for r in quality['rows']]!=[r['record_id'] for r in v['records']]:raise Failure(409,'画像完整逐行依据不符。','version_conflict')
  policy=Policies(self.store,self.contracts).fixed(db,w,json.loads(row['input'])['profile_rule_version']['id']);root=policy['head']['policy_id']
  latest=db.execute("select j.body from jobs j join policy_versions p on p.workspace=j.workspace and p.object_id=json_extract(j.input,'$.profile_rule_version.id') where j.workspace=? and p.policy=? and json_extract(j.body,'$.operation_id')='refreshProfiles' and json_extract(j.body,'$.state')='succeeded' order by j.created desc,j.rowid desc limit 1",(w,root)).fetchone()
  current=bool(latest and json.loads(latest[0])['output_version']==ref and policy['head']['latest_definition_version']==quality['profile_rule_version'])
  return v,quality,current
 def prepare(self,db,actor,w,p,current=True,runtime=True):
  self.contracts.input('planLaunch',p);self.guard(db,actor,w);window(p['window'])
  if p.get('calculation_mode')!='evaluation' or p.get('purpose')!='analytics' or p.get('confirmed_public_or_fictional') is not True:raise Failure(403,'需明确evaluation/analytics及公开或虚构资料本机保存确认。','policy_unconfirmed')
  if not p.get('model_version'):raise Failure(422,'请明确固定新品模型版本。')
  refs=[p[k] for k in ['product_version','profile_version','policy_version','model_version']]+p['evidence_versions']
  if len({r['id'] for r in p['evidence_versions']})!=len(p['evidence_versions']):raise Failure(422,'依据版本不能重复。')
  self.basis.lineage(db,actor,w,refs);model=self.model(db,actor,w,p['model_version'],current,runtime)
  from .selling_points import SellingPoints
  products=SellingPoints(self.store,self.contracts);product=products.product(db,w,p['product_version']);product_current=products.head(db,w,product['product_id'])['latest_version']==p['product_version']
  profile,quality,profile_current=self.profile(db,actor,w,p['profile_version']);policy=self.object(db,actor,w,p['policy_version'],'policy');pd=policy['definition']
  if pd['kind']!='launch_strategy':raise Failure(422,'需固定新品策略政策版本。')
  validate_policy(pd);policy_current=Policies(self.store,self.contracts).fixed(db,w,p['policy_version']['id'])['head']['latest_definition_version']==p['policy_version']
  if pd['window']!=p['window'] or pd['product_version']!=p['product_version'] or pd['profile_version']!=p['profile_version']:raise Failure(422,'政策固定商品、人群或窗口与当前选择不同。')
  if current and not all([product_current,profile_current,policy_current]):raise Failure(409,'商品、人群或政策已有新版本，请核对后重新生成。','version_conflict')
  evidence_current=True; evidence=[];market=[];excluded=[];gaps=[WARNING,'画像的观察窗口与标签事实保留原范围；与当前新品/市场的适用性由运营人员声明，未证明实际消费者需求或广告用途许可。'];creatives=[dict(id='C1',kind='literal_product_title',text=product['title'],source_version=p['product_version'],review_required=True,meaning='商品原题测试候选；原题声明未独立核实')]
  for ref in p['evidence_versions']:
   obj=self.object(db,actor,w,ref);row=db.execute('select kind from objects where workspace=? and id=?',(w,ref['id'])).fetchone();kind=row[0]
   if kind=='dataset':
    item=market_rows(obj,product,p['window']);market+=item['rows'];excluded+=item['excluded'];evidence.append(dict(kind=kind,value=item))
   elif kind=='forecast_report':
    item=self.basis.forecast(db,actor,w,ref);evidence.append(dict(kind=kind,value=item));gaps.append('预测为固定历史/样本背景，未证实与当前商品、人群、市场或未来效果相同；不用于推算曝光、互动或价格。')
   elif kind=='copy_source_review':
    from .copy_generation import CopyGeneration
    from .copy_source_review import CopySourceReviews
    reviews=CopySourceReviews(CopyGeneration(self.store,self.contracts));review=reviews.read(db,w,ref['id'])
    if review['version']!=ref:raise Failure(409,'创意审核固定版本不同。','version_conflict')
    review_context=reviews.basis(db,w,review['copy_version']['id']);original_product=dict(review_context['product'],details_artifact=review_context['source']['details_artifact'])
    facts=lambda v:{k:x for k,x in v.items() if k not in ['version','selling_points_version','selling_points','created_at']}
    if facts(original_product)!=facts(product):raise Failure(422,'创意审核与目标商品的固定事实不同，未猜测跨商品/改版适用性。')
    if review['state']!='reviewed_for_local_draft':raise Failure(409,'创意尚未通过本机逐句来源审核，不能作为已复核草稿。','version_conflict')
    evidence_current=evidence_current and reviews.head(db,w,review['copy_version']['id'])==ref
    if current and not evidence_current:raise Failure(409,'创意来源审核已有新版本。','version_conflict')
    copy=review_context['copy'];creatives.append(dict(id='C'+str(len(creatives)+1),kind='source_reviewed_draft',original_product_version=review['product_version'],target_product_version=p['product_version'],reviewed_details_artifact=review_context['source']['details_artifact']['version'],association='exact source product identity/title plus reviewed details;canonical selling-point attachment revisions remain distinct',text={k:copy[k] for k in ['headline','body','cta'] if k in copy},source_version=ref,copy_version=copy['version'],review_required=True,facts_verified=False));evidence.append(dict(kind=kind,value=review))
   else:raise Failure(422,'新品依据支持明确市场观察、原023预测报告和原016来源审核版本。')
  if not profile['records']:gaps.append('固定画像没有消费者记录，目标人群覆盖未知，未推断需求。')
  if any(not r['complete'] or r['unknown_tags'] for r in quality['rows']):gaps.append('部分人群行为覆盖或标签未知；已观察数量不作完整人群需求。')
  if any(v['association']=='category_context' for v in market):gaps.append('同类商品市场资料仅作背景，来源商品身份单列；未证明目标商品属性、目标消费者需求或经营效果。')
  if not any(v['association']=='declared_target' for v in market):gaps.append('缺同商品同市场同观察窗口的合格市场事实；仅按已声明候选提出试验，不称市场验证。')
  if len(creatives)==1:gaps.append('尚无同商品已来源审核的文案候选；仅保留原题测试，不补造创意卖点。')
  if excluded:gaps.append('部分观察身份、市场、窗口或完整性不符，逐条排除见账本。')
  if len(creatives)>20 or len(market)>30:raise Failure(413,'一次最多20份完整创意、30条合格市场观察，未截断。')
  options=dict(distributions=pd['distributions'],bids=pd['bids'],creatives=creatives)
  target=dict(version=product['version'],product_id=product['product_id'],title=product['title'],source_url=product['source_url'],identity=product['identity'])
  text=encode(dict(objective='exposure_and_engagement_experiment',product=target,profile=profile_summary(profile,quality),market=market,evidence_gaps=gaps,policy=dict(version=policy['version'],assumptions=pd['assumptions'],creative_test=pd['creative_test'],currency=pd['currency'],bid_cap_minor=pd['bid_cap_minor']),**options))
  if len(text.encode())>24000:raise Failure(413,'完整模型上下文超过24KB，请明确准备更小输入；未截取前缀。')
  if runtime and not self.setup(db,actor,w)['enabled']:raise Failure(503,'本机新品文本模型未配置，未替换为预览模板。','capability_unverified')
  authority=self.guard(db,actor,w);refs=refs+[authority['authority_version']]
  return dict(payload=p,refs=refs,model=model,product=product,profile=profile,quality=quality,policy=policy,options=options,evidence=evidence,market=market,excluded=excluded,gaps=gaps,text=text,current=all([product_current,profile_current,policy_current,evidence_current]))
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='planLaunch' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'当前空间已有5个新品任务，请先查看或停止。','version_conflict')
 def submit(self,db,actor,w,p):
  self.guard(db,actor,w,True);self.capacity(db,w);ctx=self.prepare(db,actor,w,p);return self.store.new_job(db,actor,w,'planLaunch',p,ctx['refs'])
 def calculate(self,ctx,transport,check):
  check();receipt=transport.run(ctx['text'],ctx['model']['definition'],check);validate_receipt(receipt,ctx['text'],ctx['model']['definition']);parse(receipt['raw'],ctx['options']);return dict(receipt=receipt)
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);receipt=prepared['receipt'];validate_receipt(receipt,ctx['text'],ctx['model']['definition']);selection=parse(receipt['raw'],ctx['options']);items=recommendations(selection,ctx)
  if db.execute("select count(*) from objects where workspace=? and kind='launch_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'每空间最多2000份新品结果，历史未删除。')
  provenance=self.service.provenance(db,w,ctx['refs']);provenance['model_version']=p['model_version'];provenance['gaps']+=ctx['gaps']
  analysis=dict(objective='exposure_and_engagement_experiment',recommendations=items,selection=selection,gaps=ctx['gaps'],excluded=ctx['excluded'],review_required=True,quality_state='unknown',execution_state='not_submitted',model_calls=1)
  ledger=dict(input=p,analysis=analysis,product=ctx['product'],profile=ctx['profile'],profile_quality=ctx['quality'],policy=ctx['policy'],evidence=ctx['evidence'],options=ctx['options'],model_input=ctx['text'],model_receipt=receipt,source_versions=ctx['refs']);raw=encode(ledger).encode()
  if len(raw)>8*1024*1024:raise Failure(413,'完整新品方案账本超过8MiB，整份未保存。')
  artifact=self.service.artifact(db,w,raw,'application/json',ctx['refs']);strategy=self.store.put(db,w,'launch_strategy',dict(objective='曝光与互动试验；未投放、待复核',audience_version=p['profile_version'],recommendations=[x['title']+'：'+encode(x['candidate']) for x in items],provenance=provenance,execution_state='not_submitted'));self.contracts.definition('common.schema.json','Strategy',strategy)
  result=dict(requirement_id='REQ-010',operation_id='planLaunch',data=dict(strategy=strategy,provenance=provenance,ledger_artifact=artifact));self.contracts.definition('marketing.schemas.json','planLaunchResult',result)
  v=self.store.put(db,w,'launch_result',dict(payload=p,analysis=analysis,artifact=artifact,result=result,ledger=ledger,created_at=now(),source_versions=ctx['refs']+[strategy['version'],artifact['version']],review_required=True,quality_state='unknown'));return result,v['version']
 def read(self,db,actor,w,identifier):
  v=self.store.object(db,w,identifier,'launch_result')[0];self.object(db,actor,w,v['version'],'launch_result');ctx=self.prepare(db,actor,w,v['payload'],False,False);_,raw=self.basis.object(db,w,v['artifact']['version'],'artifact')
  if raw!=encode(v['ledger']).encode() or v['ledger']['analysis']!=v['analysis'] or v['ledger']['input']!=v['payload'] or v['ledger']['model_input']!=ctx['text'] or v['ledger']['options']!=ctx['options'] or self.object(db,actor,w,v['result']['data']['strategy']['version'],'launch_strategy')!=v['result']['data']['strategy']:raise Failure(409,'新品方案与固定完整账本不符。','version_conflict')
  validate_receipt(v['ledger']['model_receipt'],ctx['text'],ctx['model']['definition']);selection=parse(v['ledger']['model_receipt']['raw'],ctx['options'])
  if selection!=v['analysis']['selection'] or recommendations(selection,ctx)!=v['analysis']['recommendations']:raise Failure(409,'方案与固定模型输出不符。','version_conflict')
  head=db.execute('select value from settings where key=?',('launch_model:'+w,)).fetchone();current=ctx['current'] and bool(head and json.loads(head[0])==v['payload']['model_version'] and ctx['model']['definition']==definition());return dict(v,applicability='current' if current else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,current=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False,False)
  if ctx['refs']!=current['input_versions']:raise Failure(409,'新品任务固定输入不同。','version_conflict')
  if current['output_version']:
   v=self.read(db,actor,w,current['output_version']['id'])
   if v['version']!=current['output_version'] or v['result']!=json.loads(row['result']):raise Failure(409,'任务与固定方案不同。','version_conflict')
  return current
 def artifact_access(self,db,actor,w,v):
  for row in db.execute("select id from objects where workspace=? and kind='launch_result' and json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])):self.read(db,actor,w,row[0])
  for row in db.execute("select id from objects where workspace=? and kind='launch_revision' and json_extract(body,'$.artifact.version.id')=?",(w,v['version']['id'])):self.revision(db,actor,w,row[0])
 def revision(self,db,actor,w,identifier):
  v=self.object(db,actor,w,self.store.object(db,w,identifier,'launch_revision')[0]['version'],'launch_revision');base=self.read(db,actor,w,v['plan_version']['id']);_,raw=self.basis.object(db,w,v['artifact']['version'],'artifact')
  if base['version']!=v['plan_version'] or raw!=encode({k:x for k,x in v.items() if k not in ['version','artifact','source_versions']}).encode():raise Failure(409,'人工修订与固定方案/账本不同。','version_conflict')
  return v
 def revise(self,db,actor,w,identifier,p):
  self.guard(db,actor,w,True);base=self.read(db,actor,w,identifier)
  if not isinstance(p,dict) or set(p)!={'expected_version','reason','recommendations','confirmed_manual_hypothesis'} or p['confirmed_manual_hypothesis'] is not True:raise Failure(422,'需明确原头版本、修订原因、四类建议及人工假设确认。')
  row=db.execute('select ref from launch_revision_heads where workspace=? and plan=?',(w,identifier)).fetchone();old=json.loads(row[0]) if row else None
  if old!=p['expected_version']:raise Failure(409,'人工修订已有新版本，请重载核对。','version_conflict')
  if old:self.revision(db,actor,w,old['id'])
  readable(p['reason'],1000);items=p['recommendations'];allowed={r['id'] for r in [base['payload'][k] for k in ['product_version','profile_version','policy_version']]+base['payload']['evidence_versions']}
  if not isinstance(items,list) or len(items)!=4 or {v.get('category') for v in items if isinstance(v,dict)}!={'channel','placement','creative','bid'}:raise Failure(422,'人工修订须保留四类完整建议。')
  for item in items:
   if not isinstance(item,dict) or set(item)!={'category','text','basis_ids'}:raise Failure(422,'每类修订需要文字及固定依据ID。')
   readable(item['text'],4000)
   if not isinstance(item['basis_ids'],list) or not item['basis_ids'] or any(not isinstance(k,str) or k not in allowed for k in item['basis_ids']) or len(set(item['basis_ids']))!=len(item['basis_ids']):raise Failure(422,'修订引用必须来自原方案固定依据，不猜测新来源。')
  if db.execute("select count(*) from objects where workspace=? and kind='launch_revision'",(w,)).fetchone()[0]>=5000:raise Failure(413,'人工修订最多5000版本，旧记录保留。')
  body=dict(plan_version=base['version'],parent_version=old,reason=p['reason'],recommendations=items,created_by=actor,created_at=now(),review_required=True,facts_verified=False,advertising_approved=False,execution_state='not_submitted',creation='manual_hypothesis')
  refs=base['source_versions']+[base['version']]+([old] if old else []);artifact=self.service.artifact(db,w,encode(body).encode(),'application/json',refs);v=self.store.put(db,w,'launch_revision',dict(body,artifact=artifact,source_versions=refs+[artifact['version']]),revision=old['revision']+1 if old else 1);db.execute('insert or replace into launch_revision_heads values(?,?,?)',(w,identifier,encode(v['version'])));return v
