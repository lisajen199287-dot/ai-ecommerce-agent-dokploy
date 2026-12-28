"""Observed co-purchase support and declared coupon hypotheses; no execution."""
from .store import Failure
from .repurchase_orders import time_number


def opportunities(observed,cycle_rows,policy,catalog,target_id):
 """All co-purchase denominators are explicit IDs in this fixed order sample.

 A catalog title is a source declaration, not independently verified attributes,
 availability or compatibility. Coupon eligibility/effect remain unverified.
 """
 products={v['source_product_id']:v['product_id'] for v in policy['product_bindings']};orders_by_person={};unavailable=[]
 for order in observed['orders']:orders_by_person.setdefault(order['consumer_id'],[]).append(order)
 owners={};spend={}
 for person,orders in orders_by_person.items():
  if observed['all_consumers_uncertain'] or person in observed['uncertain_consumers'] or any(line['source_product_id'] not in products for order in orders for line in order['lines']):continue
  owners[person]={products[line['source_product_id']] for order in orders for line in order['lines']};spend[person]=sum(int(o['net_minor']) for o in orders)
 target_buyers=sorted(p for p,v in owners.items() if target_id in v);pairs={};target=next((v for v in catalog if v['product_id']==target_id),None)
 if not target:raise Failure(422,'复购目标不属于完整固定商品目录。')
 for product in catalog:
  if product['product_id']==target_id:continue
  supporters=[p for p in target_buyers if product['product_id'] in owners[p]];pairs[product['product_id']]=dict(observed_support=len(supporters),observed_target_buyers=len(target_buyers),supporting_consumer_ids=supporters,basis='same declared consumer observed buying both products within fixed order window;not causal effect,population interest or compatibility')
 timing=[];crosssell=[];coupons=[];as_of=time_number(observed['scope']['end'])
 for person in cycle_rows:
  identity=person['declared_consumer_id'];basis=dict(profile_record_id=person['profile_record_id'],declared_consumer_id=identity,observed_order_ids=[o['order_id'] for o in orders_by_person.get(identity,[])],order_source_version=observed['source_version'],target_product_version=target['version'],scope=observed['scope']);eligible=person['analysis_consent'] is True and observed['source_complete'] and identity in owners and target_id in owners[identity]
  if not eligible:
   unavailable.append(dict(basis,reason='目标购买、完整覆盖、身份/商品关联或分析许可不足，未补造个性化建议。'));continue
  if person['state']=='historical_median_hypothesis':timing.append(dict(id='T'+str(len(timing)+1),**basis,cycle=person,suggested_at=person['suggested_at'],due_at_observation_cut=time_number(person['suggested_at'])<=as_of,kind='historical_interval_hypothesis',effect='unknown',delivery_state='not_submitted'))
  for product in catalog:
   pid=product['product_id']
   if pid==target_id or pid in owners[identity]:continue
   support=pairs[pid]
   if support['observed_support']<policy['minimum_crosssell_support']:continue
   crosssell.append(dict(id='X'+str(len(crosssell)+1),**basis,candidate_product=dict(product_id=pid,version=product['version'],title=product['title']),support=support,previous_purchase_scope='not observed in this fixed window;earlier/later ownership unknown',interest_probability='unknown',stock='unknown',compatibility='unknown',facts_verified=False))
  for coupon in policy['coupons']:
   if target_id not in coupon['eligible_product_ids'] or coupon['currency']!=policy['currency'] or spend[identity]<coupon['minimum_historical_net_minor'] or not time_number(coupon['valid_from'])<=as_of<time_number(coupon['valid_until']):continue
   coupons.append(dict(id='K'+str(len(coupons)+1),**basis,declared_coupon=coupon,historical_net_minor=str(spend[identity]),currency=policy['currency'],eligibility='draft_hypothesis_only;future_cart,merchant_terms,margin andcustomer advertising permission unverified',margin='unknown',future_order_price='unknown',coupon_code=None,issued=False,advertising_approved=False))
 if any(len(v)>30 for v in [timing,crosssell,coupons]):raise Failure(413,'每类最多30个完整复购候选，未截取前缀。')
 gaps=['历史间隔只是待验证的周期估计，不证明未来需求或预测准确率。','共购计数仅描述固定订单样本，未推断因果关系、产品兼容性或真实总体兴趣。','优惠为声明政策假设，未来购物车、毛利、商家条款与消费者营销许可尚未核验，未发券或联系。']
 for key,value in [('timing',timing),('crosssell',crosssell),('coupon',coupons)]:
  if not value:gaps.append(key+'缺少合格来源候选，保持未知，没有补造时机、商品或优惠。')
 return dict(options=dict(timing=timing,crosssell=crosssell,coupon=coupons),observed_cohort_pairs=pairs,observed_target_buyers=target_buyers,unavailable=unavailable,gaps=gaps)
