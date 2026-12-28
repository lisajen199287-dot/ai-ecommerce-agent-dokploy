"""Separate immutable manual hypotheses; original generated plans stay intact."""
import json
from .store import Failure,encode,now
from .launch_inputs import readable


class StrategyRevisions:
 def __init__(self,lib,operation,kind,categories):self.lib,self.operation,self.kind,self.categories=lib,operation,kind,set(categories);self.store=lib.store
 def initialize(self):
  with self.store.connection() as db:db.execute('CREATE TABLE IF NOT EXISTS strategy_revision_heads(workspace TEXT NOT NULL,operation TEXT NOT NULL,plan TEXT NOT NULL,ref TEXT NOT NULL,PRIMARY KEY(workspace,operation,plan))')
 def head(self,db,w,identifier):
  row=db.execute('select ref from strategy_revision_heads where workspace=? and operation=? and plan=?',(w,self.operation,identifier)).fetchone();return json.loads(row[0]) if row else None
 def read(self,db,actor,w,identifier):
  raw=self.store.object(db,w,identifier,self.kind)[0];v=self.lib.object(db,actor,w,raw['version'],self.kind);base=self.lib.read(db,actor,w,v['plan_version']['id']);_,content=self.lib.sources.basis.object(db,w,v['artifact']['version'],'artifact')
  if base['version']!=v['plan_version'] or content!=encode({k:x for k,x in v.items() if k not in ['version','artifact','source_versions']}).encode():raise Failure(409,'人工修订与固定原方案或完整账本不同。','version_conflict')
  return v
 def save(self,db,actor,w,identifier,p):
  self.lib.guard(db,actor,w,True);base=self.lib.read(db,actor,w,identifier)
  if not isinstance(p,dict) or set(p)!={'expected_version','reason','recommendations','confirmed_manual_hypothesis'} or p['confirmed_manual_hypothesis'] is not True:raise Failure(422,'需完整原头版本、原因、各类建议和人工假设确认。')
  if p['expected_version'] is not None:self.lib.contracts.definition('common.schema.json','VersionRef',p['expected_version'])
  old=self.head(db,w,identifier)
  if old!=p['expected_version']:raise Failure(409,'人工修订已有新版本，请重载核对。','version_conflict')
  if old:self.read(db,actor,w,old['id'])
  readable(p['reason'],1000);items=p['recommendations'];allowed={r['id'] for r in [base['payload'][k] for k in ['product_version','profile_version','policy_version']]+base['payload']['evidence_versions']}
  if not isinstance(items,list) or len(items)!=len(self.categories) or any(not isinstance(v,dict) or not isinstance(v.get('category'),str) for v in items):raise Failure(422,'人工修订须保留本方案全部建议类别。')
  if {v['category'] for v in items}!=self.categories:raise Failure(422,'人工修订类别与原方案不同。')
  for item in items:
   if not isinstance(item,dict) or set(item)!={'category','text','basis_ids'}:raise Failure(422,'每类人工建议需要文字和固定依据ID。')
   readable(item['text'],4000);ids=item['basis_ids']
   if not isinstance(ids,list) or not ids or any(not isinstance(k,str) or k not in allowed for k in ids) or len(set(ids))!=len(ids):raise Failure(422,'人工引用须来自原方案固定输入，不猜测新来源。')
  if db.execute('select count(*) from objects where workspace=? and kind=?',(w,self.kind)).fetchone()[0]>=5000:raise Failure(413,'人工修订最多5000版本，原历史未删除。')
  body=dict(plan_version=base['version'],parent_version=old,reason=p['reason'],recommendations=items,created_by=actor,created_at=now(),creation='manual_hypothesis',review_required=True,facts_verified=False,advertising_approved=False,execution_state='not_submitted');refs=base['source_versions']+[base['version']]+([old] if old else []);artifact=self.lib.sources.service.artifact(db,w,encode(body).encode(),'application/json',refs);v=self.store.put(db,w,self.kind,dict(body,artifact=artifact,source_versions=refs+[artifact['version']]),revision=old['revision']+1 if old else 1);db.execute('insert or replace into strategy_revision_heads values(?,?,?,?)',(w,self.operation,identifier,encode(v['version'])));return v
