"""Independent order-grain/refund/window/time arithmetic oracles for012."""
import copy,unittest
from aiec.repurchase_orders import FIELDS,history,cycles,time_number,time_text
from aiec.store import Failure

class RepurchaseOrderTests(unittest.TestCase):
 def setUp(self):
  self.scope=dict(start='2026-10-01T00:00:00Z',end='2026-12-01T00:00:00Z',time_zone='UTC',market='explicit-fictional');self.policy=dict(order_namespace='fictional-shop-a',currency='USD',allow_partial_refunds=True,order_coverage='complete',order_fields={k:k for k in FIELDS},consumer_bindings=[dict(profile_record_id='r1',consumer_id='P1',analysis_consent=True)],product_bindings=[dict(source_product_id='SKU-A',product_id='canonical-A'),dict(source_product_id='SKU-B',product_id='canonical-B')]);self.profile=dict(records=[dict(record_id='r1')]);self.rows=[self.order('O1','2026-10-01T00:00:00Z'),self.order('O2','2026-10-11T00:00:00Z'),self.order('O3','2026-10-31T00:00:00Z')]
 def order(self,id,at,**patch):return dict(namespace='fictional-shop-a',order_id=id,line_id='L1',consumer_id='P1',source_product_id='SKU-A',paid_at=at,status='paid',cancelled=False,line_amount_minor='1000',refunded_minor='0',currency='USD',analysis_consent=True,**patch)
 def dataset(self,rows=None):return dict(snapshot=dict(version=dict(id='order-source',revision=1),base_kind='order',created_for='analytics',state='ready',fields=[dict(id=k) for k in FIELDS]),records=[dict(record_id=str(i),cells=[dict(field_id=k,cell=dict(state='known',value=v) if v is not None else dict(state='unknown',value=None)) for k,v in row.items()]) for i,row in enumerate(self.rows if rows is None else rows)])
 def run_history(self):return history(self.dataset(),self.policy,self.scope)
 def run_cycle(self):return cycles(self.run_history(),self.profile,self.policy,'canonical-A')[0]
 def test_three_paid_orders_10_and20_day_gaps_predict15_days_after_last_under_fixed_window(self):
  v=self.run_cycle();self.assertEqual(v['observed_gaps_seconds'],['864000','1728000']);self.assertEqual(v['estimated_cycle_seconds'],'1296000');self.assertEqual(v['suggested_at'],'2026-11-15T00:00:00Z');self.assertEqual(v['purchase_order_ids'],['O1','O2','O3']);self.assertEqual(v['predicted_accuracy'],'unknown');self.assertEqual(v['advertising_eligible'],'unknown')
 def test_multiple_lines_and_exact_duplicates_count_one_purchase_per_order_and_keep_refund_net(self):
  extra=dict(self.rows[1],line_id='L2',line_amount_minor='200',refunded_minor='50');self.rows += [extra,copy.deepcopy(self.rows[1])];v=self.run_history();self.assertEqual(len(v['orders']),3);self.assertEqual(len(v['exact_duplicate_lines']),1);self.assertEqual(v['orders'][1]['net_minor'],'1150');self.assertEqual(self.run_cycle()['distinct_paid_instants'],3)
 def test_conflicting_line_identity_or_common_order_metadata_isolate_whole_order_and_cycle_unknown(self):
  for patch in [dict(line_amount_minor='999'),dict(consumer_id='another'),dict(paid_at='2026-10-12T00:00:00Z'),dict(currency='EUR')]:
   with self.subTest(patch=patch):
    self.setUp();self.rows.append(dict(self.rows[1],**patch));v=self.run_history();self.assertEqual(len(v['orders']),2);self.assertTrue(v['uncertain_consumers']);self.assertEqual(self.run_cycle()['state'],'unknown')
 def test_known_draft_unpaid_cancelled_or_full_refund_are_not_purchases(self):
  for patch in [dict(status='draft'),dict(status='unpaid'),dict(status='cancelled'),dict(cancelled=True),dict(refunded_minor='1000')]:
   with self.subTest(patch=patch):
    self.setUp();self.rows[1].update(patch);v=self.run_cycle();self.assertEqual(v['purchase_order_ids'],['O1','O3']);self.assertEqual(v['estimated_cycle_seconds'],'2592000');self.assertEqual(v['suggested_at'],'2026-11-30T00:00:00Z')
 def test_partial_refund_rule_explicit_and_unknown_refund_never_defaults_zero(self):
  self.rows[1]['refunded_minor']='500';self.assertEqual(self.run_cycle()['estimated_cycle_seconds'],'1296000');self.policy['allow_partial_refunds']=False;self.assertEqual(self.run_cycle()['estimated_cycle_seconds'],'2592000')
  for value in [None,'1001','-1',True,'NaN']:
   self.setUp();self.rows[1]['refunded_minor']=value;self.assertEqual(self.run_cycle()['state'],'unknown')
 def test_unknown_time_status_or_consent_in_middle_order_blocks_invented_cycle(self):
  for patch in [dict(paid_at=None),dict(status=None),dict(cancelled=None),dict(analysis_consent=False),dict(consumer_id=None),dict(order_id=None),dict(currency='EUR')]:
   with self.subTest(patch=patch):
    self.setUp();self.rows[1].update(patch);self.assertEqual(self.run_cycle()['state'],'unknown');self.assertIsNone(self.run_cycle()['suggested_at'])
 def test_half_open_absolute_time_window_includes_equivalent_offset_start_excludes_end(self):
  self.rows[0]['paid_at']='2026-10-01T08:00:00+08:00';self.rows.append(self.order('END',self.scope['end']));v=self.run_cycle();self.assertEqual(v['purchase_order_ids'],['O1','O2','O3']);self.assertEqual(v['suggested_at'],'2026-11-15T00:00:00Z')
 def test_no_order_partial_coverage_or_consumer_permission_does_not_guess_period(self):
  self.rows=self.rows[:1];self.assertIsNone(self.run_cycle()['suggested_at']);self.setUp();self.policy['order_coverage']='partial';self.assertIsNone(self.run_cycle()['suggested_at']);self.setUp();self.policy['consumer_bindings'][0]['analysis_consent']=False;self.assertIsNone(self.run_cycle()['suggested_at']);self.setUp();d=self.dataset();d['snapshot']['state']='partial';self.assertEqual(cycles(history(d,self.policy,self.scope),self.profile,self.policy,'canonical-A')[0]['state'],'unknown')
 def test_unmapped_products_and_identity_mapping_ambiguity_remain_explicit(self):
  self.rows[1]['source_product_id']='unmapped';self.assertEqual(self.run_cycle()['state'],'unknown');self.setUp();self.policy['consumer_bindings'][0]['profile_record_id']='unknown'
  with self.assertRaises(Failure):self.run_cycle()
  self.setUp();self.policy['consumer_bindings'].append(copy.deepcopy(self.policy['consumer_bindings'][0]))
  with self.assertRaises(Failure):self.run_cycle()
 def test_sub_microsecond_offsets_and_even_median_keep_exact_fractional_timestamp(self):
  self.rows=[self.order('O1','2026-10-01T00:00:00Z'),self.order('O2','2026-10-01T00:00:00.000000000001Z'),self.order('O3','2026-10-01T00:00:00.000000000003Z')];v=self.run_cycle();self.assertEqual(v['estimated_cycle_seconds'],'3/2000000000000');self.assertEqual(v['suggested_at'],'2026-10-01T00:00:00.0000000000045Z');self.assertEqual(time_text(time_number('2026-10-01T08:00:00.000000000001+08:00')),'2026-10-01T00:00:00.000000000001Z')
 def test_large_money_is_preserved_as_decimal_strings_for_browser_and_no_cross_currency_total(self):
  self.rows[0].update(line_amount_minor='999999999999999999999999999999',refunded_minor='1');v=self.run_history();self.assertEqual(v['orders'][0]['net_minor'],'999999999999999999999999999998');self.assertIsInstance(v['orders'][0]['lines'][0]['amount_minor'],str)
 def test_other_namespace_never_merges_same_order_consumer_but_unknown_namespace_blocks_absence(self):
  self.rows.append(dict(self.rows[1],namespace='another-shop'));self.assertEqual(len(self.run_history()['orders']),3);self.assertEqual(self.run_cycle()['suggested_at'],'2026-11-15T00:00:00Z');self.rows[-1]['namespace']=None;self.assertEqual(self.run_cycle()['state'],'unknown')
 def test_mapping_missing_field_wrong_grain_and_full_record_bound_fail_without_prefix(self):
  d=self.dataset();d['snapshot']['base_kind']='draft_order'
  with self.assertRaises(Failure):history(d,self.policy,self.scope)
  d=self.dataset();d['snapshot']['fields']=d['snapshot']['fields'][:-1]
  with self.assertRaises(Failure):history(d,self.policy,self.scope)
  d=self.dataset();d['records']*=168
  with self.assertRaises(Failure):history(d,self.policy,self.scope)

if __name__=='__main__':unittest.main()
