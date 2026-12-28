import copy,unittest
from aiec.attribution_inputs import compare,rows,TOUCH,PURCHASE,COLUMNS
from aiec.store import Failure

def dataset(kind,items):return dict(snapshot=dict(base_kind=kind,state='ready',created_for='analytics',fields=[dict(id=COLUMNS[k]) for k in (TOUCH if kind=='click' else PURCHASE)]),records=[dict(record_id=str(i),cells=[dict(field_id=COLUMNS[k],cell=dict(state='known',value=v) if v is not None else dict(state='unknown',value=None)) for k,v in row.items()]) for i,row in enumerate(items)])
class AttributionInputTests(unittest.TestCase):
 def setUp(self):
  self.t=dict(id='T1',instance='demo-a',personId='P1',at='2026-10-20T10:00:00Z',channel='google_ads',campaignId=None,analysisConsent=True);self.c=dict(id='C1',instance='demo-a',personId='P1',at='2026-10-23T10:00:00Z',orderId='O1',amountMinor=100,currency='USD',kind='purchase',confirmed=True,analysisConsent=True);self.rule=dict(name='Explicit fictional',currency='USD',lookback_days=30,time_zone='UTC',as_of='2026-10-31T00:00:00Z',confirmed_fictional_data=True);self.window=dict(start='2026-10-01T00:00:00Z',end='2026-10-30T00:00:00Z',time_zone='UTC',market='fictional')
 def calc(self,t=None,c=None):return compare(dataset('click',t if t is not None else [self.t]),dataset('conversion',c if c is not None else [self.c]),self.rule,self.window,['first','last','last_nondirect','linear','any_channel'])
 def test_duplicates_alias_and_same_order_conflict_are_not_extra_sales(self):
  v=self.calc(c=[self.c,copy.deepcopy(self.c),dict(self.c,id='ALIAS')]);self.assertEqual(v['baseCount'],1);self.assertEqual(v['duplicatesIgnored']['conversions'],2)
  v=self.calc(c=[self.c,dict(self.c,id='OTHER',amountMinor=101)]);self.assertEqual(v['baseCount'],0);self.assertEqual(v['rows'][0]['status'],'conflict')
 def test_cross_instance_and_unknown_identity_remain_unattributed(self):
  for patch in [dict(instance='other'),dict(personId=None)]:
   v=self.calc(c=[dict(self.c,**patch)]);self.assertEqual(v['baseMinor'],100);self.assertEqual(v['models'][0]['unattributedMinor'],100);self.assertEqual(v['models'][0]['attributedMinor'],0)
 def test_no_permission_unknown_and_end_boundary_are_not_zero_success(self):
  for patch,status in [(dict(analysisConsent=False),'no_permission'),(dict(confirmed=False),'unconfirmed'),(dict(amountMinor=None),'unknown'),(dict(at=self.window['end']),'outside_window'),(dict(kind='refund'),'not_purchase')]:
   v=self.calc(c=[dict(self.c,**patch)]);self.assertEqual(v['baseCount'],0);self.assertEqual(v['rows'][0]['status'],status)
 def test_conflicting_or_unknown_click_path_is_not_arbitrary_choice(self):
  for touches in [[self.t,dict(self.t,channel='email')],[dict(self.t,channel=None)],[dict(self.t,at=None)],[dict(self.t,analysisConsent=False)]]:
   v=self.calc(t=touches);self.assertEqual(v['rows'][0]['status'],'path_unknown');self.assertEqual(v['models'][0]['unattributedMinor'],100)
 def test_exact_ties_and_last_nondirect_preserve_integer_total(self):
  t=[self.t,dict(self.t,id='T2',channel='email'),dict(self.t,id='T3',channel='direct',at='2026-10-22T00:00:00Z')];v=self.calc(t=t);m={r['method']:r for r in v['models']};self.assertEqual([r['amountMinor'] for r in m['first']['allocations'][0]['credits']],[50,50]);self.assertEqual([r['amountMinor'] for r in m['last_nondirect']['allocations'][0]['credits']],[50,50]);self.assertEqual(m['last']['channels'][4]['amountMinor'],100)
 def test_lexical_csv_parser_never_changes_identity_or_money_units(self):
  c={k:(str(v).lower() if isinstance(v,bool) else str(v) if isinstance(v,int) else v) for k,v in self.c.items()};v=self.calc(c=[c]);self.assertEqual(v['baseMinor'],100)
  for patch in [dict(analysisConsent='yes'),dict(amountMinor='1.00'),dict(amountMinor='١٠٠')]:
   with self.assertRaises(Failure):self.calc(c=[dict(c,**patch)])
 def test_bounds_cannot_reach_known_component_parity_failures(self):
  for patch in [dict(personId='😀'*51),dict(amountMinor=10**22),dict(amountMinor=(2**53-1)//2500+1),dict(at='٢٠٢٦-10-23T10:00:00Z')]:
   with self.assertRaises(Failure):self.calc(c=[dict(self.c,**patch)])
  for value in ['٧',10**22,True]:
   self.rule['lookback_days']=value
   with self.assertRaises(Failure):self.calc()
