"""Original001/002 behavior and independent label snapshots behind guarded reads."""
import json
from .store import Failure,encode
from .strategy_sources import StrategySources

class WinbackSources(StrategySources):
 def dataset(self,db,actor,w,ref,kind):
  value=self.object(db,actor,w,ref,'dataset');s=value['snapshot']
  if s.get('base_kind')!=kind or s.get('created_for')!='analytics' or s.get('state') not in ['ready','partial'] or s['version']!=ref:raise Failure(422,'需原数据源/标准化生产者的固定行为或独立标签数据。')
  if len(encode(value).encode())>2*1024*1024:raise Failure(413,'完整来源快照超过2MiB，未截取前缀。')
  row=db.execute("select body,result from jobs where workspace=? and json_extract(body,'$.output_version.id')=? and json_extract(body,'$.operation_id') in ('registerDataset','syncConnection','standardizeDataset') order by created desc,rowid desc limit 1",(w,ref['id'])).fetchone()
  if not row or not row['result']:raise Failure(409,'来源缺少原001/002的固定成功任务。','version_conflict')
  job=json.loads(row['body']);result=json.loads(row['result']);version=result.get('snapshot',{}).get('version') or result.get('data',{}).get('dataset_version')
  if job['state']!='succeeded' or job['output_version']!=ref or version!=ref:raise Failure(409,'来源与原成功任务不同。','version_conflict')
  return value,{k:job[k] for k in ['id','operation_id','state','input_versions','output_version']}
 def inputs(self,db,actor,w,p,policy):
  expected=[policy['behavior_version'],policy['labels_version']]
  if len(p['evidence_versions'])!=2 or sorted(p['evidence_versions'],key=lambda v:v['id'])!=sorted(expected,key=lambda v:v['id']) or expected[0]['id']==expected[1]['id']:raise Failure(422,'需明确选择与政策绑定的唯一行为和独立标签快照。')
  behavior,bp=self.dataset(db,actor,w,policy['behavior_version'],'behavior');labels,lp=self.dataset(db,actor,w,policy['labels_version'],'feedback');return dict(behavior=behavior,labels=labels,producers=dict(behavior=bp,labels=lp))
