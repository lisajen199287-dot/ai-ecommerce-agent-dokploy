import copy,json,tempfile,unittest,uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec.concepts import Concepts
from aiec.concept_codec import literal_candidates
from aiec.store import Failure
from aiec.store import digest

FIXTURE=Path(__file__).resolve().parents[3]/'fixtures/concepts-simulation-20261031'


class ConceptSourceCaseTests(unittest.TestCase):
 def test_model_case_only_candidate_recovers_unique_original_phrase(self):
  raw=json.dumps({'candidates':[{'term':'mma forum','record_id':'p001s00000'}]})
  self.assertEqual(literal_candidates(raw,[{'record_id':'p001s00000','text':'some MMA forum on his phone'}]),[{'term':'MMA forum','record_id':'p001s00000'}])
  self.assertEqual(json.loads(raw)['candidates'][0]['term'],'mma forum')

 def test_case_reconciliation_rejects_ambiguous_partial_wrong_post_and_unicode(self):
  for term,text,record in [('Usb','USB usb','p'),('Phone','smartphone','p'),('mma forum','some MMA forum','other'),('σ','Σ','p')]:
   with self.subTest(term=term,text=text,record=record),self.assertRaises(Failure):
    literal_candidates(json.dumps({'candidates':[{'term':term,'record_id':record}]}),[{'record_id':'p','text':text}])

 def test_exact_original_phrase_keeps_existing_case_and_duplicate_counting_semantics(self):
  raw=json.dumps({'candidates':[{'term':'USB','record_id':'p'}]})
  self.assertEqual(literal_candidates(raw,[{'record_id':'p','text':'USB usb USB'}]),[{'term':'USB','record_id':'p'}])


class ExplicitConceptDouble:
 def __init__(self):self.calls=[];self.bad=None
 def run(self,text,definition,check):
  check();self.calls.append(text);posts=json.loads(text)['posts'];candidates=[]
  for term in ['refill loops','pocket repair kits']:
   post=next((p for p in posts if term in p['text']),None)
   if post:candidates.append(dict(term=term,record_id=post['record_id']))
  raw=json.dumps(dict(candidates=candidates));raw=self.bad if self.bad is not None else raw
  return dict(raw=raw,source_sha256=digest(text.encode()),model_revision=definition['lock']['revision'],versions=definition['runtime_versions'],device='cpu',threads=8,input_tokens=100,output_tokens=50,ended=True,load_seconds=0,total_seconds=0)


