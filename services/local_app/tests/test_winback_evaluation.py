"""Independent hand-oracle holdout diagnostics and outcome availability."""
import copy,unittest
from aiec.winback_evaluation import evaluate,FIELDS

class WinbackEvaluationTests(unittest.TestCase):
 def setUp(self):
  self.scope=dict(start='2026-10-01T00:00:00Z',end='2026-10-22T00:00:00Z');self.policy=dict(label_fields={k:k for k in FIELDS},behavior_namespace='SIM-A',evaluation_horizon_days=7);self.features=[dict(declared_consumer_id=p,tier=t) for p,t in [('P1','high'),('P2','medium'),('P3','not_candidate'),('P4','not_candidate'),('P5','unknown')]]
 def label(self,person,churned,**patch):return dict(namespace='SIM-A',consumer_id=person,as_of=self.scope['end'],observed_until='2026-10-29T00:00:00Z',recorded_at='2026-10-30T00:00:00Z',churned=churned,confirmed=True,partition='holdout')|patch
 def dataset(self,rows):return dict(snapshot=dict(base_kind='feedback',created_for='analytics',state='ready',version=dict(id='label-fixture'),provenance=dict(as_of='2026-11-01T00:00:00Z'),fields=[dict(id=k) for k in FIELDS]),records=[dict(record_id=str(i),cells=[dict(field_id=k,cell=dict(state='known' if v.get(k) is not None else 'unknown',value=v.get(k))) for k in FIELDS]) for i,v in enumerate(rows)])
 def test_four_confusion_cells_exact_ratios_and_no_feature_mutation(self):
  before=copy.deepcopy(self.features);v=evaluate(self.dataset([self.label('P1',True),self.label('P2',False),self.label('P3',True),self.label('P4',False)]),self.policy,self.scope,self.features);self.assertEqual(v['counts'],dict(true_positive=1,false_positive=1,false_negative=1,true_negative=1));self.assertEqual([v[k]['value'] for k in ['precision','recall','accuracy']],['1/2','1/2','1/2']);self.assertEqual(self.features,before);self.assertFalse(v['training']);self.assertFalse(v['threshold_tuning']);self.assertFalse(v['outcomes_used_in_features'])
 def test_calibration_rows_not_used_and_duplicate_labels_once(self):
  a=self.label('P1',True);v=evaluate(self.dataset([a,a,self.label('P2',False,partition='calibration')]),self.policy,self.scope,self.features);self.assertEqual(v['counts']['true_positive'],1);self.assertEqual(len(v['used']),1);self.assertEqual(len(v['duplicate_labels']),1);self.assertEqual(len(v['excluded']),1)
 def test_conflicting_unconfirmed_unknown_identity_and_scope_labels_are_excluded(self):
  rows=[self.label('P1',True),self.label('P1',False),self.label('P2',True,confirmed=False),self.label('P3',None),self.label('P4',True,namespace='OTHER'),self.label(None,True)];v=evaluate(self.dataset(rows),self.policy,self.scope,self.features);self.assertEqual(v['used'],[]);self.assertEqual(v['precision']['state'],'unknown');self.assertIsNone(v['accuracy']['value']);self.assertEqual(len(v['excluded']),5)
 def test_horizon_recording_and_source_availability_are_independent_from_cutoff_features(self):
  rows=[self.label('P1',True,observed_until='2026-10-28T23:59:59Z'),self.label('P2',True,recorded_at='2026-10-28T00:00:00Z'),self.label('P3',True,recorded_at='2026-11-02T00:00:00Z'),self.label('P4',True,as_of='2026-10-23T00:00:00Z')];v=evaluate(self.dataset(rows),self.policy,self.scope,self.features);self.assertEqual(v['used'],[]);self.assertEqual(len(v['excluded']),4);s=self.dataset([self.label('P1',True)]);del s['snapshot']['provenance'];v=evaluate(s,self.policy,self.scope,self.features);self.assertIsNone(v['accuracy']['value'])
 def test_unknown_risk_never_becomes_false_negative_and_offset_cutoff_matches(self):
  v=evaluate(self.dataset([self.label('P5',True),self.label('P1',True,as_of='2026-10-22T08:00:00+08:00')]),self.policy,self.scope,self.features);self.assertEqual(v['counts']['true_positive'],1);self.assertEqual(v['counts']['false_negative'],0);self.assertEqual(v['recall']['value'],'1');self.assertEqual(len(v['excluded']),1)

if __name__=='__main__':unittest.main()
