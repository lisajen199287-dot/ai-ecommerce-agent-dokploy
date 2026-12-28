"""Original support ingest/native NLP/state consumption; only model process doubled."""
import copy,json,math,unittest,uuid
from unittest.mock import patch
import test_support_context
from aiec.store import digest,Failure
from aiec.worker import Worker
from aiec.intent_features import LOCK,VERSIONS,HYPOTHESES,premise
class IntentDouble:
    def __init__(self,chosen=('query',),hook=None,invalid=False):self.chosen,self.hook,self.invalid,self.calls=chosen,hook,invalid,0
    def run(self,source,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-NLI-process-double',source=source);sha=digest(premise(source).encode());units=[]
        for label,hypothesis in HYPOTHESES.items():
            logits=[3.,0.,-1.] if label in self.chosen else [-1.,3.,0.];e=[math.exp(v-max(logits)) for v in logits];scores=[v/sum(e) for v in e]
            units.append(dict(label=label,hypothesis=hypothesis,premise_sha256=sha,tokens=180,model_ran=True,logits=logits,scores=scores))
        receipt=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,truncation=False,forward_calls=5,premise_sha256=sha,units=units,load_seconds=.1,total_seconds=.2)
        if self.invalid:receipt['units'][0]['scores'][0]=.5
        check();return dict(request=request,receipt=receipt)
