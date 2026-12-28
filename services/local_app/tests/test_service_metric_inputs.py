import copy,unittest
from aiec.service_metric_inputs import aggregate,declared_record
from aiec.store import Failure
class ServiceMetricInputTests(unittest.TestCase):
 def setUp(self):
  self.r=dict(id='C1',channel='owned-fixture',subject='Explicit fictional',conversationId='C1',source='fictional_fixture',initialStatus='open',messages=[dict(id='Q',actor='consumer',visibility='public',delivery='confirmed',at='2026-10-29T10:00:00Z',text='Question'),dict(id='A',actor='assistant',visibility='public',delivery='confirmed',at='2026-10-29T10:02:00Z',text='Reply')],statuses=[dict(id='S',version=1,at='2026-10-29T11:00:00Z',status='resolved',note='Declared resolved')],ratings=[dict(id='R',version=1,at='2026-10-29T12:00:00Z',respondent='consumer',value='positive',note='Explicit synthetic survey')]);self.window=dict(start='2026-10-29T00:00:00Z',end='2026-10-30T00:00:00Z',time_zone='UTC',market='declared-fictional');self.at='2026-10-31T00:00:00Z'
 def calc(self,records=None):return aggregate([self.r] if records is None else records,self.window,self.at)['snapshot']
 def test_hand_calculated_volume_resolution_response_and_satisfaction(self):
  v=self.calc()['metrics'];self.assertEqual((v['volume'],v['resolved'],v['resolutionRate'],v['responseSamples'],v['responseMeanSeconds'],v['csat']),(1,1,1,1,120,1))
 def test_empty_queue_and_unknowns_are_not_zero_rates(self):
  v=self.calc([])['metrics'];self.assertEqual(v['volume'],0);self.assertIsNone(v['resolutionRate']);self.assertIsNone(v['responseMeanSeconds']);self.assertIsNone(v['csat']);self.r.update(initialStatus='unknown',statuses=[],ratings=[]);v=self.calc()['metrics'];self.assertIsNone(v['resolutionRate']);self.assertIsNone(v['csat'])
 def test_first_unknown_public_reply_never_uses_later_reply(self):
  self.r['messages'].insert(1,dict(self.r['messages'][1],id='FIRST',at=None));v=self.calc()['metrics'];self.assertEqual(v['responseSamples'],0);self.assertIsNone(v['responseMeanSeconds'])
 def test_internal_draft_and_unconfirmed_replies_are_not_responses(self):
  for patch in [dict(visibility='internal'),dict(delivery='draft'),dict(delivery='unknown'),dict(delivery='failed')]:
   self.r['messages'][1].update(visibility='public',delivery='confirmed');self.r['messages'][1].update(patch);self.assertEqual(self.calc()['metrics']['responseSamples'],0)
 def test_reopen_and_rating_withdrawal_use_latest_versions(self):
  self.r['statuses'].append(dict(self.r['statuses'][0],id='S2',version=2,status='open'));self.r['ratings'].append(dict(self.r['ratings'][0],id='R2',version=2,value='withdrawn'));v=self.calc()['metrics'];self.assertEqual(v['resolutionRate'],0);self.assertEqual(v['rated'],0);self.assertIsNone(v['csat'])
 def test_parity_failures_cannot_enter_product_domain(self):
  for patch in [dict(version=10**22),dict(version=True),dict(at='٢٠٢٦-10-29T11:00:00Z')]:
   r=copy.deepcopy(self.r);r['statuses'][0].update(patch)
   with self.assertRaises(Failure):self.calc([r])
  r=dict(self.r,**{'9':'nine','2':'two'})
  with self.assertRaises(Failure):self.calc([r])
  self.window['start']='٢٠٢٦-10-29T00:00:00Z'
  with self.assertRaises(Failure):self.calc()
 def test_duplicate_conflict_and_window_end_are_explicit(self):
  v=self.calc([self.r,copy.deepcopy(self.r)]);self.assertEqual(v['metrics']['volume'],1);self.assertEqual(v['rows'][0]['duplicateCount'],1);r=dict(self.r,subject='Conflicting subject');v=self.calc([self.r,r]);self.assertEqual(v['metrics']['volume'],0);self.assertTrue(v['rows'][0]['conflictingRecords'])
  self.r['messages'][0]['at']=self.window['end'];self.assertEqual(self.calc()['metrics']['volume'],0)
 def test_declared_json_duplicate_keys_and_nonfinite_versions_are_rejected(self):
  import json
  text=json.dumps(self.r);duplicate=text.replace('"initialStatus": "open"','"initialStatus": "unknown", "initialStatus": "open"')
  with self.assertRaises(Failure):declared_record(duplicate)
  with self.assertRaises(Failure):declared_record(text.replace('"version": 1','"version": NaN'))
