"""Real upstream producers and context joins; only owned model processes doubled."""
import copy,json,math,unittest,uuid
from unittest.mock import patch
import test_support_context
from test_entity_extractions import EntityDouble
from test_intent_classifications import IntentDouble
from aiec.worker import Worker
from aiec.store import Failure,digest
from aiec.meaning_spec import plan,premise,VERSIONS
from aiec.meaning_features import LOCK,references
class MeaningDouble:
    def __init__(self,hook=None,invalid=False,ambiguous=False):self.hook,self.invalid,self.ambiguous,self.calls=hook,invalid,ambiguous,0
    def run(self,source,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-semantic-process-double',source=source);sha=digest(premise(source).encode());units=[]
        for relation in plan(source):
            yes=relation['kind']=='condition' or relation['kind']=='reference' and (self.ambiguous or relation['antecedent_index']==0) or relation['label'] in ['question','ellipsis'];raw=[3.,0.,-1.] if yes else [-1.,3.,0.];e=[math.exp(v-max(raw)) for v in raw]
            units.append(dict(relation=relation,premise_sha256=sha,tokens=180,model_ran=True,logits=raw,scores=[v/sum(e) for v in e]))
        out=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,truncation=False,forward_calls=len(units),premise_sha256=sha,units=units,load_seconds=.1,total_seconds=.2)
        if self.invalid:out['units'][0]['relation']['hypothesis']='not original'
        check();return dict(request=request,receipt=out)
