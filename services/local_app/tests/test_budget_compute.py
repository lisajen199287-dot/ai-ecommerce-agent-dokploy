import copy
from fractions import Fraction
from decimal import Decimal,localcontext
import itertools
import random
import unittest

from aiec.budget_compute import calculate,validate_constraints,validate_policy
from aiec.store import Failure

FIELDS=['platform','account_id','ad_group_id','date','currency','cost_amount','cost_micros','clicks','conversions','conversion_value_amount','report_timezone','report_date_basis','attribution_model','conversion_action']
def ref(identifier):return dict(platform='google_ads',account_id='SIM-CNY-ACCOUNT',resource_type='ad_group',external_id=identifier)
def constraints():
 return dict(kind='budget_constraints',currency='CNY',window=dict(start='2026-10-31',end='2026-11-06',time_zone='Asia/Shanghai'),groups=[dict(ad_group=ref(i),minimum=dict(amount='10.00',currency='CNY'),maximum=dict(amount='100.00',currency='CNY')) for i in ['A','B','C','D']])
def policy(goal='conversion_value'):
 return dict(kind='budget_allocation',objective=goal,fields={k:k for k in FIELDS},reporting_window=dict(start='2026-10-19',end='2026-10-21',time_zone='Asia/Shanghai'),report_date_basis='interaction_date',attribution_model='explicit_synthetic_attribution',conversion_action='SIM-purchase',unknown_behavior='reserve_minimum',assumption='constant_historical_efficiency',tie_break='capped_equal_share_stable_ref',zero_efficiency='reserve_unallocated')
def source():
 rows=[]
 for day in ['2026-10-19','2026-10-20','2026-10-21']:
  for group,clicks,conversions,value,cost in [('A','1000','10','200','100'),('B','300','20','50','100'),('C','100','5','300','100'),('D','0','0','0','0')]:
   values=dict(platform='google_ads',account_id='SIM-CNY-ACCOUNT',ad_group_id=group,date=day,currency='CNY',cost_amount=cost,cost_micros=str(int(cost)*1000000),clicks=clicks,conversions=conversions,conversion_value_amount=value,report_timezone='Asia/Shanghai',report_date_basis='interaction_date',attribution_model='explicit_synthetic_attribution',conversion_action='SIM-purchase')
   rows.append(dict(record_id=str(len(rows)+1),source_position=len(rows)+2,cells=[dict(field_id=k,cell=dict(type='text',state='known',value=v)) for k,v in values.items()]))
 return dict(snapshot=dict(state='ready',base_kind='ad_performance',fields=[dict(id=k,type='text') for k in FIELDS]),records=rows)
def setcell(s,index,field,value):
 next(c for c in s['records'][index]['cells'] if c['field_id']==field)['cell']=dict(type='text',state='known' if value is not None else 'unknown',value=value)
def amounts(result):return {r['ad_group']['external_id']:r['proposed']['amount'] for r in result['allocations']}


