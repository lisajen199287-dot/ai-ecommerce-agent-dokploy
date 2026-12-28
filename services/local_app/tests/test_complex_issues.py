"""Original053 public workflow, with explicit doubles only for original045046 encoders."""
import copy,json,unittest,uuid
from unittest.mock import patch
import test_meanings
from test_emotions import EmotionDouble
from aiec.store import Failure,digest

class ComplexIssueTests(unittest.TestCase):
    def setUp(self):
        self.g=test_meanings.MeaningTests('runTest');self.g.setUp();self.addCleanup(self.g.doCleanups);self.c,self.w,self.base,self.store=self.g.c,self.g.w,self.g.base,self.g.store;self.local='/local/workspaces/'+self.w+'/support/complex-issues';self.worker=self.g.worker
        self.get(self.local+'/setup')
        _,meaning=self.g.complete();self.g.f.app.state.emotions.initialize(True);self.worker.emotion_encoder=EmotionDouble();local='/local/workspaces/'+self.w+'/support/emotions';model=self.get(local+'/setup')['model']['version'];policy=self.get(local+'/detection-policies')['items'][0]['version'];job=self.post(self.base+'/conversations/emotion:detect',dict(conversation_version=self.g.ctx,model_version=model,evaluation_policy_version=policy,calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();job=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(job['state'],'succeeded',job['problems']);self.emotion=job['output_version'];self.meaning=meaning['version'];self.definition=dict(name='Explicit local combination candidate',active=True,conversation_version=self.g.ctx,meaning_version=self.meaning,emotion_version=self.emotion,history_snapshot=None,confirmed_local_processing=True,confirmed_history_scope=True);self.policy_id=str(uuid.uuid4());self.policy=self.post(self.local+'/policies/'+self.policy_id,dict(self.definition,expected_version=None),method='put');self.payload=dict(conversation_version=self.g.ctx,meaning_version=self.meaning,emotion_version=self.emotion,policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def post(self,path,p,status=200,key=None,method='post'):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):return self.post(self.base+'/handoffs/complexity:detect',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def test_original_async_result_fixed_reasons_ledger_and_no_new_inference(self):
        calls=self.g.encoder.calls;emotion=self.worker.emotion_encoder.calls;j,v=self.complete();self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertTrue(v['analysis']['reasons']);self.assertTrue(v['analysis']['review_required']);self.assertFalse(v['actual_handoff']);self.assertFalse(v['analysis']['new_neural_inference']);self.assertIsNone(v['result']['data']['recommendation']['confidence']['value']);self.assertEqual((calls,emotion),(self.g.encoder.calls,self.worker.emotion_encoder.calls));r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['input'],self.payload);self.assertEqual(len(self.get(self.local+'/results')['items']),1)
    def test_idempotent_original_key_inspection_and_cancel_retry(self):
        j=self.submit(key='same');self.assertEqual(self.submit(key='same'),j);v=self.post(self.local+'/commands:inspect',dict(operation='detectComplexIssue',key='same',payload=self.payload));self.assertEqual(v['value'],j);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=j['revision']));old=self.get(self.base+'/jobs/'+j['id']);retry=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['input_versions'],j['input_versions']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
    def test_new_public_message_fences_new_job_and_marks_history(self):
        _,v=self.complete();self.g.f.signed(dict(self.g.ingestion,expected_version=self.g.ctx,messages=[self.g.f.message('new','Actually please speak to a human immediately.')]),key='changed');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
    def test_source_revocation_blocks_result_artifact_cached_submission(self):
        j=self.submit(key='source');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id'])
        with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.meaning['id'],))
        self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.submit(status=403,key='source')
    def test_policy_pause_historical_and_stale_command(self):
        _,v=self.complete();self.post(self.local+'/policies/'+self.policy_id,dict(self.definition,active=False,expected_version=self.policy['version']),method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical')
    def test_cross_workspace_hash_and_business_scope_denied(self):
        other=next(x['id'] for x in self.c.post('/local/session').json()['workspaces'] if x['id']!=self.w);self.get('/local/workspaces/'+other+'/support/complex-issues/setup');self.post('/v1/workspaces/'+other+'/handoffs/complexity:detect',self.payload,404);p=copy.deepcopy(self.payload);p['meaning_version']['sha256']='0'*64;self.submit(p,409);self.submit({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);self.submit(dict(self.payload,purpose='customer_service'),403)
    def test_queued_withdrawal_prevents_publication_and_atomic_result_failure(self):
        j=self.submit()
        with self.store.transaction() as db:db.execute("update origins set origin='revoked' where id=?",(self.emotion['id'],))
        self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'],403),None)
    def test_tampered_parent_ledger_rejected_before_job(self):
        with self.store.transaction() as db:
            meaning=json.loads(db.execute('select body from objects where id=?',(self.meaning['id'],)).fetchone()[0]);db.execute('update objects set content=? where id=?',(b'{}',meaning['artifact']['version']['id']))
        self.submit(status=409)
    def test_explicit_public_human_request_produces_suggestion_without_transfer(self):
        context=self.g.f.signed(dict(self.g.ingestion,expected_version=self.g.ctx,messages=[self.g.f.message('human','😀 Please speak to a human immediately, this is urgent.')]),key='explicit-human')['conversation'];self.g.ctx=context['version'];self.g.payload.update(conversation_version=self.g.ctx,intent_version=self.g.producer(self.g.intentlocal,'intent:classify'),entity_version=self.g.producer(self.g.entitylocal,'entities:extract'));_,meaning=self.g.complete();local='/local/workspaces/'+self.w+'/support/emotions';p=dict(conversation_version=self.g.ctx,model_version=self.get(local+'/setup')['model']['version'],evaluation_policy_version=self.get(local+'/detection-policies')['items'][0]['version'],calculation_mode='evaluation',purpose='analytics');job=self.post(self.base+'/conversations/emotion:detect',p,202);self.worker.run_once();emotion=self.get(self.base+'/jobs/'+job['id'])['output_version'];policy=self.post(self.local+'/policies/'+str(uuid.uuid4()),dict(self.definition,conversation_version=self.g.ctx,meaning_version=meaning['version'],emotion_version=emotion,expected_version=None),method='put');self.payload.update(conversation_version=self.g.ctx,meaning_version=meaning['version'],emotion_version=emotion,policy_version=policy['version']);_,v=self.complete();self.assertEqual(v['analysis']['label'],'suggest_handoff');self.assertFalse(v['actual_handoff']);self.assertTrue(any(x['category']=='human' and x['polarity']=='affirmed' for x in v['analysis']['literal_signals']))
    def test_result_publication_failure_rolls_back_both_candidate_and_ledger(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('select count(*) from objects').fetchone()[0]
        def fail(db,w,kind,*a,**kw):
            if kind=='support_complex_issue_result':raise Failure(500,'Injected candidate publication failure')
            return original(db,w,kind,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[])
        with self.store.connection() as db:self.assertEqual(db.execute('select count(*) from objects').fetchone()[0],before)

    def test_bad_historical_parent_is_explicitly_unavailable_without_hiding_readable_versions(self):
        _,second=self.g.complete()
        with self.store.transaction() as db:
            first=json.loads(db.execute('select body from objects where id=?',(self.meaning['id'],)).fetchone()[0]);db.execute('update objects set content=? where id=?',(b'{}',first['artifact']['version']['id']))
        page=self.get(self.local+'/meanings');self.assertGreaterEqual(page['unavailable_count'],1);self.assertIn(second['version']['id'],[v['version']['id'] for v in page['items']]);self.assertNotIn(self.meaning['id'],[v['version']['id'] for v in page['items']]);self.get('/local/workspaces/'+self.w+'/support/meanings/results/'+self.meaning['id'],409)
        with self.store.transaction() as db:db.execute("update policy_permissions set active=0 where workspace=? and capability='policy.read'",(self.w,))
        self.get(self.local+'/meanings',403)
