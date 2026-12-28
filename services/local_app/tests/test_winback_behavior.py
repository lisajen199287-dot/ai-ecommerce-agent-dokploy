"""Hand-oracle activity/cutoff tests, independent of neural selection or labels."""
import copy,unittest
from aiec.store import Failure
from aiec.winback_behavior import observations,features,FIELDS

class WinbackBehaviorTests(unittest.TestCase):
 def setUp(self):
  self.scope=dict(start='2026-10-01T00:00:00Z',end='2026-11-01T00:00:00Z',time_zone='UTC',market='explicit-fictional')
  self.policy=dict(behavior_namespace='SIM-A',behavior_fields={k:k for k in FIELDS},behavior_coverage='complete',activity_kinds=['product_view','purchase'],inactive_days=14,priority_days=30,consumer_bindings=[dict(profile_record_id=p,consumer_id=p,analysis_consent=True,marketing_consent=True) for p in ['P1','P2','P3']]);self.profile=dict(records=[dict(record_id=p) for p in ['P1','P2','P3']])
 def event(self,id,person,day,**kw):
  at='2026-10-'+day+'T00:00:00Z';return dict(namespace='SIM-A',event_id=id,consumer_id=person,occurred_at=at,recorded_at=at,kind='product_view',confirmed=True,analysis_consent=True,marketing_consent=True,**kw)
 def dataset(self,rows):return dict(snapshot=dict(base_kind='behavior',created_for='analytics',state='ready',version=dict(id='fixture-version',revision=1,sha256='fixture-sha'),fields=[dict(id=k) for k in FIELDS]),records=[dict(record_id=str(i),cells=[dict(field_id=k,cell=dict(state='known' if row.get(k) is not None else 'unknown',value=row.get(k))) for k in FIELDS]) for i,row in enumerate(rows)])
 def analyze(self,rows,policy=None,source=None):
  p=policy or self.policy;o=observations(source or self.dataset(rows),p,self.scope);return o,features(o,self.profile,p)
 def test_known_tiers_exact_thresholds_and_reasons_preserve_observed_basis(self):
  o,rows=self.analyze([self.event('E1','P1','02'),self.event('E2','P2','18'),self.event('E3','P3','31')]);self.assertEqual([v['tier'] for v in rows],['high','medium','not_candidate']);self.assertEqual([v['idle_days_floor'] for v in rows],[30,14,1]);self.assertTrue(all(v['churn_probability']=='unknown' and not v['rule_calibrated'] and v['contact_execution']=='not_submitted' for v in rows));self.assertEqual(rows[0]['event_ids'],['E1']);self.assertEqual(o['cutoff'],self.scope['end'])
 def test_postcutoff_and_late_recorded_facts_never_poison_prior_id_or_permissions(self):
  before=self.event('E1','P1','02');future=dict(before,occurred_at='2026-11-01T00:00:00Z',recorded_at='2026-11-01T00:00:00Z',marketing_consent=False,analysis_consent=False,consumer_id=None);late=dict(before,occurred_at='2026-10-31T00:00:00Z',recorded_at='2026-11-02T00:00:00Z',marketing_consent=False);o,rows=self.analyze([before,future,late]);self.assertEqual(rows[0]['tier'],'high');self.assertEqual(rows[0]['marketing_state'],'declared_true_for_fictional_evaluation_only');self.assertEqual(len(o['events']),1);self.assertEqual(len(o['excluded']),2);self.assertEqual(o['uncertain_consumers'],[]);self.assertFalse(o['all_consumers_uncertain'])
 def test_duplicate_once_and_conflicting_ids_isolate_all_affected_people(self):
  a=self.event('E1','P1','02');o,r=self.analyze([a,a]);self.assertEqual(r[0]['tier'],'high');self.assertEqual(len(o['events']),1);self.assertEqual(len(o['exact_duplicate_events']),1);o,r=self.analyze([a,dict(a,consumer_id='P2')]);self.assertEqual(o['uncertain_consumers'],['P1','P2']);self.assertEqual(r[0]['tier'],'unknown');self.assertEqual(r[1]['tier'],'unknown')
 def test_missing_history_coverage_or_binding_permission_does_not_mean_churn(self):
  o,r=self.analyze([]);self.assertTrue(all(v['tier']=='unknown' and v['last_seen'] is None for v in r));p=dict(self.policy,behavior_coverage='partial');_,r=self.analyze([self.event('E1','P1','02')],p);self.assertEqual(r[0]['tier'],'unknown');p=copy.deepcopy(self.policy);p['consumer_bindings'][0]['analysis_consent']=False;_,r=self.analyze([self.event('E1','P1','02')],p);self.assertEqual(r[0]['tier'],'unknown');s=self.dataset([self.event('E1','P1','02')]);s['snapshot']['state']='partial';_,r=self.analyze([],source=s);self.assertEqual(r[0]['tier'],'unknown')
 def test_unknown_time_identity_confirmation_or_consent_keeps_unknown(self):
  base=self.event('E1','P1','02')
  for patch in [dict(occurred_at=None),dict(recorded_at=None),dict(recorded_at='2026-10-01T00:00:00Z'),dict(confirmed=None),dict(analysis_consent=None),dict(consumer_id=None),dict(namespace=None),dict(event_id=None),dict(kind=None)]:
   with self.subTest(patch=patch):
    o,r=self.analyze([base,dict(base,event_id='E2')|patch]);self.assertEqual(r[0]['tier'],'unknown')
 def test_other_namespace_pre_window_and_unconfirmed_activity_not_used(self):
  base=self.event('E1','P1','02');rows=[base,dict(base,namespace='OTHER',event_id='E2',occurred_at='2026-10-31T00:00:00Z'),dict(base,event_id='E3',occurred_at='2026-09-30T00:00:00Z',recorded_at='2026-09-30T00:00:00Z'),dict(base,event_id='E4',kind='purchase',confirmed=False),dict(base,event_id='E5',kind='admin')];o,r=self.analyze(rows);self.assertEqual(r[0]['tier'],'high');self.assertEqual(len(o['events']),1);self.assertEqual(len(o['excluded']),4);self.assertEqual(o['uncertain_consumers'],[])
 def test_optout_unknown_and_declared_marketing_consent_are_separate_from_risk(self):
  a=self.event('E1','P1','02');_,r=self.analyze([dict(a,marketing_consent=False)]);self.assertEqual((r[0]['tier'],r[0]['marketing_state']),('high','opted_out'));_,r=self.analyze([dict(a,marketing_consent=None)]);self.assertEqual(r[0]['marketing_state'],'unknown');p=copy.deepcopy(self.policy);p['consumer_bindings'][0]['marketing_consent']=False;_,r=self.analyze([a],p);self.assertEqual(r[0]['marketing_state'],'opted_out');_,r=self.analyze([a,dict(a,event_id='E2',occurred_at='2026-10-03T00:00:00Z',recorded_at='2026-10-03T00:00:00Z',marketing_consent=False)]);self.assertEqual(r[0]['marketing_state'],'opted_out')
 def test_submicrosecond_threshold_and_equivalent_offset_remain_exact(self):
  p=dict(self.policy,inactive_days=1,priority_days=2);a=self.event('E1','P1','31');_,r=self.analyze([dict(a,occurred_at='2026-10-31T00:00:00.000000000001Z',recorded_at='2026-10-31T00:00:01Z')],p);self.assertEqual(r[0]['tier'],'not_candidate');_,r=self.analyze([dict(a,occurred_at='2026-10-31T08:00:00+08:00')],p);self.assertEqual((r[0]['tier'],r[0]['idle_days_floor']),('medium',1))
 def test_mapping_grain_and_whole_source_bound_fail_explicitly(self):
  s=self.dataset([self.event('E1','P1','02')]);bad=copy.deepcopy(self.policy);bad['behavior_fields']['kind']='missing'
  with self.assertRaises(Failure):self.analyze([],bad,s)
  s['records']*=501
  with self.assertRaises(Failure) as e:self.analyze([],source=s)
  self.assertEqual(e.exception.status,413)
  p=copy.deepcopy(self.policy);p['consumer_bindings'][1]['consumer_id']='P1'
  with self.assertRaises(Failure):self.analyze([],p)

if __name__=='__main__':unittest.main()
