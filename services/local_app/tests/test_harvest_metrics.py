"""Independent hand oracles for011 observation adapters, not allocation kernels."""
import copy,unittest
from aiec.harvest_metrics import diagnose,cohort
from aiec.store import Failure

class HarvestMetricTests(unittest.TestCase):
 def setUp(self):
  self.groups=[dict(id='G1',channel='search',ad_group=dict(platform='fictional',account_id='a',external_id='g1')),dict(id='G2',channel='video',ad_group=dict(platform='fictional',account_id='a',external_id='g2'))];self.policy=dict(groups=self.groups,currency='USD',target_cpa_minor=800,minimum_roas='3')
  def group(mapping,cost,conversions,value):return dict(ad_group=mapping['ad_group'],coverage=dict(state='complete_rows'),metrics={k:dict(state='known',value=v,known_sum=v) for k,v in [('cost_amount',cost),('conversions',conversions),('conversion_value_amount',value)]},source_records=[dict(record_id=mapping['id'])])
  self.budget=dict(version=dict(id='budget',revision=1),evidence=dict(groups=[group(self.groups[0],'10','1','20'),group(self.groups[1],'5','1','30')]),result=dict(data=dict(allocations=[dict(ad_group=m['ad_group'],proposed=dict(amount='50',currency='USD')) for m in self.groups])))
 def test_exact_two_group_CPA_ROAS_and_declared_threshold_diagnosis(self):
  a,b=diagnose(self.budget,self.policy);self.assertEqual((a['CPA']['value'],a['ROAS']['value']),('10','2'));self.assertEqual((b['CPA']['value'],b['ROAS']['value']),('5','6'));self.assertEqual(a['labels'],['above_declared_CPA','below_declared_ROAS']);self.assertEqual(b['labels'],['within_declared_CPA','at_or_above_declared_ROAS']);self.assertEqual(a['allocation'],self.budget['result']['data']['allocations'][0]);self.assertIn('not014',a['measurement_basis'])
 def test_zero_conversions_missing_cost_and_partial_days_never_effective_ROAS(self):
  for mutate in [lambda g:g['metrics']['conversions'].update(value='0'),lambda g:g['metrics']['cost_amount'].update(state='unknown',value=None),lambda g:g['coverage'].update(state='incomplete')]:
   source=copy.deepcopy(self.budget);mutate(source['evidence']['groups'][0]);self.assertEqual(diagnose(source,self.policy)[0]['ROAS']['state'],'unknown')
 def test_decimal_source_values_have_exact_rational_denominators(self):
  g=self.budget['evidence']['groups'][0];g['metrics']['cost_amount']['value']='0.1';g['metrics']['conversions']['value']='0.3';g['metrics']['conversion_value_amount']['value']='0.2';v=diagnose(self.budget,self.policy)[0];self.assertEqual(v['CPA']['value'],'1/3');self.assertEqual(v['CPA']['denominator'],'3');self.assertEqual(v['ROAS']['value'],'2')
 def test_missing_or_duplicate_ad_group_mapping_is_not_silently_ignored(self):
  for groups in [self.groups[:1],[self.groups[0],self.groups[0]]]:
   with self.assertRaises(Failure):diagnose(self.budget,dict(self.policy,groups=groups))

class HarvestCohortTests(unittest.TestCase):
 def setUp(self):
  self.scope=dict(start='2026-10-01T00:00:00Z',end='2026-10-31T00:00:00Z');self.profile=dict(snapshot=dict(version=dict(id='profile'),fields=[dict(id='intent',type='boolean')]),records=[dict(record_id=str(i),cells=[dict(field_id='intent',cell=dict(state='known',value=True))]) for i in [1,2]])
  self.policy=dict(groups=[dict(channel='search')],identity_bindings=[dict(profile_record_id=str(i),instance='fixture-a',person_id='P'+str(i)) for i in [1,2]],intent_weights=[dict(field_id='intent',weight=5)],touch_weight=2,minimum_score=5,minimum_touches=2,confirmed_fictional_identity=True,conversion_coverage='complete',coverage_note='Explicit complete fictional script,not verified real consumer coverage')
  self.touch=lambda id,p:dict(id=id,instance='fixture-a',personId=p,at='2026-10-20T00:00:00Z',channel='search',analysisConsent=True)
  self.purchase=dict(id='order1',orderId='order1',instance='fixture-a',personId='P1',at='2026-10-21T00:00:00Z',kind='purchase',confirmed=True,analysisConsent=True,currency='USD')
  self.attribution=dict(payload=dict(click_snapshot=dict(id='click'),conversion_snapshot=dict(id='conversion')),analysis=dict(declared_fictional=True,input=dict(touches=[self.touch('T11','P1'),self.touch('T12','P1'),self.touch('T21','P2'),self.touch('T22','P2')],conversions=[self.purchase])))
 def run_cohort(self):return cohort(self.profile,self.attribution,self.policy,self.scope)
 def test_unattributed_purchase_still_excludes_converter_and_observed_intent_stays_hypothesis(self):
  v=self.run_cohort();self.assertEqual([r['profile_record_id'] for r in v['candidates']],['2']);self.assertEqual(v['candidates'][0]['intent_score_lower'],9);self.assertEqual(len(v['candidates'][0]['touches']),2);self.assertEqual(v['candidates'][0]['advertising_eligible'],'unknown');self.assertEqual(v['candidates'][0]['intent_probability'],'unknown');self.assertEqual(v['unavailable'][0]['profile_record_id'],'1')
 def test_unknown_purchase_time_identity_or_consent_never_becomes_nonconverter(self):
  for change in [dict(personId=None),dict(personId='P2',at=None),dict(personId='P2',analysisConsent=None),dict(personId='P2',kind='refund')]:
   with self.subTest(change=change):
    self.attribution['analysis']['input']['conversions']=[self.purchase,dict(self.purchase,id='ambiguous2',orderId='ambiguous2',**change)];self.assertEqual(self.run_cohort()['candidates'],[])
 def test_exact_duplicate_touch_counts_once_conflict_does_not_contribute(self):
  touches=self.attribution['analysis']['input']['touches'];touches.append(copy.deepcopy(touches[-1]));self.assertEqual(len(self.run_cohort()['candidates'][0]['touches']),2);touches[-1]['channel']='other';self.assertEqual(self.run_cohort()['candidates'],[])
 def test_partial_coverage_and_unmapped_identity_are_unknown_not_guessed(self):
  self.policy['conversion_coverage']='partial';self.assertEqual(self.run_cohort()['candidates'],[]);self.policy['conversion_coverage']='complete';self.policy['identity_bindings']=[];v=self.run_cohort();self.assertEqual(v['candidates'],[]);self.assertTrue(v['gaps'])
 def test_cross_instance_matching_and_non_boolean_intent_weights_reject(self):
  self.policy['identity_bindings'][1]['instance']='different-fixture';self.assertEqual(self.run_cohort()['candidates'],[]);self.profile['snapshot']['fields'][0]['type']='text'
  with self.assertRaises(Failure):self.run_cohort()
