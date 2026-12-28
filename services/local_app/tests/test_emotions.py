"""Native emotion and trajectory workflows; only owned model process is doubled."""
import copy,json,math,unittest,uuid
from unittest.mock import patch
import test_support_context
from aiec.worker import Worker
from aiec.store import Failure,digest
from aiec.emotion_spec import plan,VERSIONS
from aiec.emotion_features import LOCK
from aiec.emotion_lexicon import features
class EmotionDouble:
    def __init__(self,labels=None,invalid=False,hook=None):self.labels,self.invalid,self.hook,self.calls=labels,invalid,hook,0
    def run(self,source,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-emotion-process-double',source=source);units=[]
        for pair in plan(source):
            index=pair['message_index'];text=source['messages'][index]['text'];selected=self.labels.get(index,()) if self.labels is not None else ('angry',) if 'angry' in text else ('happy',) if 'happy' in text else ();raw=[3.,0.,-1.] if pair['label'] in selected else [-1.,3.,0.];ex=[math.exp(v-max(raw)) for v in raw];relation={k:v for k,v in pair.items() if k!='premise'};units.append(dict(relation=relation,premise_sha256=digest(pair['premise'].encode()),tokens=180,model_ran=True,logits=raw,scores=[v/sum(ex) for v in ex]))
        out=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,truncation=False,forward_calls=len(units),units=units,load_seconds=.1,total_seconds=.2)
        if self.invalid:out['units'][0]['premise_sha256']='0'*64
        check();return dict(request=request,receipt=out)