class IntentClassificationTests(unittest.TestCase):
    def setUp(self):
        self.f=test_support_context.SupportContextTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.lib=self.f.app.state.intent_classifications;self.lib.initialize(True);self.local='/local/workspaces/'+self.w+'/support/intents/classification';self.ingestion=dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('m1','😀 I need advice for this stand, not a new purchase.')],expected_version=None);self.conversation=self.f.signed(self.ingestion)['conversation'];self.ctx=self.conversation['version'];self.policy=self.get(self.local+'/policies')['items'][0];self.model=self.get(self.local+'/setup')['model']['version'];self.payload=dict(conversation_version=self.ctx,model_version=self.model,evaluation_policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics');self.encoder=IntentDouble();self.worker=Worker(self.store,intent_encoder=self.encoder)
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def request(self,path,p,status=200,key=None,method='post'):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/conversations/intent:classify',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def transition(self,v,previous=None,status=200,key=None):
        previous=previous or self.conversation;setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];p=dict(expected_version=previous['version'],rule_version=setup['rule_version'],command='start' if previous['lifecycle']=='new' else 'update_topic',trigger_message_ids=[previous['messages'][-1]['id']],reason='明确本机模型候选复核，不代表模型准确率通过',intent_update=dict(mode='use_classification',classification_version=v['version']));return self.request(self.base+'/conversations/'+self.f.conversation+':transition',p,status,key)
    def test_native_classifier_exact_source_quote_unknown_probability_and_ledger(self):
        j,v=self.complete();self.assertEqual(self.get(self.local+'/contexts')['items'][0]['conversation_id'],self.f.conversation);self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);item=v['result']['data']['intents'][0];self.assertEqual(item['label'],'query');self.assertEqual(item['confidence']['state'],'unknown');self.assertEqual(item['evidence'][0]['position']['end'],len(self.conversation['messages'][0]['text'].encode('utf-16-le'))//2);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['analysis']['history']['state'],'unknown');self.assertEqual(self.encoder.calls,1)
    def test_real_model_version_consumed_by_original041_transition_and_service(self):
        _,v=self.complete();out=self.transition(v,key='model-state');c=out['data']['conversation'];self.assertEqual(c['intent_state']['source'],'model_output');self.assertEqual(c['intent_state']['classification_version'],v['version']);self.assertEqual(c['intent_state']['model_version'],self.model);self.assertEqual(self.transition(v,key='model-state'),out)
        state=self.get('/local/workspaces/'+self.w+'/support/conversations/'+self.f.conversation+'/service-context');self.assertEqual(state['model_classification_applicability'],'same_transcript_current_model_policy');self.assertFalse(state['automatic_reply_allowed']);self.assertFalse(state['model_classification_verified']);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'same_transcript_current_model_policy')
    def test_new_public_message_stales_classification_and_model_intent_while_history_stays(self):
        _,v=self.complete();out=self.transition(v);previous=out['data']['conversation'];p=dict(self.ingestion,expected_version=previous['version'],messages=[self.f.message('m2','Please cancel that request and check the size.')]);current=self.f.signed(p,key='new-message')['conversation'];self.assertFalse(current['intent_state']['current']);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.transition(v,previous=current,status=409)
    def test_original_key_inspection_replay_and_unknown_multilabel(self):
        j=self.submit(key='lost');self.assertEqual(self.submit(key='lost'),j);i=self.request(self.local+'/commands:inspect',dict(operation='classifyIntent',key='lost',payload=self.payload));self.assertEqual(i['value'],j);self.worker.intent_encoder=IntentDouble(chosen=());self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);self.assertEqual(v['analysis']['labels'],['unknown'])
        self.worker.intent_encoder=IntentDouble(chosen=('purchase','complaint'));_,v=self.complete();self.assertEqual(v['analysis']['labels'],['purchase','complaint'])
    def test_default_business_or_service_use_denied_without_fallback(self):
        p={k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']};self.submit(p,403);self.submit(dict(self.payload,purpose='customer_service'),403);self.submit(dict(self.payload,calculation_mode='business'),403)
    def test_private_notes_not_forwarded_latest_consumer_separate_from_agent_context(self):
        agent=self.f.message('agent','Please wait, this is not a consumer request.','agent');note=dict(self.f.message('private','Private purchase detail.','agent'),visibility='internal');p=dict(self.ingestion,expected_version=self.ctx,messages=[agent,note]);ctx=self.f.signed(p,key='roles')['conversation'];self.payload['conversation_version']=ctx['version'];_,v=self.complete();r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content').json();self.assertEqual(len(r['features']['request']['source']['messages']),2);self.assertEqual(r['features']['request']['source']['latest_message_id'],self.conversation['messages'][0]['id']);self.assertEqual(len(v['analysis']['excluded_messages']),1);self.assertNotIn('Private purchase',json.dumps(r['features']))
    def test_queued_original_context_change_fences_before_inference(self):
        j=self.submit();self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('m2','New question')]),key='changed');self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.encoder.calls,0)
    def test_policy_cas_pause_old_result_remains_and_consumption_denied(self):
        _,v=self.complete();p=dict(expected_version=self.policy['version'],name='暂停',active=False,confirmed_local_processing=True);self.request(self.local+'/policies/'+self.policy['policy_id'],p,method='put');self.request(self.local+'/policies/'+self.policy['policy_id'],p,409,method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.transition(v,status=409)
    def test_source_withdrawal_hides_job_ledger_and_consumed_state(self):
        j,v=self.complete();self.transition(v);ref=self.conversation['messages'][0]['source']['version']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(ref['id'],))
        self.get(self.base+'/jobs/'+j['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.get('/local/workspaces/'+self.w+'/support/conversations/'+self.f.conversation+'/service-context',403)
    def test_invalid_model_receipt_fails_atomically_then_original_retry(self):
        self.worker.intent_encoder=IntentDouble(invalid=True);j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[]);r=self.request(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.worker.intent_encoder=self.encoder;self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+r['id'])['state'],'succeeded')
    def test_actual_running_cancel_and_original_control_receipt(self):
        j=self.submit()
        def stop(check):
            current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.request(self.base+'/jobs/'+j['id']+':cancel',p,key='stop');i=self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='stop',payload=p));self.assertEqual(i['state'],'recorded');check()
        self.worker.intent_encoder=IntentDouble(hook=stop);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_stolen_lease_publishes_only_once(self):
        j=self.submit();other=Worker(self.store,intent_encoder=IntentDouble())
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
            self.assertTrue(other.run_once());check()
        self.worker.intent_encoder=IntentDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='support_intent_classification'",(self.w,)).fetchone()[0],1)
    def test_cross_space_and_changed_source_hash_fail_closed(self):
        _,v=self.complete();session=self.c.post('/local/session').json();other=next(x['id'] for x in session['workspaces'] if x['id']!=self.w);self.request('/v1/workspaces/'+other+'/conversations/intent:classify',self.payload,404);self.get('/local/workspaces/'+other+'/support/intents/classification/results/'+v['version']['id'],404);p=copy.deepcopy(self.payload);p['conversation_version']['sha256']='0'*64;self.submit(p,409)
    def test_result_publication_failure_rolls_back_ledger_and_output(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*a,**kw):
            if kind=='support_intent_classification':raise Failure(500,'injected')
            return original(db,w,kind,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)

    def test_classification_origin_withdrawal_blocks_consumed_state_and_original_receipt(self):
        _,v=self.complete();self.transition(v,key='consumed')
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(v['version']['id'],))
        self.get('/local/workspaces/'+self.w+'/support/conversations/'+self.f.conversation+'/service-context',403);self.transition(v,key='consumed',status=403)
    def test_policy_pause_after_adoption_marks_service_candidate_historical_and_keeps_source(self):
        _,v=self.complete();self.transition(v);self.request(self.local+'/policies/'+self.policy['policy_id'],dict(expected_version=self.policy['version'],name='暂停',active=False,confirmed_local_processing=True),method='put');state=self.get('/local/workspaces/'+self.w+'/support/conversations/'+self.f.conversation+'/service-context');self.assertEqual(state['intent_state']['source'],'model_output');self.assertEqual(state['model_classification_applicability'],'historical')
    def test_original_model_adoption_inspection_recovers_transition_not_new_command(self):
        _,v=self.complete();setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];p=dict(expected_version=self.ctx,rule_version=setup['rule_version'],command='start',trigger_message_ids=[self.conversation['messages'][-1]['id']],reason='明确采用原模型候选',intent_update=dict(mode='use_classification',classification_version=v['version']));out=self.request(self.base+'/conversations/'+self.f.conversation+':transition',p,key='adopt-original');i=self.request(self.local+'/commands:inspect',dict(operation='transitionConversation:'+self.f.conversation,key='adopt-original',payload=p));self.assertEqual(i['state'],'recorded');self.assertEqual(i['value'],out);self.assertEqual(self.request(self.base+'/conversations/'+self.f.conversation+':transition',p,key='adopt-original'),out)

if __name__=='__main__':unittest.main()
