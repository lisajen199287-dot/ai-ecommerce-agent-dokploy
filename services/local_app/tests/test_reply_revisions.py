"""A rejected actual-shaped model response can be explicitly revised without rewriting its job."""
import copy,json,unittest
import test_reply_generation
from aiec.store import encode,Failure

class ReplyRevisionTests(unittest.TestCase):
    def setUp(self):
        self.h=test_reply_generation.ReplyGenerationTests('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups);self.c,self.w,self.base,self.store=self.h.c,self.h.w,self.h.base,self.h.store;self.root='/local/workspaces/'+self.w+'/support/reply-revisions';self.h.transport.raw=encode(dict(text='Unverified raw model product description.',emoji='',unexpected='invalid in either protocol'));self.job=self.h.post(self.base+'/replies:generate',self.h.payload,202);self.h.worker.run_once();self.assertEqual(self.h.get(self.base+'/jobs/'+self.job['id'])['state'],'failed');attempts=self.h.get(self.h.local+'/attempts')['items'];self.assertEqual(len(attempts),1);self.attempt=attempts[0];self.p=dict(attempt_version=self.attempt['version'],conversation_version=self.h.h.ctx,expected_revision_version=None,text='Could you share the order reference and the detail you would like us to verify?',emoji='🙂',knowledge_versions=self.h.payload['knowledge_versions'],confirmed_original_response=True,confirmed_revision_scope=True)
    def get(self,*a):return self.h.get(*a)
    def post(self,*a,**kw):return self.h.post(*a,**kw)
    def save(self,p=None,key=None):
        receipt=self.post(self.root,p or self.p,key=key);return receipt,self.get(self.root+'/results/'+receipt['revision_version']['id'])
    def test_original_failed_job_kept_and_revision_feedback_not_model_success_or_delivery(self):
        receipt,v=self.save();self.assertEqual(self.h.transport.calls,1);self.assertEqual(v['original_job_state'],'failed');self.assertFalse(v['body_authored_by_model']);self.assertFalse(v['quality_pass']);self.assertEqual(self.get(self.base+'/jobs/'+self.job['id'])['state'],'failed');self.get(self.base+'/jobs/'+self.job['id']+'/result',409);consumer=self.post(self.root+'/context:read',dict(revision_version=v['version'],conversation_version=self.p['conversation_version']));self.assertEqual(consumer['reply'],v['reply']);self.assertFalse(consumer['automatic_reply']);self.assertFalse(consumer['model_generation_verified']);self.assertTrue(consumer['original_model_response_verified']);evaluation=self.get('/local/workspaces/'+self.w+'/support/evaluation/replies/'+v['evaluation_version']['id']);self.assertEqual(evaluation['source_message']['sender'],'operator_revision');self.assertFalse(evaluation['model_generation_verified']);self.assertEqual(evaluation['source_message']['text'],v['reply']['text']);feedback=self.post('/local/workspaces/'+self.w+'/support/evaluation/reviews',dict(feedback=dict(reply_version=v['evaluation_version'],rating='negative',comment='明确虚构流程复核；原模型协议和质量失败未改判。',context_message_id=None),relevance='unrated'));self.assertEqual(feedback['data']['feedback']['actor'],'reviewer');self.assertEqual(self.h.transport.calls,1)
    def test_original_key_inspection_and_CAS_keep_one_record_per_submission(self):
        receipt,v=self.save(key='revision-original');self.assertEqual(self.post(self.root,self.p,key='revision-original'),receipt);self.assertEqual(self.post(self.root+'/commands:inspect',dict(operation='reviseReplyFromAttempt',key='revision-original',payload=self.p))['value'],receipt);self.post(self.root,dict(self.p,text='Different input'),409,key='revision-original');self.post(self.root,self.p,409);new,w=self.save(dict(self.p,expected_revision_version=v['version'],text='Which detail should be checked first?'));self.assertEqual(w['version']['revision'],2);self.assertEqual(self.get(self.root+'/results/'+v['version']['id'])['applicability'],'historical');self.post(self.root+'/context:read',dict(revision_version=v['version'],conversation_version=self.p['conversation_version']),409);self.assertEqual(self.get(self.base+'/jobs/'+self.job['id'])['state'],'failed')
    def test_citations_and_manual_promises_require_explicit_valid_review(self):
        self.post(self.root,dict(self.p,confirmed_original_response=False),422);self.post(self.root,dict(self.p,knowledge_versions=[]),409);self.post(self.root,dict(self.p,text='We have refunded your order.'),422);self.post(self.root,dict(self.p,emoji='😂'),422);self.assertEqual(self.get(self.root)['items'],[])
    def test_current_source_and_permissions_guard_history_ledger_and_feedback(self):
        _,v=self.save()
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.p['knowledge_versions'][0]['id'],))
        self.get(self.root+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.get('/local/workspaces/'+self.w+'/support/evaluation/replies/'+v['evaluation_version']['id'],403)
    def test_pending_writer_reads_and_consumer_do_not_write_audit(self):
        _,v=self.save()
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM audit').fetchone()[0]
        with self.store.connection() as db:
            db.execute('BEGIN IMMEDIATE');db.execute('UPDATE settings SET value=value');self.get(self.root+'/results/'+v['version']['id']);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.post(self.root+'/context:read',dict(revision_version=v['version'],conversation_version=self.p['conversation_version']));db.rollback()
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
    def test_new_source_preserves_revision_history_but_stops_current_entry(self):
        _,v=self.save();self.h.h.f.signed(dict(self.h.h.ingestion,expected_version=self.h.h.ctx,messages=[self.h.h.f.message('revision-new','A new manual question')]),key='revision-new-source');self.assertEqual(self.get(self.root+'/results/'+v['version']['id'])['applicability'],'historical');self.post(self.root+'/context:read',dict(revision_version=v['version'],conversation_version=self.p['conversation_version']),409);self.post(self.root,dict(self.p,expected_revision_version=v['version']),409)
    def test_other_workspace_cannot_read_model_response_revision_or_artifact(self):
        _,v=self.save()
        with self.store.connection() as db:other=next(x['id'] for x in self.store.context(db)['workspaces'] if x['id']!=self.w)
        root='/local/workspaces/'+other+'/support/reply-revisions';self.assertEqual(self.get(root)['items'],[]);self.get(root+'/results/'+v['version']['id'],404);self.get('/v1/workspaces/'+other+'/artifacts/'+v['artifact']['version']['id']+'/content',404);self.post(root,self.p,404)
    def test_undelivered_revision_not_signed_consumer_satisfaction(self):
        _,v=self.save();p=dict(reply_version=v['evaluation_version'],rating='positive',comment='not delivered',context_message_id=None)
        with self.store.connection() as db,self.assertRaises(Failure) as issue:self.h.app.state.reply_evaluation.signed_context(db,self.w,p,self.h.h.f.config)
        self.assertEqual(issue.exception.status,403)
