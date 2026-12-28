"""Original012 actual001/004 source producers/API/worker with neural double."""
import copy,csv,io,json,unittest,uuid
from unittest.mock import patch
import test_launch as launch_fixture
from aiec.store import Failure,digest
from aiec.repurchase_orders import FIELDS
from aiec.repurchase_inputs import parse

class RepurchaseTests(unittest.TestCase):
 get=launch_fixture.LaunchTests.get
 post=launch_fixture.LaunchTests.post
 def setUp(self):
  launch_fixture.LaunchTests.setUp(self);self.local='/local/workspaces/'+self.w+'/repurchase';self.window=dict(start='2026-10-01T00:00:00Z',end='2026-12-01T00:00:00Z',time_zone='UTC',market='explicit-fictional-market');self.worker.copy_transport=launch_fixture.ModelDouble('{"timing_ids":["T1"],"crosssell_ids":["X1"],"coupon_ids":["K1"]}')
  src=self.dataset('product',[dict(sku='explicit-B',title='Explicit fictional second catalog product')]);row=self.get(self.base+'/datasets/'+src['id']+'/records?purpose=analytics')['items'][0];self.other_product=self.post('/local/workspaces/'+self.w+'/selling-points/products',dict(source_version=src,record_id=row['record_id'],title_field='title',details_field=None,url_field=None))['product']
  def order(o,p,at,sku='SKU-A',line='L1'):return dict(namespace='fictional-shop-a',order_id=o,line_id=line,consumer_id=p,source_product_id=sku,paid_at=at,status='paid',cancelled=False,line_amount_minor='1000',refunded_minor='0',currency='USD',analysis_consent=True)
  self.rows=[order('O1','P1','2026-10-01T00:00:00Z'),order('O2','P1','2026-10-11T00:00:00Z'),order('O3','P1','2026-10-31T00:00:00Z'),order('PAIR','P2','2026-10-15T00:00:00Z'),order('PAIR','P2','2026-10-15T00:00:00Z','SKU-B','L2')];self.orders=self.dataset('order',[dict(row_id=str(i),**r) for i,r in enumerate(self.rows)])
  with self.store.connection() as db:profile=self.store.object(db,self.w,self.profile['id'],'dataset')[0]
  coupon=dict(id='Q10',label='Explicit fictional ten percent proposal',currency='USD',eligible_product_ids=[self.product['product_id']],minimum_historical_net_minor=2000,minimum_future_order_minor=1000,maximum_discount_minor=500,never_exceeds_future_cart_total=True,valid_from='2026-10-01T00:00:00Z',valid_until='2027-01-01T00:00:00Z',assumptions='Declared hypothetical coupon terms,no issuance',kind='percent',basis_points=1000)
  self.policy_definition=dict(kind='repurchase_strategy',product_version=self.product['version'],profile_version=self.profile,order_version=self.orders,window=self.window,currency='USD',order_namespace='fictional-shop-a',order_fields={k:k for k in FIELDS},order_coverage='complete',coverage_note='Explicit fictional complete declared order sample;not real customer history',allow_partial_refunds=True,consumer_bindings=[dict(profile_record_id=profile['records'][0]['record_id'],consumer_id='P1',analysis_consent=True)],product_bindings=[dict(source_product_id=k,product_id=v['product_id'],product_version=v['version']) for k,v in [('SKU-A',self.product),('SKU-B',self.other_product)]],minimum_crosssell_support=1,coupons=[coupon],confirmed_fictional_identity=True,assumptions='Explicit fictional order/profile/product associations,local evaluation only')
  self.policy=self.policy_for(self.policy_definition);self.payload=dict(product_version=self.product['version'],profile_version=self.profile,evidence_versions=[self.orders,self.other_product['version']],window=self.window,policy_version=self.policy,model_version=self.get(self.local+'/setup')['model_version'],calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def policy_for(self,d):return self.post(self.base+'/business-policies',dict(name='Explicit fictional source policy012',purpose='analytics',definition=d))['definition']['version']
 def dataset(self,kind,items):
  fields=list(dict.fromkeys(k for r in items for k in r));stream=io.StringIO(newline='');wr=csv.writer(stream,lineterminator='\n');wr.writerow(fields)
  for row in items:wr.writerow([str(row.get(k)).lower() if isinstance(row.get(k),bool) else row.get(k) for k in fields])
  r=self.c.post(self.base+'/artifacts',files={'file':('012-explicit-fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);mapping=self.policy_for(dict(kind='field_mapping',dataset_kind=kind,identity_fields=[fields[0]],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k==fields[0] else 'text',required=False)) for k in fields]));job=self.post(self.base+'/datasets',dict(name='012 explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.worker.run_once());return self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version']
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/strategies/repurchase',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def manual(self,expected=None):return dict(expected_version=expected,reason='Manual source review hypothesis',confirmed_manual_hypothesis=True,recommendations=[dict(category=k,text='Manual '+k+' source-bound hypothesis',basis_ids=[self.product['version']['id'],self.orders['id']]) for k in ['timing','crosssell','coupon']])
 def test_original202_three_concrete_categories_exact_history_cohort_and_immutable_ledger(self):
  j,v=self.complete();a=v['analysis'];self.assertEqual(self.worker.copy_transport.calls,1);self.assertEqual([x['category'] for x in a['recommendations']],['timing','crosssell','coupon']);self.assertEqual(a['recommendations'][0]['candidate'][0]['suggested_at'],'2026-11-15T00:00:00Z');self.assertEqual(a['recommendations'][1]['candidate'][0]['support']['observed_support'],1);self.assertEqual(a['recommendations'][1]['candidate'][0]['support']['observed_target_buyers'],2);coupon=a['recommendations'][2]['candidate'][0];self.assertEqual(coupon['historical_net_minor'],'3000');self.assertFalse(coupon['issued']);self.assertIsNone(coupon['coupon_code']);self.assertFalse(a['causal_effect']);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['order']['version'],self.orders);self.assertEqual(r.json()['order_producer']['operation_id'],'registerDataset')
 def test_original_command_manual_replay_inspection_and_cas_do_not_duplicate_or_overwrite(self):
  j=self.submit(key='012-original');self.assertEqual(self.submit(key='012-original'),j);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='planRepurchase',key='012-original',payload=self.payload))['value'],j);self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);path=self.local+'/results/'+v['version']['id']+'/revisions';p=self.manual();m=self.post(path,p,key='012-manual');self.assertEqual(self.post(path,p,key='012-manual'),m);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='reviseRepurchase:'+v['version']['id'],key='012-manual',payload=p))['value'],m);self.post(path,p,409);m2=self.post(path,self.manual(m['version']));self.assertEqual(m2['version']['revision'],2);self.assertEqual(self.get(self.local+'/revisions/'+m['version']['id']),m);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['analysis'],v['analysis'])
 def test_missing_unknown_history_or_permission_never_invents_cycle_crosssell_or_coupon(self):
  pd=dict(self.policy_definition,order_coverage='partial');pv=self.policy_for(pd);self.payload['policy_version']=pv;self.worker.copy_transport=launch_fixture.ModelDouble('{"timing_ids":[],"crosssell_ids":[],"coupon_ids":[]}');_,v=self.complete();self.assertTrue(all(x['state']=='unknown' and x['candidate']==[] for x in v['analysis']['recommendations']));self.assertIsNone(v['analysis']['cycles'][0]['suggested_at'])
 def test_invalid_neural_id_preserves_raw_attempt_and_same_input_retry(self):
  self.worker.copy_transport=launch_fixture.ModelDouble('{"timing_ids":["invented"],"crosssell_ids":["X1"],"coupon_ids":["K1"]}');j=self.submit();self.worker.run_once();old=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(old['state'],'failed');self.assertIsNone(old['output_version']);attempt=self.get(self.local+'/sources/attempts')['items'][0];self.assertIn('invented',attempt['prepared']['receipt']['raw']);self.worker.copy_transport=launch_fixture.ModelDouble('{"timing_ids":["T1"],"crosssell_ids":["X1"],"coupon_ids":["K1"]}');retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['input_versions'],old['input_versions']);self.worker.run_once();done=self.get(self.base+'/jobs/'+retry['id']);self.assertEqual(done['state'],'succeeded',done['problems'])
 def test_policy_order_and_window_revision_preserves_historical_plan_but_blocks_fresh_manual(self):
  _,v=self.complete();pd=copy.deepcopy(self.policy_definition);pd['window']['end']='2026-12-02T00:00:00Z';payload=dict(name='New source window012',purpose='analytics',expected_version=self.policy,definition=pd);key='012-policy-revision';updated=self.post(self.base+'/business-policies/'+self.policy['id']+'/versions',payload,key=key);found=self.post(self.local+'/commands:inspect',dict(operation='reviseBusinessPolicy:'+self.policy['id'],key=key,payload=payload));self.assertEqual(found['value'],updated);self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),409)
  row=next(x for x in self.get(self.local+'/sources/policies')['items'] if x['version']==updated['definition']['version']);self.assertEqual(row['policy_id'],self.policy['id']);pd['window']['end']='2026-12-03T00:00:00Z';payload=dict(payload,expected_version=row['version'],definition=pd);third=self.post(self.base+'/business-policies/'+row['policy_id']+'/versions',payload,key='012-policy-third');self.assertEqual(third['definition']['version']['revision'],3);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='reviseBusinessPolicy:'+row['policy_id'],key='012-policy-third',payload=payload))['value'],third)
 def test_recursive_source_and_current_role_withdrawal_protect_all_paths_and_replays(self):
  j=self.submit(key='012-fixed');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);m=self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),key='012-manual')
  for ref in [self.orders,self.other_product['source_version'],self.profile_payload['tag_versions'][0],self.product['source_version']]:
   with self.store.transaction() as db:old=db.execute('select origin from origins where id=?',(ref['id'],)).fetchone()[0];db.execute("update origins set origin='revoked' where id=?",(ref['id'],))
   self.submit(status=403,key='012-fixed')
   for path in [self.base+'/jobs/'+j['id'],self.base+'/jobs/'+j['id']+'/result',self.local+'/results/'+v['version']['id'],self.local+'/revisions/'+m['version']['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',self.base+'/artifacts/'+m['artifact']['version']['id']+'/content']:self.get(path,403)
   with self.store.transaction() as db:db.execute('update origins set origin=? where id=?',(old,ref['id']))
  with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403)
 def test_original_required_inputs_policy_mapping_and_explicit_evaluation_boundary(self):
  for key in ['product_version','profile_version','evidence_versions','window','policy_version','model_version']:self.submit({k:v for k,v in self.payload.items() if k!=key},422)
  self.submit(dict(self.payload,calculation_mode='business'),403);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403);self.submit(dict(self.payload,evidence_versions=[self.orders]),422)
  pd=copy.deepcopy(self.policy_definition);pd['product_bindings'][0]['product_version']=self.other_product['version'];pv=self.policy_for(pd);self.submit(dict(self.payload,policy_version=pv),422)
 def test_cancel_lease_and_atomic_failure_do_not_publish_partial_strategy(self):
  j=self.submit()
  def cancel(check):
   old=self.get(self.base+'/jobs/'+j['id']);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=old['revision']));check()
  self.worker.copy_transport=launch_fixture.ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=launch_fixture.ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);self.worker.copy_transport=launch_fixture.ModelDouble('{"timing_ids":["T1"],"crosssell_ids":["X1"],"coupon_ids":["K1"]}');self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded');j=self.submit();put=self.store.put
  def fail(db,w,kind,*args,**kw):
   if kind=='repurchase_result':raise Failure(500,'Explicit atomic test failure')
   return put(db,w,kind,*args,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(len(self.get(self.local+'/sources/results')['items']),1)
 def test_readonly_history_signed_pages_and_original_inspection_under_writer(self):
  self.complete();self.complete()
  with self.store.connection() as db:
   before=db.total_changes;db.execute('BEGIN IMMEDIATE');p=self.get(self.local+'/sources/results?limit=1');cursor=p['page']['next_cursor'];self.assertTrue(cursor);self.get(self.local+'/sources/results?limit=1&cursor='+cursor);self.post(self.local+'/commands:inspect',dict(operation='planRepurchase',key='012-absent',payload=self.payload));self.assertEqual(db.total_changes,before);db.rollback()
  self.get(self.local+'/sources/results?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/profiles?limit=1&cursor='+cursor,409)
 def test_tampered_ledger_blocks_result_job_and_download_and_selection_parser_is_strict(self):
  j,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  for path in [self.local+'/results/'+v['version']['id'],self.base+'/jobs/'+j['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,409)
  options={k:[dict(id=id)] for k,id in [('timing','T1'),('crosssell','X1'),('coupon','K1')]};good=dict(timing_ids=['T1'],crosssell_ids=['X1'],coupon_ids=['K1'])
  for raw in ['{}',json.dumps(dict(good,timing_ids=['unknown'])),json.dumps(dict(good,coupon_ids=[{}])),json.dumps(dict(good,crosssell_ids=['X1','X1'])),json.dumps(good).replace('"timing_ids":','"timing_ids":[],"timing_ids":')]:
   with self.assertRaises(Failure):parse(raw,options)

if __name__=='__main__':unittest.main()
