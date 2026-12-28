"""Co-purchase denominators and coupon proposals from fixed observed orders."""
import copy,unittest
import test_repurchase_orders as order_fixture
from aiec.repurchase_orders import history,cycles
from aiec.repurchase_opportunities import opportunities
from aiec.store import Failure

class RepurchaseOpportunityTests(unittest.TestCase):
 def setUp(self):
  self.f=order_fixture.RepurchaseOrderTests('runTest');self.f.setUp();self.policy=self.f.policy;self.catalog=[dict(product_id='canonical-'+k,version=dict(id=k,revision=1),title='Explicit fictional '+k) for k in ['A','B']];self.policy.update(minimum_crosssell_support=1,coupons=[dict(id='coupon10',currency='USD',eligible_product_ids=['canonical-A'],minimum_historical_net_minor=2000,minimum_future_order_minor=1000,kind='percent',basis_points=1000,maximum_discount_minor=500,valid_from='2026-10-01T00:00:00Z',valid_until='2027-01-01T00:00:00Z',assumptions='Declared fictional terms;not issued')])
  # P1, the selected profile, has three A orders and no observed B. Another
  # explicitly distinct source identity P2 purchased A and B in one order.
  self.f.rows.extend([dict(self.f.order('PAIR','2026-10-10T00:00:00Z'),consumer_id='P2'),dict(self.f.order('PAIR','2026-10-10T00:00:00Z'),consumer_id='P2',line_id='L2',source_product_id='SKU-B')])
 def run_opportunities(self):
  h=history(self.f.dataset(),self.policy,self.f.scope);return opportunities(h,cycles(h,self.f.profile,self.policy,'canonical-A'),self.policy,self.catalog,'canonical-A')
 def test_three_distinct_categories_observed_pair_one_of_two_and_coupon_terms_unchanged(self):
  v=self.run_opportunities();o=v['options'];self.assertEqual([len(o[k]) for k in ['timing','crosssell','coupon']],[1,1,1]);self.assertEqual(o['timing'][0]['suggested_at'],'2026-11-15T00:00:00Z');pair=o['crosssell'][0]['support'];self.assertEqual((pair['observed_support'],pair['observed_target_buyers']),(1,2));self.assertEqual(pair['supporting_consumer_ids'],['P2']);self.assertEqual(o['crosssell'][0]['candidate_product']['version'],self.catalog[1]['version']);self.assertEqual(o['coupon'][0]['declared_coupon'],self.policy['coupons'][0]);self.assertEqual(o['coupon'][0]['historical_net_minor'],'3000');self.assertFalse(o['coupon'][0]['issued']);self.assertIsNone(o['coupon'][0]['coupon_code'])
 def test_duplicate_lines_and_orders_never_inflate_cohort_support(self):
  self.f.rows.extend(copy.deepcopy(self.f.rows[-2:]));v=self.run_opportunities();self.assertEqual(v['options']['crosssell'][0]['support']['observed_support'],1);self.assertEqual(v['options']['crosssell'][0]['support']['observed_target_buyers'],2)
 def test_observed_owned_candidate_is_excluded_without_claiming_lifetime_absence(self):
  self.f.rows.append(dict(self.f.order('OWNED','2026-10-15T00:00:00Z'),source_product_id='SKU-B'));v=self.run_opportunities();self.assertEqual(v['options']['crosssell'],[]);self.assertTrue(v['options']['coupon'])
 def test_missing_history_or_consent_partial_scope_and_unknown_middle_order_do_not_make_personalized_candidates(self):
  for setup in [lambda:self.f.rows.clear(),lambda:self.policy['consumer_bindings'][0].update(analysis_consent=False),lambda:self.policy.update(order_coverage='partial'),lambda:self.f.rows[1].update(paid_at=None)]:
   self.setUp();setup();v=self.run_opportunities();self.assertTrue(all(not x for x in v['options'].values()));self.assertTrue(v['gaps'])
 def test_coupon_expired_future_validity_wrong_currency_or_insufficient_historical_spend_exclude(self):
  for patch in [dict(valid_until=self.f.scope['end']),dict(valid_from='2026-12-02T00:00:00Z'),dict(currency='EUR'),dict(minimum_historical_net_minor=3001),dict(eligible_product_ids=['canonical-B'])]:
   self.setUp();self.policy['coupons'][0].update(patch);self.assertEqual(self.run_opportunities()['options']['coupon'],[])
 def test_unknown_other_buyer_does_not_become_a_supported_interest_pair(self):
  self.f.rows[-1]['refunded_minor']=None;v=self.run_opportunities();self.assertEqual(v['options']['crosssell'],[]);self.assertEqual(v['observed_target_buyers'],['P1']);self.assertTrue(v['options']['timing'])
 def test_full_candidate_bound_rejects_instead_of_dropping_people(self):
  for i in range(30):
   person='EXTRA-'+str(i);record='extra-r'+str(i);self.f.profile['records'].append(dict(record_id=record));self.policy['consumer_bindings'].append(dict(profile_record_id=record,consumer_id=person,analysis_consent=True));self.f.rows.extend(dict(self.f.order(person+'-'+str(j),at),consumer_id=person) for j,at in enumerate(['2026-10-01T00:00:00Z','2026-10-11T00:00:00Z','2026-10-31T00:00:00Z']))
  with self.assertRaises(Failure):self.run_opportunities()

if __name__=='__main__':unittest.main()