class ConceptsTests(unittest.TestCase):
 def setUp(self):
  self.folder=tempfile.TemporaryDirectory();self.addCleanup(self.folder.cleanup);self.app=create_app(self.folder.name);self.store=self.app.state.store;self.c=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});self.addCleanup(self.c.close);session=self.c.post('/local/session').json();self.c.headers['Authorization']='Bearer '+session['token'];self.w,self.other=[w['id'] for w in session['workspaces']];self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/concepts';self.fake=ExplicitConceptDouble();self.module=Concepts(self.store,Worker(self.store).service.contracts);self.module.initialize()
  with self.store.transaction() as db:
   self.actor=self.store.context(db)['actor'];db.execute("UPDATE settings SET value=? WHERE key='text_runtime'",(json.dumps(dict(enabled=True)),));self.model=self.module.setup(db,self.actor,self.w)['model_version']
  self.mapping=self.policy(json.loads((FIXTURE/'mapping.json').read_text()));r=self.c.post(self.base+'/artifacts',files={'file':('explicit-fictional-ugc.csv',(FIXTURE/'ugc.csv').read_bytes(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.upload=r.json()['data'];job=self.post('/datasets',dict(name='明确虚构UGC',dataset_kind='ugc',source=dict(mode='artifact',artifact_version=self.upload['version']),mapping_version=self.mapping['definition']['version'],purpose='analytics',maximum_records=500),202);self.assertTrue(Worker(self.store).run_once());self.source=self.c.get(self.base+'/jobs/'+job['id']+'/result').json()['data']['snapshot']['version'];self.definition=json.loads((FIXTURE/'baseline.json').read_text());self.baseline=self.policy(self.definition);self.payload=dict(ugc_snapshot=self.source,baseline_dictionary=self.baseline['definition']['version'],model_version=self.model,window=json.loads((FIXTURE/'window.json').read_text()),calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
 def post(self,path,value,status=200,key=None):
  r=self.c.post(self.base+path,json=value,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())
 def policy(self,definition):return self.post('/business-policies',dict(name='明确虚构概念基准',purpose='analytics',definition=definition))
 def queue(self,payload=None,status=202,key=None):return self.post('/concepts:mine',payload or self.payload,status,key)
 def job(self,job):return self.c.get(self.base+'/jobs/'+job['id']).json()['data']
 def runjob(self,job):self.assertTrue(Worker(self.store,concept_transport=self.fake).run_once());return self.job(job)
 def result(self,job):
  r=self.c.get(self.local+'/results/'+self.job(job)['output_version']['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
 def count(self,kind):
  with self.store.connection() as db:return db.execute('SELECT COUNT(*) FROM objects WHERE kind=?',(kind,)).fetchone()[0]

 def test_native_fixed_ugc_baseline_model_returns_literal_concepts_and_hash_verified_report(self):
  key=str(uuid.uuid4());job=self.queue(key=key);self.assertEqual(self.queue(key=key)['id'],job['id']);done=self.runjob(job);self.assertEqual(done['state'],'succeeded',done);read=self.result(job);themes=read['result']['data']['concepts'];self.assertEqual(len(themes),1);self.assertEqual(themes[0]['label'],'refill loops');self.assertEqual(themes[0]['count'],dict(state='known',value=2));self.assertEqual(len(themes[0]['examples']),4);self.assertEqual(read['analysis']['counts']['in_window_posts'],4);self.assertTrue(read['review_required']);self.assertEqual(read['quality_state'],'unknown');self.assertEqual(len(self.fake.calls),1)
  for artifact in [read['corpus'],read['artifact']]:
   r=self.c.get(self.base+'/artifacts/'+artifact['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),artifact['version']['sha256'])
  self.assertEqual(len(job['input_versions']),3);self.assertEqual(read['applicability']['state'],'fixed_inputs_unchanged');self.assertEqual(self.count('concept_result'),1)

 def test_default_business_unconfirmed_kind_hash_space_and_window_fail_before_queue(self):
  self.queue({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose','confirmed_public_or_fictional']},403)
  for p in [dict(calculation_mode='business'),dict(confirmed_public_or_fictional=False),dict(purpose='advertising')]:self.queue(dict(self.payload,**p),422 if p.get('purpose')=='advertising' else 403)
  self.queue(dict(self.payload,ugc_snapshot=self.model),404);bad=copy.deepcopy(self.payload);bad['model_version']['sha256']='0'*64;self.queue(bad,409);self.queue(dict(self.payload,window=dict(self.payload['window'],start=self.payload['window']['end'])),422)
  r=self.c.post('/v1/workspaces/'+self.other+'/concepts:mine',json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,404);self.assertEqual(self.count('concept_result'),0)

 def test_baseline_revision_invalidates_queued_job_and_cached_submit_not_original_inputs(self):
  key=str(uuid.uuid4());job=self.queue(key=key);new=copy.deepcopy(self.definition);new['terms'].append('refill loops');self.post('/business-policies/'+self.baseline['head']['policy_id']+'/versions',dict(name='新的固定基准',purpose='analytics',definition=new,expected_version=self.baseline['definition']['version']));self.queue(status=409,key=key);done=self.runjob(job);self.assertEqual(done['state'],'failed');self.assertEqual(self.fake.calls,[]);self.assertEqual(self.count('concept_result'),0)

 def test_source_withdrawal_and_role_revocation_guard_history_reports_and_cached_commands(self):
  key=str(uuid.uuid4());job=self.queue(key=key);self.assertEqual(self.runjob(job)['state'],'succeeded');read=self.result(job)
  with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.upload['version']['id'],))
  paths=[self.local+'/results/'+read['version']['id'],self.base+'/jobs/'+job['id'],self.base+'/jobs/'+job['id']+'/result',self.base+'/artifacts/'+read['artifact']['version']['id'],self.base+'/artifacts/'+read['artifact']['version']['id']+'/content',self.base+'/artifacts/'+read['corpus']['version']['id']+'/content']
  for path in paths:self.assertEqual(self.c.get(path).status_code,403,path)
  self.queue(status=403,key=key)
  with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
  self.assertEqual(self.c.get(self.local+'/setup').status_code,403)

 def test_invalid_model_output_and_transaction_failure_never_publish_partial_concepts(self):
  self.fake.bad='{"candidates":[{"term":"invented","record_id":"missing"}]}';job=self.queue();self.assertEqual(self.runjob(job)['state'],'failed');self.assertEqual(self.count('concept_result'),0);self.assertEqual(self.count('concept_report'),0)
  self.fake.bad=None;job=self.queue();original=self.store.put
  def fail(db,w,kind,*args,**kw):
   value=original(db,w,kind,*args,**kw)
   if kind=='concept_result':raise RuntimeError('injected concept persistence failure')
   return value
  before=self.count('artifact')
  with patch.object(self.store,'put',side_effect=fail):self.assertEqual(self.runjob(job)['state'],'failed')
  self.assertEqual(self.count('artifact'),before);self.assertEqual(self.count('concept_report'),0)

 def test_cancel_retry_concurrent_workers_model_empty_and_no_data_are_distinct(self):
  job=self.queue();receipt=self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(receipt['observed_state'],'cancelled');retry=self.post('/jobs/'+job['id']+':retry',dict(expected_revision=self.job(job)['revision']));self.assertEqual(retry['input_versions'],job['input_versions'])
  with ThreadPoolExecutor(max_workers=2) as pool:observed=list(pool.map(lambda _:Worker(self.store,concept_transport=self.fake).run_once(),range(2)))
  self.assertEqual(sorted(observed),[False,True]);self.assertEqual(self.job(retry)['state'],'succeeded');self.assertEqual(len(self.fake.calls),1)
  self.fake.bad='{"candidates":[]}';job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');self.assertEqual(self.result(job)['analysis']['state'],'model_empty');before=len(self.fake.calls);payload=copy.deepcopy(self.payload);payload['window']['market']='FR';reference=copy.deepcopy(self.definition);reference['baseline_window']['market']='FR';rule=self.policy(reference);payload['baseline_dictionary']=rule['definition']['version'];job=self.queue(payload);self.assertEqual(self.runjob(job)['state'],'succeeded');self.assertEqual(self.result(job)['analysis']['state'],'no_data');self.assertEqual(len(self.fake.calls),before)

 def test_rule_revision_leaves_historical_view_but_blocks_old_blob_export(self):
  job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');read=self.result(job);self.post('/business-policies/'+self.baseline['head']['policy_id']+'/versions',dict(name='新基准',purpose='analytics',definition=self.definition,expected_version=self.baseline['definition']['version']));old=self.result(job);self.assertEqual(old['applicability']['state'],'historical_inputs');self.assertEqual(self.c.get(self.base+'/artifacts/'+read['artifact']['version']['id']+'/content').status_code,409)

 def test_running_cancel_and_forged_model_receipts_do_not_publish_reports(self):
  job=self.queue()
  def cancel(text,definition,check):
   current=self.job(job);self.post('/jobs/'+job['id']+':cancel',dict(expected_revision=current['revision']));check();raise AssertionError('Cancellation was ignored')
  with patch.object(self.fake,'run',side_effect=cancel):self.assertEqual(self.runjob(job)['state'],'cancelled')
  self.assertEqual(self.count('concept_result'),0);original=self.fake.run
  for changed in [dict(source_sha256='0'*64),dict(ended=False),dict(input_tokens=0)]:
   job=self.queue()
   def corrupt(text,definition,check):return dict(original(text,definition,check),**changed)
   with patch.object(self.fake,'run',side_effect=corrupt):self.assertEqual(self.runjob(job)['state'],'failed')
  self.assertEqual(self.count('concept_report'),0)

 def test_restart_preserves_fixed_result_and_tampered_content_is_not_served(self):
  job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');read=self.result(job);app=create_app(self.folder.name)
  with TestClient(app,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers)) as client:
   r=client.get(self.local+'/results/'+read['version']['id']);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['version'],read['version']);self.assertEqual(r.json()['data']['analysis'],read['analysis'])
  with self.store.transaction() as db:db.execute('UPDATE objects SET content=? WHERE id=?',(b'tampered',read['corpus']['version']['id']))
  self.assertEqual(self.c.get(self.base+'/artifacts/'+read['corpus']['version']['id']+'/content').status_code,409);self.assertEqual(self.c.get(self.local+'/results/'+read['version']['id']).status_code,409)
