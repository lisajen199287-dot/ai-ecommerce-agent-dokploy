"""Fixed-source asynchronous attribution; unchanged WorkBuddy kernel behind typed adapters."""
from pathlib import Path
import json
from datetime import datetime
from .store import Failure,digest,encode,now
from .budget import Budget
from .service import Service
from .attribution_inputs import METHODS,TOUCH,PURCHASE,COLUMNS,WARNING,validate_rule,compare,stamp


def definition():
 return dict(algorithm='demo-attribution-click-rules-v1',neural_model=False,methods=list(METHODS),kernel_owner='WorkBuddy',kernel_sha256=digest(Path(__file__).with_name('attribution_kernel.py').read_bytes()),adapter_sha256={k:digest(Path(__file__).with_name(k).read_bytes()) for k in ['attribution.py','attribution_inputs.py']},component_full_input_parity_accepted=False,calculation_scope='explicit_declared_fictional_analytics',causal_effect=False)

class Attribution:
 def __init__(self,store,contracts):self.store,self.contracts=store,contracts;self.shared=Budget(store,contracts);self.access=self.shared.access;self.service=Service(store,contracts)
 def guard(self,db,actor,w,write=False):return self.access.guard(db,actor,w,'policy.prepare' if write else 'policy.read')
 def object(self,db,actor,w,ref,kind):
  self.shared.lineage(db,actor,w,[ref]);return self.shared.object(db,w,ref,kind)[0]
 def initialize(self):
  with self.store.transaction() as db:
   for w in self.store.context(db)['workspaces']:
    for method in METHODS:
     key='attribution_model:'+w['id']+':'+method;r=db.execute('select value from settings where key=?',(key,)).fetchone();d=dict(definition(),method=method)
     if not r or self.store.object(db,w['id'],json.loads(r[0])['id'],'attribution_model')[0]['definition']!=d:
      v=self.store.put(db,w['id'],'attribution_model',dict(definition=d,source_versions=[self.access.authority(db,w['id'])],created_at=now(),evaluation_only=True));db.execute('insert or replace into settings values(?,?)',(key,encode(v['version'])))
 def setup(self,db,actor,w):
  self.guard(db,actor,w);models=[self.object(db,actor,w,json.loads(db.execute('select value from settings where key=?',('attribution_model:'+w+':'+m,)).fetchone()[0]),'attribution_model') for m in METHODS]
  return dict(models=models,warning=WARNING,fields=dict(click=[COLUMNS[k] for k in TOUCH],purchase=[COLUMNS[k] for k in PURCHASE]),currencies=['USD','EUR','CNY'],time_zones=['UTC','Asia/Shanghai','America/New_York'],data_driven='not_connected',max_clicks=1000,max_purchases=500)
 def save_rule(self,db,actor,w,p):
  authority=self.guard(db,actor,w,True);validate_rule(p)
  if db.execute("select count(*) from objects where workspace=? and kind='attribution_rule'",(w,)).fetchone()[0]>=2000:raise Failure(413,'最多2000份固定归因口径。')
  return self.store.put(db,w,'attribution_rule',dict(definition=p,engine=definition(),source_versions=[authority['authority_version']],created_at=now(),created_by=actor,evaluation_only=True))
 def prepare(self,db,actor,w,p,current=True):
  self.contracts.input('compareAttribution',p);self.guard(db,actor,w)
  if p.get('calculation_mode','business')!='evaluation' or p.get('purpose','analytics')!='analytics':raise Failure(403,'归因仅支持明确evaluation/analytics，未授予真实消费者归因或广告执行。','policy_unconfirmed')
  refs=[p['click_snapshot'],p['conversion_snapshot'],*p['models'],p['dedup_rule_version']];self.shared.lineage(db,actor,w,refs)
  clicks=self.object(db,actor,w,p['click_snapshot'],'dataset');purchases=self.object(db,actor,w,p['conversion_snapshot'],'dataset');rule=self.object(db,actor,w,p['dedup_rule_version'],'attribution_rule');models=[self.object(db,actor,w,r,'attribution_model') for r in p['models']];methods=[v['definition']['method'] for v in models]
  if current and (rule['engine']!=definition() or any(v['definition']!=dict(definition(),method=m) for v,m in zip(models,methods))):raise Failure(409,'固定规则/计算实现已改版，原任务不自动升级输入。','version_conflict')
  if stamp(rule['definition']['as_of'])>datetime.fromisoformat(now()).timestamp()*1000:raise Failure(422,'数据截至晚于当前时刻，未使用未来资料。')
  # Domain validation also runs before queuing; a failed input never becomes a success job.
  analysis=compare(clicks,purchases,rule['definition'],p['window'],methods)
  return dict(clicks=clicks,purchases=purchases,rule=rule,models=models,methods=methods,refs=refs,analysis=analysis,payload=p)
 def capacity(self,db,w):
  if db.execute("select count(*) from jobs where workspace=? and json_extract(body,'$.operation_id')='compareAttribution' and json_extract(body,'$.state') in ('queued','running')",(w,)).fetchone()[0]>=5:raise Failure(409,'每空间最多5个活动归因任务。','version_conflict')
 def submit(self,db,actor,w,p):self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p);self.capacity(db,w);return self.store.new_job(db,actor,w,'compareAttribution',p,ctx['refs'])
 def calculate(self,ctx,check):return compare(ctx['clicks'],ctx['purchases'],ctx['rule']['definition'],ctx['payload']['window'],ctx['methods'],check)
 def publish(self,db,actor,w,p,prepared):
  self.guard(db,actor,w,True);ctx=self.prepare(db,actor,w,p)
  if ctx['analysis']!=prepared:raise Failure(409,'归因计算期间固定来源或输出不同。','version_conflict')
  if db.execute("select count(*) from objects where workspace=? and kind='attribution_result'",(w,)).fetchone()[0]>=2000:raise Failure(413,'最多2000份归因结果。')
  provenance=self.service.provenance(db,w,ctx['refs'],p['dedup_rule_version']);provenance['gaps']+=[WARNING,'输入仅声明虚构，用途许可值是声明字段；真实消费者身份/许可及业务效果未核验。'];reports=[]
  for ref,model in zip(p['models'],prepared['models']):
   report=self.store.put(db,w,'attribution_model_report',dict(window=p['window'],sections=[dict(title=model['method'],text=encode(dict(channels=[{k:c[k] for k in ['channel','count','amountMinor']} for c in model['channels']],base_count=prepared['baseCount'],base_minor=prepared['baseMinor'],unattributed_count=model['unattributedCount'],unattributed_minor=model['unattributedMinor'],conserves=model['conserves'])),charts=[],evidence=provenance['inputs'],gaps=[WARNING])],source_versions=ctx['refs']))
   reports.append(report)
  result=dict(requirement_id='REQ-014',operation_id='compareAttribution',data=dict(model_reports=reports,unattributed=dict(state='known',value=prepared['models'][0]['unattributedCount']),provenance=provenance));self.contracts.definition('marketing.schemas.json','compareAttributionResult',result)
  ledger=self.service.artifact(db,w,encode(dict(input=p,analysis=prepared,result=result,source_versions=ctx['refs'],engine=definition())).encode(),'application/json',ctx['refs'])
  value=self.store.put(db,w,'attribution_result',dict(payload=p,analysis=prepared,result=result,artifact=ledger,source_versions=ctx['refs']+[ledger['version']]+[r['version'] for r in reports],created_at=now(),evaluation_only=True,review_required=True,engine=definition()));return result,value['version']
 def read(self,db,actor,w,identifier):
  value,raw=self.store.object(db,w,identifier,'attribution_result');self.object(db,actor,w,value['version'],'attribution_result');self.prepare(db,actor,w,value['payload'],False);artifact,content=self.shared.object(db,w,value['artifact']['version'],'artifact')
  if artifact!=value['artifact'] or content is None or len(content)!=artifact['byte_length']:raise Failure(409,'固定归因账本不一致。','version_conflict')
  ledger=json.loads(content)
  if ledger!=dict(input=value['payload'],analysis=value['analysis'],result=value['result'],source_versions=[value['payload']['click_snapshot'],value['payload']['conversion_snapshot'],*value['payload']['models'],value['payload']['dedup_rule_version']],engine=value['engine']):raise Failure(409,'归因结果与账本不同。','version_conflict')
  self.contracts.definition('marketing.schemas.json','compareAttributionResult',value['result']);return dict(value,applicability='current' if value['engine']==definition() else 'historical',warning=WARNING)
 def guard_job(self,db,actor,w,job):
  row,v=self.store.job(db,w,job['id']);ctx=self.prepare(db,actor,w,json.loads(row['input']),False)
  if ctx['refs']!=v['input_versions']:raise Failure(409,'归因任务固定输入不同。','version_conflict')
  if v['output_version']:
   value=self.read(db,actor,w,v['output_version']['id'])
   if value['version']!=v['output_version'] or value['result']!=json.loads(row['result']):raise Failure(409,'归因任务结果与固定输出不同。','version_conflict')
  return v
 def artifact_access(self,db,actor,w,artifact):
  for row in db.execute("select id from objects where workspace=? and kind='attribution_result' and json_extract(body,'$.artifact.version.id')=?",(w,artifact['version']['id'])).fetchall():self.read(db,actor,w,row[0])
