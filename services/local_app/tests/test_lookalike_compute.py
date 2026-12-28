"""Independent hand-derived similarity cases and exact identity boundaries."""
import copy
import unittest
from fractions import Fraction
from aiec.lookalike_compute import pair,calculate,component

def cell(kind,value,state='known'):return dict(type=kind,state=state,value=value)
def field(id,kind='decimal',weight='1',low='0',high='10'):return dict(field_id=id,label=id,type=kind,weight=weight,range_min=low if kind in ['decimal','integer','timestamp'] else None,range_max=high if kind in ['decimal','integer','timestamp'] else None)
def record(id,value,n='1'):return dict(record_id=n,cells=[dict(field_id='consumer_id',cell=cell('identifier',id)),dict(field_id='amount',cell=cell('decimal',value))])
def context():
 return dict(seed=dict(identities=[['0001']],exclusion_identities=[['0001']],identity_fields=['consumer_id'],consumer_namespace='fictional'),seed_source=dict(records=[record('0001','8')]),candidate_source=dict(records=[record('0001','8'),record('900719925474099312345','7','2'),record('0003','2','3')]),feature=dict(features=[field('amount')]),algorithm=dict(minimum_similarity='0.7',minimum_coverage='1'),exclude_seed=True,maximum_count=10,refs=[])

class SimilarityTests(unittest.TestCase):
 def test_hand_derived_weighted_numeric_category_and_set_score(self):
  features=[field('n',weight='2'),field('c','text'),field('s','string_list')]
  left=dict(n=cell('decimal','8'),c=cell('text','US'),s=cell('string_list',['a','b']))
  right=dict(n=cell('decimal','6'),c=cell('text','US'),s=cell('string_list',['b','c']))
  score,coverage,_=pair(features,left,right)
  self.assertEqual(score,(Fraction(8,10)*2+1+Fraction(1,3))/4);self.assertEqual(coverage,1)
 def test_unknown_and_empty_sets_never_turn_into_a_zero_or_perfect_match(self):
  features=[field('n'),field('s','string_list')]
  score,coverage,e=pair(features,dict(n=cell('decimal',None,'unknown'),s=cell('string_list',[])),dict(n=cell('decimal','0'),s=cell('string_list',[])))
  self.assertIsNone(score);self.assertEqual(coverage,0);self.assertTrue(all(v['similarity'] is None for v in e))
 def test_time_offsets_and_subsecond_precision_are_compared_as_instants(self):
  f=field('at','timestamp',low='2026-10-30T10:00:00Z',high='2026-10-30T10:00:01Z')
  score,_=component(f,cell('timestamp','2026-10-30T18:00:00.123456789+08:00'),cell('timestamp','2026-10-30T10:00:00.123456788Z'))
  self.assertEqual(score,Fraction(999999999,1000000000))
  score,_=component(f,cell('timestamp','2026-10-30T10:00:00-00:00'),cell('timestamp','2026-10-30T10:00:00Z'));self.assertIsNone(score)
 def test_native_order_top_k_and_all_valid_seed_exclusion_preserve_long_ids(self):
  c=context();r=calculate(c,lambda:None);self.assertEqual([v['identity'] for v in r['selected']],[['900719925474099312345']]);self.assertEqual(r['selected'][0]['similarity']['decimal'],'0.900000000000');self.assertEqual(r['excluded_seed_count'],1);self.assertEqual(r['below_threshold_count'],1)
 def test_seed_features_can_be_separate_from_the_candidate_pool(self):
  c=context();c['candidate_source']['records']=c['candidate_source']['records'][1:];r=calculate(c,lambda:None);self.assertEqual(r['usable_seed_count'],1);self.assertEqual(r['selected_count'],1);self.assertEqual(r['excluded_seed_count'],0)
 def test_all_seed_ids_excluded_even_when_a_seed_profile_is_missing(self):
  c=context();c['seed']['identities'].append(['MISSING']);c['seed']['exclusion_identities'].append(['MISSING']);c['candidate_source']['records'].append(record('MISSING','8','4'));r=calculate(c,lambda:None);self.assertEqual(r['excluded_seed_count'],2);self.assertEqual(r['missing_seeds'][0]['identity'],['MISSING'])
 def test_conflicting_identity_is_excluded_and_exact_duplicates_keep_all_sources(self):
  c=context();c['candidate_source']['records']+=[record('900719925474099312345','1','4'),record('0003','2','5')];r=calculate(c,lambda:None);self.assertEqual(r['candidate_duplicates'],1);self.assertEqual(r['candidate_rejections'][0]['reason'],'conflicting_identity');self.assertEqual(r['selected_count'],0)
 def test_trimmed_identity_never_leaks_a_seed_as_a_new_candidate(self):
  c=context();c['candidate_source']['records'][0]=record(' 0001 ','8');r=calculate(c,lambda:None);self.assertEqual(r['excluded_seed_count'],1)
 def test_rank_ties_are_lexical_not_numeric_and_not_source_order(self):
  c=context();c['maximum_count']=1;c['candidate_source']['records']=[record('9','8','1'),record('09','8','2')];a=calculate(c,lambda:None);c['candidate_source']['records'].reverse();b=calculate(c,lambda:None);self.assertEqual(a['selected'],b['selected']);self.assertEqual(a['selected'][0]['identity'],['09']);self.assertEqual(a['above_threshold_count'],2)
 def test_coverage_applies_per_seed_before_choosing_a_match(self):
  c=context();c['feature']['features'].append(field('other'));r=calculate(c,lambda:None);self.assertEqual(r['selected_count'],0);self.assertEqual(r['unknown_count'],2)
 def test_cancellation_callback_is_exercised_during_pair_computation(self):
  c=context();count=[0]
  def cancel():
   count[0]+=1
   if count[0]>2:raise RuntimeError('stop')
  with self.assertRaisesRegex(RuntimeError,'stop'):calculate(c,cancel)
 def test_repeated_long_seed_values_stop_at_the_ledger_budget_before_all_candidates_are_materialized(self):
  from aiec.store import Failure
  c=context();c['feature']['features']=[field('text'+str(i),'text') for i in range(20)]
  def profile(who,value):return dict(record_id=who,cells=[dict(field_id='consumer_id',cell=cell('identifier',who))]+[dict(field_id='text'+str(i),cell=cell('text',value)) for i in range(20)])
  c['seed_source']['records']=[profile('0001','X'*10000)];c['candidate_source']['records']=[profile('C'+str(i),'Y') for i in range(500)];checks=[0]
  def check():checks[0]+=1
  with self.assertRaises(Failure) as failure:calculate(c,check)
  self.assertEqual(failure.exception.status,413);self.assertLess(checks[0],500)