class BudgetComputeTests(unittest.TestCase):
 def test_three_explicit_goals_change_allocations_and_keep_amount_plus_unallocated_exact(self):
  expected={'conversion_value':{'A':'30.00','B':'10.00','C':'100.00','D':'10.00'},'conversions':{'A':'30.00','B':'100.00','C':'10.00','D':'10.00'},'clicks':{'A':'100.00','B':'30.00','C':'10.00','D':'10.00'}}
  for goal in expected:
   result=calculate(source(),constraints(),policy(goal),dict(amount='150.00',currency='CNY'));self.assertEqual(amounts(result),expected[goal]);self.assertEqual(result['unallocated']['amount'],'0.00')

 def test_missing_metric_or_daily_coverage_remains_unknown_and_never_scores_as_zero(self):
  s=source();setcell(s,0,'conversion_value_amount',None);result=calculate(s,constraints(),policy(),dict(amount='150.00',currency='CNY'));self.assertEqual(amounts(result)['A'],'10.00');a=result['evidence']['groups'][0];self.assertEqual(a['efficiency']['state'],'unknown');self.assertIsNone(a['efficiency']['value']);self.assertEqual(a['metrics']['conversion_value_amount']['state'],'unknown')
  s['records']=[r for r in s['records'] if r['record_id']!='2'];result=calculate(s,constraints(),policy('clicks'),dict(amount='150.00',currency='CNY'));self.assertEqual(result['evidence']['groups'][1]['coverage']['state'],'incomplete')
  with self.assertRaises(Failure):calculate(s,constraints(),dict(policy(),unknown_behavior='withhold_plan'),dict(amount='150.00',currency='CNY'))
  # An unknown conversion value does not erase valid click evidence for the click objective.
  s=source();setcell(s,0,'conversion_value_amount',None);self.assertEqual(amounts(calculate(s,constraints(),policy('clicks'),dict(amount='150.00',currency='CNY')))['A'],'100.00')

 def test_unknown_zero_spend_negative_value_and_full_caps_reserve_unallocated_budget(self):
  s=source();c=constraints()
  for row in range(len(s['records'])):setcell(s,row,'conversion_value_amount','-1')
  result=calculate(s,c,policy(),dict(amount='150.00',currency='CNY'));self.assertEqual(set(amounts(result).values()),{'10.00'});self.assertEqual(result['unallocated']['amount'],'110.00');self.assertEqual(result['evidence']['groups'][3]['efficiency']['state'],'unknown')
  for group in c['groups']:group['maximum']['amount']='20.00'
  result=calculate(source(),c,policy(),dict(amount='150.00',currency='CNY'));self.assertEqual(result['unallocated']['amount'],'80.00')

 def test_infeasible_mixed_currency_wrong_grain_and_invalid_numbers_fail_without_truncation(self):
  for c,b in [(constraints(),dict(amount='1.00',currency='CNY')),(constraints(),dict(amount='150.001',currency='CNY')),(constraints(),dict(amount='150',currency='USD'))]:
   with self.assertRaises(Failure):calculate(source(),c,policy(),b)
  for field,value in [('cost_amount','NaN'),('cost_amount','-1'),('clicks','1.5'),('currency','USD'),('report_timezone','UTC'),('report_date_basis','conversion_date'),('attribution_model','different'),('conversion_action','another'),('cost_micros','1')]:
   s=source();setcell(s,0,field,value)
   with self.assertRaises(Failure,msg=field):calculate(s,constraints(),policy(),dict(amount='150',currency='CNY'))
  c=constraints();c['groups'][0]['ad_group']['resource_type']='campaign'
  with self.assertRaises(Failure):validate_constraints(c)
  with self.assertRaises(Failure):validate_policy(dict(policy(),objective='make money'))
  c=constraints();c['groups'].append(copy.deepcopy(c['groups'][0]))
  with self.assertRaises(Failure):validate_constraints(c)

 def test_duplicates_and_partial_upstream_do_not_become_complete_performance(self):
  s=source();s['records'].append(copy.deepcopy(s['records'][0]))
  with self.assertRaises(Failure):calculate(s,constraints(),policy(),dict(amount='150',currency='CNY'))
  s=source();s['snapshot']['state']='partial'
  with self.assertRaises(Failure):calculate(s,constraints(),policy(),dict(amount='150',currency='CNY'))

 def test_exact_rational_efficiencies_and_ties_are_invariant_to_record_and_constraint_order(self):
  s=source();c=constraints();p=policy();p['fields']['cost_micros']=None
  for i in range(len(s['records'])):
   setcell(s,i,'cost_amount','1');setcell(s,i,'conversion_value_amount','1.000000000000000000000000000001' if i%4==1 else '1')
  result=calculate(s,c,p,dict(amount='40.01',currency='CNY'));self.assertEqual(amounts(result)['B'],'10.01')
  for i in range(len(s['records'])):setcell(s,i,'conversion_value_amount','1')
  expected=amounts(calculate(s,c,p,dict(amount='40.02',currency='CNY')));s['records'].reverse();c['groups'].reverse();self.assertEqual(amounts(calculate(s,c,p,dict(amount='40.02',currency='CNY'))),expected);self.assertEqual(expected,{'A':'10.01','B':'10.01','C':'10.00','D':'10.00'})

 def test_small_portfolios_match_an_independent_exhaustive_integer_optimization_oracle(self):
  rng=random.Random(21)
  for _ in range(45):
   s=source();c=constraints();p=policy();p['fields']['cost_micros']=None;mins=[rng.randrange(2) for i in range(3)];caps=[m+rng.randrange(4) for m in mins];scores=[Fraction(rng.randrange(-1,7),rng.randrange(1,5)) for i in range(3)];budget=sum(mins)+rng.randrange(8);c['groups']=c['groups'][:3]
   for i,g in enumerate(c['groups']):g['minimum']['amount']=str(mins[i]/100);g['maximum']['amount']=str(caps[i]/100)
   for i in range(len(s['records'])):
    group=i%4
    if group<3:setcell(s,i,'cost_amount',str(scores[group].denominator));setcell(s,i,'conversion_value_amount',str(scores[group].numerator))
   result=calculate(s,c,p,dict(amount=format(budget/100,'.2f'),currency='CNY'));proposed=[round(float(x['proposed']['amount'])*100) for x in result['allocations']];actual=sum((scores[i]*proposed[i] for i in range(3)),Fraction());feasible=[xs for xs in itertools.product(*(range(a,b+1) for a,b in zip(mins,caps))) if sum(xs)<=budget];best=max(sum((scores[i]*xs[i] for i in range(3)),Fraction()) for xs in feasible);self.assertEqual(actual,best,(mins,caps,scores,budget,proposed));self.assertEqual(sum(proposed)+round(float(result['unallocated']['amount'])*100),budget)

 def test_different_currency_scales_and_large_amounts_do_not_use_binary_float(self):
  for currency,budget,floor,maximum in [('JPY','100','0','30'),('KWD','0.007','0.001','0.005'),('CNY','999999999999999999999.99','0.00','999999999999999999999.99')]:
   c=constraints();c['currency']=currency
   for g in c['groups']:g['minimum']=dict(amount=floor,currency=currency);g['maximum']=dict(amount=maximum,currency=currency)
   s=source()
   for i in range(len(s['records'])):setcell(s,i,'currency',currency)
   result=calculate(s,c,policy(),dict(amount=budget,currency=currency));self.assertEqual(result['unallocated']['currency'],currency)
   with localcontext() as ctx:
    ctx.prec=100;self.assertEqual(sum(Decimal(x['proposed']['amount']) for x in result['allocations'])+Decimal(result['unallocated']['amount']),Decimal(budget))

 def test_filled_or_model_estimated_metrics_are_not_promoted_to_observed_efficiency(self):
  for attribute,value in [('derivation','imputed'),('model_version',{'id':'explicit-model-estimate'})]:
   s=source();cell=next(c['cell'] for c in s['records'][0]['cells'] if c['field_id']=='conversion_value_amount');cell[attribute]=value
   result=calculate(s,constraints(),policy(),dict(amount='150',currency='CNY'));self.assertEqual(amounts(result)['A'],'10.00');self.assertEqual(result['evidence']['groups'][0]['efficiency']['state'],'unknown')

 def test_cancel_and_date_or_field_definition_conflicts_are_explicit(self):
  def stop():raise RuntimeError('cancelled')
  with self.assertRaisesRegex(RuntimeError,'cancelled'):calculate(source(),constraints(),policy(),dict(amount='150',currency='CNY'),stop)
  for p in [dict(policy(),reporting_window=dict(start='2026-10-20',end='2026-10-19',time_zone='Asia/Shanghai')),dict(policy(),reporting_window=dict(start='2026-10-19',end='2026-11-01',time_zone='Asia/Shanghai'))]:
   with self.assertRaises(Failure):calculate(source(),constraints(),p,dict(amount='150',currency='CNY'))
  p=policy();p['fields']['cost_amount']='missing'
  with self.assertRaises(Failure):calculate(source(),constraints(),p,dict(amount='150',currency='CNY'))


if __name__=='__main__':unittest.main()
