import unittest
from aiec.handoff_timing_spec import decide
class TimingSpecTests(unittest.TestCase):
 def d(self,**kw):
  p=dict(complexity='no_trigger_observed',human='absent',urgency='absent',purchase_followup=False,emotion='neutral',consumer_turns=1,ownership='assistant',lifecycle='active');p.update(kw);return decide(**p)
 def test_purchase_only_is_later_prevents_early_handoff(self):self.assertEqual(self.d(purchase_followup=True)['decision'],'later')
 def test_explicit_human_request_is_now_even_with_unknown_emotion_prevents_late_handoff(self):self.assertEqual(self.d(human='affirmed',emotion='unknown')['decision'],'now')
 def test_repeated_complex_negative_candidate_uses_explicit_threshold(self):
  self.assertEqual(self.d(complexity='review_handoff',emotion='angry',consumer_turns=2)['decision'],'now');self.assertEqual(self.d(complexity='review_handoff',emotion='angry',consumer_turns=1)['decision'],'unknown');self.assertEqual(self.d(complexity='review_handoff',emotion='angry',consumer_turns=2,escalate_negative=False)['decision'],'unknown')
 def test_negated_human_request_not_overwritten_by_old_or_model_cue(self):
  self.assertEqual(self.d(human='negated',complexity='suggest_handoff',emotion='angry')['decision'],'unknown');self.assertEqual(self.d(human='negated')['decision'],'not_required')
 def test_human_owned_or_closed_does_not_duplicate_transfer(self):
  for v in [dict(ownership='human'),dict(lifecycle='closed')]:self.assertEqual(self.d(human='affirmed',**v)['decision'],'not_required')
 def test_unknown_not_neutral_and_no_trigger_not_global_promise(self):
  self.assertEqual(self.d(emotion='mixed')['decision'],'unknown');self.assertEqual(self.d()['decision'],'not_required');self.assertFalse(self.d()['automatic_handoff'])

 def test_unknown_ownership_cannot_be_treated_as_already_human(self):
  from aiec.store import Failure
  with self.assertRaises(Failure):self.d(ownership='unknown')

 def test_model_negative_conflict_with_explicit_denial_stays_unknown(self):
  self.assertEqual(self.d(complexity='review_handoff',emotion='angry',consumer_turns=2,negative_conflict=True)['decision'],'unknown');self.assertEqual(self.d(human='affirmed',emotion='angry',negative_conflict=True)['decision'],'now')

class HandoffContractOwnershipTests(unittest.TestCase):
 def test_real_pending_failure_states_do_not_trigger_duplicate_timing(self):
  from aiec.handoff_timing_spec import decide
  for ownership in ['transfer_requested','transfer_failed']:
   self.assertEqual(decide('suggest_handoff','affirmed','affirmed',False,'angry',1,ownership,'active')['decision'],'not_required')
