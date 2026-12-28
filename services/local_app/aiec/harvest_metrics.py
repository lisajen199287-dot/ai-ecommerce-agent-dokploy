"""Exact observations from existing021 metrics and separately scoped014 events.

This adapter does not recalculate attribution or allocate budgets. The two
producers keep their own measurement basis; explicit mappings are declarations.
"""
from fractions import Fraction
from .store import Failure,encode
from .budget_compute import number,CURRENCIES
from .conditions import instant


def ratio(numerator,denominator,reason):
 if numerator is None or denominator is None or denominator<=0:return dict(state='unknown',value=None,reason=reason)
 value=numerator/denominator
 return dict(state='known',value=str(value),numerator=str(value.numerator),denominator=str(value.denominator))


def diagnose(budget,policy):
 """Read021's own cost/conversion/value basis; never insert014 credits."""
 source=budget['evidence'];groups={encode(v['ad_group']):v for v in source['groups']};allocations={encode(v['ad_group']):v for v in budget['result']['data']['allocations']}
 if len(groups)!=len(source['groups']) or set(groups)!=set(allocations):raise Failure(409,'原预算报告的广告组与诊断依据不一致。','version_conflict')
 mappings=policy['groups']
 if len({v['id'] for v in mappings})!=len(mappings) or len({encode(v['ad_group']) for v in mappings})!=len(mappings) or {encode(v['ad_group']) for v in mappings}!=set(groups):raise Failure(422,'请逐一明确原预算广告组的渠道映射，不省略或重复组合。')
 result=[];target=Fraction(policy['target_cpa_minor'],10**CURRENCIES[policy['currency']]);minimum=Fraction(number(policy['minimum_roas'],'ROAS候选阈值'))
 for mapping in mappings:
  key=encode(mapping['ad_group']);g=groups[key];metrics=g['metrics']
  def observed(k):
   v=metrics[k]
   return Fraction(number(v['value'],k)) if v['state']=='known' and g['coverage']['state']=='complete_rows' else None
  cost,conversions,value=[observed(k) for k in ['cost_amount','conversions','conversion_value_amount']]
  cpa=ratio(cost,conversions,'费用/转化或日覆盖未知，或没有正转化；没有计算有效CPA。')
  roas=ratio(value,cost,'费用/转化价值或日覆盖未知，或费用非正；没有计算有效ROAS。') if conversions is not None and conversions>0 else dict(state='unknown',value=None,reason='没有已知正转化，不生成有效ROAS。')
  labels=[]
  if cpa['state']=='known':labels.append('above_declared_CPA' if cost/conversions>target else 'within_declared_CPA')
  else:labels.append('CPA_unknown')
  if roas['state']=='known':labels.append('at_or_above_declared_ROAS' if value/cost>=minimum else 'below_declared_ROAS')
  else:labels.append('ROAS_unknown')
  result.append(dict(id=mapping['id'],ad_group=mapping['ad_group'],channel=mapping['channel'],source_version=budget['version'],currency=policy['currency'],metrics=metrics,coverage=g['coverage'],CPA=cpa,ROAS=roas,labels=labels,allocation=allocations[key],source_records=g['source_records'],measurement_basis='original021 fixed reporting/attribution basis;not014 click credits',future_effect='unknown',creative_effect='unknown;aggregate ad-group observations'))
 return result