class MeaningTests(unittest.TestCase):
    def setUp(self):
        self.f=test_support_context.SupportContextTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.lib=self.f.app.state.meanings;self.lib.initialize(True);self.f.app.state.entity_extractions.initialize(True);self.f.app.state.intent_classifications.initialize(True);self.local='/local/workspaces/'+self.w+'/support/meanings';self.entitylocal='/local/workspaces/'+self.w+'/support/entities/extraction';self.intentlocal='/local/workspaces/'+self.w+'/support/intents/classification';self.ingestion=dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('m1','The product is Acme Trail mugs.'),self.f.message('m2','😀 Can it ship? I need two, blue, to Paris tomorrow.')],expected_version=None);self.conversation=self.f.signed(self.ingestion)['conversation'];self.ctx=self.conversation['version'];self.encoder=MeaningDouble();self.worker=Worker(self.store,entity_encoder=EntityDouble(),intent_encoder=IntentDouble(),meaning_encoder=self.encoder);i=self.producer(self.intentlocal,'intent:classify');e=self.producer(self.entitylocal,'entities:extract');self.payload=dict(conversation_version=self.ctx,intent_version=i,entity_version=e,model_version=self.get(self.local+'/setup')['model']['version'],calculation_mode='evaluation',purpose='analytics')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def request(self,path,p,status=200,key=None,method='post'):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def producer(self,local,path):
        model=self.get(local+'/setup')['model']['version'];policy=self.get(local+'/policies')['items'][0]['version'];j=self.request(self.base+'/conversations/'+path,dict(conversation_version=self.ctx,model_version=model,evaluation_policy_version=policy,calculation_mode='evaluation',purpose='analytics'),202);self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j['output_version']
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/conversations/meaning:resolve',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def test_original_native_meaning_and_guarded_consumer_ledger_quotes(self):
        j,v=self.complete();self.assertEqual(self.get(self.base+'/jobs/'+j['id']+'/result'),v['result']);self.assertTrue(any('指代候选' in x for x in v['analysis']['conditions']));self.assertTrue(any('two' in x for x in v['analysis']['conditions']));self.assertFalse(v['analysis']['verified_facts']);self.assertEqual(len(v['result']['data']['evidence']),2);self.assertEqual(v['result']['data']['evidence'][-1]['position']['end'],len(self.conversation['messages'][-1]['text'].encode('utf-16-le'))//2);s=self.request(self.local+'/context:read',dict(meaning_version=v['version'],conversation_version=self.ctx));self.assertFalse(s['automatic_reply_allowed']);self.assertEqual(s['conditions'],v['analysis']['conditions']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['input'],self.payload);self.assertEqual(self.encoder.calls,1)
    def test_same_transcript_after_state_transition_can_join_old_model_outputs(self):
        setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];out=self.request(self.base+'/conversations/'+self.f.conversation+':transition',dict(expected_version=self.ctx,rule_version=setup['rule_version'],command='start',trigger_message_ids=[self.conversation['messages'][-1]['id']],reason='测试状态版本与原话版本分离',intent_update=dict(mode='use_classification',classification_version=self.payload['intent_version'])));self.payload['conversation_version']=out['data']['conversation']['version'];_,v=self.complete();self.assertEqual(v['applicability'],'same_transcript_current_models_policies')
    def test_new_message_fences_before_model_but_preserves_history(self):
        _,v=self.complete();j=self.submit();current=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('new','Cancel that, check the price.')]),key='new-message')['conversation'];self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.encoder.calls,1);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.submit(dict(self.payload,conversation_version=current['version']),409);self.request(self.local+'/context:read',dict(meaning_version=v['version'],conversation_version=current['version']),409)
    def test_other_conversation_same_words_does_not_join(self):
        old=self.f.conversation;self.f.conversation=str(uuid.uuid4());other=self.f.signed(dict(self.ingestion,expected_version=None),key='other')['conversation'];self.f.conversation=old;self.submit(dict(self.payload,conversation_version=other['version']),409)
    def test_default_service_or_business_use_denied(self):
        self.submit({k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode']},403);self.submit(dict(self.payload,purpose='customer_service'),403);self.submit(dict(self.payload,calculation_mode='business'),403)
    def test_original_key_inspection_replay_one_job_result(self):
        j=self.submit(key='lost');self.assertEqual(j,self.submit(key='lost'));i=self.request(self.local+'/commands:inspect',dict(operation='resolveConversationMeaning',key='lost',payload=self.payload));self.assertEqual(i['value'],j);self.worker.run_once();self.assertEqual(self.encoder.calls,1);self.assertEqual(len(self.get(self.local+'/results')['items']),1);self.submit(dict(self.payload,purpose='customer_service'),409,key='lost')
    def test_invalid_receipt_atomic_failure_and_original_retry(self):
        self.worker.meaning_encoder=MeaningDouble(invalid=True);j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[]);r=self.request(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.worker.meaning_encoder=self.encoder;self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+r['id'])['state'],'succeeded')
    def test_cancel_during_model_keeps_original_receipt(self):
        j=self.submit()
        def stop(check):
            current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.request(self.base+'/jobs/'+j['id']+':cancel',p,key='stop');i=self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='stop',payload=p));self.assertEqual(i['state'],'recorded');check()
        self.worker.meaning_encoder=MeaningDouble(hook=stop);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_source_withdrawal_hides_cached_job_result_ledger_and_consumer(self):
        j,v=self.complete();ref=self.conversation['messages'][0]['source']['version']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(ref['id'],))
        self.get(self.base+'/jobs/'+j['id'],403);self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403);self.request(self.local+'/context:read',dict(meaning_version=v['version'],conversation_version=self.ctx),403)
    def test_policy_pause_marks_historical_denies_new_job_and_consumer(self):
        _,v=self.complete();p=self.get(self.intentlocal+'/policies')['items'][0];self.request(self.intentlocal+'/policies/'+p['policy_id'],dict(expected_version=p['version'],name='暂停',active=False,confirmed_local_processing=True),method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.request(self.local+'/context:read',dict(meaning_version=v['version'],conversation_version=self.ctx),409)
    def test_cross_space_and_hash_mismatch(self):
        _,v=self.complete();s=self.c.post('/local/session').json();w=next(x['id'] for x in s['workspaces'] if x['id']!=self.w);self.get('/local/workspaces/'+w+'/support/meanings/results/'+v['version']['id'],404);self.request('/v1/workspaces/'+w+'/conversations/meaning:resolve',self.payload,404);p=copy.deepcopy(self.payload);p['entity_version']['sha256']='0'*64;self.submit(p,409)
    def test_model_publication_failure_rolls_back_ledger(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*args,**kw):
            if kind=='support_meaning_result':raise Failure(500,'injected')
            return original(db,w,kind,*args,**kw)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
    def test_stolen_lease_only_one_publication(self):
        j=self.submit();other=Worker(self.store,meaning_encoder=MeaningDouble())
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
            other.run_once();check()
        self.worker.meaning_encoder=MeaningDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded');self.assertEqual(len(self.get(self.local+'/results')['items']),1)
    def test_literal_reference_offsets_unicode_and_ambiguous_no_forced_argmax(self):
        self.assertEqual(references('😀 it 这个')[0]['position'],dict(start=3,end=5,offset_unit='utf16_code_unit'));ctx=None
        with self.store.connection() as db:ctx=self.lib.prepare(db,self.store.context(db)['actor'],self.w,self.payload)
        ctx['source']['antecedents'].append(dict(text='another product',kind='product',mentions=[]));out=MeaningDouble(ambiguous=True).run(ctx['source'],lambda:None);a=self.lib.analysis(ctx,out);self.assertTrue(any(x.get('state')=='ambiguous' for x in a['relations']));self.assertFalse(any('指代候选' in x for x in a['conditions']))
    def test_private_note_excluded_and_agent_not_latest_consumer(self):
        ctx=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('agent','Please wait.','agent'),dict(self.f.message('note','secret internal order code','agent'),visibility='internal')]),key='roles')['conversation'];self.ctx=ctx['version'];self.payload.update(conversation_version=self.ctx,intent_version=self.producer(self.intentlocal,'intent:classify'),entity_version=self.producer(self.entitylocal,'entities:extract'));_,v=self.complete();r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content').json();self.assertNotIn('secret internal',json.dumps(r['features']));self.assertEqual(len(v['analysis']['excluded_messages']),1);self.assertEqual(v['analysis']['latest_quote'],self.conversation['messages'][-1]['text'])
    def test_upstream_result_withdrawal_and_current_permissions_deny(self):
        j,v=self.complete()
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.payload['entity_version']['id'],))
        self.get(self.base+'/jobs/'+j['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='first_party' WHERE id=?",(self.payload['entity_version']['id'],));db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.get(self.local+'/contexts',403);self.get(self.local+'/results/'+v['version']['id'],403)
    def test_disabled_semantic_runtime_no_fallback_but_old_result_readable(self):
        _,v=self.complete();self.lib.initialize(False);self.submit(status=503);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['version'],v['version'])
    def test_queued_five_limit_and_idempotent_replay_does_not_take_capacity(self):
        j=self.submit(key='capacity')
        for _ in range(4):self.submit()
        self.submit(status=409);self.assertEqual(self.submit(key='capacity'),j)
    def test_missing_reference_antecedent_stays_unknown(self):
        with self.store.connection() as db:ctx=self.lib.prepare(db,self.store.context(db)['actor'],self.w,self.payload)
        ctx['source']['antecedents']=[];out=MeaningDouble().run(ctx['source'],lambda:None);v=self.lib.analysis(ctx,out);self.assertTrue(any(x.get('state')=='unknown' for x in v['relations']));self.assertTrue(any('没有唯一' in x for x in v['unresolved_slots']))

    def test_complete_relation_plan_over_limit_rejected_before_model(self):
        ctx=self.f.signed(dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('bound',' '.join(['it']*40))]),key='bound')['conversation'];self.ctx=ctx['version'];self.payload.update(conversation_version=self.ctx,intent_version=self.producer(self.intentlocal,'intent:classify'),entity_version=self.producer(self.entitylocal,'entities:extract'));self.submit(status=413);self.assertEqual(self.encoder.calls,0)

if __name__=='__main__':unittest.main()
