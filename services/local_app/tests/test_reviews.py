"""Original review ingestion/job/report workflow; deterministic model process double only."""
import copy,io,csv,json,unittest,uuid
from unittest.mock import patch
import test_tagging
from aiec.review_features import LOCK,VERSIONS
from aiec.store import digest,Failure
from aiec.worker import Worker
class ModelDouble:
    def __init__(self,invalid=False,hook=None):self.calls,self.invalid,self.hook=0,invalid,hook
    def run(self,rows,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-model-test-double',rows=rows);units=[]
        for i,r in enumerate(rows):
            t=r['text'];label=['positive','negative','neutral'][i%3];scores={k:.01 for k in ['positive','negative','neutral']};scores[label]=.98
            units.append(dict(key=r['key'],start=0,end=len(t),utf16_start=0,utf16_end=len(t.encode('utf-16-le'))//2,quote=t,sha256=digest(t.encode()),tokens=10,probabilities=scores,vector=[float(j==i%3) for j in range(768)]))
        receipt=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,units=units,load_seconds=.1,total_seconds=.2)
        if self.invalid:units[0]['end']-=1
        check();return dict(request=request,receipt=receipt)
class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.f=test_tagging.TaggingTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown);self.c,self.w,self.other,self.base,self.store=self.f.c,self.f.w,self.f.other,self.f.base,self.f.app.state.store;self.lib=self.f.app.state.review_analysis;self.lib.initialize(True);self.local='/local/workspaces/'+self.w+'/review-analysis';self.encoder=ModelDouble();self.worker=Worker(self.store,review_encoder=self.encoder)
        self.source=self.ingest();self.model=self.get(self.local+'/setup')['model']['version'];self.payload=dict(review_snapshot=self.source,model_version=self.model,window=dict(start='2026-10-01T00:00:00Z',end='2026-11-01T00:00:00Z',time_zone='UTC',market='explicit fictional review corpus'))
    def request(self,path,p,status=200,key=None):
        r=self.c.post(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def ingest(self,rows=None,kind='competitor_review'):
        rows=rows if rows is not None else [['r1','😀 excellent original quote','2026-10-30T00:00:00Z','https://example.com/a','',''],['r2','original bad battery quote','2026-10-30T00:00:00Z','https://example.com/a','',''],['r3','original neutral quote','2026-10-30T00:00:00Z','https://example.com/a','','']];fields=['review_id','review_text','observed_at','source_url','published_at','product_id'];stream=io.StringIO(newline='');writer=csv.writer(stream);writer.writerow(fields);writer.writerows(rows)
        r=self.c.post(self.base+'/artifacts',files={'file':('fictional.csv',stream.getvalue(),'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)
        mapping=self.request(self.base+'/business-policies',dict(name='评论原字段',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,identity_fields=['review_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='review_id' else 'text',required=False)) for k in fields])))['definition']['version']
        job=self.request(self.base+'/datasets',dict(name='明确虚构评论',dataset_kind=kind,source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=100),202);self.assertTrue(self.f.worker.run_once());return self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version']
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/competitor-reviews:analyze',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def test_native_dataset_job_themes_utf16_report_and_ledger(self):
        job,value=self.complete();result=self.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result,value['result']);self.assertEqual(len(result['data']['strengths']),1);self.assertEqual(len(result['data']['pain_points']),1);self.assertEqual(result['data']['strengths'][0]['examples'][0]['position']['end'],len('😀 excellent original quote'.encode('utf-16-le'))//2);self.assertIsNone(value['analysis']['records'][0]['product_id']);self.assertEqual(value['analysis']['counts'],dict(positive=1,negative=1,neutral=1,unknown=0));self.assertFalse(value['analysis']['model_performance_optimized']);self.assertEqual(self.encoder.calls,1)
        r=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),value['artifact']['version']['sha256']);self.assertEqual(r.json()['analysis'],value['analysis'])
    def test_unknown_outside_window_and_no_sample_never_invents_or_calls_model(self):
        source=self.ingest([['r1','','2026-10-30T00:00:00Z','https://example.com','',''],['r2','outside original','2026-11-01T00:00:00Z','https://example.com','','']]);self.payload['review_snapshot']=source;_,v=self.complete();self.assertEqual(v['analysis']['strengths'],[]);self.assertEqual([r['state'] for r in v['analysis']['records']],['excluded','outside_window']);self.assertEqual(self.encoder.calls,0)
    def test_wrong_kind_hash_other_workspace_and_invalid_window(self):
        wrong=self.ingest(kind='product');self.submit(dict(self.payload,review_snapshot=wrong),422);p=copy.deepcopy(self.payload);p['review_snapshot']['sha256']='0'*64;self.submit(p,409);self.request('/v1/workspaces/'+self.other+'/competitor-reviews:analyze',self.payload,404);p=copy.deepcopy(self.payload);p['window']['time_zone']='invalid/zone';self.submit(p,422)
    def test_original_key_inspection_replay_and_conflict(self):
        j=self.submit(key='lost');self.assertEqual(self.submit(key='lost'),j);r=self.request(self.local+'/commands:inspect',dict(operation='analyzeCompetitorReviews',key='lost',payload=self.payload));self.assertEqual(r['value'],j);p=copy.deepcopy(self.payload);p['window']['market']='other';self.submit(p,409,'lost');self.worker.run_once();self.assertEqual(self.encoder.calls,1)
    def test_invalid_partial_receipt_no_publish_retry_same_inputs(self):
        self.worker.review_encoder=ModelDouble(invalid=True);j=self.submit();self.worker.run_once();failed=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[])
        retry=self.request(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=failed['revision']));self.worker.review_encoder=self.encoder;self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded');self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
    def test_source_revocation_blocks_cached_commands_history_job_and_artifact(self):
        j=self.submit(key='cached');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id'])
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.source['id'],))
        self.submit(status=403,key='cached');self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/jobs/'+j['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
    def test_mid_model_cancel_and_original_cancel_receipt_inspection(self):
        j=self.submit();key='cancel'
        def cancel(check):
            current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.request(self.base+'/jobs/'+j['id']+':cancel',p,key=key);r=self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key=key,payload=p));self.assertEqual(r['state'],'recorded');check()
        self.worker.review_encoder=ModelDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_mid_model_lease_loss_cannot_publish_and_second_worker_reclaims(self):
        j=self.submit()
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET epoch=epoch+1,lease=0 WHERE id=?',(j['id'],))
            check()
        self.worker.review_encoder=ModelDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.local+'/results')['items'],[]);Worker(self.store,review_encoder=self.encoder).run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
    def test_role_revocation_model_history_and_cross_space_empty(self):
        _,v=self.complete();self.assertEqual(self.get('/local/workspaces/'+self.other+'/review-analysis/results')['items'],[]);self.get('/local/workspaces/'+self.other+'/review-analysis/results/'+v['version']['id'],404)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.get(self.local+'/results/'+v['version']['id'],403)
    def test_explicit_raw_field_binding_preserves_values_and_replays_without_duplicates(self):
        source=self.get(self.base+'/datasets/'+self.source['id']+'?purpose=analytics')['snapshot'];fields={k:k for k in ['review_id','review_text','observed_at','source_url','published_at','product_id']};p=dict(source_version=source['version'],fields=fields,confirmed_review_scope=True)
        value=self.request(self.local+'/materials:bind',p,key='bind');self.assertEqual(self.request(self.local+'/materials:bind',p,key='bind'),value);self.assertEqual(self.request(self.local+'/materials:bind',p)['version'],value['version'])
        self.payload['review_snapshot']=value['version'];_,result=self.complete();self.assertEqual(result['analysis']['units'][0]['quote'],'😀 excellent original quote');self.assertEqual(len(self.get(self.local+'/sources')['items']),2)
        p=copy.deepcopy(p);p['fields']['review_text']='review_id';self.request(self.local+'/materials:bind',p,422)
    def test_original_collection_to_review_dataset_keeps_exact_source_and_missing_identity(self):
        import test_competitor_collections
        fixture=test_competitor_collections.CompetitorCollectionTests(methodName='runTest');fixture.setUpClass();self.addCleanup(fixture.tearDownClass);fixture.setUp();self.addCleanup(fixture.doCleanups);self.addCleanup(fixture.tearDown)
        plan=fixture.activation();job=fixture.submit(plan['policy_version']);fixture.work();ref=fixture.result(job)['data']['snapshot'];path='/local/workspaces/'+fixture.workspace+'/review-analysis'
        r=fixture.client.post(path+'/materials:derive',json=dict(source_version=ref,confirmed_review_scope=True),headers={'Idempotency-Key':'derive'});self.assertEqual(r.status_code,200,r.text);v=r.json()['data'];cells={c['field_id']:c['cell'] for c in v['records'][0]['cells']};self.assertEqual(cells['review_text']['value'],'😀 真实原话\nline2');self.assertEqual(cells['product_id']['state'],'unknown');self.assertEqual(v['review_collection_source'],ref)
        r2=fixture.client.post(path+'/materials:derive',json=dict(source_version=ref,confirmed_review_scope=True),headers={'Idempotency-Key':'derive-again'});self.assertEqual(r2.status_code,200,r2.text);self.assertEqual(r2.json()['data']['version'],v['version'])
    def test_atomic_publish_exception_rolls_back_artifact_report_result(self):
        j=self.submit();original=self.store.put
        def fail(db,w,kind,*args,**kwargs):
            if kind=='review_analysis':raise Failure(500,'injected')
            return original(db,w,kind,*args,**kwargs)
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
if __name__=='__main__':unittest.main()
