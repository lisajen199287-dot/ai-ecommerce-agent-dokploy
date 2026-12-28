import copy
import json
import tempfile
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_application as fixture
from aiec.api import create_app
from aiec.worker import Worker
from aiec.store import digest,Failure
from aiec.selling_points import LOCK,VERSIONS
from aiec.text_codec import grounded_points,text_content

TEXT='😀 Test mug. Body material: 304 stainless steel. A folding handle reduces packing space. For adult hikers and campers.'


class TextTransportDouble:
    """Only subprocess transport is doubled; product/API/worker/publication use real storage."""
    def __init__(self,raw=None,hook=None):self.raw,self.hook=raw,hook;self.calls=0
    def run(self,value,check):
        self.calls+=1;check()
        if self.hook:self.hook(value,check)
        check();return dict(raw=self.raw if self.raw is not None else json.dumps([dict(category='material',quote='304 stainless steel'),dict(category='function',quote='A folding handle reduces packing space'),dict(category='audience',quote='adult hikers and campers')]),source_sha256=digest(value['text'].encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=90,output_tokens=60,load_seconds=.1,total_seconds=.2,ended=True)


class SellingPointTests(unittest.TestCase):
    def setUp(self):
        configured=patch('aiec.api.TextRunner.configured',return_value=True);configured.start();self.addCleanup(configured.stop)
        self.f=fixture.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown);self.c,self.w,self.base=self.f.client,self.f.workspace,self.f.base;self.local='/local/workspaces/'+self.w+'/selling-points';self.setup=self.c.get(self.local+'/setup').json()['data']
        initial=self.f.post('/datasets',self.f.prepare(b'store,variant,title,price,quantity\nA,90071992547409931,Camp,49.90,1\n'),202);self.assertTrue(self.f.worker.run_once());self.source=self.f.result(initial)['snapshot'];rows=self.c.get(self.base+'/datasets/'+self.source['version']['id']+'/records?purpose=analytics').json()['data']['items'];self.record=rows[0]
        self.product_input=dict(source_version=self.source['version'],record_id=self.record['record_id'],title_field='title',details_field=None,url_field=None)
        self.product=self.localpost('/products',self.product_input);self.details=self.localpost('/details',dict(text=TEXT,confirmed_public_or_fictional=True))
        self.payload=dict(product_version=self.product['product']['version'],details_artifact=self.details,product_url=None,model_version=self.setup['model_version'],calculation_mode='evaluation',purpose='analytics')

    def localpost(self,path,payload,status=200,key=None):
        r=self.c.post(self.local+path,json=payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def queue(self,payload=None,status=202,key=None):return self.f.post('/products/selling-points:extract',payload or self.payload,status,key)
    def runjob(self,job,runner=None):
        worker=Worker(self.f.app.state.store,text_runner=runner or TextTransportDouble());self.assertTrue(worker.run_once());return self.c.get(self.base+'/jobs/'+job['id']).json()['data']
    def current(self):return self.c.get(self.local+'/products/'+self.product['head']['product_id']).json()['data']

    def test_native_large_model_job_writes_product_and_fixed_result_with_exact_utf16_evidence(self):
        job=self.queue(key='extract');self.assertEqual(self.queue(key='extract')['id'],job['id']);done=self.runjob(job);self.assertEqual(done['state'],'succeeded',done)
        result=self.f.result(job);new=self.current();self.assertEqual(result['operation_id'],'extractSellingPoints');self.assertEqual(new['head']['revision'],2);self.assertEqual(new['product']['version'],result['data']['product_version']);self.assertEqual(new['product']['version']['revision'],2)
        self.assertEqual(new['product']['identity'],dict(store='A',variant='90071992547409931'));self.assertEqual(new['product']['selling_points_version'],done['output_version']);self.assertEqual(len(new['product']['selling_points']),3)
        point=result['data']['selling_points'][0];self.assertEqual(point['verification'],'unconfirmed');position=point['evidence'][0]['position'];start=TEXT.index('304');self.assertEqual(position['start'],start+1);self.assertEqual(position['offset_unit'],'utf16_code_unit');self.assertEqual(TEXT.encode('utf-16-le')[position['start']*2:position['end']*2].decode('utf-16-le'),'304 stainless steel')
        old=self.c.get(self.local+'/products/versions/'+self.payload['product_version']['id']).json()['data'];self.assertEqual(old['product']['selling_points'],[]);self.assertEqual(old['head'],new['head'])
        output=self.c.get(self.local+'/results/'+done['output_version']['id']);self.assertEqual(output.status_code,200);self.assertEqual(output.json()['data']['input_product_version'],self.payload['product_version']);self.assertEqual(output.json()['data']['model_version'],self.payload['model_version'])
        receipt=self.c.get(self.local+'/attempts/'+job['id']).json()['data'];self.assertEqual(receipt['state'],'succeeded');raw=self.c.get(self.base+'/artifacts/'+receipt['raw_response']['version']['id']+'/content');self.assertEqual(raw.status_code,200);self.assertIn('304 stainless steel',raw.json()['raw'])

    def test_product_is_one_fixed_record_and_reselecting_fields_does_not_silently_replace_it(self):
        self.assertEqual(self.localpost('/products',self.product_input)['product']['version'],self.product['product']['version']);self.assertEqual(self.c.get(self.local+'/products').json()['data']['items'][0]['product']['source_record_id'],self.record['record_id'])
        self.localpost('/products',dict(self.product_input,title_field='variant'),409);self.localpost('/products',dict(self.product_input,record_id='not-present'),404)
        bad=copy.deepcopy(self.product_input);bad['source_version']['sha256']='0'*64;self.localpost('/products',bad,409)

    def test_business_default_and_mixed_purpose_do_not_fallback_or_queue(self):
        for mode,purpose in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:self.queue(dict(self.payload,calculation_mode=mode,purpose=purpose),403)
        old={k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']};self.queue(old,403);self.queue(dict(old,purpose='analytics'),422)
        self.localpost('/details',dict(text=TEXT,confirmed_public_or_fictional=False),403)

    def test_entire_dataset_or_image_model_and_cross_space_cannot_be_used_as_product_or_text_model(self):
        self.queue(dict(self.payload,product_version=self.source['version']),404);self.queue(dict(self.payload,model_version=self.source['version']),404)
        r=self.c.post('/v1/workspaces/'+self.f.other+'/products/selling-points:extract',json=self.payload,headers={'Idempotency-Key':'other'});self.assertEqual(r.status_code,404)
        self.assertEqual(self.c.get('/local/workspaces/'+self.f.other+'/selling-points/products/versions/'+self.payload['product_version']['id']).status_code,404)
        wrong=copy.deepcopy(self.payload);wrong['details_artifact']['byte_length']+=1;self.queue(wrong,409);self.queue(dict(self.payload,reviewed=True),422)

    def test_unknown_product_url_is_not_fetched_and_text_input_is_bounded(self):
        self.queue(dict(self.payload,details_artifact=None,product_url='http://127.0.0.1/admin'),422);self.queue(dict(self.payload,product_url='https://another.invalid/product'),409)
        for text in [' ','bad\x00text','x'*12001]:self.localpost('/details',dict(text=text,confirmed_public_or_fictional=True),422)

    def test_invalid_or_invented_model_output_fails_without_writing_product_and_keeps_diagnostic(self):
        for raw in ['not JSON','[]',json.dumps([dict(category='material',quote='Titanium')]),json.dumps([dict(category='material',quote='304 stainless steel',verified=True)])]:
            job=self.queue();done=self.runjob(job,TextTransportDouble(raw));self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version']);self.assertEqual(self.current()['head']['revision'],1);self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,409)
            attempt=self.c.get(self.local+'/attempts/'+job['id']);self.assertEqual(attempt.status_code,200,attempt.text);self.assertEqual(attempt.json()['data']['state'],'failed')

    def test_retry_keeps_inputs_and_success_after_bad_output_is_one_new_product_version(self):
        job=self.queue();failed=self.runjob(job,TextTransportDouble('bad'));retry=self.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=failed['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);self.assertEqual(retry['retry_of'],job['id']);self.assertEqual(self.runjob(retry)['state'],'succeeded');self.assertEqual(self.current()['head']['revision'],2)

    def test_stale_product_cas_and_two_queued_jobs_cannot_overwrite_each_other(self):
        one,two=self.queue(),self.queue();self.assertEqual(self.runjob(one)['state'],'succeeded');runner=TextTransportDouble();done=self.runjob(two,runner);self.assertEqual(done['state'],'failed');self.assertEqual(runner.calls,0);self.assertEqual(self.current()['head']['revision'],2);self.queue(status=409)

    def test_cancel_queued_and_running_keeps_product_unchanged(self):
        job=self.queue();cancel=self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(cancel['observed_state'],'cancelled')
        running=self.queue()
        def stop(value,check):
            current=self.c.get(self.base+'/jobs/'+running['id']).json()['data'];self.f.post('/jobs/'+running['id']+':cancel',dict(expected_revision=current['revision']));check()
        self.assertEqual(self.runjob(running,TextTransportDouble(hook=stop))['state'],'cancelled');self.assertEqual(self.current()['head']['revision'],1)

    def test_current_source_revocation_blocks_cached_requests_results_and_raw_artifact(self):
        job=self.queue(key='cached-job');done=self.runjob(job);attempt=self.c.get(self.local+'/attempts/'+job['id']).json()['data'];raw=attempt['raw_response']['version']['id']
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.source['version']['id'],))
        self.queue(status=403,key='cached-job');self.localpost('/products',self.product_input,403);self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,403);self.assertEqual(self.c.get(self.base+'/artifacts/'+raw+'/content').status_code,403)

    def test_organization_withdrawal_blocks_existing_session_and_restore_does_not_rewrite_history(self):
        job=self.queue();self.runjob(job);head=self.current()['head']
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0')
        self.assertEqual(self.c.get(self.local+'/products').status_code,404)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=1')
        with TestClient(create_app(self.f.path),base_url='http://127.0.0.1:8787',headers=dict(self.c.headers)) as restored:
            result=restored.get(self.local+'/products/'+self.product['head']['product_id']);self.assertEqual(result.status_code,200,result.text);self.assertEqual(result.json()['data']['head'],head)

    def test_transaction_fault_after_product_head_write_rolls_back_all_success_objects(self):
        job=self.queue();worker=Worker(self.f.app.state.store,text_runner=TextTransportDouble());validate=worker.text.contracts.definition
        def fail(file,name,value):
            if name=='extractSellingPointsResult':raise RuntimeError('interruption after product head update')
            return validate(file,name,value)
        with patch.object(worker.text.contracts,'definition',side_effect=fail):self.assertTrue(worker.run_once())
        done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'failed');self.assertEqual(self.current()['head']['revision'],1)
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='selling_points'").fetchone()[0],0)

    def test_old_models_do_not_silently_switch_and_duplicate_source_quotes_keep_all_utf16_positions(self):
        source=self.f.app.state.store
        with source.transaction() as db:db.execute("UPDATE settings SET value=? WHERE key=?",(json.dumps(dict(enabled=False)),'text_runtime'))
        self.queue(status=503)
        source_ref={'version':self.details['version']};points=grounded_points(json.dumps([dict(category='other',quote='mug')]),'😀 mug mug',source_ref);self.assertEqual([(e['position']['start'],e['position']['end']) for e in points[0]['evidence']],[(3,6),(7,10)])

    def test_duplicate_product_identity_requires_standardization_instead_of_creating_ambiguous_products(self):
        source=self.f.imported();rows=self.c.get(self.base+'/datasets/'+source['version']['id']+'/records?purpose=analytics').json()['data']['items'];payload=dict(self.product_input,source_version=source['version'],record_id=rows[0]['record_id']);self.localpost('/products',payload,422)
        sources=self.c.get(self.local+'/sources?limit=1');self.assertEqual(sources.status_code,200);self.assertEqual(sources.json()['data']['items'][0]['base_kind'],'product')

    def test_concurrent_text_workers_publish_only_one_product_head_from_the_same_expected_version(self):
        import threading
        barrier=threading.Barrier(2,timeout=10);one,two=self.queue(),self.queue();workers=[Worker(self.f.app.state.store,text_runner=TextTransportDouble(hook=lambda value,check:barrier.wait())) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:self.assertEqual(list(pool.map(lambda w:w.run_once(),workers)),[True,True])
        states=[self.c.get(self.base+'/jobs/'+j['id']).json()['data']['state'] for j in [one,two]];self.assertEqual(sorted(states),['failed','succeeded']);self.assertEqual(self.current()['head']['revision'],2)

    def test_cached_detail_metadata_and_normal_artifact_reader_recheck_current_classification(self):
        payload=dict(text=TEXT,confirmed_public_or_fictional=True);details=self.localpost('/details',payload,key='detail-cache')
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(details['version']['id'],))
        self.localpost('/details',payload,403,key='detail-cache');self.assertEqual(self.c.get(self.base+'/artifacts/'+details['version']['id']).status_code,403)

    def test_text_job_history_is_scoped_and_source_revocation_also_blocks_job_metadata(self):
        job=self.queue();page=self.c.get(self.local+'/jobs');self.assertEqual(page.status_code,200);self.assertEqual([j['id'] for j in page.json()['data']['items']],[job['id']]);self.assertEqual(self.c.get(self.local+'/jobs?ids='+job['id']).status_code,200)
        self.assertEqual(self.c.get('/local/workspaces/'+self.f.other+'/selling-points/jobs').json()['data']['items'],[])
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.source['version']['id'],))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']).status_code,403);self.assertEqual(self.c.get(self.local+'/jobs').status_code,403)

    def test_vendor_test_origins_use_the_real_contract_enum_without_opening_production_data(self):
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='vendor_test_api' WHERE id=?",(self.source['version']['id'],))
        job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded')
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='production_api' WHERE id=?",(self.source['version']['id'],))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,403)
