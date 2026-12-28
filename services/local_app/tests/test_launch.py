"""Original010 real API/store/worker/source producers with an explicit neural double."""
import copy,csv,io,json,unittest,uuid
from unittest.mock import patch
import test_profiles
from aiec.worker import Worker
from aiec.store import Failure,digest
from aiec.selling_points import LOCK,VERSIONS
from aiec.launch_inputs import parse

class ModelDouble:
 def __init__(self,raw=None,hook=None):self.raw,self.hook,self.calls=raw,hook,0
 def run(self,text,definition,check):
  self.calls+=1;check()
  if self.hook:self.hook(check)
  check();return dict(raw=self.raw or '{"distribution_id":"D1","creative_ids":["C1"],"bid_id":"B1"}',source_sha256=digest(text.encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=200,output_tokens=30,load_seconds=.1,total_seconds=.2,ended=True)

class LaunchTests(unittest.TestCase):
 def setUp(self):
  self.f=test_profiles.ProfilesTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store
  profile_payload=self.f.setup_payload();self.profile_payload=profile_payload;self.profile=self.f.fixture.result(self.f.post('/profiles:refresh',profile_payload,202))['data']['profile_snapshot'];self.local='/local/workspaces/'+self.w+'/launch';self.worker=Worker(self.store,copy_transport=ModelDouble())
  with self.store.transaction() as db:db.execute("update settings set value=? where key='text_runtime'",(json.dumps(dict(enabled=True)),))
  source=self.dataset('product',[dict(sku='explicit-fictional-product',title='Explicit fictional tabletop holder')]);row=self.get(self.base+'/datasets/'+source['id']+'/records?purpose=analytics')['items'][0];self.product=self.post('/local/workspaces/'+self.w+'/selling-points/products',dict(source_version=source,record_id=row['record_id'],title_field='title',details_field=None,url_field=None))['product'];self.window=dict(start='2026-10-01T00:00:00Z',end='2026-10-31T00:00:00Z',time_zone='UTC',market='explicit-fictional-market');self.observation=dict(observation_id='literal1',product_id=self.product['product_id'],market=self.window['market'],source_url='https://example.com/holder',observed_at='2026-10-30T00:00:00Z',text='Explicit fictional market note: holders used on desks;coverage unknown.');self.market=self.dataset('source_document',[self.observation]);self.policy_definition=dict(kind='launch_strategy',product_version=self.product['version'],profile_version=self.profile,window=self.window,market=self.window['market'],currency='USD',bid_cap_minor=100,distributions=[dict(id='D1',channel='fictional search candidate',placement='fictional feed candidate',rationale='Test declared distribution;no channel claim',bid_ids=['B1'])],bids=[dict(id='B1',label='declared experiment',currency='USD',unit='cpc',amount_minor=50)],creative_test='Compare title candidate before expanding;measure exposure and engagement.',assumptions='Explicit fictional candidate assumptions;no fee or permission grant.');self.policy=self.post(self.base+'/business-policies',dict(name='Explicit launch policy',purpose='analytics',definition=self.policy_definition))['definition']['version'];self.payload=dict(product_version=self.product['version'],profile_version=self.profile,evidence_versions=[self.market],window=self.window,policy_version=self.policy,model_version=self.get(self.local+'/setup')['model_version'],calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def get(self,path,status=200):
  r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())
 def post(self,path,p,status=200,key=None):
  r=self.c.post(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())
 def dataset(self,kind,items):
  fields=list(dict.fromkeys(k for r in items for k in r));stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n');writer.writeheader();writer.writerows(items);r=self.c.post(self.base+'/artifacts',files={'file':('explicit-fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);mapping=self.post(self.base+'/business-policies',dict(name='Explicit '+kind,purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,identity_fields=[fields[0]],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k==fields[0] else 'text',required=False)) for k in fields])))['definition']['version'];j=self.post(self.base+'/datasets',dict(name='Explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=100),202);self.assertTrue(self.worker.run_once());return self.get(self.base+'/jobs/'+j['id']+'/result')['snapshot']['version']
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/strategies/launch',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def manual(self,expected=None):return dict(expected_version=expected,reason='Operator hypothesis edit',confirmed_manual_hypothesis=True,recommendations=[dict(category=k,text='Manual '+k+' hypothesis',basis_ids=[self.product['version']['id']]) for k in ['channel','placement','creative','bid']])
 def test_original202_four_categories_full_producer_ledger_and_separate_manual_cas(self):
  j,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,1);self.assertEqual([i['category'] for i in v['analysis']['recommendations']],['channel','placement','creative','bid']);self.assertEqual(v['analysis']['execution_state'],'not_submitted');self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertIn(self.observation['text'],r.json()['model_input']);self.assertEqual(len(r.json()['profile']['records']),3)
  path=self.local+'/results/'+v['version']['id']+'/revisions';key=str(uuid.uuid4());manual=self.post(path,self.manual(),key=key);self.assertEqual(self.post(path,self.manual(),key=key),manual);self.post(path,self.manual(),409);new=self.post(path,self.manual(manual['version']));self.assertEqual(new['version']['revision'],2);self.assertEqual(self.get(self.local+'/revisions/'+manual['version']['id']),manual);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['analysis'],v['analysis']);self.assertEqual(self.get(self.local+'/sources/revisions?plan='+v['version']['id'])['items'][0]['version'],new['version'])
 def test_scope_unknown_evidence_and_fixed_policy_inputs(self):
  for k in ['product_version','profile_version','evidence_versions','window','policy_version','model_version']:self.submit({n:v for n,v in self.payload.items() if n!=k},422)
  self.submit(dict(self.payload,calculation_mode='business'),403);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403);self.submit(dict(self.payload,policy_version=self.market),404)
  bad=self.dataset('source_document',[dict(self.observation,product_id='other'),dict(self.observation,observation_id='wrong-market',market='other')]);self.payload['evidence_versions']=[bad];_,v=self.complete();self.assertEqual(len(v['analysis']['excluded']),2);self.assertTrue(any('缺同商品' in g for g in v['analysis']['gaps']));self.assertNotIn(self.observation['text'],v['ledger']['model_input'])
 def test_invalid_model_has_no_partial_success_retry_and_current_policy(self):
  self.worker.copy_transport=ModelDouble('{"distribution_id":"D1","creative_ids":["invented"],"bid_id":"B1"}');j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertIsNone(j['output_version']);self.worker.copy_transport=ModelDouble();retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.worker.run_once();done=self.get(self.base+'/jobs/'+retry['id']);self.assertEqual(done['state'],'succeeded',done['problems']);v=self.get(self.local+'/results/'+done['output_version']['id']);old=self.policy
  self.post(self.base+'/business-policies/'+old['id']+'/versions',dict(name='New assumptions',purpose='analytics',expected_version=old,definition=dict(self.policy_definition,assumptions='new assumptions')));self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_sources_and_readonly_history(self):
  _,v=self.complete()
  for resource in ['products','profiles','market','policies','jobs','results']:
   result=self.get(self.local+'/sources/'+resource+'?limit=1');self.assertTrue(result['items'],resource)
  with self.store.connection() as db:before=db.total_changes;db.execute('BEGIN IMMEDIATE');self.get(self.local+'/sources/results');self.assertEqual(db.total_changes,before)
 def test_strict_selection_no_free_prose_duplicate_ids_or_wrong_pair(self):
  options=dict(distributions=self.policy_definition['distributions'],creatives=[dict(id='C1')])
  for raw in ['{}','{"distribution_id":"D1","creative_ids":["C1"],"bid_id":"B2"}','{"distribution_id":"D1","creative_ids":["C1","C1"],"bid_id":"B1"}','{"distribution_id":"D1","creative_ids":["C1"],"bid_id":"B1","claim":"invented"}']:
   with self.assertRaises(Failure):parse(raw,options)
 def test_original_command_and_manual_inspection_do_not_duplicate(self):
  j=self.submit(key='launch-original');self.assertEqual(self.submit(key='launch-original'),j);self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='planLaunch',key='launch-original',payload=self.payload))['value'],j);self.worker.run_once();done=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+done['output_version']['id']);p=self.manual();saved=self.post(self.local+'/results/'+v['version']['id']+'/revisions',p,key='manual-original');found=self.post(self.local+'/commands:inspect',dict(operation='reviseLaunch:'+v['version']['id'],key='manual-original',payload=p));self.assertEqual(found['value'],saved);self.assertEqual(self.worker.copy_transport.calls,1)
 def test_transitive_profile_source_revoke_blocks_replay_job_result_revision_download(self):
  j=self.submit(key='original');self.worker.run_once();done=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+done['output_version']['id']);manual=self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),key='manual');source=self.profile_payload['tag_versions'][0]['id']
  with self.store.transaction() as db:old=db.execute('select origin from origins where id=?',(source,)).fetchone()[0];db.execute("update origins set origin='revoked' where id=?",(source,))
  self.submit(status=403,key='original')
  for path in [self.base+'/jobs/'+j['id'],self.base+'/jobs/'+j['id']+'/result',self.local+'/results/'+v['version']['id'],self.local+'/revisions/'+manual['version']['id'],self.base+'/artifacts/'+manual['artifact']['version']['id']+'/content',self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,403)
  self.post(self.local+'/results/'+v['version']['id']+'/revisions',self.manual(),403,key='manual')
  with self.store.transaction() as db:db.execute('update origins set origin=? where id=?',(old,source));db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403)
 def test_source_and_write_permission_loss_during_model_prevent_publication(self):
  def revoke(check):
   with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.prepare'",(self.w,))
   check()
  self.worker.copy_transport=ModelDouble(hook=revoke);j=self.submit();self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_cancellation_and_exact_control_inspection(self):
  j=self.submit()
  def cancel(check):
   current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.post(self.base+'/jobs/'+j['id']+':cancel',p,key='cancel010');self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='cancel010',payload=p))['state'],'recorded');check()
  self.worker.copy_transport=ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_lease_fencing_reclaims_without_partial_result(self):
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);Worker(self.store,copy_transport=ModelDouble()).run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
 def test_ledger_tamper_and_atomic_publication(self):
  j,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  for path in [self.local+'/results/'+v['version']['id'],self.base+'/jobs/'+j['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,409)
  j=self.submit();original=self.store.put
  def fail(db,w,kind,*a,**kw):
   if kind=='launch_result':raise Failure(500,'Explicit unit publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
  with self.store.connection() as db:self.assertEqual(db.execute("select count(*) from objects where kind='launch_result'").fetchone()[0],1)
 def test_profile_refresh_and_model_change_are_historical(self):
  _,v=self.complete();self.f.fixture.result(self.f.post('/profiles:refresh',self.profile_payload,202));self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_stateless_pages_bound_to_resource_limit_and_no_database_writes(self):
  self.complete();self.dataset('source_document',[dict(self.observation,observation_id='second')])
  with self.store.connection() as db:
   before=db.execute('select count(*) from pages').fetchone()[0];db.execute('BEGIN IMMEDIATE');page=self.get(self.local+'/sources/market?limit=1');cursor=page['page']['next_cursor'];self.assertTrue(cursor);self.get(self.local+'/sources/market?limit=1&cursor='+cursor);self.post(self.local+'/commands:inspect',dict(operation='planLaunch',key='not-recorded',payload=self.payload));self.assertEqual(db.execute('select count(*) from pages').fetchone()[0],before);db.rollback()
  self.get(self.local+'/sources/market?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/profiles?limit=1&cursor='+cursor,409)
 def test_policy_wrong_currency_caps_unknown_ids_and_manual_shape_reject(self):
  for change in [dict(currency='XXX'),dict(bid_cap_minor=10),dict(distributions=[dict(self.policy_definition['distributions'][0],bid_ids=['unknown'])])]:self.post(self.base+'/business-policies',dict(name='Bad policy',purpose='analytics',definition=dict(self.policy_definition,**change)),422)
  _,v=self.complete();path=self.local+'/results/'+v['version']['id']+'/revisions'
  for bad in [[],{},dict(self.manual(),recommendations=[]),dict(self.manual(),recommendations=[dict(category=k,text='x',basis_ids=['invented']) for k in ['channel','placement','creative','bid']])]:self.post(path,bad,422)

 def test_original016_reviewed_creative_and_revision_applicability(self):
  import test_copy_source_review,test_tagging
  f=test_copy_source_review.CopySourceReviewTests('runTest');f.setUp();self.addCleanup(f.doCleanups);review=f.post();t=LaunchTests('runTest');t.c,t.w,t.base,t.store=f.c,f.w,f.base,f.c.app.state.store;t.worker=Worker(t.store,copy_transport=ModelDouble('{"distribution_id":"D1","creative_ids":["C2","C1"],"bid_id":"B1"}'));t.local='/local/workspaces/'+t.w+'/launch'
  tags=test_tagging.TaggingTests('runTest');tags.c,tags.w,tags.base,tags.app,tags.worker,tags.n=t.c,t.w,t.base,t.c.app,t.worker,10000
  profile=test_profiles.ProfilesTests('runTest');profile.fixture=tags;profile.c,profile.w,profile.base,profile.app,profile.worker=t.c,t.w,t.base,t.c.app,t.worker
  source,_,_=tags.source();rule=tags.policy([test_tagging.tag('repeat',test_tagging.condition('orders','gte','2'))]);profile.tags=tags.result(tags.calculate([source],rule))['data']['tag_snapshot'];pp=profile.setup_payload();pv=tags.result(tags.post('/profiles:refresh',pp,202))['data']['profile_snapshot'];t.product=t.get('/local/workspaces/'+t.w+'/selling-points/products/versions/'+review['product_version']['id'])['product'];t.product=t.get('/local/workspaces/'+t.w+'/selling-points/products/'+t.product['product_id'])['product'];pd=dict(self.policy_definition,product_version=t.product['version'],profile_version=pv);policy=t.post(t.base+'/business-policies',dict(name='Creative source plan',purpose='analytics',definition=pd))['definition']['version'];market=t.dataset('source_document',[dict(self.observation,product_id=t.product['product_id'])]);t.payload=dict(self.payload,product_version=t.product['version'],profile_version=pv,policy_version=policy,evidence_versions=[market,review['version']],model_version=t.get(t.local+'/setup')['model_version']);_,v=t.complete();creative=v['analysis']['recommendations'][2]['candidate'];self.assertEqual(creative[0]['source_version'],review['version']);self.assertEqual(creative[0]['kind'],'source_reviewed_draft');self.assertFalse(creative[0]['facts_verified']);self.assertEqual(creative[0]['text']['headline'],f.copy['headline']);f.post(f.payload(False));t.submit(status=409);self.assertEqual(t.get(t.local+'/results/'+v['version']['id'])['applicability'],'historical')
