"""Original upstream APIs and immutable model receipts; model processes only are doubled."""
import copy,json,unittest,uuid
from aiec.worker import Worker
from aiec.store import digest,encode,uid
from aiec.selling_points import LOCK,VERSIONS
from aiec.reply_generation_spec import parse
from aiec.store import Failure
import test_meanings
from test_emotions import EmotionDouble
import test_tagging
from test_tagging import tag,condition
import test_profiles

class ReplyProcessDouble:
    def __init__(self,raw=None,hook=None):self.raw,self.hook,self.calls=raw,hook,0
    def run(self,text,definition,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        source=json.loads(text);content=dict(text='Could you specify the detail you would like us to verify?',emoji='🙂' if source['emoji_allowed'] else '')
        if definition.get('response_protocol')!='text_emoji_content_v2':content['knowledge_ids']=[source['knowledge'][0]['knowledge_version']['id']]
        raw=self.raw if self.raw is not None else encode(content)
        check();return dict(raw=raw,source_sha256=digest(text.encode()),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=8,input_tokens=300,output_tokens=70,load_seconds=.01,total_seconds=.02,ended=True)

class ReplyGenerationTests(unittest.TestCase):
    def setUp(self):
        self.h=test_meanings.MeaningTests('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups);self.c,self.w,self.base,self.store=self.h.c,self.h.w,self.h.base,self.h.store;self.app=self.h.f.app;self.lib=self.app.state.reply_generation;self.local='/local/workspaces/'+self.w+'/support/reply-generation';self.n=0;self.transport=ReplyProcessDouble();self.worker=Worker(self.store,copy_transport=self.transport,emotion_encoder=EmotionDouble())
        # Existing helper submits the actual original045 operation and runs the joined upstream process doubles.
        meaning_job,meaning=self.h.complete();self.meaning=meaning
        tracking=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];transition=self.post(self.base+'/conversations/'+self.h.f.conversation+':transition',dict(expected_version=self.h.ctx,rule_version=tracking['rule_version'],command='start',trigger_message_ids=[self.h.conversation['messages'][-1]['id']],reason='明确虚构个性化草稿服务状态',intent_update=dict(mode='use_classification',classification_version=self.h.payload['intent_version'])));self.h.ctx=transition['data']['conversation']['version']
        self.app.state.emotions.initialize(True);self.app.state.emotion_trajectories.initialize(True)
        with self.store.transaction() as db:db.execute("INSERT OR REPLACE INTO settings VALUES('text_runtime',?)",(encode(dict(enabled=True)),))
        self.lib.initialize(True);emotionroot='/local/workspaces/'+self.w+'/support/emotions';setup=self.get(emotionroot+'/setup');pol=self.get(emotionroot+'/detection-policies')['items'][0];trackpol=self.get(emotionroot+'/trajectory-policies')['items'][0]
        j=self.post(self.base+'/conversations/emotion:detect',dict(conversation_version=self.h.ctx,model_version=setup['model']['version'],evaluation_policy_version=pol['version'],calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();emotion=self.get(emotionroot+'/detection/results/'+self.get(self.base+'/jobs/'+j['id'])['output_version']['id'])
        j=self.post(self.base+'/conversations/emotion:track',dict(conversation_version=self.h.ctx,emotion_versions=[emotion['version']],policy_version=trackpol['version'],calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();trajectory=self.get(emotionroot+'/trajectory/results/'+self.get(self.base+'/jobs/'+j['id'])['output_version']['id'])
        t=test_tagging.TaggingTests('runTest');t.c,t.app,t.w,t.base,t.worker,t.n=self.c,self.app,self.w,self.base,self.worker,0;source,mapping,_=t.source();tagrule=t.policy([tag('repeat',condition('orders','gte','2'))]);tags=t.result(t.calculate([source],tagrule))['data']['tag_snapshot'];helper=test_profiles.ProfilesTests('runTest');helper.fixture,helper.c,helper.base,helper.w,helper.tags=t,self.c,self.base,self.w,tags;behavior=helper.behavior();rule=helper.rule(behavior);j=t.post('/profiles:refresh',dict(tag_versions=[tags],behavior_versions=[behavior],profile_rule_version=rule,schedule=dict(frequency='manual',time_zone='UTC'),calculation_mode='evaluation',purpose='analytics'),202);profile=t.result(j)['data']['profile_snapshot'];records=t.records(profile)
        product_id=uid()
        with self.store.transaction() as db:
            product=self.store.put(db,self.w,'canonical_product',dict(product_id=product_id,title='Explicit fixture mug',identity={},source_version=self.h.ctx,source_record_id='explicit-fixture',source_selection={},details_artifact=None,source_url=None,selling_points_version=None,selling_points=[],created_at='2026-11-01T00:00:00Z',evaluation_only=True));db.execute('INSERT INTO product_heads VALUES(?,?,?,?)',(self.w,product_id,product_id,encode(dict(id=product_id,latest_version=product['version']))))
        knowledge=self.post('/local/workspaces/'+self.w+'/support/quick-replies/knowledge/versions/'+uid(),dict(expected_version=None,name='明确测试商品关系',active=True,conversation_version=self.h.ctx,product_version=product['version'],confirmed_product_relation=True,confirmed_local_processing=True),method='put')
        self.policy_id=uid();self.policy_payload=dict(expected_version=None,name='明确人工测试画像关联',active=True,confirmed_local_processing=True,fixture_association_confirmed=True,conversation_version=self.h.ctx,profile_version=profile,profile_record_id=records[0]['record_id'],profile_field_ids=['tag:repeat','behavior:window_count'],knowledge_versions=[knowledge['version']],product_versions=[product['version']],emotion_version=emotion['version'],meaning_version=meaning['version'],trajectory_version=trajectory['version'],language='en',tone='concise',emoji_allowed=True);self.policy=self.post(self.local+'/policies/'+self.policy_id,self.policy_payload,method='put');self.payload={k:self.policy_payload[k] for k in ['conversation_version','profile_version','knowledge_versions','product_versions','emotion_version']};self.payload.update(model_version=self.get(self.local+'/setup')['model']['version'],data_policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,str((path,p if 'p' in locals() else None,r.text)));return r.json().get('data',r.json())
    def post(self,path,p,status=200,key=None,method='post'):
        self.n+=1;r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or 'personalized-'+str(self.n)});self.assertEqual(r.status_code,status,str((path,p if 'p' in locals() else None,r.text)));return r.json().get('data',r.json())
    def complete(self):
        j=self.post(self.base+'/replies:generate',self.payload,202);self.assertTrue(self.worker.run_once());current=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(current['state'],'succeeded',current['problems']);return j,self.get(self.local+'/results/'+current['output_version']['id'])
    def test_native_generation_keeps_selected_profile_actual_parents_and_operator_feedback(self):
        j,v=self.complete();self.assertEqual(self.transport.calls,1);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertTrue(v['reply']['text'].endswith('🙂'));raw=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),v['artifact']['version']['sha256']);source=raw.json()['source'];self.assertEqual(len(source['profile']['facts']),2);self.assertFalse(source['profile']['real_consumer_identity_verified']);self.assertNotIn('consumer_id',encode(source['profile']['facts']));consumer=self.post(self.local+'/context:read',dict(reply_version=v['version'],conversation_version=self.h.ctx));self.assertFalse(consumer['delivery_verified']);self.assertFalse(consumer['automatic_reply']);feedback=self.post('/local/workspaces/'+self.w+'/support/evaluation/reviews',dict(feedback=dict(reply_version=v['evaluation_version'],rating='negative',comment='明确虚构运营复核：保持待核对。',context_message_id=None),relevance='unrated'));self.assertEqual(feedback['data']['feedback']['actor'],'reviewer');evaluated=self.get('/local/workspaces/'+self.w+'/support/evaluation/replies/'+v['evaluation_version']['id']);self.assertEqual(evaluated['source_message']['text'],v['reply']['text']);self.assertEqual(evaluated['source_kind'],'generated_undelivered_draft')
    def test_bad_model_JSON_retains_attempt_and_never_publishes_partial_draft(self):
        self.transport.raw='not JSON';j=self.post(self.base+'/replies:generate',self.payload,202);self.worker.run_once();current=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version']);self.assertEqual(len(self.get(self.local+'/attempts')['items']),1);self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_content_protocol_records_fixed_input_knowledge_separately_from_model_citations(self):
        self.transport.raw=encode(dict(text='Which detail would you like us to verify?',emoji='🙂'))
        _,value=self.complete()
        ledger=self.c.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content').json()
        self.assertEqual(set(json.loads(ledger['model_response']['raw'])),{'text','emoji'})
        self.assertEqual(value['parsed']['knowledge_ids'],[v['id'] for v in self.payload['knowledge_versions']])
        self.assertEqual(value['knowledge_reference_source'],'fixed_input_versions')
        self.assertEqual(ledger['input_knowledge_versions'],self.payload['knowledge_versions'])
        self.assertEqual(ledger['model_citation_status'],'not_requested')
        self.assertEqual(ledger['knowledge_reference_source'],'fixed_input_versions')
        self.assertFalse(value['delivery_verified'])
    def test_policy_explicit_association_nonidentity_fields_CAS_and_input_mismatch(self):
        self.post(self.local+'/policies/'+uid(),dict(self.policy_payload,fixture_association_confirmed=False),422,method='put');self.post(self.local+'/policies/'+uid(),dict(self.policy_payload,profile_field_ids=['consumer_id']),422,method='put');self.post(self.local+'/policies/'+uid(),dict(self.policy_payload,profile_record_id=uid()),422,method='put');self.post(self.local+'/policies/'+self.policy_id,self.policy_payload,409,method='put');self.post(self.base+'/replies:generate',dict(self.payload,product_versions=[]),422)
    def test_default_or_business_purpose_denied_and_changed_source_historical(self):
        self.post(self.base+'/replies:generate',{k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);self.post(self.base+'/replies:generate',dict(self.payload,calculation_mode='business',purpose='customer_service'),403);_,v=self.complete();self.h.f.signed(dict(self.h.ingestion,expected_version=self.h.ctx,messages=[self.h.f.message('new-personalized','New question')]),key='new-personalized-context');self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.post(self.local+'/context:read',dict(reply_version=v['version'],conversation_version=self.h.ctx),409);self.post(self.base+'/replies:generate',self.payload,409)
    def test_original_submit_key_recovery_and_read_permissions_apply_to_history(self):
        j=self.post(self.base+'/replies:generate',self.payload,202,key='original-generation');self.assertEqual(self.post(self.base+'/replies:generate',self.payload,202,key='original-generation'),j);v=self.post(self.local+'/commands:inspect',dict(operation='generateReply',key='original-generation',payload=self.payload));self.assertEqual(v['value'],j)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.get(self.local+'/jobs',403);self.get(self.base+'/jobs/'+j['id'],403);self.post(self.base+'/replies:generate',self.payload,403,key='original-generation')
    def test_other_space_has_no_profiles_policies_jobs_results_or_crossspace_result(self):
        _,v=self.complete()
        with self.store.connection() as db:other=next(x['id'] for x in self.store.context(db)['workspaces'] if x['id']!=self.w)
        root='/local/workspaces/'+other+'/support/reply-generation'
        for res in ['profiles','policies','jobs','results','attempts']:self.assertEqual(self.get(root+'/'+res)['items'],[])
        self.get(root+'/results/'+v['version']['id'],404);self.get('/v1/workspaces/'+other+'/artifacts/'+v['artifact']['version']['id']+'/content',404)

    def test_recovered_lease_reuses_original_recorded_model_response_once(self):
        from unittest.mock import patch
        from aiec.worker import LostLease
        j=self.post(self.base+'/replies:generate',self.payload,202)
        with patch.object(self.worker.reply_generation,'publish',side_effect=LostLease()):self.worker.run_once()
        self.assertEqual(self.transport.calls,1)
        with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
        self.worker.run_once();current=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(current['state'],'succeeded',current['problems']);self.assertEqual(self.transport.calls,1);self.assertEqual(len(self.get(self.local+'/attempts')['items']),1);self.assertEqual(len(self.get(self.local+'/results')['items']),1)
    def test_profile_source_withdrawal_and_corrupt_snapshot_are_not_accepted(self):
        _,v=self.complete()
        with self.store.transaction() as db:
            original=self.store.object(db,self.w,self.payload['profile_version']['id'],'dataset')[0];upstream=original['snapshot']['input_versions'][0];db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(upstream['id'],))
        self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
    def test_dataset_self_version_normalization_still_detects_changed_profile_cells(self):
        with self.store.transaction() as db:
            v=self.store.object(db,self.w,self.payload['profile_version']['id'],'dataset')[0];v['records'][0]['cells'][-1]['cell']['value']='tampered';db.execute('UPDATE objects SET body=? WHERE id=?',(encode(v),v['version']['id']))
        self.post(self.base+'/replies:generate',self.payload,409)
    def test_undelivered_model_draft_cannot_be_signed_consumer_satisfaction(self):
        _,v=self.complete();p=dict(reply_version=v['evaluation_version'],rating='positive',comment='not consumer delivery evidence',context_message_id=None)
        with self.store.connection() as db,self.assertRaises(Failure) as failure:self.app.state.reply_evaluation.signed_context(db,self.w,p,self.h.f.config)
        self.assertEqual(failure.exception.status,403)
    def test_generation_reads_do_not_write_under_other_pending_writer(self):
        _,v=self.complete()
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM audit').fetchone()[0]
        with self.store.connection() as writer:
            writer.execute('BEGIN IMMEDIATE');writer.execute('UPDATE settings SET value=value');self.get(self.local+'/results/'+v['version']['id']);self.post(self.local+'/context:read',dict(reply_version=v['version'],conversation_version=self.h.ctx));self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');writer.rollback()
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
    def test_unknown_selected_persona_fields_are_not_replaced_by_other_rows(self):
        p=dict(self.policy_payload,profile_record_id='3');policy=self.post(self.local+'/policies/'+uid(),p,method='put');self.payload=dict(self.payload,data_policy_version=policy['version']);_,v=self.complete();ledger=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content').json();facts=ledger['source']['profile']['facts'];self.assertTrue(all(x['cell']['state']=='unknown' for x in facts));self.assertEqual(ledger['source']['profile']['record_id'],'3')

    def test_cancel_and_retry_keep_original_input_and_new_job_identity(self):
        j=self.post(self.base+'/replies:generate',self.payload,202);current=self.get(self.base+'/jobs/'+j['id']);receipt=self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=current['revision']),key='generation-cancel');self.assertEqual(receipt['observed_state'],'cancelled');old=self.get(self.base+'/jobs/'+j['id']);new=self.post(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=old['revision']));self.assertNotEqual(new['id'],j['id']);self.assertEqual(new['retry_of'],j['id']);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+new['id'])['state'],'succeeded');self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.transport.calls,1)
    def test_mid_model_cancel_does_not_publish_or_convert_stop_to_success(self):
        j=self.post(self.base+'/replies:generate',self.payload,202)
        def stop(check):
            current=self.get(self.base+'/jobs/'+j['id']);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=current['revision']));check()
        self.transport.hook=stop;self.worker.run_once();current=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(current['state'],'cancelled');self.assertIsNone(current['output_version']);self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_write_permission_loss_blocks_new_submit_replay_and_stop(self):
        j=self.post(self.base+'/replies:generate',self.payload,202,key='write-replay')
        with self.store.transaction() as db:db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'",(self.w,))
        current=self.get(self.base+'/jobs/'+j['id']);self.post(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=current['revision']),403);self.post(self.base+'/replies:generate',self.payload,403,key='write-replay')
    def test_model_implementation_change_preserves_history_and_blocks_new_generation(self):
        from unittest.mock import patch
        _,v=self.complete()
        with patch('aiec.reply_generation.PROMPT','changed fixed protocol'):
            self.post(self.base+'/replies:generate',self.payload,409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.post(self.local+'/context:read',dict(reply_version=v['version'],conversation_version=self.h.ctx),409)

    def test_original_closed_state_blocks_generation_without_releasing_ownership(self):
        setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];transition=self.post(self.base+'/conversations/'+self.h.f.conversation+':transition',dict(expected_version=self.h.ctx,rule_version=setup['rule_version'],command='resolve',trigger_message_ids=[self.h.conversation['messages'][-1]['id']],reason='明确虚构关闭保护'));context=transition['data']['conversation']['version'];policy=self.post(self.local+'/policies/'+uid(),dict(self.policy_payload,conversation_version=context),method='put');self.post(self.base+'/replies:generate',dict(self.payload,conversation_version=context,data_policy_version=policy['version']),409);self.assertEqual(self.transport.calls,0)

    def test_write_permission_withdrawn_during_model_prevents_publication(self):
        j=self.post(self.base+'/replies:generate',self.payload,202)
        def withdraw(check):
            with self.store.transaction() as db:db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'",(self.w,))
            check()
        self.transport.hook=withdraw;self.worker.run_once();current=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version']);self.assertEqual(self.get(self.local+'/results')['items'],[])

