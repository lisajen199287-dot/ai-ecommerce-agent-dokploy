"""Native ingestion/profile/product/job integration; only encoder transport is doubled."""
import copy
import io
import json
import unittest
import uuid
from unittest.mock import patch
from PIL import Image
import test_profiles
from test_tagging import tag,condition
from aiec.content_features import LOCK,VERSIONS
from aiec.store import digest,encode
from aiec.worker import Worker

class EncoderDouble:
    def __init__(self,hook=None,invalid=False):self.hook,self.invalid,self.calls=hook,invalid,0
    def run(self,texts,images,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        request=dict(assets='/explicit-test-double',texts=texts,images=[dict(key=v['key'],filename=str(i)+'.image',sha256=digest(v['content'])) for i,v in enumerate(images)])
        def vector(n):return [float(i==n) for i in range(768)]
        rows=[]
        for i,v in enumerate(texts):
            t=v['text'];rows.append(dict(key=v['key'],sha256=digest(t.encode()),vector=vector(0 if i<2 else 1),chunks=[dict(start=0,end=len(t),utf16_start=0,utf16_end=len(t.encode('utf-16-le'))//2,text=t,sha256=digest(t.encode()),tokens=10)]))
        receipt=dict(input_sha256=digest(request),model_revision=LOCK['revision'],versions=VERSIONS,device='cpu',threads=4,ended=True,texts=rows,images=[dict(key=v['key'],sha256=digest(v['content']),size=[32,32],vector=vector(i)) for i,v in enumerate(images)],logit_scale=10,logit_bias=-2,load_seconds=.1,total_seconds=.2)
        if self.invalid:receipt['texts'][0]['chunks'][0]['end']-=1
        check();return dict(request=request,receipt=receipt)

class ContentRecommendationTests(unittest.TestCase):
    def setUp(self):
        self.f=test_profiles.ProfilesTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base,self.store=self.f.c,self.f.w,self.f.base,self.f.app.state.store;self.other=self.f.fixture.other;self.local='/local/workspaces/'+self.w+'/content-recommendations';self.lib=self.f.app.state.content_recommendations;self.lib.initialize(True)
        fields=['consumer_id','orders','country','at','history_preference'];mapping=self.request(self.base+'/business-policies',dict(name='明确虚构历史偏好',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='consumer',identity_fields=['consumer_id'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='consumer_id' else 'text',required=False)) for k in fields])))['definition']['version']
        source,_,_=self.f.fixture.source('consumer_id,orders,country,at,history_preference\n0001,2,US,2026-10-29T10:00:00Z,a red mug\n0002,0,DE,2026-10-29T10:00:00Z,\n',mapping)
        rule=self.f.fixture.policy([tag('repeat',condition('orders','gte','2'))]);self.f.tags=self.f.fixture.result(self.f.fixture.calculate([source],rule))['data']['tag_snapshot']
        job=self.f.post('/profiles:refresh',self.f.setup_payload(),202);self.profile=self.f.fixture.result(job)['data']['profile_snapshot']
        snapshot=self.get(self.base+'/datasets/'+self.profile['id']+'?purpose=analytics')['snapshot'];rows=self.get(self.base+'/datasets/'+self.profile['id']+'/records?purpose=analytics')['items'];self.record_id=rows[0]['record_id'];self.unknown_id=rows[1]['record_id'];self.assertIn('history_preference',[v['id'] for v in snapshot['fields']])
        self.products=self.product_inputs();self.catalog_id=str(uuid.uuid4());self.scheme_id=str(uuid.uuid4())
        self.catalog_payload=dict(expected_version=None,active=True,confirmed_local_processing=True,confirmed_image_relations=True,entries=self.products)
        self.catalog=self.save('catalogs',self.catalog_id,self.catalog_payload)
        self.scheme_payload=dict(expected_version=None,active=True,confirmed_local_processing=True,confirmed_preference_semantics=True,record_id=self.record_id,preference_fields=['history_preference'],weights=dict(text=70,image=30),excluded_product_ids=[])
        self.scheme=self.save('schemes',self.scheme_id,self.scheme_payload);model=self.get(self.local+'/setup')['model']['version']
        self.payload=dict(profile_version=self.profile,product_snapshot=self.catalog['version'],feature_version=self.scheme['version'],model_version=model,maximum_count=10,calculation_mode='evaluation',purpose='analytics');self.encoder=EncoderDouble();self.worker=Worker(self.store,content_encoder=self.encoder)
    def request(self,path,p,status=200,method='post',key=None):
        r=getattr(self.c,method)(path,json=p,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def get(self,path,status=200):
        r=self.c.get(path);self.assertEqual(r.status_code,status,r.text);return r.json().get('data')
    def save(self,kind,identifier,p,status=200,key=None):return self.request(self.local+'/'+kind+'/'+identifier,p,status,'put',key)
    def upload(self,data,purpose='source_data'):
        r=self.c.post(self.base+'/artifacts',data=dict(purpose=purpose),files={'file':('fictional.png' if purpose=='image' else 'fictional.csv',data)},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']['version']
    def product_inputs(self):
        artifact=self.upload(b'sku,title\nred,a red mug\nblue,a blue bottle\n');mapping=self.request(self.base+'/business-policies',dict(name='虚构商品原文',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='product',identity_fields=['sku'],fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='sku' else 'text',required=False)) for k in ['sku','title']])))['definition']['version']
        job=self.request(self.base+'/datasets',dict(name='虚构商品',dataset_kind='product',source=dict(mode='artifact',artifact_version=artifact),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.assertTrue(self.f.worker.run_once());source=self.get(self.base+'/jobs/'+job['id']+'/result')['snapshot']['version'];rows=self.get(self.base+'/datasets/'+source['id']+'/records?purpose=analytics')['items'];items=[]
        for row,color in zip(rows,['red','blue']):
            product=self.request('/local/workspaces/'+self.w+'/selling-points/products',dict(source_version=source,record_id=row['record_id'],title_field='title',details_field=None,url_field=None))['product']['version'];out=io.BytesIO();Image.new('RGB',(32,32),color).save(out,format='PNG');image=self.upload(out.getvalue(),'image');items.append(dict(product_version=product,image_version=image))
        return items
    def submit(self,p=None,status=202,key=None):return self.request(self.base+'/recommendations',p or self.payload,status,key=key)
    def complete(self):
        job=self.submit();self.assertTrue(self.worker.run_once());done=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(done['state'],'succeeded',done['problems']);return done,self.get(self.local+'/results/'+done['output_version']['id'])
    def test_actual_profile_product_images_native_job_and_traceable_multimodal_result(self):
        job,v=self.complete();self.assertEqual(len(v['analysis']['items']),2);self.assertEqual(v['analysis']['items'][0]['score'],1);self.assertEqual(len(v['analysis']['below_image_threshold']),1);self.assertFalse(v['analysis']['purchase_probability']);self.assertFalse(v['analysis']['threshold_applied']);self.assertTrue(v['analysis']['review_required'])
        result=self.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result,v['result']);self.assertEqual(result['data']['recommendation_version'],job['output_version']);r=self.c.get(self.base+'/artifacts/'+v['artifact']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['preference_parts'],[dict(field_id='history_preference',value='a red mug')]);self.assertEqual(self.encoder.calls,1)
    def test_default_business_and_mixed_modes_deny_without_fallback(self):
        for patching in [dict(calculation_mode='business'),dict(purpose='customer_service')]:self.submit(dict(self.payload,**patching),403)
        p={k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']};self.submit(p,403);self.assertEqual(self.get(self.local+'/jobs')['items'],[])
    def test_unknown_preferences_wrong_kinds_cross_workspace_and_hash_reject(self):
        s=self.save('schemes',str(uuid.uuid4()),dict(self.scheme_payload,record_id=self.unknown_id));self.submit(dict(self.payload,feature_version=s['version']),422)
        self.submit(dict(self.payload,profile_version=self.catalog['version']),404);p=copy.deepcopy(self.payload);p['profile_version']['sha256']='0'*64;self.submit(p,409)
        self.request('/v1/workspaces/'+self.other+'/recommendations',self.payload,404);self.get('/local/workspaces/'+self.other+'/content-recommendations/catalogs/'+self.catalog_id,404)
    def test_saved_cas_stale_execution_history_and_snapshot_pagination(self):
        job,v=self.complete();page=self.get(self.local+'/results?limit=1');p=dict(self.scheme_payload,expected_version=self.scheme['version'],weights=dict(text=60,image=40));new=self.save('schemes',self.scheme_id,p);self.save('schemes',self.scheme_id,p,409);self.submit(status=409);self.assertEqual(self.get(self.local+'/results/'+v['version']['id'])['applicability'],'historical');self.assertEqual(page['items'][0]['version'],v['version']);self.assertNotEqual(new['version'],self.scheme['version'])
    def test_response_loss_inspection_same_key_and_changed_payload(self):
        key='original-lost-reply';job=self.submit(key=key);self.assertEqual(self.submit(key=key)['id'],job['id']);ins=self.request(self.local+'/commands:inspect',dict(operation='recommendProducts',key=key,payload=self.payload));self.assertEqual(ins['value']['id'],job['id']);self.assertEqual(ins['state'],'recorded');self.submit(dict(self.payload,maximum_count=1),409,key);self.assertTrue(self.worker.run_once())
    def test_source_withdrawal_blocks_cached_submit_result_job_and_ledger(self):
        job=self.submit(key='cached');self.worker.run_once();done=self.get(self.base+'/jobs/'+job['id']);value=self.get(self.local+'/results/'+done['output_version']['id'])
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.products[0]['image_version']['id'],))
        self.submit(status=403,key='cached');self.get(self.local+'/results/'+value['version']['id'],403);self.get(self.base+'/jobs/'+job['id'],403);self.get(self.base+'/artifacts/'+value['artifact']['version']['id']+'/content',403)
    def test_invalid_chunk_receipt_atomic_failure_then_retry_fixed_inputs(self):
        self.worker.content_encoder=EncoderDouble(invalid=True);job=self.submit();self.worker.run_once();failed=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(failed['state'],'failed');self.assertEqual(self.get(self.local+'/results')['items'],[])
        retry=self.request(self.base+'/jobs/'+job['id']+':retry',dict(expected_revision=failed['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);self.worker.content_encoder=EncoderDouble();self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+retry['id'])['state'],'succeeded')
    def test_queued_running_cancellation_and_write_withdrawal(self):
        job=self.submit();self.request(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'cancelled')
        job=self.submit()
        def stop(check):
            current=self.get(self.base+'/jobs/'+job['id']);self.request(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=current['revision']));check()
        self.worker.content_encoder=EncoderDouble(hook=stop);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'cancelled');self.assertEqual(self.get(self.local+'/results')['items'],[])
        job=self.submit()
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.prepare'",(self.w,))
        self.request(self.base+'/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']),403);self.submit(status=403)
    def test_stolen_lease_fences_old_encoder_and_publishes_only_one_result(self):
        job=self.submit();other=Worker(self.store,content_encoder=EncoderDouble())
        def steal(check):
            with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
            self.assertTrue(other.run_once());check()
        self.worker.content_encoder=EncoderDouble(hook=steal);self.worker.run_once();self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'succeeded')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_result'",(self.w,)).fetchone()[0],1)
    def test_running_withdrawal_rechecks_original_material_before_publication(self):
        job=self.submit()
        def withdraw(check):
            with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.products[1]['image_version']['id'],))
            check()
        self.worker.content_encoder=EncoderDouble(hook=withdraw);self.worker.run_once()
        with self.store.connection() as db:
            _,done=self.store.job(db,self.w,job['id']);self.assertEqual(done['state'],'failed');self.assertIsNone(done['output_version']);self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE workspace=? AND kind='recommendation_result'",(self.w,)).fetchone()[0],0)
    def test_cancel_lost_receipt_inspects_original_control_body_instead_of_treating_it_as_job(self):
        job=self.submit();payload=dict(expected_revision=job['revision']);key='cancel-original';reply=self.request(self.base+'/jobs/'+job['id']+':cancel',payload,key=key)
        inspected=self.request(self.local+'/commands:inspect',dict(operation='cancelJob:'+job['id'],key=key,payload=payload));self.assertEqual(inspected['state'],'recorded');self.assertEqual(inspected['value'],reply);self.assertEqual(reply['observed_state'],'cancelled');self.assertEqual(self.request(self.base+'/jobs/'+job['id']+':cancel',payload,key=key),reply)
    def test_original_per_product_reasons_remain_fixed_when_current_presentation_warning_changes(self):
        job,v=self.complete();original=self.get(self.base+'/jobs/'+job['id']+'/result');self.assertIn('固定商品原名：',original['data']['items'][0]['reasons'][1]);self.assertIn('70/30',original['data']['items'][0]['reasons'][2])
        with patch('aiec.content_recommendations.WARNING','A changed present-day UI warning'):
            self.assertEqual(self.get(self.base+'/jobs/'+job['id']+'/result'),original)

if __name__=='__main__':unittest.main()
