"""Original013 public API with actual001/004 producers and an explicit neural double."""
import copy,json,unittest
from unittest.mock import patch
import test_launch as launch_fixture
import test_repurchase as source_fixture
from aiec.store import Failure,digest
from aiec.winback_behavior import FIELDS as BFIELDS
from aiec.winback_evaluation import FIELDS as LFIELDS
from aiec.winback_inputs import parse

class WinbackTests(unittest.TestCase):
 get=launch_fixture.LaunchTests.get
 post=launch_fixture.LaunchTests.post
 dataset=source_fixture.RepurchaseTests.dataset
 def policy_for(self,d):return self.post(self.base+'/business-policies',dict(name='Explicit fictional source policy013',purpose='analytics',definition=d))['definition']['version']
 def setUp(self):
  launch_fixture.LaunchTests.setUp(self);self.local='/local/workspaces/'+self.w+'/winback';self.window=dict(start='2026-10-01T00:00:00Z',end='2026-10-22T00:00:00Z',time_zone='UTC',market='explicit-fictional-market');self.good='{"cohort_ids":["U1","U2"],"followup_ids":["F1"],"channel_ids":["C1","C2"]}';self.worker.copy_transport=launch_fixture.ModelDouble(self.good)
  def event(id,person,day,marketing=True):
   at='2026-10-'+day+'T00:00:00Z';return dict(row_id=id,namespace='SIM-013',event_id=id,consumer_id=person,occurred_at=at,recorded_at=at,kind='product_view',confirmed=True,analysis_consent=True,marketing_consent=marketing)
  self.behavior_rows=[event('E1','P1','01'),event('E2','P2','10',False),event('E3','P3','21')];self.behavior=self.dataset('behavior',self.behavior_rows)
  self.label_rows=[dict(row_id=p,namespace='SIM-013',consumer_id=p,as_of=self.window['end'],observed_until='2026-10-29T00:00:00Z',recorded_at='2026-10-30T00:00:00Z',churned=churned,confirmed=True,partition='holdout') for p,churned in [('P1',True),('P2',False),('P3',False)]];self.labels=self.dataset('feedback',self.label_rows)
  with self.store.connection() as db:profile=self.store.object(db,self.w,self.profile['id'],'dataset')[0]
  self.assertEqual(len(profile['records']),3);bindings=[dict(profile_record_id=r['record_id'],consumer_id='P'+str(i+1),analysis_consent=True,marketing_consent=True) for i,r in enumerate(profile['records'])]
  self.policy_definition=dict(kind='winback_strategy',product_version=self.product['version'],profile_version=self.profile,behavior_version=self.behavior,labels_version=self.labels,window=self.window,behavior_namespace='SIM-013',behavior_fields={k:k for k in BFIELDS},label_fields={k:k for k in LFIELDS},behavior_coverage='complete',coverage_note='Complete explicitly fictional merchant activity sample only',activity_kinds=['product_view','purchase'],inactive_days=7,priority_days=14,evaluation_horizon_days=7,consumer_bindings=bindings,channels=[dict(id='sms',kind='sms',availability='unknown',readiness_basis='No approved provider',assumptions='Local fictional research only'),dict(id='push',kind='app_push',availability='not_ready',readiness_basis='No push account or device',assumptions='No readiness or permission grant')],benefits=[dict(id='membership',label='Declared membership benefit',kind='member_benefit',content='Explicit hypothetical membership benefit for source review',currency='USD',maximum_cost_minor=500,assumptions='Terms/cost/permission unverified,no issuance')],confirmed_fictional_identity=True,assumptions='Explicit fictional identity/activity/labels,local evaluation only');self.policy=self.policy_for(self.policy_definition);self.payload=dict(product_version=self.product['version'],profile_version=self.profile,evidence_versions=[self.behavior,self.labels],window=self.window,policy_version=self.policy,model_version=self.get(self.local+'/setup')['model_version'],calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/strategies/winback',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def manual(self,expected=None):return dict(expected_version=expected,reason='Independent source-bound manual hypothesis',confirmed_manual_hypothesis=True,recommendations=[dict(category=k,text='Manual '+k+' review proposal',basis_ids=[self.product['version']['id'],self.behavior['id']]) for k in ['cohort','followup','premises']])
 def test_original202_complete_risklist_three_categories_independent_holdout_and_ledger(self):
  j,v=self.complete();a=v['analysis'];self.assertEqual([r['tier'] for r in a['cohort']],['high','medium','not_candidate']);self.assertEqual(a['cohort'][1]['marketing_state'],'opted_out');self.assertEqual([r['category'] for r in a['recommendations']],['cohort','followup','premises']);self.assertTrue(all(r['declared_consumer_id']=='P1' and r['execution_state']=='not_submitted' for r in a['recommendations'][1]['candidate']));self.assertEqual(a['independent_holdout']['precision']['value'],'1/2');self.assertEqual(a['independent_holdout']['accuracy']['value'],'2/3');self.assertEqual(self.worker.copy_transport.calls,1);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);raw=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),v['artifact']['version']['sha256']);self.assertEqual(raw.json()['source_producers']['behavior']['operation_id'],'registerDataset');text=v['ledger']['model_input'];self.assertNotIn('2026-10-30',text);self.assertNotIn('confirmed_label',text);self.assertNotIn('independent_holdout',text);self.assertIn(self.product['title'],text)
 def test_changed_independent_labels_never_change_current_features_options_or_model_context(self):
  _,old=self.complete();labels=self.dataset('feedback',[dict(r,churned=not r['churned']) for r in self.label_rows]);pd=dict(self.policy_definition,labels_version=labels);self.payload=dict(self.payload,policy_version=self.policy_for(pd),evidence_versions=[self.behavior,labels]);_,new=self.complete();self.assertEqual(old['analysis']['cohort'],new['analysis']['cohort']);self.assertEqual(old['ledger']['model_input'],new['ledger']['model_input']);self.assertEqual(old['ledger']['options'],new['ledger']['options']);self.assertNotEqual(old['analysis']['independent_holdout']['counts'],new['analysis']['independent_holdout']['counts'])
 def test_future_and_late_behavior_cannot_change_current_neural_features_or_tiers(self):
  _,old=self.complete();base=self.behavior_rows[0];future=dict(base,row_id='future',occurred_at='2026-10-22T00:00:00Z',recorded_at='2026-10-22T00:00:00Z',consumer_id=None,analysis_consent=False,marketing_consent=False);late=dict(base,row_id='late',occurred_at='2026-10-21T00:00:00Z',recorded_at='2026-10-23T00:00:00Z',marketing_consent=False);behavior=self.dataset('behavior',self.behavior_rows+[future,late]);pd=dict(self.policy_definition,behavior_version=behavior);self.payload=dict(self.payload,policy_version=self.policy_for(pd),evidence_versions=[behavior,self.labels]);_,new=self.complete();self.assertEqual(old['analysis']['cohort'],new['analysis']['cohort']);self.assertEqual(old['ledger']['model_input'],new['ledger']['model_input']);self.assertEqual(len(new['analysis']['observations']['excluded']),2)
 def test_partial_coverage_or_optout_does_not_create_contact_candidates(self):
  pd=dict(self.policy_definition,behavior_coverage='partial');self.payload['policy_version']=self.policy_for(pd);self.worker.copy_transport=launch_fixture.ModelDouble('{"cohort_ids":[],"followup_ids":[],"channel_ids":["C1"]}');_,v=self.complete();self.assertTrue(all(r['tier']=='unknown' for r in v['analysis']['cohort']));self.assertEqual(v['analysis']['recommendations'][1]['candidate'],[]);self.assertEqual(v['analysis']['independent_holdout']['accuracy']['state'],'unknown')
 def test_replay_manual_cas_unknown_inspect_and_historical_policy_updates(self):
  j=self.submit(key='013-fixed');self.assertEqual(self.submit(key='013-fixed'),j);self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);path=self.local+'/results/'+v['version']['id']+'/revisions';m=self.post(path,self.manual(),key='013-manual');self.assertEqual(self.post(path,self.manual(),key='013-manual'),m);self.post(path,self.manual(),409);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='planWinback',key='013-fixed',payload=self.payload))['value']['id'],j['id']);pd=copy.deepcopy(self.policy_definition);pd['window']['end']='2026-10-23T00:00:00Z';p=dict(name='New winback window',purpose='analytics',definition=pd,expected_version=self.policy);v2=self.post(self.base+'/business-policies/'+self.policy['id']+'/versions',p);row=next(v for v in self.get(self.local+'/sources/policies')['items'] if v['version']==v2['definition']['version']);self.assertEqual(row['policy_id'],self.policy['id']);p=dict(p,expected_version=row['version']);v3=self.post(self.base+'/business-policies/'+row['policy_id']+'/versions',p,key='013-policy-v3');self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='reviseBusinessPolicy:'+row['policy_id'],key='013-policy-v3',payload=p))['value'],v3);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.post(path,self.manual(m['version']),409);self.assertEqual(self.get(self.local+'/revisions/'+m['version']['id']),m)
 def test_legacy_model_input_and_normal_ledger_remain_readable_after_protocol_upgrade(self):
  from aiec.winback import definition
  legacy=definition();legacy['method']='qwen3-fixed-cutoff-winback-selection-v1';legacy['prompt']='Explicit legacy finite-ID protocol'
  with patch('aiec.winback.definition',return_value=legacy):
   self.f.app.state.winback.initialize();self.payload['model_version']=self.get(self.local+'/setup')['model_version'];_,old=self.complete();self.assertNotIn('selection_contract',old['ledger']['model_input'])
  self.f.app.state.winback.initialize();restored=self.get(self.local+'/results/'+old['version']['id']);self.assertEqual(restored['applicability'],'historical');self.assertEqual(restored['ledger'],old['ledger']);self.payload['model_version']=self.get(self.local+'/setup')['model_version'];_,current=self.complete();context=json.loads(current['ledger']['model_input']);self.assertEqual(context['selection_contract']['cohort_ids']['minimum'],1);self.assertEqual(context['selection_contract']['cohort_ids']['allowed_ids'],['U1','U2']);self.assertNotIn('independent_holdout',context)
 def test_bad_selection_preserves_raw_attempt_and_retry_keeps_original_sources(self):
  self.worker.copy_transport=launch_fixture.ModelDouble('{"cohort_ids":["invented"],"followup_ids":["F1"],"channel_ids":["C1"]}');j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertIn('invented',self.get(self.local+'/sources/attempts')['items'][0]['prepared']['receipt']['raw']);self.worker.copy_transport=launch_fixture.ModelDouble(self.good);retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.assertEqual(retry['input_versions'],j['input_versions']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
 def test_behavior_labels_recursive_profile_and_product_withdrawal_protect_all_paths(self):
  j=self.submit(key='013-original');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);m=self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),key='013-manual')
  for ref in [self.behavior,self.labels,self.profile_payload['tag_versions'][0],self.product['source_version']]:
   with self.store.transaction() as db:old=db.execute('select origin from origins where id=?',(ref['id'],)).fetchone()[0];db.execute("update origins set origin='revoked' where id=?",(ref['id'],))
   try:
    self.submit(status=403,key='013-original')
    for path in [self.base+'/jobs/'+j['id'],self.base+'/jobs/'+j['id']+'/result',self.local+'/results/'+v['version']['id'],self.local+'/revisions/'+m['version']['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',self.base+'/artifacts/'+m['artifact']['version']['id']+'/content']:self.get(path,403)
   finally:
    with self.store.transaction() as db:db.execute('update origins set origin=? where id=?',(old,ref['id']))
 def test_required_inputs_evaluation_scope_mapping_and_immutable_rule_boundaries(self):
  for key in ['product_version','profile_version','evidence_versions','window','policy_version','model_version']:self.submit({k:v for k,v in self.payload.items() if k!=key},422)
  self.submit(dict(self.payload,calculation_mode='business'),403);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403);self.submit(dict(self.payload,evidence_versions=[self.behavior]),422)
  for pd in [dict(self.policy_definition,priority_days=7),dict(self.policy_definition,channels=self.policy_definition['channels']*2),dict(self.policy_definition,benefits=[dict(self.policy_definition['benefits'][0],currency='XXX')])]:self.post(self.base+'/business-policies',dict(name='Bad winback policy',purpose='analytics',definition=pd),422)
 def test_readonly_sources_signed_scope_and_inspection_under_writer(self):
  self.complete();self.complete()
  with self.store.connection() as db:
   before=db.execute('select count(*) from pages').fetchone()[0];db.execute('BEGIN IMMEDIATE');first=self.get(self.local+'/sources/results?limit=1');cursor=first['page']['next_cursor'];self.assertTrue(cursor);self.get(self.local+'/sources/results?limit=1&cursor='+cursor);self.post(self.local+'/commands:inspect',dict(operation='planWinback',key='absent',payload=self.payload));self.assertEqual(db.execute('select count(*) from pages').fetchone()[0],before);db.rollback()
  self.get(self.local+'/sources/results?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/profiles?limit=1&cursor='+cursor,409)
 def test_cancel_atomic_rollback_and_current_role_guard(self):
  j=self.submit()
  def cancel(check):
   v=self.get(self.base+'/jobs/'+j['id']);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=v['revision']));check()
  self.worker.copy_transport=launch_fixture.ModelDouble(self.good,hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);j=self.submit();put=self.store.put
  def fail(db,w,kind,*args,**kw):
   if kind=='winback_result':raise Failure(500,'Explicit atomic test failure')
   return put(db,w,kind,*args,**kw)
  self.worker.copy_transport=launch_fixture.ModelDouble(self.good)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/setup',403)
 def test_stale_lease_cannot_publish_and_reclaimed_job_uses_original_inputs(self):
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=launch_fixture.ModelDouble(self.good,hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);self.worker.copy_transport=launch_fixture.ModelDouble(self.good);self.worker.run_once();done=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(done['state'],'succeeded');self.assertEqual(done['input_versions'],j['input_versions'])
 def test_tampered_ledger_and_nonfinite_duplicate_free_prose_selection_reject(self):
  j,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  for path in [self.local+'/results/'+v['version']['id'],self.base+'/jobs/'+j['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,409)
  choices=dict(cohort=[dict(id='U1')],followup=[dict(id='F1')],channel=[dict(id='C1')]);good=dict(cohort_ids=['U1'],followup_ids=['F1'],channel_ids=['C1'])
  for raw in ['{}','[]',json.dumps(good)+' prose',json.dumps(dict(good,cohort_ids=['U1','U1'])),json.dumps(dict(good,channel_ids=[{}])),json.dumps(good).replace('"cohort_ids":','"cohort_ids":[],"cohort_ids":')]:
   with self.assertRaises(Failure):parse(raw,choices)

if __name__=='__main__':unittest.main()
