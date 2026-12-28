"""Original011 via actual004/014/021 API producers; explicit neural double."""
import copy,csv,io,json,unittest,uuid
from unittest.mock import patch
import test_launch,test_budget_compute as budget_fixture
from aiec.attribution_inputs import TOUCH,PURCHASE,COLUMNS
from aiec.worker import Worker
from aiec.store import Failure,digest
from aiec.harvest_inputs import parse

class HarvestTests(unittest.TestCase):
 get=test_launch.LaunchTests.get
 post=test_launch.LaunchTests.post
 def setUp(self):
  test_launch.LaunchTests.setUp(self)
  self.local='/local/workspaces/'+self.w+'/harvest';self.window=dict(start='2026-10-19T00:00:00Z',end='2026-10-22T00:00:00Z',time_zone='UTC',market='explicit-fictional-market')
  self.worker.copy_transport=test_launch.ModelDouble('{"audience_ids":["U1"],"bid_id":"B1","budget_ids":["G3","G1"],"creative_ids":["C1"]}')
  records=[]
  for index,row in enumerate(budget_fixture.source()['records']):
   record={c['field_id']:c['cell']['value'] for c in row['cells']};record.update(row_id=str(index),currency='USD',report_timezone='UTC');records.append(record)
  self.performance=self.dataset('ad_performance',records)
  constraints=budget_fixture.constraints();constraints.update(currency='USD',window=dict(start='2026-10-23',end='2026-10-29',time_zone='UTC'))
  for group in constraints['groups']:
   for key in ['minimum','maximum']:group[key]['currency']='USD'
  allocation=budget_fixture.policy();allocation['reporting_window']['time_zone']='UTC'
  self.constraints=self.policy_for(constraints);self.allocation=self.policy_for(allocation)
  self.budget_payload=dict(performance_snapshot=self.performance,objective='conversion_value',total_budget=dict(amount='150.00',currency='USD'),constraints_version=self.constraints,allocation_policy_version=self.allocation,calculation_mode='evaluation',purpose='analytics',confirmed_assumptions=True)
  self.budget_job,self.budget=self.produce('/budgets:allocate',self.budget_payload,'budgets')
  setup=self.get('/local/workspaces/'+self.w+'/attribution/setup');rule=self.post('/local/workspaces/'+self.w+'/attribution/rules',dict(name='011 explicit fictional identity source',currency='USD',lookback_days=30,time_zone='UTC',as_of='2026-10-22T00:00:00Z',confirmed_fictional_data=True))
  touches=[dict(id='T'+str(i),instance='demo-a',personId='P'+str(i),at='2026-10-20T10:00:00Z',channel='google_ads',campaignId=None,analysisConsent=True) for i in [1,2]]
  purchases=[dict(id='C1',instance='demo-a',personId='P1',at='2026-10-21T10:00:00Z',orderId='O1',amountMinor=100,currency='USD',kind='purchase',confirmed=True,analysisConsent=True)]
  self.click=self.dataset('click',touches,TOUCH,COLUMNS);self.purchase=self.dataset('conversion',purchases,PURCHASE,COLUMNS)
  self.attribution_payload=dict(click_snapshot=self.click,conversion_snapshot=self.purchase,models=[v['version'] for v in setup['models']],window=self.window,dedup_rule_version=rule['version'],calculation_mode='evaluation',purpose='analytics');self.attribution_job,self.attribution=self.produce('/attribution:compare',self.attribution_payload,'attribution')
  with self.store.connection() as db:profile=self.store.object(db,self.w,self.profile['id'],'dataset')[0]
  self.policy_definition=dict(kind='harvest_strategy',product_version=self.product['version'],profile_version=self.profile,attribution_version=self.attribution['version'],budget_version=self.budget['version'],window=self.window,currency='USD',target_cpa_minor=1500,minimum_roas='2',bid_cap_minor=100,bids=[dict(id='B1',label='Explicit fictional trial',group_id='G1',currency='USD',unit='cpc',amount_minor=50)],groups=[dict(id='G'+str(i+1),ad_group=g['ad_group'],channel=['google_ads','email','direct','fictional_feed'][i]) for i,g in enumerate(self.budget['evidence']['groups'])],identity_bindings=[dict(profile_record_id=r['record_id'],instance='demo-a',person_id='P'+str(i+1)) for i,r in enumerate(profile['records'][:2])],intent_weights=[],touch_weight=1,minimum_score=1,minimum_touches=1,conversion_coverage='complete',coverage_note='Explicit fictional sample complete in this declared observation window;not real consumer evidence.',confirmed_fictional_identity=True,creative_test='Review title test hypothesis separately;group performance is not creative causal effect.',assumptions='Declared fixed fictional policy;no fee or external permission.')
  self.policy=self.policy_for(self.policy_definition);self.payload=dict(product_version=self.product['version'],profile_version=self.profile,evidence_versions=[self.budget['version'],self.attribution['version']],window=self.window,policy_version=self.policy,model_version=self.get(self.local+'/setup')['model_version'],calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def policy_for(self,d):return self.post(self.base+'/business-policies',dict(name='011 explicit fictional source rule',purpose='analytics',definition=d))['definition']['version']
 def dataset(self,kind,items,fields=None,columns=None):
  fields=fields or list(dict.fromkeys(k for r in items for k in r));columns=columns or {k:k for k in fields};stream=io.StringIO(newline='');writer=csv.writer(stream,lineterminator='\n');writer.writerow(fields)
  for row in items:writer.writerow([str(row.get(k)).lower() if isinstance(row.get(k),bool) else row.get(k) for k in fields])
  r=self.c.post(self.base+'/artifacts',files={'file':('011-explicit-fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);mapping=self.policy_for(dict(kind='field_mapping',dataset_kind=kind,identity_fields=[columns[fields[0]]],fields=[dict(source_field=k,target=dict(id=columns[k],label=k,type='identifier' if k==fields[0] else 'text',required=False)) for k in fields]));job=self.post(self.base+'/datasets',dict(name='011 explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.worker.run_once());return self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version']
 def produce(self,path,p,resource):
  job=self.post(self.base+path,p,202);self.assertTrue(self.worker.run_once());job=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(job['state'],'succeeded',job['problems']);return job,self.get('/local/workspaces/'+self.w+'/'+resource+'/results/'+job['output_version']['id'])
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/strategies/harvest',p or self.payload,status,key)
 def complete(self):
  job=self.submit();self.assertTrue(self.worker.run_once());job=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(job['state'],'succeeded',job['problems']);return job,self.get(self.local+'/results/'+job['output_version']['id'])
 def manual(self,expected=None):return dict(expected_version=expected,reason='Operator review of fixed observations',confirmed_manual_hypothesis=True,recommendations=[dict(category=k,text='Manual '+k+' hypothesis',basis_ids=[self.product['version']['id']]) for k in ['audience','bid','budget','creative']])
 def test_original202_actual_producers_four_categories_and_exact_denominators(self):
  j,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,1);a=v['analysis'];self.assertEqual([x['category'] for x in a['recommendations']],['audience','bid','budget','creative']);groups={g['id']:g for g in a['diagnostics']};self.assertEqual(groups['G1']['CPA']['value'],'10');self.assertEqual(groups['G1']['ROAS']['value'],'2');self.assertEqual(groups['G2']['CPA']['value'],'5');self.assertEqual(groups['G4']['ROAS']['state'],'unknown');self.assertEqual(a['audience']['candidates'][0]['declared_event_identity']['person_id'],'P2');self.assertEqual(len(a['audience']['candidates']),1);self.assertEqual(a['recommendations'][2]['candidate']['fixed_original_allocation'],self.budget['result']['data']);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['budget_performance_snapshot']['version'],self.performance);self.assertFalse(a['causal_effect']);self.assertEqual(a['execution_state'],'not_submitted')
 def test_manual_cas_is_separate_and_unknown_command_inspection_is_readonly(self):
  j,v=self.complete();path=self.local+'/results/'+v['version']['id']+'/revisions';p=self.manual();m=self.post(path,p,key='011-manual');self.assertEqual(self.post(path,p,key='011-manual'),m);self.post(path,p,409);new=self.post(path,self.manual(m['version']));self.assertEqual(new['version']['revision'],2);self.assertEqual(self.get(self.local+'/revisions/'+m['version']['id']),m);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['analysis'],v['analysis']);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='reviseHarvest:'+v['version']['id'],key='011-manual',payload=p))['value'],m)
 def test_invalid_neural_selection_preserves_failed_raw_attempt_and_same_input_retry(self):
  self.worker.copy_transport=test_launch.ModelDouble('{"audience_ids":["invented"],"bid_id":"B1","budget_ids":["G1"],"creative_ids":["C1"]}');j=self.submit(key='011-fail');self.worker.run_once();old=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(old['state'],'failed');self.assertIsNone(old['output_version']);attempt=self.get(self.local+'/sources/attempts')['items'][0];self.assertIn('invented',attempt['prepared']['receipt']['raw']);self.worker.copy_transport=test_launch.ModelDouble('{"audience_ids":["U1"],"bid_id":"B1","budget_ids":["G1"],"creative_ids":["C1"]}');retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['input_versions'],old['input_versions']);self.worker.run_once();done=self.get(self.base+'/jobs/'+retry['id']);self.assertEqual(done['state'],'succeeded',done['problems'])
 def test_scope_and_full_policy_mapping_do_not_mix_window_currency_or_missing_groups(self):
  for key in ['product_version','profile_version','evidence_versions','window','policy_version','model_version']:self.submit({k:v for k,v in self.payload.items() if k!=key},422)
  self.submit(dict(self.payload,calculation_mode='business'),403);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403)
  for change in [dict(currency='CNY',bids=[dict(self.policy_definition['bids'][0],currency='CNY')]),dict(groups=self.policy_definition['groups'][:-1]),dict(window=dict(self.window,end='2026-10-23T00:00:00Z'))]:
   pd=dict(self.policy_definition,**change);policy=self.policy_for(pd);self.submit(dict(self.payload,policy_version=policy,window=pd['window']),422)
 def test_current_recursive_sources_and_role_guard_replay_jobs_artifacts_and_manual(self):
  j=self.submit(key='011-fixed');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);m=self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),key='011-manual')
  refs=[self.performance,self.click,self.profile_payload['tag_versions'][0],self.product['source_version']]
  for ref in refs:
   with self.store.transaction() as db:old=db.execute('select origin from origins where id=?',(ref['id'],)).fetchone()[0];db.execute("update origins set origin='revoked' where id=?",(ref['id'],))
   self.submit(status=403,key='011-fixed')
   for path in [self.base+'/jobs/'+j['id'],self.base+'/jobs/'+j['id']+'/result',self.local+'/results/'+v['version']['id'],self.local+'/revisions/'+m['version']['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',self.base+'/artifacts/'+m['artifact']['version']['id']+'/content']:self.get(path,403)
   with self.store.transaction() as db:db.execute('update origins set origin=? where id=?',(old,ref['id']))
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403)
 def test_cancel_lease_and_atomic_publication_failure_leave_no_partial_plan(self):
  j=self.submit()
  def cancel(check):
   current=self.get(self.base+'/jobs/'+j['id']);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=current['revision']));check()
  self.worker.copy_transport=test_launch.ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=test_launch.ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);self.worker.copy_transport=test_launch.ModelDouble('{"audience_ids":["U1"],"bid_id":"B1","budget_ids":["G1"],"creative_ids":["C1"]}');self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
  j=self.submit();original=self.store.put
  def fail(db,w,kind,*a,**kw):
   if kind=='harvest_result':raise Failure(500,'Explicit atomic unit failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(len(self.get(self.local+'/sources/results')['items']),1)
 def test_history_pages_and_inspection_do_not_write_under_reserved_writer(self):
  self.complete();self.complete()
  with self.store.connection() as db:
   before=db.total_changes;db.execute('BEGIN IMMEDIATE');page=self.get(self.local+'/sources/results?limit=1');cursor=page['page']['next_cursor'];self.assertTrue(cursor);self.get(self.local+'/sources/results?limit=1&cursor='+cursor);self.post(self.local+'/commands:inspect',dict(operation='planHarvest',key='011-absent',payload=self.payload));self.assertEqual(db.total_changes,before);db.rollback()
  self.get(self.local+'/sources/results?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/profiles?limit=1&cursor='+cursor,409)
 def test_policy_refresh_marks_history_and_tampered_ledger_blocks_download(self):
  j,v=self.complete();self.post(self.base+'/business-policies/'+self.policy['id']+'/versions',dict(name='New assumption',purpose='analytics',expected_version=self.policy,definition=dict(self.policy_definition,assumptions='new declared assumption')));self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  self.get(self.base+'/jobs/'+j['id'],409);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',409)
 def test_parser_rejects_duplicate_keys_free_prose_wrong_type_and_unknown_candidate(self):
  opts=dict(audiences=[dict(id='U1')],bids=[dict(id='B1')],budget_groups=[dict(id='G1')],creatives=[dict(id='C1')]);good=dict(audience_ids=['U1'],bid_id='B1',budget_ids=['G1'],creative_ids=['C1'])
  for raw in ['{}',json.dumps(dict(good,bid_id='invented')),json.dumps(dict(good,creative_ids=['C1','C1'])),json.dumps(dict(good,claim='invented')),json.dumps(dict(good,audience_ids=[{}])),json.dumps(good).replace('"bid_id": "B1"','"bid_id":"B1","bid_id":"B1"')]:
   with self.assertRaises(Failure):parse(raw,opts)

if __name__=='__main__':unittest.main()
