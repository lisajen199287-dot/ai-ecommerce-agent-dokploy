"""Original support-context/native async entity workflow; only neural process is doubled."""
import copy,json,unittest,uuid
from unittest.mock import patch
import test_support_context
from aiec.entity_features import LOCK,VERSIONS,LABELS
from aiec.entity_words import split_words
from aiec.store import digest,Failure
from aiec.worker import Worker
class EntityDouble:
    def __init__(self,invalid=False,hook=None):self.invalid,self.hook,self.calls=invalid,hook,0
    def run(self,rows,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-neural-process-double',rows=rows);units=[]
        examples={'product':'Trail mugs','brand':'Acme','product specification':'blue','price':'USD 29.90','quantity':'two','date or time':'tomorrow','location':'Paris','order number':'ORD-0001'}
        for row in rows:
            text=row['text'];framed=text if text.endswith(('.', '!', '?')) else text+'.';raw={k:[] for k in LABELS}
            for label,quote in examples.items():
                a=text.find(quote)
                if a>=0:raw[label].append(dict(text=quote,start=a,end=a+len(quote),confidence=.9))
            units.append(dict(key=row['key'],start=0,end=len(text),quote=text,sha256=digest(text.encode()),utf16_start=0,utf16_end=len(text.encode('utf-16-le'))//2,tokens=80,encoder_text=framed,framing_tail=framed[len(text):],encoder_words=[dict(text=w.lower(),start=a,end=z) for w,a,z in split_words(framed)],word_spans=[dict(text=w,start=a,end=z) for w,a,z in split_words(text)],model_ran=True,raw=dict(entities=raw)))
        receipt=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,strict_preprocessing=True,no_word_truncation=True,builtin_encoder_guarded=True,forward_calls=len(rows),units=units,load_seconds=.1,total_seconds=.2)
        if self.invalid:units[0]['end']-=1
        check();return dict(request=request,receipt=receipt)
class EntityExtractionTests(unittest.TestCase):
    def setUp(self):
        self.f=test_support_context.SupportContextTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.other=self.f.f.other_workspace if hasattr(self.f.f,'other_workspace') else None;self.lib=self.f.app.state.entity_extractions;self.lib.initialize(True);self.local='/local/workspaces/'+self.w+'/support/entities/extraction'
        self.ingestion=dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('m1','😀 Send two Acme Trail mugs, blue, USD 29.90, to Paris tomorrow. ORD-0001')],expected_version=None);self.conversation=self.f.signed(self.ingestion)['conversation'];self.ctx=self.conversation['version'];self.model=self.get(self.local+'/setup')['model']['version'];self.policy=self.get(self.local+'/policies')['items'][0];self.payload=dict(conversation_version=self.ctx,model_version=self.model,evaluation_policy_version=self.policy['version'],calculation_mode='evaluation',purpose='analytics');self.encoder=EntityDouble();self.worker=Worker(self.store,entity_encoder=self.encoder)
    def request(self,path,p,status=200,key=None,method='post'):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/conversations/entities:extract',p or self.payload,status,key)
    def complete(self):
        j=self.submit();self.assertTrue(self.worker.run_once());j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'succeeded',j['problems']);return j,self.get(self.local+'/results/'+j['output_version']['id'])
    def test_native_context_neural_mentions_all_original_kinds_and_original_evidence(self):
        j,v=self.complete();result=self.get(self.base+'/jobs/'+j['id']+'/result');self.assertEqual(result,v['result']);entities=result['data']['entities'];self.assertEqual({v['kind'] for v in entities},set(LABELS.values()));self.assertTrue(all(not v['verified'] and v['normalized_value'] is None for v in entities));self.assertEqual(self.encoder.calls,1);self.assertEqual(entities[0]['evidence'][0]['position']['offset_unit'],'utf16_code_unit');r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(digest(r.content),v['artifact']['version']['sha256']);self.assertEqual(r.json()['analysis'],v['analysis'])
    def test_default_business_denied_without_fallback(self):
        p={k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']};self.submit(p,403);self.submit(dict(self.payload,purpose='customer_service'),403);self.submit(dict(self.payload,calculation_mode='business'),403);self.assertEqual(self.get(self.local+'/jobs')['items'],[])
    def test_new_context_fences_queued_job_and_marks_old_result_historical(self):
        _,v=self.complete();j=self.submit();p=dict(self.ingestion,expected_version=self.ctx,messages=[self.f.message('m2','Please change the address to Berlin.')]);new=self.f.signed(p,key='new-context')['conversation']['version'];self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed');self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.submit(status=409)
    def test_original_key_replay_and_inspect_no_duplicate(self):
        j=self.submit(key='lost');self.assertEqual(self.submit(key='lost'),j);v=self.request(self.local+'/commands:inspect',dict(operation='extractEntities',key='lost',payload=self.payload));self.assertEqual(v['value'],j);self.worker.run_once();self.assertEqual(self.encoder.calls,1)
    def test_invalid_receipt_atomic_failure_and_original_retry(self):
        self.worker.entity_encoder=EntityDouble(invalid=True);j=self.submit();self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);self.assertEqual(j['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[]);retry=self.request(self.base+'/jobs/'+j['id']+':retry',dict(expected_revision=j['revision']));self.worker.entity_encoder=self.encoder;self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
    def test_policy_cas_pause_historical_and_no_automatic_input_replacement(self):
        _,v=self.complete();p=dict(expected_version=self.policy['version'],name='暂停',active=False,catalog_version=None,confirmed_local_processing=True);new=self.request(self.local+'/policies/'+self.policy['policy_id'],p,method='put');self.request(self.local+'/policies/'+self.policy['policy_id'],p,409,method='put');self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.assertEqual(new['version']['revision'],2)
    def test_source_withdrawal_denies_cached_job_result_and_artifact(self):
        j=self.submit(key='cached');self.worker.run_once();j=self.get(self.base+'/jobs/'+j['id']);v=self.get(self.local+'/results/'+j['output_version']['id']);ref=self.conversation['messages'][0]['source']['version']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(ref['id'],))
        self.submit(status=403,key='cached');self.get(self.base+'/jobs/'+j['id'],403);self.get(self.local+'/results/'+v['version']['id'],403);self.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content',403)
    def test_actual_cancel_inside_model_and_control_inspection(self):
        j=self.submit()
        def cancel(check):
            current=self.get(self.base+'/jobs/'+j['id']);p=dict(expected_revision=current['revision']);self.request(self.base+'/jobs/'+j['id']+':cancel',p,key='cancel');v=self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+j['id'],key='cancel',payload=p));self.assertEqual(v['state'],'recorded');check()
        self.worker.entity_encoder=EntityDouble(hook=cancel);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/results')['items'],[])
    def test_publish_failure_rolls_back_all_derived_objects(self):
        j=self.submit();original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*args,**kwargs):
            if kind=='entity_extraction_result':raise Failure(500,'injected')
            return original(db,w,kind,*args,**kwargs)
        with patch.object(self.store,'put',side_effect=fail):self.worker.run_once()
        self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)

    def test_stolen_lease_fences_old_inference_and_publishes_once(self):
        j=self.submit();other=Worker(self.store,entity_encoder=EntityDouble())
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(j['id'],))
            self.assertTrue(other.run_once());check()
        self.worker.entity_encoder=EntityDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+j['id'])['state'],'succeeded')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='entity_extraction_result'",(self.w,)).fetchone()[0],1)
    def test_cross_space_and_wrong_source_hash_fail_without_leaking_result(self):
        _,v=self.complete();session=self.c.post('/local/session').json();other=next(w['id'] for w in session['workspaces'] if w['id']!=self.w);base='/v1/workspaces/'+other;root='/local/workspaces/'+other+'/support/entities/extraction'
        self.request(base+'/conversations/entities:extract',self.payload,404);self.get(root+'/results/'+v['version']['id'],404);self.get(base+'/artifacts/'+v['artifact']['version']['id']+'/content',404);self.assertEqual(self.get(root+'/results')['items'],[])
        p=copy.deepcopy(self.payload);p['conversation_version']['sha256']='0'*64;self.submit(p,409)
    def test_internal_note_is_excluded_and_raw_sender_roles_retained(self):
        note=dict(self.f.message('internal','Private brand Acme and ORD-PRIVATE','agent'),visibility='internal');p=dict(self.ingestion,expected_version=self.ctx,messages=[note]);self.ctx=self.f.signed(p,key='private-note')['conversation']['version'];self.payload['conversation_version']=self.ctx;_,v=self.complete()
        self.assertEqual(len(v['analysis']['excluded_messages']),1);self.assertEqual(len(v['analysis']['sender_roles']),1);self.assertTrue(all(e['text']!='ORD-PRIVATE' for e in v['result']['data']['entities']))
        r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(len(r.json()['features']['request']['rows']),1);self.assertNotIn('Private brand',json.dumps(r.json()['features']))
    def test_encoder_only_suffix_is_not_an_original_quote(self):
        from aiec.entity_features import validate,mentions,framing_exclusions
        rows=[dict(key=str(uuid.uuid4()),text='😀 Acme')];v=EntityDouble().run(rows,lambda:None);u=v['receipt']['units'][0];n=len(u['quote']);u['raw']['entities']['brand']=[dict(text='Acme.',start=2,end=n+1,confidence=.9)];u['raw']['entities']['location']=[dict(text='.',start=n,end=n+1,confidence=.9)]
        validate(v['receipt'],v['request']);items=mentions(v['receipt'],rows);self.assertEqual(len(items),1);self.assertEqual(items[0]['text'],'Acme');self.assertEqual(items[0]['position'],dict(start=3,end=7,offset_unit='utf16_code_unit'));self.assertTrue(items[0]['encoder_framing_tail_removed']);self.assertEqual(len(framing_exclusions(v['receipt'])),1)
        u['raw']['entities']['brand'][0]['text']='ACME.'
        with self.assertRaises(Failure):validate(v['receipt'],v['request'])
    def test_reference_changes_stale_execution_but_preserve_immutable_history(self):
        identifier=str(uuid.uuid4());payload=dict(name='明确参考',entries=[dict(id=str(uuid.uuid4()),kind='brand',canonical_name='Acme',aliases=['Acme'])],active=True,confirmed_reference_content=True,expected_version=None);path='/local/workspaces/'+self.w+'/support/entities/catalogs/'+identifier;cat=self.request(path,payload,method='put')
        pol=self.request(self.local+'/policies/'+self.policy['policy_id'],dict(expected_version=self.policy['version'],name='带参考',active=True,catalog_version=cat['version'],confirmed_local_processing=True),method='put');self.payload['evaluation_policy_version']=pol['version'];_,v=self.complete();original=self.get(self.base+'/jobs/'+self.get(self.local+'/jobs')['items'][0]['id']+'/result')
        self.request(path,dict(payload,expected_version=cat['version'],name='参考已改版'),method='put');self.submit(status=409);historical=self.get(self.local+'/results/'+v['version']['id']);self.assertEqual(historical['applicability'],'historical');self.assertEqual(historical['result'],original);self.assertTrue(historical['analysis']['reference_matches'])

if __name__=='__main__':unittest.main()
