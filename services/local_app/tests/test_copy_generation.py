import copy
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from fastapi.testclient import TestClient
import test_selling_points as selling_fixture
from aiec.api import create_app
from aiec.store import digest
from aiec.worker import Worker
from aiec.selling_points import LOCK,VERSIONS


class CopyProcessDouble:
    """Only the model subprocess is doubled; real native contracts/worker/storage run."""
    def __init__(self,bad_at=None,hook=None,wrong_pair=False):self.calls=0;self.bad_at=bad_at;self.hook=hook;self.wrong_pair=wrong_pair
    def run(self,text,definition,check):
        check();self.calls+=1;data=json.loads(text)
        if self.hook:self.hook(data,check)
        check();value=dict(language=data['language'],style=data['style'],headline='Fixed '+data['style'],body=' | '.join(p['claim'] for p in data['selling_points']))
        if self.wrong_pair:value['style']='another style'
        return dict(raw='not JSON' if self.bad_at==self.calls else json.dumps(value),source_sha256=digest(text.encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=100,output_tokens=80,load_seconds=.1,total_seconds=.2,ended=True)


class CopyGenerationTests(unittest.TestCase):
    def setUp(self):
        self.f=selling_fixture.SellingPointTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base=self.f.c,self.f.w,self.f.base;self.local='/local/workspaces/'+self.w+'/copy'
        j=self.f.queue();self.f.runjob(j);self.source=self.c.get(self.base+'/jobs/'+j['id']).json()['data']['output_version'];self.setup=self.c.get(self.local+'/setup').json()['data']
        self.payload=dict(selling_points_version=self.source,model_version=self.setup['model_version'],languages=['en'],styles=['促销吼叫','场景种草','理性说明'],calculation_mode='evaluation',purpose='analytics');self.original=self.f.current()
    def queue(self,payload=None,status=202,key=None):return self.f.f.post('/copy:generate',payload or self.payload,status,key)
    def runjob(self,job,runner=None):
        worker=Worker(self.f.f.app.state.store,copy_transport=runner or CopyProcessDouble());self.assertTrue(worker.run_once());return self.c.get(self.base+'/jobs/'+job['id']).json()['data']
    def count(self,kind):
        with self.f.f.app.state.store.connection() as db:return db.execute('SELECT COUNT(*) FROM objects WHERE kind=?',(kind,)).fetchone()[0]
    def attempt(self,job):return self.c.get(self.local+'/attempts/'+job['id']).json()['data']

    def test_native_matrix_is_generated_from_same_fixed_selling_points_and_saves_actual_versions(self):
        job=self.queue(key='copy-fixed');self.assertEqual(self.queue(key='copy-fixed')['id'],job['id']);runner=CopyProcessDouble();done=self.runjob(job,runner);self.assertEqual(done['state'],'succeeded',done);self.assertEqual(runner.calls,3)
        result=self.f.f.result(job);copies=result['data']['copies'];self.assertEqual([p['style'] for p in copies],self.payload['styles']);self.assertEqual({p['language'] for p in copies},{'en'});self.assertEqual(self.f.current(),self.original);self.assertEqual(self.count('copy'),3)
        for value in copies:
            saved=self.c.get(self.local+'/copies/'+value['version']['id']).json()['data'];self.assertEqual(saved['copy'],value);self.assertTrue(saved['review_required']);self.assertEqual(saved['quality_state'],'unknown');self.assertTrue(any('待复核' in p for p in value['provenance']['gaps']));self.assertEqual(value['product_version'],self.f.payload['product_version'])
        collection=self.c.get(self.local+'/results/'+done['output_version']['id']).json()['data'];self.assertEqual(collection['copies'],copies);self.assertEqual(len(self.attempt(job)['responses']),3);self.assertEqual(self.attempt(job)['state'],'succeeded')

    def test_default_business_mixed_purposes_and_duplicate_combinations_cannot_queue(self):
        self.queue({k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']},403)
        for mode,purpose in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:self.queue(dict(self.payload,calculation_mode=mode,purpose=purpose),403)
        self.queue(dict(self.payload,styles=['same','same']),422);self.queue(dict(self.payload,languages=['en','en']),422);self.queue(dict(self.payload,styles=[' ']),422)
        for key in ['styles','languages']:
            self.queue(dict(self.payload,**{key:[]}),422);self.queue(dict(self.payload,**{key:['xx']*11}),422)

    def test_wrong_kind_hash_model_and_cross_space_are_not_accepted(self):
        self.queue(dict(self.payload,selling_points_version=self.f.source['version']),404);self.queue(dict(self.payload,model_version=self.f.setup['model_version']),409)
        payload=copy.deepcopy(self.payload);payload['selling_points_version']['sha256']='0'*64;self.queue(payload,409)
        r=self.c.post('/v1/workspaces/'+self.f.f.other+'/copy:generate',json=self.payload,headers={'Idempotency-Key':'wrong-space'});self.assertEqual(r.status_code,404)
        self.assertEqual(self.c.get('/local/workspaces/'+self.f.f.other+'/copy/sources/'+self.source['id']).status_code,404)

    def test_failure_in_second_combination_keeps_raw_responses_but_publishes_no_half_set(self):
        job=self.queue();done=self.runjob(job,CopyProcessDouble(bad_at=2));self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version']);self.assertEqual(self.count('copy'),0);self.assertEqual(self.count('copy_set'),0);self.assertEqual(self.f.current(),self.original)
        attempt=self.attempt(job);self.assertEqual(attempt['state'],'failed');self.assertEqual(len(attempt['responses']),2);raw=self.c.get(self.base+'/artifacts/'+attempt['responses'][1]['raw_response']['version']['id']+'/content').json();self.assertEqual(raw['raw'],'not JSON')
        retry=self.f.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=done['revision']));self.assertEqual(retry['retry_of'],job['id']);self.assertEqual(retry['input_versions'],job['input_versions']);self.assertEqual(self.runjob(retry)['state'],'succeeded');self.assertEqual(self.attempt(job),attempt);self.assertEqual(self.count('copy'),3)

    def test_wrong_pair_is_not_silently_relabeled(self):
        job=self.queue();done=self.runjob(job,CopyProcessDouble(wrong_pair=True));self.assertEqual(done['state'],'failed');self.assertEqual(self.count('copy'),0);self.assertEqual(len(self.attempt(job)['responses']),1)

    def test_source_revocation_blocks_cache_result_copy_diagnostic_and_generic_raw_read(self):
        job=self.queue(key='replay');done=self.runjob(job);attempt=self.attempt(job);result=self.f.f.result(job);identifier=result['data']['copies'][0]['version']['id'];raw=attempt['responses'][0]['raw_response']['version']['id']
        with self.f.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.f.source['version']['id'],))
        self.queue(status=403,key='replay')
        for path in [self.local+'/copies/'+identifier,self.local+'/results/'+done['output_version']['id'],self.local+'/attempts/'+job['id'],self.base+'/jobs/'+job['id']+'/result',self.base+'/artifacts/'+raw+'/content',self.local+'/sources']:
            self.assertEqual(self.c.get(path).status_code,403,path)

    def test_revoked_during_processing_never_publishes_and_restored_access_shows_terminal_attempt(self):
        job=self.queue()
        def revoke(data,check):
            if data['style']==self.payload['styles'][1]:
                with self.f.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.f.source['version']['id'],))
        runner=CopyProcessDouble(hook=revoke);worker=Worker(self.f.f.app.state.store,copy_transport=runner);self.assertTrue(worker.run_once());self.assertEqual(self.count('copy'),0)
        with self.f.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='unverified_upload' WHERE id=?",(self.f.source['version']['id'],))
        done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'failed');self.assertEqual(self.attempt(job)['state'],'failed');self.assertEqual(len(self.attempt(job)['responses']),1)

    def test_cancellation_after_one_response_preserves_it_without_publishing(self):
        job=self.queue()
        def cancel(data,check):
            if data['style']==self.payload['styles'][1]:
                current=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.f.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=current['revision']))
        done=self.runjob(job,CopyProcessDouble(hook=cancel));self.assertEqual(done['state'],'cancelled');self.assertEqual(self.count('copy'),0);self.assertEqual(self.attempt(job)['state'],'cancelled');self.assertEqual(len(self.attempt(job)['responses']),1)

    def test_two_workers_do_not_duplicate_one_job_and_successful_versions_remain_immutable(self):
        job=self.queue(key='one-job');self.assertEqual(self.queue(key='one-job')['id'],job['id']);runner=CopyProcessDouble()
        workers=[Worker(self.f.f.app.state.store,copy_transport=runner) for _ in range(2)]
        with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(lambda w:w.run_once(),workers))
        self.assertEqual(sorted(out),[False,True]);self.assertEqual(runner.calls,3);self.assertEqual(self.count('copy'),3)
        old=self.f.f.result(job);new=self.queue();self.assertEqual(self.runjob(new)['state'],'succeeded');self.assertEqual(self.f.f.result(job),old);self.assertEqual(self.count('copy'),6)

    def test_publication_fault_rolls_back_every_copy_and_record_but_keeps_attempt(self):
        job=self.queue();store=self.f.f.app.state.store;put=store.put;calls=[]
        def fail(db,w,kind,*args,**kwargs):
            if kind=='copy':
                calls.append(1)
                if len(calls)==2:raise RuntimeError('injected copy publication fault')
            return put(db,w,kind,*args,**kwargs)
        with patch.object(store,'put',side_effect=fail):done=self.runjob(job)
        self.assertEqual(done['state'],'failed');self.assertEqual(self.count('copy'),0);self.assertEqual(self.count('copy_set'),0);self.assertEqual(len(self.attempt(job)['responses']),3);self.assertEqual(self.attempt(job)['state'],'failed')
        with store.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM copy_records').fetchone()[0],0)

    def test_full_ten_by_ten_matrix_has_one_hundred_distinct_versions(self):
        job=self.queue(dict(self.payload,languages=['l'+str(n) for n in range(10)],styles=['style'+str(n) for n in range(10)]));runner=CopyProcessDouble();done=self.runjob(job,runner);self.assertEqual(done['state'],'succeeded',done);values=self.f.f.result(job)['data']['copies'];self.assertEqual(len(values),100);self.assertEqual(runner.calls,100);self.assertEqual(len({v['version']['id'] for v in values}),100);self.assertEqual(len({(v['language'],v['style']) for v in values}),100)

    def test_restart_preserves_result_attempt_model_and_old_sources(self):
        job=self.queue();done=self.runjob(job);result=self.f.f.result(job);attempt=self.attempt(job);app=create_app(self.f.f.folder.name);client=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});ctx=client.post('/local/session').json();client.headers['Authorization']='Bearer '+ctx['token']
        self.assertEqual(client.get(self.base+'/jobs/'+job['id']+'/result').json()['data'],result);self.assertEqual(client.get(self.local+'/attempts/'+job['id']).json()['data'],attempt);self.assertEqual(client.get(self.local+'/models/'+self.setup['model_version']['id']).status_code,200);self.assertEqual(self.f.current(),self.original);client.close()

    def test_edit_saves_an_immutable_child_without_generation_or_overwriting_group(self):
        job=self.queue();done=self.runjob(job);original=self.f.f.result(job);parent=original['data']['copies'][0];payload=dict(parent_version=parent['version'],headline='Edited fictional headline',body='304 stainless steel')
        def save(payload,key='same-edit'):
            r=self.c.post(self.local+'/copies/versions',json=payload,headers={'Idempotency-Key':key});self.assertEqual(r.status_code,200,r.text);return r.json()['data']
        child=save(payload);self.assertEqual(save(payload),child);self.assertEqual(child['copy']['version']['revision'],2);self.assertEqual(child['parent_version'],parent['version']);self.assertEqual(child['creation'],'operator_edit');self.assertTrue(child['review_required']);self.assertEqual(child['quality_state'],'unknown');self.assertEqual(child['copy']['language'],parent['language']);self.assertEqual(child['copy']['style'],parent['style']);self.assertEqual(self.f.f.result(job),original)
        self.assertEqual(self.c.get(self.local+'/copies/'+parent['version']['id']).json()['data']['copy'],parent);self.assertEqual(self.c.get(self.local+'/copies/'+child['copy']['version']['id']).json()['data'],child)
        with self.f.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(child['copy']['version']['id'],))
        self.assertEqual(self.c.post(self.local+'/copies/versions',json=payload,headers={'Idempotency-Key':'same-edit'}).status_code,403)

    def test_edit_validation_and_current_origin_are_checked_before_cached_response(self):
        job=self.queue();self.runjob(job);parent=self.f.f.result(job)['data']['copies'][0];payload=dict(parent_version=parent['version'],headline='Title',body='Body')
        for patch_payload in [dict(payload,headline=' '),dict(payload,body='bad\x00text'),dict(payload,headline='x'*1001),dict(payload,body='x'*4001),dict(payload,reviewed=True)]:
            r=self.c.post(self.local+'/copies/versions',json=patch_payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,422,r.text)
        wrong=copy.deepcopy(payload);wrong['parent_version']['sha256']='0'*64;self.assertEqual(self.c.post(self.local+'/copies/versions',json=wrong,headers={'Idempotency-Key':'wrong'}).status_code,409)

    def test_worker_lease_recovery_retains_old_response_and_restarts_complete_matrix(self):
        job=self.queue();store=self.f.f.app.state.store;first=Worker(store,copy_transport=CopyProcessDouble());row,running,epoch=first.claim();context=None
        with store.transaction() as db:
            context=first.copy.prepare(db,self.w,self.payload);first.copy.begin(db,self.w,job['id'],self.payload,context)
            item=context['inputs'][0];response=CopyProcessDouble().run(item['text'],context['model']['definition'],lambda:None);first.copy.record(db,self.w,job['id'],self.payload,item['pair'],response);db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
        original=self.attempt(job)['responses'][0];second=Worker(store,copy_transport=CopyProcessDouble());self.assertTrue(second.run_once());done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'succeeded');attempt=self.attempt(job);self.assertEqual(len(attempt['responses']),3);self.assertEqual(attempt['previous_runs'][0]['responses'][0],original);self.assertEqual(self.count('copy'),3);self.assertEqual(self.c.get(self.base+'/artifacts/'+original['raw_response']['version']['id']+'/content').status_code,200)

    def test_disabled_runtime_blocks_new_or_cached_generation_but_history_and_edit_remain_readable(self):
        job=self.queue(key='already');self.runjob(job);values=self.f.f.result(job);parent=values['data']['copies'][0]
        with self.f.f.app.state.store.transaction() as db:db.execute("UPDATE settings SET value=? WHERE key='text_runtime'",(json.dumps(dict(enabled=False)),))
        self.queue(status=503);self.queue(status=503,key='already');self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').json()['data'],values);self.assertFalse(self.c.get(self.local+'/setup').json()['data']['enabled'])
        r=self.c.post(self.local+'/copies/versions',json=dict(parent_version=parent['version'],headline='Offline edited text',body='304 stainless steel'),headers={'Idempotency-Key':'offline-edit'});self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['creation'],'operator_edit')
