"""Exact paid-order observations for original012; no order or coupon execution."""
from datetime import date
from fractions import Fraction
import re
from .store import Failure,encode
from .conditions import instant

FIELDS=['namespace','order_id','line_id','consumer_id','source_product_id','paid_at','status','cancelled','line_amount_minor','refunded_minor','currency','analysis_consent']

def time_number(value):
 if not isinstance(value,str) or len(value)>100:raise ValueError('需不超过100字符的绝对时刻，未截断。')
 a,b=instant(value);return Fraction(a)+Fraction(b)

def time_text(value):
 whole,remainder=divmod(value.numerator,value.denominator);ordinal,second=divmod(whole,86400)
 try:day=date.fromordinal(ordinal)
 except ValueError:return None
 hour,second=divmod(second,3600);minute,second=divmod(second,60);suffix=''
 if remainder:
  denominator=value.denominator;a=b=0;d=denominator
  while d%2==0:a+=1;d//=2
  while d%5==0:b+=1;d//=5
  if d!=1:raise Failure(422,'周期时刻不能精确表示为有限小数，未舍入日期。')
  places=max(a,b);digits=remainder*(10**places//denominator);suffix='.'+str(digits).zfill(places).rstrip('0')
 return day.isoformat()+f'T{hour:02}:{minute:02}:{second:02}'+suffix+'Z'

def identity(v):
 return isinstance(v,str) and 0<len(v)<=200 and bool(v.strip()) and not any(ord(c)<32 or 0xD800<=ord(c)<=0xDFFF for c in v)

def boolean(v):
 if type(v)is bool:return v
 return {'true':True,'false':False}.get(v) if isinstance(v,str) else None

def minor(v):
 if type(v)is int and v>=0:return v
 if isinstance(v,str) and re.fullmatch(r'[0-9]{1,30}',v):return int(v)
 return None

def history(dataset,policy,scope):
 """One row per line,one qualified purchase per consumer/product/order.

 Unknown transaction metadata blocks an estimate for affected consumers. Known
 unpaid/cancelled/full-refund rows remain explicit exclusions. Source rows and
 exact duplicates are retained in the caller's immutable ledger.
 """
 fields=policy['order_fields'];available={f['id'] for f in dataset['snapshot']['fields']}
 if set(fields)!=set(FIELDS) or len(set(fields.values()))!=len(fields) or not set(fields.values())<=available:raise Failure(422,'订单映射须完整、唯一且引用所选来源字段。')
 if dataset['snapshot'].get('base_kind')!='order' or dataset['snapshot'].get('created_for')!='analytics' or dataset['snapshot'].get('state') not in ['ready','partial']:raise Failure(422,'请选择可用于分析的固定订单行数据，不采用草稿订单准备对象。')
 if len(dataset['records'])>500:raise Failure(413,'一次最多500条完整订单行，未截取前缀。')
 groups={};excluded=[];duplicates=[];uncertain=set();all_uncertain=False
 def exclude(rows,reason,unknown=False):
  nonlocal all_uncertain
  people={v['values']['consumer_id'] for v in rows if identity(v['values'].get('consumer_id'))}
  if unknown:
   uncertain.update(people)
   if any(not identity(v['values'].get('consumer_id')) for v in rows):all_uncertain=True
  excluded.append(dict(record_ids=[v['record_id'] for v in rows],order_id=rows[0]['values'].get('order_id'),consumer_ids=sorted(people),reason=reason,uncertain=unknown))
 for row in dataset['records']:
  cells={c['field_id']:c['cell'] for c in row['cells']};values={k:cells.get(fid,{}).get('value') if cells.get(fid,{}).get('state')=='known' else None for k,fid in fields.items()};item=dict(record_id=row['record_id'],values=values)
  if not identity(values['namespace']):exclude([item],'订单所属实例未知，不暗合其他经营实例。',True);continue
  if values['namespace']!=policy['order_namespace']:exclude([item],'订单属于其他声明经营实例，未跨实例拼接。');continue
  if not identity(values['order_id']):exclude([item],'订单身份未知或无效，不能确定购买次数。',True);continue
  groups.setdefault(values['order_id'],[]).append(item)
 start,end=time_number(scope['start']),time_number(scope['end']);orders=[]
 for order_id,rows in groups.items():
  common=['consumer_id','paid_at','status','cancelled','currency','analysis_consent']
  if any(len({encode(r['values'][k]) for r in rows})!=1 for k in common):exclude(rows,'同一订单的消费者、支付时刻、状态、取消、币种或许可冲突，整单隔离。',True);continue
  facts=rows[0]['values'];person=facts['consumer_id']
  if not identity(person):exclude(rows,'消费者身份未知，未暗合所选画像。',True);continue
  if facts['status'] in ['draft','unpaid','pending','authorized','cancelled','refunded'] or boolean(facts['cancelled']) is True:exclude(rows,'草稿/未支付/取消/已退款状态不作为合格支付购买。');continue
  if facts['status']!='paid' or boolean(facts['cancelled']) is not False or boolean(facts['analysis_consent']) is not True:exclude(rows,'支付、取消或分析许可未知/不足，不推断购买。',True);continue
  try:at=time_number(facts['paid_at'])
  except (ValueError,TypeError):exclude(rows,'支付时刻未知或无效，不能推测周期。',True);continue
  if not start<=at<end:exclude(rows,'支付时刻在本次起含止不含观察窗口外。');continue
  if facts['currency']!=policy['currency']:exclude(rows,'订单币种与声明政策不同，未换汇或混合加总。',True);continue
  lines={};invalid=None
  for row in rows:
   values=row['values'];line=values['line_id']
   if not identity(line) or not identity(values['source_product_id']):invalid='订单行或商品身份未知，整单未用于周期。';break
   if line in lines:
    if lines[line]['values']!=values:invalid='同一订单行ID内容冲突，整单隔离。';break
    duplicates.append(dict(order_id=order_id,line_id=line,kept_record_id=lines[line]['record_id'],duplicate_record_id=row['record_id']));continue
   amount,refund=minor(values['line_amount_minor']),minor(values['refunded_minor'])
   if amount is None or refund is None or refund>amount:invalid='支付或退款金额未知、无效或退款超额，整单隔离。';break
   lines[line]=dict(row,amount_minor=amount,refunded_minor=refund,net_minor=amount-refund)
  if invalid:exclude(rows,invalid,True);continue
  paid=[]
  for line,item in lines.items():
   if item['net_minor']<=0:exclude([item],'订单行净支付为0，未作为购买依据。');continue
   if item['refunded_minor'] and not policy['allow_partial_refunds']:exclude([item],'本政策排除部分退款行，未作为购买依据。');continue
   paid.append(dict(record_id=item['record_id'],line_id=line,source_product_id=item['values']['source_product_id'],amount_minor=str(item['amount_minor']),refunded_minor=str(item['refunded_minor']),net_minor=str(item['net_minor'])))
  if paid:orders.append(dict(order_id=order_id,consumer_id=person,paid_at=facts['paid_at'],currency=facts['currency'],lines=paid,net_minor=str(sum(int(v['net_minor']) for v in paid))))
 orders.sort(key=lambda v:(time_number(v['paid_at']),v['order_id']))
 return dict(orders=orders,excluded=excluded,exact_duplicate_lines=duplicates,uncertain_consumers=sorted(uncertain),all_consumers_uncertain=all_uncertain,source_complete=dataset['snapshot']['state']=='ready' and policy['order_coverage']=='complete',source_version=dataset['snapshot']['version'],scope=scope,refund_rule='positive net paid lines;partial refunds '+('included' if policy['allow_partial_refunds'] else 'excluded'),identity_basis='operator declared fictional namespace and source IDs;not verified real consumers')

def cycles(observed,profile,policy,target_product_id):
 records={r['record_id']:r for r in profile['records']};bindings=policy['consumer_bindings'];products={v['source_product_id']:v['product_id'] for v in policy['product_bindings']};results=[]
 if len({b['profile_record_id'] for b in bindings})!=len(bindings) or len({b['consumer_id'] for b in bindings})!=len(bindings):raise Failure(422,'画像/消费者映射须逐一唯一，不暗合消费者。')
 if len(products)!=len(policy['product_bindings']):raise Failure(422,'原订单商品映射不能重复。')
 for binding in bindings:
  if binding['profile_record_id'] not in records:raise Failure(422,'消费者映射不属于当前固定画像。')
  person=binding['consumer_id'];orders=[v for v in observed['orders'] if v['consumer_id']==person];purchases=[v for v in orders if any(products.get(line['source_product_id'])==target_product_id for line in v['lines'])];times=sorted({time_number(v['paid_at']) for v in purchases});gaps=[b-a for a,b in zip(times,times[1:])];reasons=[]
  if binding['analysis_consent'] is not True:reasons.append('所选消费者分析许可不足/未知。')
  if not observed['source_complete']:reasons.append('订单观察覆盖不完整/未知，不能确认周期。')
  if observed['all_consumers_uncertain'] or person in observed['uncertain_consumers']:reasons.append('存在未能确定的交易事实，不忽略中间未知订单推测周期。')
  if any(line['source_product_id'] not in products for order in orders for line in order['lines']):reasons.append('部分订单商品未明确映射，不猜测其是否为目标商品。')
  if len(times)<2:reasons.append('目标商品不足两次不同已知支付时刻，未猜测复购周期。')
  median=None;suggested=None
  if not reasons:
   values=sorted(gaps);n=len(values);median=values[n//2] if n%2 else (values[n//2-1]+values[n//2])/2;suggested=time_text(times[-1]+median)
   if suggested is None:reasons.append('推测时刻超出可表示的日历范围，未舍入或补造日期。')
  results.append(dict(profile_record_id=binding['profile_record_id'],declared_consumer_id=person,analysis_consent=binding['analysis_consent'],target_product_id=target_product_id,purchase_order_ids=[v['order_id'] for v in purchases],all_observed_order_ids=[v['order_id'] for v in orders],distinct_paid_instants=len(times),observed_gaps_seconds=[str(v) for v in gaps],estimated_cycle_seconds=str(median) if median is not None and not reasons else None,suggested_at=suggested if not reasons else None,state='historical_median_hypothesis' if not reasons else 'unknown',reasons=reasons,as_of=observed['scope']['end'],predicted_accuracy='unknown',advertising_eligible='unknown'))
 return results
