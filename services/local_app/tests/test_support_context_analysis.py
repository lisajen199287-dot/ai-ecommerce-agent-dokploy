"""The original multi-turn context consumes its existing semantic producers."""
import unittest
import test_meanings
from aiec.store import encode, now


class ContextAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.f=test_meanings.MeaningTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w=self.f.c,self.f.w
        self.path='/local/workspaces/'+self.w+'/support/conversations/'+self.f.f.conversation+'/semantic-context'

    def get(self, path=None, status=200):
        r=self.c.get(path or self.path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def test_existing_actual_producer_chain_is_automatically_joined_with_source_quotes(self):
        job,result=self.f.complete();view=self.get()
        self.assertEqual(view['state'],'current_candidates')
        self.assertEqual(view['meaning_version'],result['version'])
        self.assertEqual(view['context_version'],self.f.ctx)
        self.assertEqual(view['source_versions']['entity'],self.f.payload['entity_version'])
        self.assertTrue(view['entities']);self.assertTrue(view['topic_candidates']);self.assertTrue(view['relations'])
        self.assertFalse(view['verified_facts']);self.assertFalse(view['automatic_reply_allowed'])
        self.assertEqual(len(view['public_turns']),2)
        self.assertEqual(view['public_turns'][-1]['text'],self.f.conversation['messages'][-1]['text'])
        self.assertEqual(self.get(),view)
        self.assertEqual(self.f.encoder.calls,1)

    def test_missing_analysis_is_unknown_and_new_turn_never_reuses_old_semantic_context(self):
        empty=self.get();self.assertEqual(empty['state'],'not_analyzed');self.assertEqual(empty['entities'],[])
        _,result=self.f.complete();old=self.get();self.assertEqual(old['state'],'current_candidates')
        changed=self.f.f.signed(dict(self.f.ingestion,expected_version=self.f.ctx,
            messages=[self.f.f.message('new-context-turn','Cancel that; the other one is blue.')]),key='context-follow-up')['conversation']
        fresh=self.get();self.assertEqual(fresh['context_version'],changed['version']);self.assertEqual(fresh['state'],'not_analyzed')
        self.assertIsNone(fresh['meaning_version']);self.assertEqual(fresh['entities'],[])
        history=self.get(self.path+'?context_version='+self.f.ctx['id'])
        self.assertEqual(history['state'],'historical_candidates');self.assertFalse(history['current_use_allowed'])
        self.assertEqual(history['meaning_version'],result['version']);self.assertEqual(self.f.encoder.calls,1)

    def test_foreign_space_and_withdrawn_analysis_are_not_exposed(self):
        _,result=self.f.complete();self.get()
        with self.f.f.app.state.store.connection() as db:
            other=next(w['id'] for w in self.f.f.app.state.store.context(db)['workspaces'] if w['id']!=self.w)
        self.get(self.path.replace('/'+self.w+'/', '/'+other+'/'),404)
        with self.f.f.app.state.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(result['version']['id'],))
        self.get(status=403)

    def test_state_only_revision_preserves_same_transcript_analysis_without_model_rerun(self):
        _,result=self.f.complete()
        setup=self.f.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking']
        out=self.f.request(self.f.base+'/conversations/'+self.f.f.conversation+':transition',
            dict(expected_version=self.f.ctx,rule_version=setup['rule_version'],command='start',
                trigger_message_ids=[self.f.conversation['messages'][-1]['id']],reason='Same transcript, new lifecycle state',
                intent_update=dict(mode='use_classification',classification_version=self.f.payload['intent_version'])))
        view=self.get();self.assertEqual(view['context_version'],out['data']['conversation']['version'])
        self.assertEqual(view['state'],'current_candidates');self.assertEqual(view['meaning_version'],result['version'])
        self.assertEqual(self.f.encoder.calls,1)

    def test_new_model_registration_does_not_present_old_analysis_as_current(self):
        self.f.complete();self.assertEqual(self.get()['state'],'current_candidates')
        with self.f.f.app.state.store.transaction() as db:
            old=self.f.f.app.state.store.object(db,self.w,self.f.payload['model_version']['id'])[0]
            changed=self.f.f.app.state.store.put(db,self.w,'support_meaning_model',dict(definition=old['definition'],created_at=now(),evaluation_only=True))
            db.execute('UPDATE settings SET value=? WHERE key=?',(encode(changed['version']),'meaning_model:'+self.w))
        view=self.get();self.assertEqual(view['state'],'analysis_not_current')
        self.assertIsNone(view['meaning_version']);self.assertEqual(view['entities'],[]);self.assertFalse(view['current_use_allowed'])