def cohort(profile,attribution,policy,scope):
 """Conservative observed nonpurchase candidates, with explicit fictional joins."""
 records={r['record_id']:r for r in profile['records']};bindings=policy['identity_bindings'];people={};excluded=[];gaps=[]
 if len({b['profile_record_id'] for b in bindings})!=len(bindings) or len({(b['instance'],b['person_id']) for b in bindings})!=len(bindings):raise Failure(422,'画像记录及事件身份映射须唯一，不能暗合不同消费者。')
 for b in bindings:
  if b['profile_record_id'] not in records:raise Failure(422,'身份映射引用了所选画像中不存在的记录。')
  people[b['instance'],b['person_id']]=dict(binding=b,touches=[],issues=[],purchase_evidence=[])
 if len({v['field_id'] for v in policy['intent_weights']})!=len(policy['intent_weights']):raise Failure(422,'同一意向字段不能重复配置权重。')
 selected_instances={b['instance'] for b in bindings};fields={f['id']:f for f in profile['snapshot']['fields']}
 for item in policy['intent_weights']:
  if item['field_id'] not in fields or fields[item['field_id']]['type']!='boolean':raise Failure(422,'意向权重必须明确引用当前画像的布尔字段；不猜测标签语义。')
 a,z=instant(scope['start']),instant(scope['end']);analysis=attribution['analysis'];source=analysis['input']
 if not analysis.get('declared_fictional') or not policy['confirmed_fictional_identity']:raise Failure(403,'当前身份关联仅为明确声明的虚构分析，不授予真实消费者用途。','policy_unconfirmed')
 def stamp(v):
  try:return instant(v) if isinstance(v,str) else None
  except ValueError:return None
 def targets(event):
  instance,person=event.get('instance'),event.get('personId')
  if instance is not None and instance not in selected_instances:return []
  return [p for key,p in people.items() if (instance is None or key[0]==instance) and (person is None or key[1]==person)]
 # Purchase presence does not require an attributed monetary credit. Unknown
 # identity/time/consent/state cannot prove absence, including refunded rows.
 for index,event in enumerate(source['conversions']):
  matching=targets(event);t=stamp(event.get('at'));ref=dict(source_version=attribution['payload']['conversion_snapshot'],input_ordinal=index,conversion_id=event.get('id'),order_id=event.get('orderId'))
  if not matching:continue
  if t is not None and not a<=t<z:continue
  if event.get('kind')=='purchase' and event.get('confirmed') is False:continue
  known=event.get('instance') is not None and event.get('personId') is not None and t is not None and event.get('analysisConsent') is True and event.get('kind')=='purchase' and event.get('confirmed') is True
  for person in matching:
   if known:person['purchase_evidence'].append(ref)
   else:person['issues'].append(dict(ref,reason='交易身份、时间、许可、类型或确认状态待核对；不能断言没有转化。'))
 # Exact duplicate touch IDs count once. Conflicting IDs do not contribute to
 # an intent score. Original touch objects and exclusions stay in the ledger.
 touches={};channels={v['channel'] for v in policy['groups']}
 for index,event in enumerate(source['touches']):touches.setdefault((event.get('instance'),event.get('id')),[]).append((event,index))
 for group in touches.values():
  event,index=group[0];matching=targets(event);ref=dict(source_version=attribution['payload']['click_snapshot'],input_ordinals=[i for _,i in group],touch_id=event.get('id'));t=stamp(event.get('at'))
  reason=None
  if len({encode(e) for e,_ in group})!=1:reason='同一触点ID内容冲突，未计意向。'
  elif event.get('instance') is None or not event.get('id') or event.get('personId') is None or t is None or event.get('analysisConsent') is not True:reason='触点身份、时间或分析许可未知/不足，未计意向。'
  elif not a<=t<z:reason='触点不在本次起含止不含窗口。'
  elif event.get('channel') not in channels:reason='触点渠道不在本次明确映射范围。'
  elif len(matching)!=1:reason='未能唯一关联所选画像记录，未暗合身份。'
  if reason:excluded.append(dict(ref,reason=reason));continue
  matching[0]['touches'].append(dict(ref,at=event['at'],channel=event['channel']))
 result=[];unavailable=[]
 for key,person in people.items():
  binding=person['binding'];row=records[binding['profile_record_id']];cells={v['field_id']:v['cell'] for v in row['cells']};score=len(person['touches'])*policy['touch_weight'];upper=score;tags=[]
  for item in policy['intent_weights']:
   cell=cells.get(item['field_id'],{});state=cell.get('state');value=cell.get('value')
   if state=='known' and type(value) is bool:
    if value:score+=item['weight'];upper+=item['weight']
   else:upper+=item['weight']
   tags.append(dict(field_id=item['field_id'],weight=item['weight'],state=state or 'unknown',value=value if state=='known' and type(value) is bool else None))
  reasons=[]
  if person['purchase_evidence']:reasons.append('窗口内有已确认购买声明，未列为待转化候选；不依赖是否被归因或金额币种。')
  if person['issues']:reasons.append('交易状态可能未完整识别，不把未知当作未购买。')
  if policy['conversion_coverage']!='complete':reasons.append('转换资料覆盖未声明完整，不能确认观察内未购买。')
  if len(person['touches'])<policy['minimum_touches']:reasons.append('已知合格触点不足；未知或排除事件未补0。')
  if score<policy['minimum_score']:reasons.append('明确意向分下界未达到声明阈值。')
  item=dict(profile_version=profile['snapshot']['version'],profile_record_id=binding['profile_record_id'],declared_event_identity=binding,touches=person['touches'],purchase_evidence=person['purchase_evidence'],issues=person['issues'],intent_score_lower=score,intent_score_upper=upper,intent_tag_observations=tags,classification='no_observed_confirmed_purchase_under_declared_coverage',identity_verified=False,advertising_eligible='unknown',intent_probability='unknown')
  if reasons:unavailable.append(dict(item,reasons=reasons))
  else:result.append(item)
 result.sort(key=lambda v:(-v['intent_score_lower'],-len(v['touches']),v['profile_record_id']))
 for index,item in enumerate(result):item['id']='U'+str(index+1)
 if len(result)>30:raise Failure(413,'完整合格待转化候选超过30人，请明确更小范围重新准备来源；未截取前缀。')
 if len(bindings)<len(records):gaps.append('部分画像未提供明确事件身份映射，未将相同字面ID自动视为同一消费者。')
 if not result:gaps.append('没有具明确身份、触点和覆盖依据的待转化研究候选；未补造名单。')
 return dict(candidates=result,unavailable=unavailable,excluded_touches=excluded,gaps=gaps,coverage_declaration=policy['conversion_coverage'],coverage_note=policy['coverage_note'],identity_relation='operator declared fictional mapping;not verified consumer identity or advertising eligibility')