class ReplyProtocolTests(unittest.TestCase):
    def test_content_protocol_rejects_model_metadata_and_keeps_legacy_citation_rules(self):
        from aiec.reply_generation_spec import parse_content
        content=dict(text='Which detail would you like checked?',emoji='🙂');policy=dict(emoji_allowed=True)
        self.assertEqual(parse_content(encode(content),policy),content)
        with self.assertRaises(Failure):parse(encode(content),policy,['one'])
        for value in [dict(content,knowledge_ids=['one']),dict(content,knowledge_ids=['invented']),dict(content,verified=True)]:
            with self.subTest(value=value),self.assertRaises(Failure):parse_content(encode(value),policy)
    def test_content_protocol_keeps_emoji_unicode_and_unsupported_assertion_guards(self):
        from aiec.reply_generation_spec import parse_content
        content=dict(text='Which detail would you like checked?',emoji='🙂')
        for value in [dict(content,emoji='😂'),dict(content,text='We have refunded your order.'),dict(content,text='The item is in stock.'),dict(content,text='We guarantee delivery by Friday.'),dict(content,text='Text 🙂'),dict(content,text='\0invalid'),dict(content,text='\ud800')]:
            with self.subTest(value=value),self.assertRaises(Failure):parse_content(encode(value),dict(emoji_allowed=True))
        with self.assertRaises(Failure):parse_content(encode(content),dict(emoji_allowed=False))
    def test_no_silent_fix_for_wrong_citation_emoji_or_unsupported_assertions(self):
        valid=dict(text='Which detail would you like checked?',emoji='🙂',knowledge_ids=['one']);self.assertEqual(parse(encode(valid),dict(emoji_allowed=True),['one']),valid)
        for value in [dict(valid,knowledge_ids=['invented']),dict(valid,emoji='😂'),dict(valid,text='We have refunded your order.'),dict(valid,text='The item is in stock.'),dict(valid,text='We guarantee delivery by Friday.'),dict(valid,text='Text 🙂')]:
            with self.subTest(value=value),self.assertRaises(Failure):parse(encode(value),dict(emoji_allowed=True),['one'])
        with self.assertRaises(Failure):parse(encode(valid),dict(emoji_allowed=False),['one'])
