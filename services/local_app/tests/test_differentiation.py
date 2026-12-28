"""Original032 native producers/storage/API/worker; explicit model subprocess doubles."""
import copy,csv,io,json,unittest,uuid
from unittest.mock import patch
import test_reviews
from aiec.store import digest,Failure
from aiec.worker import Worker
from aiec.selling_points import LOCK,VERSIONS
from aiec.differentiation_inputs import case_rows,parse

class ModelDouble:
 def __init__(self,raw=None,hook=None):self.raw,self.hook,self.calls=raw,hook,0
 def run(self,text,definition,check):
  self.calls+=1;check()
  if self.hook:self.hook(check)
  check();return dict(raw=self.raw if self.raw is not None else json.dumps(dict(case_id='C1',direction='明确虚构开发假设：比较两种可更换结构，实测适用性、成本和耐用性。')),source_sha256=digest(text.encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=110,output_tokens=45,load_seconds=.1,total_seconds=.2,ended=True)

class DifferentiationTests(unittest.TestCase):
 def setUp(self):
  self.f=test_reviews.ReviewTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.store;_,review=self.f.complete();self.review=review;self.local='/local/workspaces/'+self.w+'/differentiation';self.worker=Worker(self.store,copy_transport=ModelDouble())
  with self.store.transaction() as db:db.execute("update settings set value=? where key='text_runtime'",(json.dumps(dict(enabled=True)),))
  self.case=self.dataset('case_study',dict(case_id='explicit-case',case_text='Explicit fictional design case used replaceable modular parts;business success unknown.',source_url='https://example.com/design-case',observed_at='2026-10-30T00:00:00Z',case_product_id='case-product'))
  product=self.dataset('product',dict(sku='explicit-product',title='Explicit fictional target product'))
  with self.store.connection() as db:row=self.store.object(db,self.w,product['id'],'dataset')[0]['records'][0]
  v=self.post('/local/workspaces/'+self.w+'/selling-points/products',dict(source_version=product,record_id=row['record_id'],title_field='title',details_field=None,url_field=None));self.product=v['product'];self.product_head=v['head'];model=self.get(self.local+'/setup')['model_version'];self.payload=dict(pain_point_version=review['version'],case_snapshot=self.case,product_version=self.product['version'],model_version=model,calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def get(self,path,status=200):return self.f.get(path,status)
 def post(self,path,p,status=200,key=None):return self.f.request(path,p,status,key)
 def dataset(self,kind,row):
  stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=list(row),lineterminator='\n');writer.writeheader();writer.writerow(row);r=self.c.post(self.base+'/artifacts',files={'file':('explicit-fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);mapping=self.post(self.base+'/business-policies',dict(name='Explicit fixed '+kind,purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,identity_fields=[next(iter(row))],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k==next(iter(row)) else 'text',required=False)) for k in row])))['definition']['version'];j=self.post(self.base+'/datasets',dict(name='Explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=100),202);self.assertTrue(self.worker.run_once());return self.get(self.base+'/jobs/'+j['id']+'/result')['snapshot']['version']
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/differentiation:suggest',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);v=self.get(self.local+'/results/'+j['output_version']['id']);return j,v
 def test_original_async_actual_producer_pain_case_and_complete_fixed_ledger(self):
  j,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,1);self.assertTrue(v['review_required']);self.assertEqual(v['analysis']['quality_state'],'unknown');d=v['analysis']['directions'];self.assertEqual(len(d),1);self.assertEqual(d[0]['case']['case_id'],'explicit-case');self.assertEqual(d[0]['pain']['examples'][0]['quote'],'original bad battery quote');self.assertIsNone(d[0]['pain']['examples'][0]['product_id']);self.assertEqual(d[0]['product_version'],self.product['version']);self.assertEqual(v['result']['data']['case_refs'],[self.case]);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);a=v['artifact'];r=self.c.get(self.base+'/artifacts/'+a['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),a['version']['sha256']);self.assertEqual(r.json()['analysis'],v['analysis']);self.assertIn('original bad battery quote',r.json()['model_inputs'][0]);self.assertEqual(v['result']['data']['strategy']['execution_state'],'not_submitted')
 def test_business_default_invalid_case_kind_and_wrong_workspace_denied(self):
  p={k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose','confirmed_public_or_fictional']};self.submit(p,403);self.submit(dict(self.payload,case_snapshot=self.product['source_version']),422);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403);self.post(self.base.replace(self.w,self.f.other)+'/differentiation:suggest',self.payload,404)
 def test_unknown_case_fields_produce_gap_with_no_model_or_invented_case_refs(self):
  source=self.dataset('case_study',dict(case_id='unknown-case',case_text='',source_url='https://example.com/case',observed_at='2026-10-30T00:00:00Z'));self.payload['case_snapshot']=source;_,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,0);self.assertEqual(v['analysis']['directions'],[]);self.assertEqual(v['result']['data']['case_refs'],[]);self.assertEqual(v['analysis']['model_calls'],0);self.assertEqual(len(v['analysis']['excluded_cases']),1)
 def test_bad_model_case_reference_fails_without_partial_result_and_retry_keeps_inputs(self):
  self.worker.copy_transport=ModelDouble(raw='{"case_id":"invented","direction":"unsupported"}');j=self.submit();self.worker.run_once();failed=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=failed['revision']));self.worker.copy_transport=ModelDouble();self.worker.run_once();done=self.get(self.base+'/jobs/'+retry['id']);self.assertEqual(done['state'],'succeeded',done['problems']);self.assertEqual(done['input_versions'],j['input_versions'])
 def test_original_key_replay_inspection_and_stale_payload_conflict(self):
  j=self.submit(key='original');self.assertEqual(self.submit(key='original'),j);self.worker.run_once();found=self.post(self.local+'/commands:inspect',dict(operation='suggestDifferentiation',key='original',payload=self.payload));self.assertEqual(found['state'],'recorded');self.assertEqual(found['value'],j);self.submit(dict(self.payload,confirmed_public_or_fictional=False),409,key='original');self.assertEqual(self.worker.copy_transport.calls,1)
 def test_case_source_revoke_blocks_original_key_job_result_and_ledger(self):
  j=self.submit(key='revoked');self.worker.run_once();job=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+job['output_version']['id'])
  with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.case['id'],))
  self.submit(status=403,key='revoked');self.get(self.base+'/jobs/'+j['id'],403);self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
 def test_prepare_permission_withdrawn_during_model_blocks_atomic_publication(self):
  j=self.submit()
  def revoke(check):
   with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.prepare'",(self.w,))
   check()
  self.worker.copy_transport=ModelDouble(hook=revoke);self.worker.run_once();failed=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_cancel_and_lost_control_receipt_inspection_do_not_publish(self):
  j=self.submit()
  def cancel(check):
   value=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=value['revision']);self.post(self.base+'/jobs/'+j['id']+':cancel',p,key='cancel032');found=self.post(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='cancel032',payload=p));self.assertEqual(found['state'],'recorded');check()
  self.worker.copy_transport=ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_source_offsets_with_supplementary_character_remain_exact(self):
  rows=[['p','explicit positive example','2026-10-30T00:00:00Z','https://example.com','',''],['n','😀 negative original example','2026-10-30T00:00:00Z','https://example.com','','']];self.f.payload['review_snapshot']=self.f.ingest(rows);_,v=self.f.complete();self.payload['pain_point_version']=v['version'];_,result=self.complete();e=result['analysis']['directions'][0]['pain']['examples'][0];self.assertEqual(e['quote'],'😀 negative original example');self.assertEqual(e['utf16_end'],len(e['quote'])+1)
 def test_lease_loss_cannot_publish_and_second_worker_reclaims(self):
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);Worker(self.store,copy_transport=ModelDouble()).run_once();done=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(done['state'],'succeeded',done['problems'])
 def test_current_model_and_product_versions_fence_new_work_but_keep_old_result(self):
  _,v=self.complete();lib=self.f.f.app.state.differentiation
  with self.store.transaction() as db:
   old=self.store.object(db,self.w,self.payload['model_version']['id'])[0];new=self.store.put(db,self.w,'differentiation_model',dict({k:x for k,x in old.items() if k!='version'},explicit_unit_profile_revision='2'));db.execute('update settings set value=? where key=?',(json.dumps(new['version']),'differentiation_model:'+self.w))
  self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
  with self.store.transaction() as db:
   db.execute('update settings set value=? where key=?',(json.dumps(self.payload['model_version']),'differentiation_model:'+self.w));old=lib.products.product(db,self.w,self.payload['product_version']);new=self.store.put(db,self.w,'canonical_product',dict({k:x for k,x in old.items() if k!='version'},title='Explicit new target product version'),revision=2);head=dict(self.product_head,latest_version=new['version'],revision=2);db.execute('update product_heads set body=? where workspace=? and id=?',(json.dumps(head),self.w,self.product['product_id']))
  self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_complete_ledger_tampering_blocks_result_job_and_download(self):
  j,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  self.get(self.local+'/results/'+v['version']['id'],409);self.get(self.base+'/jobs/'+j['id'],409);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',409)
 def test_multiple_source_pages_are_signed_scope_bound_and_readonly_under_writer(self):
  self.dataset('case_study',dict(case_id='second',case_text='Explicit second case.',source_url='https://example.com/second',observed_at='2026-10-30T00:00:00Z'))
  with self.store.connection() as db:
   before=db.execute('select count(*) from pages').fetchone()[0];db.execute('BEGIN IMMEDIATE');p=self.get(self.local+'/sources/cases?limit=1');cursor=p['page']['next_cursor'];self.assertTrue(cursor);q=self.get(self.local+'/sources/cases?limit=1&cursor='+cursor);self.assertNotEqual(p['items'][0]['version'],q['items'][0]['version']);self.assertEqual(db.execute('select count(*) from pages').fetchone()[0],before);db.rollback()
  self.get(self.local+'/sources/cases?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/cases?limit=1&cursor='+cursor+'bad',409)
 def test_publication_failure_rolls_back_strategy_and_ledger(self):
  j=self.submit();original=self.store.put
  with self.store.connection() as db:before=db.execute("select count(*) from objects where kind in ('differentiation_strategy','differentiation_result')").fetchone()[0]
  def fail(db,w,kind,*a,**kw):
   if kind=='differentiation_result':raise Failure(500,'Explicit unit publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
  with self.store.connection() as db:self.assertEqual(db.execute("select count(*) from objects where kind in ('differentiation_strategy','differentiation_result')").fetchone()[0],before)
 def test_read_setup_result_lists_and_inspection_under_writer_need_no_page_writes(self):
  j,v=self.complete()
  with self.store.connection() as db:
   db.execute('BEGIN IMMEDIATE')
   for path in ['/setup','/sources/products?limit=1','/sources/cases?limit=1','/sources/pains?limit=1','/sources/jobs?limit=1','/sources/results?limit=1','/results/'+v['version']['id']]:self.get(self.local+path)
   self.post(self.local+'/commands:inspect',dict(operation='suggestDifferentiation',key='missing',payload=self.payload));db.rollback()

class DifferentiationInputTests(unittest.TestCase):
 def test_unrecognized_or_nonfinite_duplicate_output_never_gets_a_fake_case(self):
  cases=[dict(model_id='C1')]
  for raw in ['{"case_id":"C2","direction":"a"}','{"case_id":"C1","case_id":"C1","direction":"a"}','{"case_id":"C1","direction":NaN}']:
   with self.assertRaises(Failure):parse(raw,cases)
  self.assertIsNone(parse('{"case_id":null,"direction":null}',cases))
