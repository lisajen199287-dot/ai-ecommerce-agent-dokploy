"""Original029 public seam, scoped evidence, atomic jobs and explicit model double."""
import copy,csv,io,json,unittest,uuid
from unittest.mock import patch
import test_reviews
from aiec.worker import Worker
from aiec.store import Failure,digest
from aiec.selling_points import LOCK,VERSIONS
from aiec.marketing_inputs import parse,rows,supported_patterns

class ModelDouble:
 def __init__(self,raw=None,hook=None):self.raw,self.hook,self.calls=raw,hook,0
 def run(self,text,definition,check):
  self.calls+=1;check()
  if self.hook:self.hook(check)
  check();raw=self.raw if self.raw is not None else json.dumps(dict(insights=[dict(pattern='ad_message_observation',refs=['A1']),dict(pattern='creator_involvement',refs=['C1']),dict(pattern='traffic_mix',refs=['T1','T2']),dict(pattern='cross_source_campaign',refs=['A1','C1'])]))
  return dict(raw=raw,source_sha256=digest(text.encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=120,output_tokens=60,load_seconds=.1,total_seconds=.2,ended=True)

class MarketingTests(unittest.TestCase):
 def setUp(self):
  self.f=test_reviews.ReviewTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.store;_,self.review=self.f.complete();self.local='/local/workspaces/'+self.w+'/marketing';self.worker=Worker(self.store,copy_transport=ModelDouble());self.id=str(uuid.uuid4());self.scope=self.f.payload['window']
  with self.store.transaction() as db:db.execute("update settings set value=? where key='text_runtime'",(json.dumps(dict(enabled=True)),))
  p=dict(target_url='https://example.com/a',external_store=None,metrics=['ads','creators','traffic','reviews'],schedule=dict(frequency='manual',time_zone='UTC'),enabled=False,expected_version=None);self.configuration=p
  response=self.c.put(self.base+'/competitor-monitors/'+self.id,json=p,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(response.status_code,200,response.text);self.competitor=response.json()['data']['data']['configuration_version']
  self.ad=dict(observation_id='ad1',competitor_id=self.id,market=self.scope['market'],source_url='https://example.com/ads',observed_at='2026-10-30T00:00:00Z',text='Explicit fictional ad statement:repairable parts;no spend information.',campaign_id='fictional-campaign')
  self.creator=dict(self.ad,observation_id='creator1',source_url='https://example.com/creator',text='Explicit fictional creator participation statement,paid status unknown.',collaboration_state='mentioned')
  self.traffic=dict(self.ad,observation_id='traffic1',text='Explicit fictional traffic script,not measured visitors.',channel='search',basis_points='6000',window_start=self.scope['start'],window_end=self.scope['end'],measurement_basis='fictional_script',denominator='100',unit='visits')
  self.ads=self.dataset('competitor_ad',[self.ad]);self.creators=self.dataset('creator_collaboration',[self.creator]);self.traffic_source=self.dataset('traffic',[self.traffic,dict(self.traffic,observation_id='traffic2',channel='direct',basis_points='3000')]);model=self.get(self.local+'/setup')['model_version'];self.payload=dict(competitor_version=self.competitor,ad_snapshot=self.ads,creator_snapshot=self.creators,traffic_snapshot=self.traffic_source,review_analysis_version=self.review['version'],window=self.scope,model_version=model,calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def get(self,path,status=200):return self.f.get(path,status)
 def post(self,path,p,status=200,key=None):return self.f.request(path,p,status,key)
 def dataset(self,kind,items):
  fields=list(dict.fromkeys(k for row in items for k in row));stream=io.StringIO(newline='');writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n');writer.writeheader();writer.writerows(items);r=self.c.post(self.base+'/artifacts',files={'file':('explicit-fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);mapping=self.post(self.base+'/business-policies',dict(name='Explicit fixed '+kind,purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,identity_fields=['observation_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='observation_id' else 'text',required=False)) for k in fields])))['definition']['version'];j=self.post(self.base+'/datasets',dict(name='Explicit fictional '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=100),202);self.assertTrue(self.worker.run_once());return self.get(self.base+'/jobs/'+j['id']+'/result')['snapshot']['version']
 def submit(self,p=None,status=202,key=None):return self.post(self.base+'/competitor-marketing:analyze',p or self.payload,status,key)
 def complete(self):
  j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
 def test_original202_four_category_brief_full_ledger_exact_sources_and_unknown_coverage(self):
  j,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,1);self.assertEqual(len(v['analysis']['insights']),4);self.assertEqual(v['analysis']['review_scope']['state'],'available');s=next(s for s in v['analysis']['sources'] if s['category']=='traffic');self.assertEqual(s['traffic']['covered_basis_points'],9000);self.assertEqual(s['traffic']['unknown_basis_points'],1000);self.assertEqual(v['result']['data']['report']['window'],self.scope);self.assertTrue(all(x['state']=='hypothesis' for x in v['analysis']['insights']));self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['analysis'],v['analysis']);self.assertIn(self.ad['text'],r.json()['model_input']);self.assertIn('original bad battery quote',r.json()['model_input']);self.assertEqual(v['analysis']['sources'][0]['rows'][0]['text'],self.ad['text'])
 def test_null_sources_gap_has_no_neural_call_and_preserves_required_original_inputs(self):
  self.payload.update(ad_snapshot=None,creator_snapshot=None,traffic_snapshot=None);_,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,0);self.assertEqual(v['analysis']['insights'],[]);self.assertTrue(all(s['state']=='missing' for s in v['analysis']['sources']));self.assertEqual(v['analysis']['model_calls'],0);self.assertEqual(len(v['result']['data']['report']['sections']),1)
 def test_explicit_scope_model_kind_and_original_required_keys(self):
  self.submit({k:v for k,v in self.payload.items() if k!='ad_snapshot'},422);self.submit({k:v for k,v in self.payload.items() if k!='model_version'},422);self.submit(dict(self.payload,calculation_mode='business'),403);self.submit(dict(self.payload,confirmed_public_or_fictional=False),403);self.submit(dict(self.payload,ad_snapshot=self.traffic_source),422);self.post(self.base.replace(self.w,self.f.other)+'/competitor-marketing:analyze',self.payload,404)
 def test_market_target_window_and_unknown_are_exclusions_not_combined_evidence(self):
  variants=[dict(self.ad,observation_id='a',market='different market'),dict(self.ad,observation_id='b',competitor_id='different target'),dict(self.ad,observation_id='c',observed_at=self.scope['end']),dict(self.ad,observation_id='d',text=''),dict(self.ad,observation_id='e',source_url='javascript:bad')];self.payload.update(ad_snapshot=self.dataset('competitor_ad',variants),creator_snapshot=None,traffic_snapshot=None);_,v=self.complete();self.assertEqual(self.worker.copy_transport.calls,0);s=v['analysis']['sources'][0];self.assertEqual(s['rows'],[]);self.assertEqual(len(s['excluded']),5)
 def test_traffic_mixed_measurement_unit_denominator_duplicate_and_overflow_are_rejected(self):
  for change in [dict(denominator='200'),dict(unit='sessions'),dict(measurement_basis='estimate'),dict(channel='search'),dict(basis_points='5000')]:
   second=dict(self.traffic,observation_id='traffic2',channel='direct',basis_points='3000');second.update(change);source=self.dataset('traffic',[self.traffic,second]);self.submit(dict(self.payload,traffic_snapshot=source),422)
 def test_wrong_traffic_statistical_window_is_missing_not_zero(self):
  self.payload.update(ad_snapshot=None,creator_snapshot=None,traffic_snapshot=self.dataset('traffic',[dict(self.traffic,window_end='2026-11-02T00:00:00Z')]));_,v=self.complete();s=v['analysis']['sources'][2];self.assertEqual(s['state'],'missing');self.assertIsNone(s['traffic']);self.assertEqual(self.worker.copy_transport.calls,0)
 def test_bad_model_refs_and_cross_campaign_fail_without_partial_brief_then_retry_original(self):
  self.worker.copy_transport=ModelDouble(raw='{"insights":[{"pattern":"ad_message_observation","refs":["invented"]}]}');j=self.submit();self.worker.run_once();failed=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=failed['revision']));self.worker.copy_transport=ModelDouble();self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
 def test_original_key_inspection_replay_and_payload_conflict_do_not_duplicate(self):
  j=self.submit(key='original');self.assertEqual(self.submit(key='original'),j);found=self.post(self.local+'/commands:inspect',dict(operation='reverseMarketingStrategy',key='original',payload=self.payload));self.assertEqual(found['value'],j);self.submit(dict(self.payload,ad_snapshot=None),409,key='original');self.worker.run_once();self.assertEqual(self.worker.copy_transport.calls,1)
 def test_source_and_current_read_permission_revoke_block_job_result_cache_download(self):
  j=self.submit(key='revoked');self.worker.run_once();job=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+job['output_version']['id'])
  with self.store.transaction() as db:old=db.execute('select origin from origins where id=?',(self.ads['id'],)).fetchone()[0];db.execute("update origins set origin='revoked' where id=?",(self.ads['id'],))
  self.submit(status=403,key='revoked');self.get(self.base+'/jobs/'+j['id'],403);self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
  with self.store.transaction() as db:db.execute('update origins set origin=? where id=?',(old,self.ads['id']));db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
  self.get(self.local+'/results/'+v['version']['id'],403)
 def test_write_permission_loss_during_model_cannot_publish(self):
  def revoke(check):
   with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.prepare'",(self.w,))
   check()
  self.worker.copy_transport=ModelDouble(hook=revoke);j=self.submit();self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_cancel_and_original_control_receipt_inspection(self):
  j=self.submit()
  def cancel(check):
   current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.post(self.base+'/jobs/'+j['id']+':cancel',p,key='cancel029');self.assertEqual(self.post(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='cancel029',payload=p))['state'],'recorded');check()
  self.worker.copy_transport=ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/sources/results')['items'],[])
 def test_lease_loss_and_reclaim_keep_original_sources(self):
  j=self.submit()
  def steal(check):
   with self.store.transaction() as db:db.execute('update jobs set epoch=epoch+1,lease=0 where id=?',(j['id'],))
   check()
  self.worker.copy_transport=ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/sources/results')['items'],[]);Worker(self.store,copy_transport=ModelDouble()).run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
 def test_ledger_tamper_blocks_result_job_and_download(self):
  j,v=self.complete()
  with self.store.transaction() as db:db.execute('update objects set content=? where id=?',(b'{}',v['artifact']['version']['id']))
  for path in [self.local+'/results/'+v['version']['id'],self.base+'/jobs/'+j['id'],self.base+'/artifacts/'+v['artifact']['version']['id']+'/content']:self.get(path,409)
 def test_atomic_publication_failure_leaves_no_partial_report(self):
  j=self.submit();original=self.store.put
  def fail(db,w,kind,*a,**kw):
   if kind=='marketing_result':raise Failure(500,'Explicit unit publication failure')
   return original(db,w,kind,*a,**kw)
  with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
  self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
  with self.store.connection() as db:self.assertEqual(db.execute("select count(*) from objects where kind in ('marketing_result','marketing_brief')").fetchone()[0],0)
 def test_configuration_and_model_change_fence_new_work_keep_old_history(self):
  _,v=self.complete();p=dict(self.configuration,expected_version=self.competitor,enabled=True);r=self.c.put(self.base+'/competitor-monitors/'+self.id,json=p,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
 def test_read_paths_signed_pagination_under_writer_and_scope_bound(self):
  j,v=self.complete();self.dataset('competitor_ad',[dict(self.ad,observation_id='second')])
  with self.store.connection() as db:
   before=db.execute('select count(*) from pages').fetchone()[0];db.execute('BEGIN IMMEDIATE')
   for path in ['/setup','/sources/competitors','/sources/reviews','/sources/ads','/sources/creators','/sources/traffic','/sources/jobs','/sources/results','/results/'+v['version']['id']]:self.get(self.local+path)
   self.post(self.local+'/commands:inspect',dict(operation='reverseMarketingStrategy',key='missing',payload=self.payload));first=self.get(self.local+'/sources/ads?limit=1');cursor=first['page']['next_cursor'];self.assertTrue(cursor);second=self.get(self.local+'/sources/ads?limit=1&cursor='+cursor);self.assertNotEqual(first['items'][0]['version'],second['items'][0]['version']);self.assertEqual(db.execute('select count(*) from pages').fetchone()[0],before);db.rollback()
  self.get(self.local+'/sources/ads?limit=2&cursor='+cursor,409);self.get(self.local+'/sources/ads?limit=1&cursor='+cursor+'bad',409)

 def test_complete_source_limits_reject_instead_of_prefix_sampling(self):
  many=[dict(self.ad,observation_id='ad'+str(i)) for i in range(31)];source=self.dataset('competitor_ad',many);self.submit(dict(self.payload,ad_snapshot=source,creator_snapshot=None,traffic_snapshot=None),413)
  long=[dict(self.ad,observation_id='long'+str(i),text='explicit fictional '+('x'*7000)) for i in range(4)];source=self.dataset('competitor_ad',long);self.submit(dict(self.payload,ad_snapshot=source,creator_snapshot=None,traffic_snapshot=None),413);self.assertEqual(self.worker.copy_transport.calls,0)
 def test_model_profile_change_fences_new_work_but_old_result_remains_readable(self):
  _,v=self.complete()
  with self.store.transaction() as db:
   old=self.store.object(db,self.w,self.payload['model_version']['id'])[0];new=self.store.put(db,self.w,'marketing_model',dict({k:x for k,x in old.items() if k!='version'},explicit_test_revision='2'));db.execute('update settings set value=? where key=?',(json.dumps(new['version']),'marketing_model:'+self.w))
  self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')

class MarketingInputTests(unittest.TestCase):
 def test_strict_model_has_no_extra_prose_unknown_refs_wrong_categories_or_duplicate_keys(self):
  evidence=[dict(model_id='A1',category='ads',campaign_id='c1'),dict(model_id='C1',category='creators',campaign_id='c2')]
  for raw in ['{"insights":[],"claim":"invented"}','{"insights":[],"insights":[]}','{"insights":NaN}','{"insights":[{"pattern":"creator_involvement","refs":["A1"]}]}']:
   with self.assertRaises(Failure):parse(raw,evidence)
  self.assertEqual(parse('{"insights":[]}',evidence),dict(insights=[],rejected_insights=[],reference_normalizations=[]))

 def test_missing_campaign_association_retains_supported_interpretation_and_rejected_model_refs(self):
  evidence=[dict(model_id='A1',category='ads',campaign_id=None),dict(model_id='C1',category='creators',campaign_id=None)];raw='{"insights":[{"pattern":"ad_message_observation","refs":["A1"]},{"pattern":"cross_source_campaign","refs":["A1","C1"]}]}'
  value=parse(raw,evidence);self.assertEqual(value['insights'],[dict(pattern='ad_message_observation',refs=['A1'])]);self.assertEqual(value['rejected_insights'][0]['refs'],['A1','C1']);self.assertIn('未采用',value['rejected_insights'][0]['reason']);self.assertNotIn('cross_source_campaign',supported_patterns(evidence));self.assertNotIn('traffic_mix',supported_patterns(evidence));self.assertEqual(set(supported_patterns(evidence)),{'ad_message_observation','creator_involvement'})

 def test_exact_original_observation_ids_resolve_without_guessing_and_keep_mapping(self):
  evidence=[dict(model_id='A1',observation_id='source-ad',category='ads',campaign_id=None),dict(model_id='C1',observation_id='source-creator',category='creators',campaign_id=None)];raw='{"insights":[{"pattern":"ad_message_observation","refs":["source-ad"]},{"pattern":"creator_involvement","refs":["source-creator"]}]}'
  result=parse(raw,evidence);self.assertEqual([i['refs'] for i in result['insights']],[['A1'],['C1']]);self.assertEqual([i['original_model_ref'] for i in result['reference_normalizations']],['source-ad','source-creator']);self.assertEqual(result['rejected_insights'],[])
 def test_original_id_alias_collision_and_duplicate_canonical_reference_are_rejected(self):
  raw='{"insights":[{"pattern":"ad_message_observation","refs":["source-ad"]}]}'
  for evidence in [[dict(model_id='A1',observation_id='source-ad',category='ads',campaign_id=None),dict(model_id='A2',observation_id='source-ad',category='ads',campaign_id=None)],[dict(model_id='A1',observation_id='A2',category='ads',campaign_id=None),dict(model_id='A2',observation_id='source-ad',category='ads',campaign_id=None)]]:
   payload=raw if evidence[0]['observation_id']=='source-ad' else raw.replace('source-ad','A2')
   with self.assertRaises(Failure):parse(payload,evidence)
  evidence=[dict(model_id='A1',observation_id='source-ad',category='ads',campaign_id=None)]
  with self.assertRaises(Failure):parse('{"insights":[{"pattern":"ad_message_observation","refs":["A1","source-ad"]}]}',evidence)
