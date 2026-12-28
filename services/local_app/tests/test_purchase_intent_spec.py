import unittest
from aiec.purchase_intent_spec import assess,DEFAULT_TERMS

def message(text,sender='consumer',visibility='public',identifier='m1'):return dict(id=identifier,text=text,sender=sender,visibility=visibility)
class PurchaseIntentSpecTests(unittest.TestCase):
 def run_case(self,text,labels=None,frames=None):return assess([message(text)],labels or ['purchase'],frames or [],DEFAULT_TERMS)
 def test_direct_buy_with_model_is_priority_followup_and_exact_unicode_quote(self):
  v=self.run_case('😀 I want to buy this phone stand.');self.assertEqual(v['label'],'priority_follow_up_candidate');self.assertTrue(v['follow_up_candidate']);s=v['literal_signals'][0];self.assertEqual('😀 I want to buy this phone stand.'.encode('utf-16-le')[s['position']['start']*2:s['position']['end']*2].decode('utf-16-le'),'want to buy')
 def test_negation_overrides_model_and_previous_buy(self):
  v=assess([message('I want to buy.',identifier='old'),message("I don't want to buy now.")],['purchase'],[],DEFAULT_TERMS);self.assertFalse(v['follow_up_candidate']);self.assertEqual(v['label'],'no_current_purchase_trigger')
 def test_quotes_internal_and_agent_do_not_trigger(self):
  v=assess([message('I want to buy.','agent',identifier='a'),message('我要购买。',visibility='internal',identifier='i'),message('He said "I want to buy"; I am asking about returns.')],['complaint'],[],DEFAULT_TERMS);self.assertFalse(v['follow_up_candidate']);self.assertEqual(v['literal_signals'],[])
 def test_conditional_and_historical_require_review(self):
  for s in ['If available I want to buy.','Maybe I want to buy.','已经下单了，问一下物流。']:
   v=self.run_case(s);self.assertFalse(v['follow_up_candidate']);self.assertTrue(v['qualifiers'])
 def test_model_literal_disagreement_and_semantic_gap_not_high_probability(self):
  for labels,frames in [(['query'],[]),(['purchase'],[dict(kind='missing_information',candidate=True)])]:self.assertEqual(self.run_case('I want to buy.',labels,frames)['label'],'review_purchase_signal')
 def test_unknown_and_absence_not_low_intent(self):
  self.assertEqual(self.run_case('Please clarify.', ['unknown'])['label'],'unknown_purchase_intent');self.assertEqual(self.run_case('Please clarify.',['query'])['label'],'no_purchase_trigger_observed')
 def test_rules_configurable_no_regex_execution(self):
  v=assess([message('Ready for checkout')],['purchase'],[],['Ready for checkout']);self.assertTrue(v['follow_up_candidate']);self.assertFalse(assess([message('buy')],['query'],[],['.*'])['follow_up_candidate'])

 def test_explicit_negative_and_only_quoted_model_positive_do_not_propose_followup(self):
  for s in ["I won't buy.",'I am not going to buy.','我不购买。','我不买。','我不会下单。','"I want to buy."','I already bought yesterday.']:
   self.assertFalse(self.run_case(s)['follow_up_candidate'],s)