class EmotionTests(unittest.TestCase):
    def setUp(self):
        self.f=test_support_context.SupportContextTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.lib=self.f.app.state.emotions;self.track=self.f.app.state.emotion_trajectories;self.lib.initialize(True);self.track.initialize(True);self.local='/local/workspaces/'+self.w+'/support/emotions';self.ingestion=dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('m1','😀 I am happy with this stand.'),self.f.message('m2','I am angry about the missing part.')],expected_version=None);self.conversation=self.f.signed(self.ingestion)['conversation'];self.ctx=self.conversation['version'];self.model=self.get(self.local+'/setup')['model']['version'];self.policy=self.get(self.local+'/detection-policies')['items'][0];self.trackpolicy=self.get(self.local+'/trajectory-policies')['items'][0];self.payload=dict(conversation_version=self.ctx,model_version=self.model,evaluation_policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics');self.encoder=EmotionDouble();self.worker=Worker(self.store,emotion_encoder=self.encoder)
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def request(self,path,p,status=200,key=None,method='post'):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/conversations/emotion:detect',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/detection/results/'+j['output_version']['id'])
    def trackpayload(self,v,context=None):return dict(conversation_version=context or self.ctx,emotion_versions=[v['version']],policy_version=self.trackpolicy['version'],calculation_mode='evaluation',purpose='analytics')
    def trajectory(self,v,p=None):
        j=self.request(self.base+'/conversations/emotion:track',p or self.trackpayload(v),202);self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/trajectory/results/'+j['output_version']['id'])
    def test_native_emotion_exact_quotes_unknown_business_probability_dictionary_and_consumer(self):
        j,v=self.complete();self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertEqual(v['result']['data']['emotion']['label'],'angry');self.assertEqual([p['emotion']['label'] for p in v['analysis']['messages']],['happy','angry']);self.assertEqual(v['analysis']['messages'][0]['emotion']['evidence'][0]['position']['end'],len(self.conversation['messages'][0]['text'].encode('utf-16-le'))//2);self.assertEqual(v['result']['data']['emotion']['confidence']['state'],'unknown');self.assertTrue(v['analysis']['messages'][0]['lexicon']['mentions']);s=self.request(self.local+'/detection/context:read',dict(emotion_version=v['version'],conversation_version=self.ctx));self.assertTrue(s['strategy']['handoff_review_recommended']);self.assertFalse(s['strategy']['automatic_reply']);self.assertFalse(s['strategy']['real_handoff']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['analysis'],v['analysis'])
    def test_all_five_model_labels_with_dictionary_and_mixed_unknown_not_neutral(self):
        for labels,expected in [(('happy',),'unknown'),(('satisfied',),'unknown'),(('neutral',),'unknown'),(('dissatisfied',),'dissatisfied'),(('angry',),'angry'),((),'unknown'),(('angry','dissatisfied'),'mixed')]:
            self.worker.emotion_encoder=EmotionDouble(labels={0:('happy',),1:labels});_,v=self.complete();self.assertEqual(v['result']['data']['emotion']['label'],expected)
    def test_lexicon_longest_raw_phrase_negation_and_unicode_offsets(self):
        v=features('😀 我不满意，但不是angry，也不是unhappy。');self.assertEqual(v['mentions'][0]['text'],'不满意');self.assertEqual(v['mentions'][0]['label'],'dissatisfied');self.assertEqual(v['mentions'][0]['position']['start'],4);self.assertFalse(v['mentions'][0]['negated']);self.assertTrue(next(p for p in v['mentions'] if p['text']=='angry')['negated']);self.assertFalse(any(p['text']=='happy' for p in v['mentions']))
    def test_default_business_or_service_use_denied_without_lexical_fallback(self):
        self.submit({k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);self.submit(dict(self.payload,purpose='customer_service'),403);self.submit(dict(self.payload,calculation_mode='business'),403);self.assertEqual(self.encoder.calls,0)
    def test_private_notes_and_future_messages_not_sent_as_target_prefix(self):
        note=dict(self.f.message('secret','PRIVATE sensitive note','agent'),visibility='internal');value=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[note,self.f.message('agent','Agent response after the customer.','agent')]),key='roles')['conversation'];self.payload['conversation_version']=value['version'];_,v=self.complete();r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content').json();self.assertNotIn('PRIVATE',json.dumps(r['features']));pairs=plan(r['features']['request']['source']);self.assertNotIn('angry',pairs[0]['premise']);self.assertNotIn('Agent response',pairs[-1]['premise']);self.assertEqual(len(v['analysis']['messages']),2);self.assertEqual(len(v['analysis']['excluded_messages']),1)
    def test_original_key_replay_inspect_one_job_and_five_queued_capacity(self):
        j=self.submit(key='original');self.assertEqual(j,self.submit(key='original'));r=self.request(self.local+'/commands:inspect',dict(operation='detectEmotion',key='original',payload=self.payload));self.assertEqual(r['value'],j)
        for _ in range(4):self.submit()
        self.submit(status=409);self.assertEqual(self.submit(key='original'),j)
    def test_queued_context_change_fences_before_model(self):
        j=self.submit();self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('new','New input')]),key='new');self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.encoder.calls,0)
    def test_policy_pause_cas_keeps_history_denies_current_consumer_and_original_retry(self):
        _,v=self.complete();p=dict(expected_version=self.policy['version'],name='暂停',active=False,confirmed_local_processing=True);self.request(self.local+'/detection/policies/'+self.policy['policy_id'],p,method='put');self.request(self.local+'/detection/policies/'+self.policy['policy_id'],p,409,method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/detection/results/'+v['version']['id'])['applicability'],'historical');self.request(self.local+'/detection/context:read',dict(emotion_version=v['version'],conversation_version=self.ctx),409)
    def test_invalid_process_receipt_fails_atomically_then_original_retry(self):
        self.worker.emotion_encoder=EmotionDouble(invalid=True);j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertEqual(self.get(self.local+'/detections')['items'],[]);retry=self.request(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.worker.emotion_encoder=self.encoder;self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
    def test_running_cancel_stops_publishing_and_recovers_control_receipt(self):
        j=self.submit()
        def stop(check):
            current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.request(self.base+'/jobs/'+j['id']+':cancel',p,key='stop');self.assertEqual(self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='stop',payload=p))['state'],'recorded');check()
        self.worker.emotion_encoder=EmotionDouble(hook=stop);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/detections')['items'],[])
    def test_stolen_lease_only_one_emotion_result(self):
        j=self.submit();other=Worker(self.store,emotion_encoder=EmotionDouble())
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
            self.assertTrue(other.run_once());check()
        self.worker.emotion_encoder=EmotionDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded');self.assertEqual(len(self.get(self.local+'/detections')['items']),1)
    def test_source_and_result_withdrawal_hides_cached_job_and_artifact(self):
        j,v=self.complete()
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(v['version']['id'],))
        self.get(self.base+'/jobs/'+j['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
    def test_cross_space_and_fixed_source_hash_rejected(self):
        _,v=self.complete();s=self.c.post('/local/session').json();w=next(v['id'] for v in s['workspaces'] if v['id']!=self.w);self.get('/local/workspaces/'+w+'/support/emotions/detection/results/'+v['version']['id'],404);self.request('/v1/workspaces/'+w+'/conversations/emotion:detect',self.payload,404);p=copy.deepcopy(self.payload);p['model_version']['sha256']='0'*64;self.submit(p,409)
    def test_emotion_publish_failure_rolls_back_ledger_and_version(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*a,**kw):
            if kind=='support_emotion_result':raise Failure(500,'injected')
            return original(db,w,kind,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
    def test_native_trajectory_orders_source_times_and_changes_strategy_without_execution(self):
        _,v=self.complete();j,t=self.trajectory(v);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),t['result']);points=t['result']['data']['trajectory'];self.assertEqual([p['emotion']['label'] for p in points],['happy','angry']);self.assertEqual(points[0]['at']['state'],'known');change=t['analysis']['transitions'][0];self.assertTrue(change['changed']);self.assertEqual(change['elapsed_seconds']['state'],'known');self.assertTrue(t['analysis']['points'][1]['strategy']['handoff_review_recommended']);service=self.request(self.local+'/trajectory/context:read',dict(trajectory_version=t['version'],conversation_version=self.ctx));self.assertFalse(service['automatic_reply']);self.assertFalse(service['real_handoff']);self.assertTrue(service['latest']['strategy']['handoff_review_recommended'])
    def test_unknown_or_mixed_breaks_comparison_and_does_not_become_neutral(self):
        self.worker.emotion_encoder=EmotionDouble(labels={0:(),1:('angry',)});_,v=self.complete();_,t=self.trajectory(v);change=t['analysis']['transitions'][0];self.assertFalse(change['comparable']);self.assertIsNone(change['changed']);self.assertEqual(t['analysis']['transition_counts'],{});self.assertEqual(t['result']['data']['trajectory'][0]['emotion']['label'],'unknown')
    def test_track_requires_current_complete_consumer_coverage_not_fabricated_unknown_model(self):
        _,v=self.complete();new=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('new','More information?')]),key='new')['conversation'];self.request(self.base+'/conversations/emotion:track',self.trackpayload(v,new['version']),422)
    def test_same_transcript_state_version_can_reuse_actual_emotion_results(self):
        _,v=self.complete();setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];out=self.request(self.base+'/conversations/'+self.f.conversation+':transition',dict(expected_version=self.ctx,command='start',trigger_message_ids=[self.conversation['messages'][-1]['id']],rule_version=setup['rule_version'],reason='核对来源后开始本机处理'));new=out['data']['conversation']['version'];_,t=self.trajectory(v,self.trackpayload(v,new));self.assertEqual(t['applicability'],'same_transcript_current_model_policies')
    def test_tracker_rejects_duplicate_results_and_other_conversation(self):
        _,v=self.complete();p=self.trackpayload(v);p['emotion_versions']*=2;self.request(self.base+'/conversations/emotion:track',p,422);old=self.f.conversation;self.f.conversation=str(uuid.uuid4());other=self.f.signed(dict(self.ingestion,expected_version=None),key='other')['conversation'];self.f.conversation=old;self.request(self.base+'/conversations/emotion:track',self.trackpayload(v,other['version']),409)
    def test_original_trajectory_receipt_replay_and_inspect(self):
        _,v=self.complete();p=self.trackpayload(v);j=self.request(self.base+'/conversations/emotion:track',p,202,key='track');self.assertEqual(self.request(self.base+'/conversations/emotion:track',p,202,key='track'),j);self.worker.run_once();inspect=self.request(self.local+'/commands:inspect',dict(operation='trackEmotionChange',key='track',payload=p));self.assertEqual(inspect['value'],j);self.assertEqual(len(self.get(self.local+'/trajectories')['items']),1)
    def test_tracking_policy_pause_marks_historical_and_current_service_denied(self):
        _,v=self.complete();_,t=self.trajectory(v);p=dict(expected_version=self.trackpolicy['version'],name='暂停',active=False,confirmed_local_processing=True);self.request(self.local+'/trajectory/policies/'+self.trackpolicy['policy_id'],p,method='put');self.assertEqual(self.get(self.local+'/trajectory/results/'+t['version']['id'])['applicability'],'historical');self.request(self.local+'/trajectory/context:read',dict(trajectory_version=t['version'],conversation_version=self.ctx),409)
    def test_upstream_emotion_withdrawal_hides_trajectory_result_job_and_ledger(self):
        _,v=self.complete();j,t=self.trajectory(v)
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(v['version']['id'],))
        self.get(self.base+'/jobs/'+j['id'],403);self.get(self.local+'/trajectory/results/'+t['version']['id'],403);self.get(self.base+'/artifacts/'+t['artifact']['version']['id']+'/content',403)
    def test_default_tracker_business_use_denied(self):
        _,v=self.complete();p=self.trackpayload(v);self.request(self.base+'/conversations/emotion:track',{k:v for k,v in p.items() if k not in ['purpose','calculation_mode']},403);self.request(self.base+'/conversations/emotion:track',dict(p,purpose='customer_service'),403)
    def test_tracking_cancel_before_worker_has_no_derived_result(self):
        _,v=self.complete();j=self.request(self.base+'/conversations/emotion:track',self.trackpayload(v),202);self.request(self.base+'/jobs/'+j['id']+':cancel',dict(expected_revision=j['revision']));self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/trajectories')['items'],[])
    def test_trajectory_publication_failure_rolls_back_ledger(self):
        _,v=self.complete();j=self.request(self.base+'/conversations/emotion:track',self.trackpayload(v),202);original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*a,**kw):
            if kind=='support_emotion_trajectory_result':raise Failure(500,'injected')
            return original(db,w,kind,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
    def test_source_time_regression_preserves_message_order_without_positive_duration(self):
        self.f.conversation=str(uuid.uuid4());messages=[dict(self.f.message('clock1','I am happy.'),occurred_at='2026-10-31T12:00:00Z'),dict(self.f.message('clock2','I am angry.'),occurred_at='2026-10-30T10:00:00Z')];self.conversation=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=messages,expected_version=None),key='clock')['conversation'];self.ctx=self.conversation['version'];self.payload['conversation_version']=self.ctx;_,v=self.complete();_,t=self.trajectory(v);self.assertEqual([x['quote'] for x in t['analysis']['points']],['I am happy.','I am angry.']);self.assertEqual(t['analysis']['transitions'][0]['elapsed_seconds']['state'],'unknown')
    def test_conflicting_actual_result_candidates_merge_as_unknown_not_first_wins(self):
        _,a=self.complete();self.worker.emotion_encoder=EmotionDouble(labels={0:(),1:('angry',)});_,b=self.complete();p=self.trackpayload(a);p['emotion_versions']=[a['version'],b['version']];_,t=self.trajectory(a,p);self.assertTrue(t['analysis']['points'][0]['conflict']);self.assertEqual(t['result']['data']['trajectory'][0]['emotion']['label'],'unknown');self.assertFalse(t['analysis']['transitions'][0]['comparable'])
    def test_actual_historical_prefix_and_current_result_can_join_without_double_counting(self):
        _,old=self.complete();new=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('new','I am happy now.')]),key='prefix')['conversation'];self.ctx=new['version'];self.payload['conversation_version']=self.ctx;_,current=self.complete();p=self.trackpayload(current);p['emotion_versions']=[old['version'],current['version']];_,t=self.trajectory(current,p);self.assertEqual(len(t['result']['data']['trajectory']),3);self.assertEqual(len(t['analysis']['points'][0]['emotion_versions']),2)
    def test_different_active_evaluation_policy_results_are_not_comparable(self):
        _,old=self.complete();identifier=str(uuid.uuid4());p=dict(expected_version=None,name='Another explicit evaluation policy',active=True,confirmed_local_processing=True);policy=self.request(self.local+'/detection/policies/'+identifier,p,method='put');self.payload['evaluation_policy_version']=policy['version'];_,new=self.complete();p=self.trackpayload(new);p['emotion_versions']=[old['version'],new['version']];self.request(self.base+'/conversations/emotion:track',p,409)

    def test_pure_unknown_source_time_does_not_fall_back_to_known_receive_time(self):
        _,v=self.complete()
        with self.store.connection() as db:ctx=self.track.prepare(db,self.store.context(db)['actor'],self.w,self.trackpayload(v))
        ctx['consumers'][0]['occurred_at']=None;self.assertTrue(ctx['consumers'][0]['received_at']);out=self.track.calculate(ctx);self.assertEqual(out['points'][0]['point']['at']['state'],'unknown');self.assertIsNone(out['points'][0]['point']['at']['value']);self.assertEqual(out['transitions'][0]['elapsed_seconds']['state'],'unknown')

    def test_each_original_named_emotion_can_be_returned_as_candidate_with_unknown_probability(self):
        for label in ['happy','satisfied','neutral','dissatisfied','angry']:
            self.f.conversation=str(uuid.uuid4());self.conversation=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('single','I am '+label+'.')],expected_version=None),key=label)['conversation'];self.ctx=self.conversation['version'];self.payload['conversation_version']=self.ctx;self.worker.emotion_encoder=EmotionDouble(labels={0:(label,)});_,v=self.complete();self.assertEqual(v['result']['data']['emotion']['label'],label);self.assertEqual(v['result']['data']['emotion']['confidence']['state'],'unknown')
    def test_no_consumer_public_message_rejected_before_model_without_agent_substitution(self):
        self.f.conversation=str(uuid.uuid4());new=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('agent-only','I am happy.','agent')],expected_version=None),key='agent-only')['conversation'];self.submit(dict(self.payload,conversation_version=new['version']),422);self.assertEqual(self.encoder.calls,0)

    def test_public_system_assistant_roles_preserved_in_model_prefix_and_not_customer_targets(self):
        self.f.conversation=str(uuid.uuid4());messages=[self.f.message('sys','Explicit public system test context.','system'),self.f.message('asst','Explicit public assistant test response.','assistant'),self.f.message('customer','I am happy.')];new=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=messages,expected_version=None),key='exact-roles')['conversation'];self.ctx=new['version'];self.payload['conversation_version']=self.ctx;self.worker.emotion_encoder=EmotionDouble(labels={2:('happy',)});_,v=self.complete();r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content').json();source=r['features']['request']['source'];self.assertEqual([m['role'] for m in source['messages']],['system','assistant','consumer']);pair=plan(source)[0];self.assertIn('SYSTEM: Explicit public system test context.',pair['premise']);self.assertIn('ASSISTANT: Explicit public assistant test response.',pair['premise']);self.assertEqual(len(v['analysis']['messages']),1)

if __name__=='__main__':unittest.main()
