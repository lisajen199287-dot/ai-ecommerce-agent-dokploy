"""Separate confirmed holdout diagnostics; outcomes never alter risk features."""
from fractions import Fraction
from .repurchase_orders import identity,boolean,time_number
from .winback_behavior import mapped_rows

FIELDS=['namespace','consumer_id','as_of','observed_until','recorded_at','churned','confirmed','partition']

def evaluate(dataset,policy,scope,features):
 cutoff=time_number(scope['end']);horizon=cutoff+policy['evaluation_horizon_days']*86400;groups={};excluded=[];used=[];duplicates=[];risk={v['declared_consumer_id']:v for v in features};counts=dict(true_positive=0,false_positive=0,false_negative=0,true_negative=0)
 try:available=time_number(dataset['snapshot']['provenance']['as_of'])
 except (ValueError,TypeError,KeyError):available=None
 for row in mapped_rows(dataset,policy['label_fields'],FIELDS,'feedback'):
  v=row['values'];person=v['consumer_id']
  if v['partition']!='holdout':excluded.append(dict(record_ids=[row['record_id']],reason='仅独立holdout用于诊断；未训练/调参或混入其他分区。'));continue
  if v['namespace']!=policy['behavior_namespace'] or not identity(person):excluded.append(dict(record_ids=[row['record_id']],reason='标签实例或消费者身份不同/未知。'));continue
  try:asof=time_number(v['as_of']);until=time_number(v['observed_until']);recorded=time_number(v['recorded_at'])
  except (ValueError,TypeError):excluded.append(dict(record_ids=[row['record_id']],reason='标签截点、完整观察期或记录时刻未知。'));continue
  if asof!=cutoff or until<horizon or recorded<until or available is None or recorded>available:excluded.append(dict(record_ids=[row['record_id']],reason='标签截点不同、观察期不足、记录先后无效或标签在来源截至尚不可用。'));continue
  if boolean(v['confirmed']) is not True or boolean(v['churned']) is None:excluded.append(dict(record_ids=[row['record_id']],reason='标签未确认或流失结果未知。'));continue
  groups.setdefault(person,[]).append(row)
 for person,rows in groups.items():
  facts={(boolean(v['values']['churned']),time_number(v['values']['observed_until'])) for v in rows}
  if len(facts)!=1:excluded.append(dict(record_ids=[v['record_id'] for v in rows],reason='同人同截点标签结果或观察期冲突，整组隔离。'));continue
  for row in rows[1:]:duplicates.append(dict(consumer_id=person,kept_record_id=rows[0]['record_id'],duplicate_record_id=row['record_id']))
  feature=risk.get(person)
  if not feature or feature['tier']=='unknown':excluded.append(dict(record_ids=[v['record_id'] for v in rows],reason='当前行为/身份/覆盖/许可不足，没有已知规则判定；不补为未流失。'));continue
  positive=feature['tier'] in ['medium','high'];truth=boolean(rows[0]['values']['churned']);cell='true_positive' if positive and truth else 'false_positive' if positive else 'false_negative' if truth else 'true_negative';counts[cell]+=1;used.append(dict(consumer_id=person,record_id=rows[0]['record_id'],rule_tier=feature['tier'],confirmed_label=truth,confusion_cell=cell))
 def ratio(n,d):return dict(numerator=n,denominator=d,value=str(Fraction(n,d)) if d else None,state='known' if d else 'unknown')
 tp,fp,fn,tn=[counts[k] for k in ['true_positive','false_positive','false_negative','true_negative']]
 return dict(subject='Declared fixed recency rule on explicit fictional independent holdout;not neural probability quality,production accuracy or recall effectiveness',source_version=dataset['snapshot']['version'],source_as_of=dataset['snapshot'].get('provenance',{}).get('as_of'),cutoff=scope['end'],evaluation_horizon_days=policy['evaluation_horizon_days'],counts=counts,precision=ratio(tp,tp+fp),recall=ratio(tp,tp+fn),accuracy=ratio(tp+tn,tp+fp+fn+tn),used=used,excluded=excluded,duplicate_labels=duplicates,training=False,threshold_tuning=False,independent_partition='holdout',outcomes_used_in_features=False,probability_calibration='unknown',real_business_effect='unknown')
