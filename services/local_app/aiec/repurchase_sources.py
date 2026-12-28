"""Original001/002 order snapshots and current canonical catalog, unchanged cores."""
import json
from .store import Failure,encode
from .strategy_sources import StrategySources

class RepurchaseSources(StrategySources):
 def order(self,db,actor,w,ref):
  value=self.object(db,actor,w,ref,'dataset');s=value['snapshot']
  if s.get('base_kind')!='order' or s.get('created_for')!='analytics' or s.get('state') not in ['ready','partial'] or s['version']!=ref:raise Failure(422,'请选择原数据源/标准化生产者的固定订单数据；草稿订单准备对象不等于确认购买。')
  if len(encode(value).encode())>2*1024*1024:raise Failure(413,'完整订单快照超过2MiB，请明确更小来源，未截取前缀。')
  row=db.execute("select body,result from jobs where workspace=? and json_extract(body,'$.output_version.id')=? and json_extract(body,'$.operation_id') in ('registerDataset','syncConnection','standardizeDataset') order by created desc,rowid desc limit 1",(w,ref['id'])).fetchone()
  if not row or not row['result']:raise Failure(409,'订单缺少原001/002生产者的固定成功任务。','version_conflict')
  job=json.loads(row['body']);result=json.loads(row['result']);version=result.get('snapshot',{}).get('version') or result.get('data',{}).get('dataset_version')
  if job['state']!='succeeded' or job['output_version']!=ref or version!=ref:raise Failure(409,'订单与原成功任务输出不同。','version_conflict')
  return value,{k:job[k] for k in ['id','operation_id','state','input_versions','output_version']}
 def inputs(self,db,actor,w,p,policy,product,current=True):
  order_refs=[];catalog={product['product_id']:product};refs={product['version']['id']:product['version']};seen=[];all_current=True
  for ref in p['evidence_versions']:
   value=self.object(db,actor,w,ref);kind=db.execute('select kind from objects where workspace=? and id=?',(w,ref['id'])).fetchone()[0]
   if kind=='dataset':order_refs.append(ref)
   elif kind=='canonical_product':
    if ref['id']==product['version']['id']:raise Failure(422,'目标商品已在原输入，扩展商品依据不重复选择目标。')
    value=self.products.product(db,w,ref)
    if value['product_id'] in catalog:raise Failure(422,'扩展商品不能同时选择同一商品的多个版本。')
    all_current=all_current and self.products.head(db,w,value['product_id'])['latest_version']==ref;catalog[value['product_id']]=value;refs[ref['id']]=ref
   else:raise Failure(422,'复购依据须为唯一固定订单数据与扩展商品版本。')
   seen.append(dict(kind=kind,version=ref))
  if len(order_refs)!=1 or policy['order_version']!=order_refs[0]:raise Failure(422,'请明确选择与本政策绑定的唯一订单快照。')
  order,producer=self.order(db,actor,w,order_refs[0]);mapped_refs={}
  for item in policy['product_bindings']:
   v=catalog.get(item['product_id']);ref=item['product_version']
   if not v or v['version']!=ref:raise Failure(422,'订单商品映射须引用本次固定的目标或扩展商品身份/版本。')
   mapped_refs[ref['id']]=ref
  if mapped_refs!=refs:raise Failure(422,'目标和扩展商品必须完整显式映射到原订单商品，不省略或借用其他来源。')
  if current and not all_current:raise Failure(409,'扩展商品已有新版本，请核对后重新生成。','version_conflict')
  return dict(order=order,order_producer=producer,catalog=list(catalog.values()),evidence=seen,current=all_current)
