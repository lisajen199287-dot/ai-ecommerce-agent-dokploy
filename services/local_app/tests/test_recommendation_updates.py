"""Native052 boundary tests; original051 producer runs with an explicit encoder double."""
import copy
import json
import unittest
import uuid
from unittest.mock import patch
import test_content_recommendations
from aiec.store import now,encode,digest,Failure
from aiec.worker import Worker


class RecommendationUpdateTests(unittest.TestCase):
    def setUp(self):
        self.h=test_content_recommendations.ContentRecommendationTests('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.c,self.w,self.base,self.store=self.h.c,self.h.w,self.h.base,self.h.store;self.root='/local/workspaces/'+self.w+'/recommendation-updates';self.lib=self.h.f.app.state.recommendation_updates;self.worker=self.h.worker;_,self.original=self.h.complete();self.baseline=self.original['version'];self.ids=[v['product_id'] for v in self.original['analysis']['items']]
        self.feedback=[self.post('/feedback',dict(baseline_version=self.baseline,product_id=identifier,rating=rating,comment='独立合成反例；不是消费者评价',expected_version=None,confirmed_operator_review=True)) for identifier,rating in zip(self.ids,['irrelevant','relevant'])]
        self.view=self.post('/events',dict(baseline_version=self.baseline,product_id=self.ids[0],kind='view',view_version=None,confirmed_operator_action=True));self.select=self.post('/events',dict(baseline_version=self.baseline,product_id=self.ids[0],kind='select',view_version=self.view['version'],confirmed_operator_action=True))
        self.f=self.snapshot('feedback',[v['version'] for v in self.feedback]);self.b=self.snapshot('behavior',[self.select['version']]);self.cid=str(uuid.uuid4());self.pid=str(uuid.uuid4())
        self.cp=dict(expected_version=None,baseline_version=self.baseline,feedback_snapshot=self.f['version'],behavior_snapshot=self.b['version'],name='合成反例候选',reason='固定人工核对排除；不优化模型',excluded_product_ids=[self.ids[0]],confirmed_candidate_only=True);self.candidate=self.post('/candidates/'+self.cid,self.cp,method='put')
        self.pp=dict(expected_version=None,name='确认固定合成样本',active=True,baseline_version=self.baseline,candidate_version=self.candidate['version'],feedback_snapshot=self.f['version'],behavior_snapshot=self.b['version'],window=dict(start='2000-01-01T00:00:00Z',end=now(),time_zone='UTC',market='unverified_local_operator_review'),cutoff=1,confirmed_fixed_sample=True,activation_mode='report_only');self.policy=self.post('/policies/'+self.pid,self.pp,method='put')
        self.payload={k:self.pp[k] for k in ['baseline_version','candidate_version','feedback_snapshot','behavior_snapshot']};self.payload.update(evaluation_policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics');self.native=self.base+'/recommendations/updates:evaluate'
    def get(self,path,status=200):return self.h.get(path if path.startswith(('/v1/','/local/')) else self.root+path,status)
    def post(self,path,p,status=200,key=None,method='post'):return self.h.request(path if path.startswith(('/v1/','/local/')) else self.root+path,p,status,method,key)
    def snapshot(self,kind,refs):return self.post('/'+kind+'-snapshots',dict(baseline_version=self.baseline,selected_versions=refs,confirmed_operator_scope=True,confirmed_empty=not refs))
    def complete(self):
        job=self.post(self.native,self.payload,202);self.assertTrue(self.worker.run_once());done=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(done['state'],'succeeded',done['problems']);return done,self.get('/results/'+done['output_version']['id'])
    def test_fixed_original_features_native_metrics_and_operator_only_nonactivation(self):
        self.assertEqual(len(self.b['records']),2);original_head=self.get(self.h.local+'/schemes/'+self.h.scheme_id)['version'];job,value=self.complete();result=self.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result,value['result']);self.assertEqual(job['input_versions'],[self.payload[k] for k in ['baseline_version','candidate_version','feedback_snapshot','behavior_snapshot','evaluation_policy_version']]);self.assertEqual(result['requirement_id'],'REQ-052');self.assertEqual(self.h.encoder.calls,1);self.assertIsNone(result['data']['activation_proposal']);self.assertFalse(value['release_performed']);self.assertEqual(original_head,self.get(self.h.local+'/schemes/'+self.h.scheme_id)['version'])
        b={v['key']:v for v in result['data']['baseline_metrics']};c={v['key']:v for v in result['data']['candidate_metrics']};self.assertEqual(b['operator_rated_precision_at_k']['value'],dict(state='known',value=0));self.assertEqual(c['operator_rated_precision_at_k']['value'],dict(state='known',value=1));self.assertEqual(b['operator_matched_selection_rate']['value']['value'],1);self.assertEqual(c['operator_matched_selection_rate']['value']['state'],'unknown');self.assertEqual(c['consumer_conversion_rate']['value']['state'],'not_applicable');self.assertFalse(value['comparison']['model_quality_pass']);response=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content');self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['comparison'],value['comparison'])
    def test_empty_unknowns_and_no_fake_training_or_business_mode(self):
        empty=self.snapshot('feedback',[]);behavior=self.snapshot('behavior',[]);cp=dict(self.cp,expected_version=self.candidate['version'],feedback_snapshot=empty['version'],behavior_snapshot=behavior['version'],excluded_product_ids=[]);candidate=self.post('/candidates/'+self.cid,cp,method='put');pp=dict(self.pp,expected_version=self.policy['version'],feedback_snapshot=empty['version'],behavior_snapshot=behavior['version'],candidate_version=candidate['version']);policy=self.post('/policies/'+self.pid,pp,method='put');self.payload.update(candidate_version=candidate['version'],feedback_snapshot=empty['version'],behavior_snapshot=behavior['version'],evaluation_policy_version=policy['version']);_,value=self.complete();metrics={v['key']:v for v in value['result']['data']['candidate_metrics']};self.assertEqual(metrics['operator_rated_precision_at_k']['value']['state'],'unknown');self.assertIsNone(metrics['operator_confirmed_recall_at_k']['value']['value']);self.assertEqual(metrics['operator_missing_label_shown_count']['value']['value'],1)
        self.post(self.native,{k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']},403);self.post(self.native,dict(self.payload,purpose='personalization'),403);self.post(self.native,dict(self.payload,train=True),422);self.post('/policies/'+self.pid,dict(pp,expected_version=policy['version'],activation_mode='automatic'),422,method='put')
    def test_cas_confirmation_wrong_product_duplicate_selection_and_snapshot_mixing(self):
        self.post('/feedback',dict(baseline_version=self.baseline,product_id=self.ids[0],rating='relevant',comment='旧CAS反例',expected_version=None,confirmed_operator_review=True),409);self.post('/candidates/'+self.cid,self.cp,409,method='put');self.post('/candidates/'+str(uuid.uuid4()),dict(self.cp,excluded_product_ids=[self.ids[1]]),422,method='put');self.post('/events',dict(baseline_version=self.baseline,product_id=self.ids[0],kind='select',view_version=self.view['version'],confirmed_operator_action=True),409);self.post('/events',dict(baseline_version=self.baseline,product_id=self.ids[1],kind='select',view_version=self.view['version'],confirmed_operator_action=True),409)
        self.post('/feedback-snapshots',dict(baseline_version=self.baseline,selected_versions=[self.feedback[0]['version']]*2,confirmed_operator_scope=True,confirmed_empty=False),422);self.post('/feedback',dict(baseline_version=self.baseline,product_id=str(uuid.uuid4()),rating='relevant',comment='不存在于固定池',expected_version=None,confirmed_operator_review=True),422);self.post('/policies/'+str(uuid.uuid4()),dict(self.pp,window=dict(self.pp['window'],start='2000-01-01T00:00:00Z',end='2001-01-01T00:00:00Z')),422,method='put');self.post('/policies/'+str(uuid.uuid4()),dict(self.pp,cutoff=11),422,method='put')
    def test_lost_receipt_inspects_all_record_save_job_and_control_kinds(self):
        key='one-evaluation';job=self.post(self.native,self.payload,202,key=key);self.assertEqual(self.post(self.native,self.payload,202,key=key)['id'],job['id']);ins=self.post('/commands:inspect',dict(operation='evaluateRecommendationUpdate',key=key,payload=self.payload));self.assertEqual(ins['value']['id'],job['id']);self.post(self.native,dict(self.payload,calculation_mode='business'),409,key=key)
        cancel=dict(expected_revision=job['revision']);receipt=self.post(self.base+'/jobs/'+job['id']+':cancel',cancel,key='stop-once');self.assertEqual(receipt['observed_state'],'cancelled');ins=self.post('/commands:inspect',dict(operation='cancelJob:'+job['id'],key='stop-once',payload=cancel));self.assertEqual(ins['value'],receipt)
        event=dict(baseline_version=self.baseline,product_id=self.ids[1],kind='view',view_version=None,confirmed_operator_action=True);v=self.post('/events',event,key='view-once');self.assertEqual(self.post('/events',event,key='view-once'),v);self.assertEqual(self.post('/commands:inspect',dict(operation='recordRecommendationUpdate:event',key='view-once',payload=event))['value'],v)
        p=dict(self.cp,expected_version=self.candidate['version']);v=self.post('/candidates/'+self.cid,p,key='candidate-save',method='put');self.assertEqual(self.post('/commands:inspect',dict(operation='saveRecommendationUpdate:candidate:'+self.cid,key='candidate-save',payload=p))['value'],v);self.assertEqual(self.post('/commands:inspect',dict(operation='evaluateRecommendationUpdate',key='never-sent',payload=self.payload))['state'],'not_recorded_stale_input')
    def test_new_candidate_preserves_historical_evaluation_and_retry_never_upgrades(self):
        _,value=self.complete();self.post('/candidates/'+self.cid,dict(self.cp,expected_version=self.candidate['version'],name='明确新版本'),method='put');self.assertEqual(self.get('/results/'+value['version']['id'])['applicability'],'historical');self.post(self.native,self.payload,409)
    def test_source_and_read_withdrawal_blocks_cached_data_and_artifact(self):
        job=self.post(self.native,self.payload,202,key='cached');self.worker.run_once();done=self.get(self.base+'/jobs/'+job['id']);value=self.get('/results/'+done['output_version']['id'])
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.h.products[0]['image_version']['id'],))
        for path in ['/results/'+value['version']['id'],self.base+'/jobs/'+job['id'],self.base+'/jobs/'+job['id']+'/result',self.base+'/artifacts/'+value['artifact']['version']['id']+'/content','/baselines/'+self.baseline['id']]:self.get(path,403)
        self.post(self.native,self.payload,403,key='cached')
    def test_pagination_workspace_scoping_read_lock_and_no_audit_write(self):
        _,value=self.complete();self.get('/setup');page=self.get('/feedback?limit=1');self.assertEqual(len(page['items']),1);self.assertIsNotNone(page['page']['next_cursor']);self.assertEqual(len(self.get('/feedback?limit=1&cursor='+page['page']['next_cursor'])['items']),1)
        with self.store.connection() as db:
            before=db.execute('SELECT count(*) FROM audit').fetchone()[0]
            with self.store.transaction() as other:
                other.execute("INSERT OR REPLACE INTO settings VALUES('unrelated_test_writer','true')");self.get('/setup');self.get('/baselines/'+self.baseline['id']);self.get('/results/'+value['version']['id']);self.get(self.base+'/jobs/'+_["id"])
            self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
        other=self.root.replace(self.w,self.h.other);self.get(other+'/results/'+value['version']['id'],404);self.post(self.native.replace(self.w,self.h.other),self.payload,404)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.get('/setup',403);self.get('/results/'+value['version']['id'],403);self.get('/candidates',403)
    def test_cancel_failed_retry_and_atomic_publish_after_revocation(self):
        job=self.post(self.native,self.payload,202)
        with patch.object(self.worker.recommendation_updates,'calculate',side_effect=Failure(502,'明确回归失败')):self.assertTrue(self.worker.run_once())
        failed=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(failed['state'],'failed');self.assertIsNone(failed['output_version']);retry=self.post(self.base+'/jobs/'+job['id']+':retry',dict(expected_revision=failed['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded');self.assertEqual(self.h.encoder.calls,1)
    def test_restart_without_encoder_preserves_original_result_and_current_heads(self):
        job=self.post(self.native,self.payload,202)
        with self.store.transaction() as db:db.execute("INSERT OR REPLACE INTO settings VALUES('content_runtime','{\"enabled\":false}')")
        class NeverEncoder:
            def run(self,*args):raise AssertionError('Original052 must not run a new neural inference')
        worker=Worker(self.store,content_encoder=NeverEncoder());self.assertTrue(worker.run_once());done=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(done['state'],'succeeded',done['problems']);self.assertEqual(self.get('/records/'+self.candidate['version']['id'])['version'],self.candidate['version']);self.assertEqual(self.get('/baselines/'+self.baseline['id'])['feedback_heads'][0]['source'],'operator_review')
    def test_running_cancel_and_revocation_fence_publication(self):
        job=self.post(self.native,self.payload,202);calculate=self.worker.recommendation_updates.calculate
        def cancel(ctx,check):
            current=self.get(self.base+'/jobs/'+job['id']);self.post(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=current['revision']));return calculate(ctx,check)
        with patch.object(self.worker.recommendation_updates,'calculate',side_effect=cancel):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'cancelled');self.assertEqual(self.get('/results')['items'],[])
        job=self.post(self.native,self.payload,202)
        def revoke(ctx,check):
            with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.h.products[1]['image_version']['id'],))
            return calculate(ctx,check)
        with patch.object(self.worker.recommendation_updates,'calculate',side_effect=revoke):self.worker.run_once()
        with self.store.connection() as db:
            _,current=self.store.job(db,self.w,job['id']);self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version']);self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_update_result'",(self.w,)).fetchone()[0],0)
    def test_changed_policy_stops_queued_compare_and_retry_keeps_rejected_original_versions(self):
        job=self.post(self.native,self.payload,202);self.post('/policies/'+self.pid,dict(self.pp,expected_version=self.policy['version'],name='明确改版'),method='put');self.worker.run_once();failed=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(failed['state'],'failed');self.post(self.base+'/jobs/'+job['id']+':retry',dict(expected_revision=failed['revision']),409);self.assertEqual(self.get('/results')['items'],[])
    def test_original_ledger_corruption_fails_instead_of_synthesizing_new_features(self):
        ref=self.original['artifact']['version']
        with self.store.transaction() as db:
            row=db.execute('SELECT * FROM objects WHERE workspace=? AND id=?',(self.w,ref['id'])).fetchone();columns=list(row.keys());raw=next(k for k in columns if isinstance(row[k],bytes));db.execute('UPDATE objects SET '+raw+'=? WHERE workspace=? AND id=?',(b'{}',self.w,ref['id']))
        self.post(self.native,self.payload,409);self.assertEqual(self.h.encoder.calls,1)

if __name__=='__main__':unittest.main()
