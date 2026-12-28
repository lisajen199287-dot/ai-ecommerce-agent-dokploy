"""Independent fixed-set examples; no neural runtime or model optimization."""
import copy
import unittest
from aiec.recommendation_update_spec import observations
from aiec.store import Failure


def label(product,rating):return dict(product_id=product,rating=rating,source='operator_review')
def event(identifier,product,kind='view',view=None,inside=True):return dict(id=identifier,product_id=product,kind=kind,source='operator_action',view_id=view,in_window=inside)


class RecommendationUpdateSpecTests(unittest.TestCase):
    def metric(self,value,key):return next(v for v in value['metrics'] if v['key']==key)
    def test_same_confirmed_pool_compares_exclusion_without_fitting_a_model(self):
        labels=[label('wrong','irrelevant'),label('target','relevant'),label('unknown','unrated')];pool=['wrong','target','unknown'];baseline=observations(pool,pool,labels,[],1);candidate=observations(['target','unknown'],pool,labels,[],1);self.assertEqual(self.metric(baseline,'operator_rated_precision_at_k')['value'],dict(state='known',value=0.0));self.assertEqual(self.metric(candidate,'operator_rated_precision_at_k')['value'],dict(state='known',value=1.0));self.assertEqual(candidate['known_relevant_pool_product_ids'],baseline['known_relevant_pool_product_ids']);self.assertFalse(candidate['model_quality_pass']);self.assertFalse(candidate['automatic_activation'])
    def test_unrated_missing_and_empty_candidates_never_create_zero_ratios(self):
        value=observations(['a','b'],['a','b'],[label('a','unrated')],[],2);precision=self.metric(value,'operator_rated_precision_at_k');self.assertEqual(precision['denominator'],0);self.assertIsNone(precision['value']['value']);self.assertEqual(precision['value']['state'],'unknown');self.assertEqual(self.metric(value,'operator_unrated_or_missing_shown_count')['value']['value'],2);self.assertEqual(self.metric(value,'operator_missing_label_shown_count')['value']['value'],1);self.assertEqual(self.metric(value,'operator_label_coverage_at_k')['value'],dict(state='known',value=0.0));empty=observations([],['a'],[label('a','relevant')],[],1);self.assertEqual(self.metric(empty,'operator_label_coverage_at_k')['value']['state'],'unknown');self.assertEqual(self.metric(empty,'operator_confirmed_recall_at_k')['value'],dict(state='known',value=0.0))
    def test_operator_view_selection_pairs_are_separate_from_consumers(self):
        events=[event('v1','a'),event('s1','a','select','v1'),event('v2','b')];value=observations(['a','b'],['a','b'],[],events,1);self.assertEqual(self.metric(value,'operator_view_count')['value']['value'],1);self.assertEqual(self.metric(value,'operator_matched_selection_rate')['value'],dict(state='known',value=1.0));self.assertEqual(self.metric(value,'consumer_conversion_rate')['value']['state'],'not_applicable');self.assertIsNone(self.metric(value,'consumer_conversion_rate')['denominator'])
    def test_selection_with_parent_outside_window_does_not_borrow_a_denominator(self):
        value=observations(['a'],['a'],[],[event('v','a',inside=False),event('s','a','select','v')],1);self.assertEqual(self.metric(value,'operator_selection_count')['value']['value'],1);self.assertEqual(self.metric(value,'operator_selection_parent_outside_window_count')['value']['value'],1);self.assertEqual(self.metric(value,'operator_matched_selection_rate')['value']['state'],'unknown')
    def test_unknown_product_duplicate_feedback_or_consumer_claim_is_rejected(self):
        for labels in [[label('other','relevant')],[label('a','relevant'),label('a','irrelevant')],[dict(label('a','relevant'),source='real_consumer')]]:
            with self.assertRaises(Failure):observations(['a'],['a'],labels,[],1)
        for args in [(['a','a'],['a'],[],[],1),(['a'],['a'],[],[],True)]:
            with self.assertRaises(Failure):observations(*args)
    def test_selection_cannot_invent_cross_product_or_duplicate_exposure(self):
        for events in [[event('s','a','select','missing')],[event('v','b'),event('s','a','select','v')],[event('v','a'),event('s','a','select','v'),event('s2','a','select','v')],[event('v','a'),event('v','a')]]:
            with self.assertRaises(Failure):observations(['a'],['a','b'],[],events,1)
