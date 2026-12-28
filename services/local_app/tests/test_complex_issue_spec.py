"""Independent source/negation/history examples; no neural inference."""
import unittest
from aiec.complex_issue_spec import assess
from aiec.store import Failure


def message(text,identifier='latest',sender='consumer',visibility='public'):return dict(id=identifier,text=text,sender=sender,visibility=visibility)
def frames(**values):return [dict(kind=k,candidate=values.get(k,False)) for k in ['question','ellipsis','changed_constraint','missing_information']]
def run(text,**kw):return assess([message(text)],frames(),[],'unknown',None,**kw)


class ComplexIssueSpecTests(unittest.TestCase):
    def test_latest_public_consumer_only_and_independent_reasons(self):
        rows=[message('Need a human urgently.','old'),message('I am angry and need a human.','agent','agent'),message('URGENT human agent','note','agent','internal'),message('No need for a human. This is not urgent.')];v=assess(rows,frames(),[],'unknown',None);self.assertEqual(v['label'],'no_trigger_observed');self.assertEqual(v['latest_message_id'],'latest');self.assertEqual(v['excluded_message_ids'],['note']);self.assertEqual(v['factors']['human']['literal_state'],'negated');self.assertEqual(v['factors']['urgency']['literal_state'],'negated');self.assertFalse(v['actual_handoff'])
    def test_negation_is_scoped_by_category_and_later_explicit_change(self):
        v=run('Not urgent. I need a human.');self.assertEqual(v['label'],'suggest_handoff');self.assertEqual(v['factors']['urgency']['literal_state'],'negated');self.assertEqual(v['factors']['human']['literal_state'],'affirmed')
        self.assertEqual(run('I need a human; actually I do not need a human.')['label'],'no_trigger_observed');self.assertEqual(run('I do not need a human; actually I need a human.')['label'],'suggest_handoff')
    def test_quotes_and_code_are_not_requests_unicode_spans_are_exact(self):
        v=run('Product title "urgent human agent". Example: `need a human`.');self.assertEqual(v['label'],'no_trigger_observed');self.assertTrue(v['excluded_quote_ranges']);v=run('😀需要人工');signal=next(x for x in v['literal_signals'] if x['category']=='human');self.assertEqual(signal['position'],dict(start=2,end=6,offset_unit='utf16_code_unit'));self.assertEqual(signal['text'],'需要人工')
    def test_semantic_complexity_and_question_alone_have_different_meaning(self):
        self.assertEqual(assess([message('What is the price?')],frames(question=True),[],'neutral',[])['label'],'no_trigger_observed');v=assess([message('What about the other one?')],frames(ellipsis=True,missing_information=True),[],'neutral',[]);self.assertEqual(v['label'],'review_handoff');self.assertTrue(v['factors']['complexity']['semantic_candidate']);v=assess([message('What about that?')],frames(),[dict(kind='reference',state='ambiguous')],'neutral',[]);self.assertEqual(v['label'],'review_handoff')
    def test_model_negative_conflict_unknown_and_mixed_are_not_verified_emotion(self):
        for label in ['unknown','mixed']:
            v=assess([message('Please check this.')],frames(),[],label,None);self.assertEqual(v['factors']['negative']['state'],'unknown');self.assertFalse(v['verified_emotional_state'])
        v=assess([message('I am not angry.')],frames(),[],'angry',[]);self.assertEqual(v['factors']['negative']['state'],'model_literal_conflict');self.assertEqual(v['label'],'review_handoff');self.assertTrue(any('冲突' in x for x in v['reasons']));self.assertFalse(v['model_quality_pass'])
    def test_bounded_local_transition_history_is_not_real_consumer_outcome(self):
        unknown=assess([message('Please check this.')],frames(),[],'neutral',None);empty=assess([message('Please check this.')],frames(),[],'neutral',[]);self.assertIsNone(unknown['factors']['history']['local_request_count']);self.assertEqual(empty['factors']['history']['local_request_count'],0);v=assess([message('Still need assistance.')],frames(),[],'neutral',['request_handoff','accept_handoff','request_handoff']);self.assertEqual(v['label'],'review_handoff');self.assertEqual(v['factors']['history']['local_request_count'],2);self.assertFalse(v['real_consumer_history_verified']);self.assertFalse(v['actual_handoff'])
    def test_invalid_or_excessive_input_fails_without_prefix_selection(self):
        for rows,fs in [([],frames()),([message('text'),message('duplicate')],frames()),([message('text')],frames()+[dict(kind='question',candidate=True)]),([message('x'*65537)],frames())]:
            with self.assertRaises(Failure):assess(rows,fs,[],'unknown',None)
        with self.assertRaises(Failure):run('urgent '*101)

if __name__=='__main__':unittest.main()
