import copy
from io import BytesIO
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
import test_copy_review as fixture
import test_creative_render as render_fixture
from aiec.api import create_app
from aiec.creatives import Creatives
from aiec.contracts import Contracts
from aiec.image_codec import png
from aiec.worker import Worker


class CreativeTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.CopyReviewTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.c,self.w,self.base=self.f.c,self.f.w,self.f.base;self.local='/local/workspaces/'+self.w+'/creative';self.foundation=self.f.f.f.f;self.store=self.foundation.app.state.store
        self.assertIsNotNone(render_fixture.ASSETS);self.fonts=render_fixture.ASSETS;Creatives(self.store,Contracts(),self.fonts).initialize()
        payload=dict(parent_version=self.f.copy['copy']['version'],headline='Fictional cup 😀',body='304 stainless steel.',cta='View details')
        r=self.c.post(self.f.local+'/copies/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.copy=r.json()['data'];self.f.copy=self.copy;self.f.payload['copy_version']=self.copy['copy']['version'];self.f.review();self.review=self.f.history()['items'][0]
        image=Image.new('RGBA',(100,50));image.paste((255,0,0,255),(0,0,50,50));self.source=self.upload(png(image),'image','fictional-square.png')
        self.layout=dict(format='aiec-template-v1',canvas=dict(width=320,height=240,background='#FFFFFF'),layers=[dict(id='subject',kind='subject',x=16,y=16,width=120,height=208),dict(id='headline',kind='text',role='headline',x=160,y=24,width=144,height=64,font_size=18,color='#000000',align='left'),dict(id='body',kind='text',role='body',x=160,y=96,width=144,height=64,font_size=14,color='#000000',align='left'),dict(id='cta',kind='text',role='cta',x=160,y=176,width=144,height=40,font_size=14,color='#000000',align='left')])
        self.template_id=str(uuid.uuid4());self.template_payload=dict(name='Explicit fictional layout',style_tags=['测试'],dimensions=dict(width=320,height=240),layout_artifact=self.upload(json.dumps(self.layout).encode(),'template','fictional-layout.json'),expected_version=None,calculation_mode='evaluation',purpose='analytics');self.template=self.save_template(self.template_payload)
        self.payload=dict(subject_image=self.source,template_version=self.template['version'],copy_version=self.copy['copy']['version'],review_version=self.review['version'],dimensions=dict(width=320,height=240),calculation_mode='evaluation',purpose='analytics',confirmed_public_or_fictional=True)
        app=create_app(self.foundation.folder.name,creative_font_assets_dir=self.fonts);self.c=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});context=self.c.post('/local/session').json();self.c.headers['Authorization']='Bearer '+context['token'];self.store=app.state.store;self.addCleanup(self.c.close)

    def upload(self,data,purpose,name):
        r=self.c.post(self.base+'/artifacts',files={'file':(name,data)},data={'purpose':purpose},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def save_template(self,payload):
        r=self.c.put(self.base+'/templates/'+self.template_id+'/versions',json=payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']['data']['template']

    def queue(self,payload=None,status=202,key=None):
        r=self.c.post(self.base+'/creatives:compose',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==202 else r.json()

    def worker(self):return Worker(self.store,creative_font_assets_dir=self.fonts)
    def runjob(self,job,worker=None):
        self.assertTrue((worker or self.worker()).run_once());r=self.c.get(self.base+'/jobs/'+job['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def result(self,job):
        r=self.c.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def count(self,kind):
        with self.store.connection() as db:return db.execute('SELECT COUNT(*) FROM objects WHERE kind=?',(kind,)).fetchone()[0]

    def test_native_job_generates_exact_png_and_preview_download_share_one_artifact(self):
        choices=self.c.get(self.local+'/images').json()['data']['items'];self.assertEqual(choices[0]['artifact'],self.source);detail=self.c.get(self.local+'/images/'+self.source['version']['id']).json()['data'];self.assertTrue(detail['has_transparency']);self.assertEqual(detail['dimensions'],dict(width=100,height=50));self.assertEqual(self.c.get(self.local+'/templates/'+self.template['version']['id']).json()['data']['layout'],self.layout)
        key=str(uuid.uuid4());job=self.queue(key=key);self.assertEqual(self.queue(key=key)['id'],job['id']);done=self.runjob(job);self.assertEqual(done['state'],'succeeded',done);result=self.result(job);data=result['data'];self.assertEqual(data['creative_version'],done['output_version']);self.assertEqual(data['dimensions'],self.payload['dimensions']);self.assertEqual(self.count('creative'),1)
        r=self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.headers['Content-Type'],'image/png');image=Image.open(BytesIO(r.content));self.assertEqual(image.size,(320,240));self.assertEqual(image.info,{})
        read=self.c.get(self.local+'/results/'+data['creative_version']['id']).json()['data'];self.assertEqual(read['image'],data['image']);self.assertEqual(read['applicability']['state'],'fixed_inputs_unchanged');self.assertTrue(read['review_required']);self.assertEqual(read['quality_state'],'unknown');self.assertEqual(read['payload']['review_version'],self.review['version'])
        image2=self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content');self.assertEqual(image2.content,r.content)

    def automatic_payload(self):
        return dict(self.payload,review_version=self.copy['automatic_review'])

    def change_automatic_selection(self):
        library=self.c.get(self.f.local+'/review-library').json()['data']
        r=self.c.put(self.f.local+'/review-library',json=dict(expected_revision=library['selection']['revision'],dictionary_version=library['selection']['dictionary_version']),headers={'Idempotency-Key':str(uuid.uuid4())})
        self.assertEqual(r.status_code,200,r.text)

    def test_automatic_check_can_compose_without_a_manual_check_and_preserves_provenance(self):
        with self.store.transaction() as db:db.execute("DELETE FROM objects WHERE workspace=? AND kind='copy_review'",(self.w,))
        payload=self.automatic_payload();job=self.queue(payload);self.assertEqual(self.runjob(job)['state'],'succeeded');data=self.result(job)['data']
        read=self.c.get(self.local+'/results/'+data['creative_version']['id']).json()['data'];self.assertEqual(read['payload']['review_version'],self.copy['automatic_review'])
        auto=self.c.get(self.f.local+'/automatic-reviews/'+self.copy['automatic_review']['id']).json()['data']
        refs=[source['version'] for source in read['provenance']['inputs']]
        self.assertIn(auto['version'],refs);self.assertIn(auto['result']['data']['review']['dictionary_version'],refs)
        image=self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content');self.assertEqual(image.status_code,200,image.text if image.status_code!=200 else '')
        self.assertEqual(Image.open(BytesIO(image.content)).size,(320,240));self.assertTrue(read['review_required'])

    def test_automatic_blocking_term_prevents_composition(self):
        policy=dict(name='Fictional blocked term',purpose='analytics',definition=dict(kind='review_dictionary',entries=[dict(term='Fictional',language='*',level='blocked',case_sensitive=False,reason='Explicit test rule')]))
        r=self.c.post(self.base+'/business-policies',json=policy,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)
        library=self.c.get(self.f.local+'/review-library').json()['data']
        r=self.c.put(self.f.local+'/review-library',json=dict(expected_revision=library['selection']['revision'],dictionary_version=r.json()['data']['definition']['version']),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text)
        p=dict(parent_version=self.copy['copy']['version'],headline='Fictional cup',body='304 stainless steel',cta='View details')
        r=self.c.post(self.f.local+'/copies/versions',json=p,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);self.copy=r.json()['data']
        self.queue(dict(self.automatic_payload(),copy_version=self.copy['copy']['version']),422);self.assertEqual(self.count('creative'),0)

    def test_automatic_selection_change_prevents_queued_publication(self):
        job=self.queue(self.automatic_payload());self.change_automatic_selection()
        self.assertEqual(self.runjob(job)['state'],'failed');self.assertEqual(self.count('creative'),0)

    def test_automatic_selection_change_keeps_historical_image_but_stops_export(self):
        job=self.queue(self.automatic_payload());self.assertEqual(self.runjob(job)['state'],'succeeded');data=self.result(job)['data'];self.change_automatic_selection()
        r=self.c.get(self.local+'/results/'+data['creative_version']['id']);self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()['data']['applicability']['state'],'historical_inputs')
        self.assertEqual(self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content').status_code,409)

    def test_automatic_reference_hash_and_copy_binding_are_verified(self):
        payload=self.automatic_payload();payload['review_version']=dict(payload['review_version'],sha256='0'*64);self.queue(payload,409)
        with self.store.transaction() as db:
            row=db.execute('SELECT body FROM copy_records WHERE workspace=? AND id=?',(self.w,self.copy['copy']['version']['id'])).fetchone();metadata=json.loads(row[0]);metadata.pop('automatic_review')
            db.execute('UPDATE copy_records SET body=? WHERE workspace=? AND id=?',(json.dumps(metadata),self.w,self.copy['copy']['version']['id']))
        self.queue(self.automatic_payload(),409);self.assertEqual(self.count('creative'),0)

    def test_default_business_mixed_context_unconfirmed_image_and_wrong_dimensions_do_not_queue(self):
        self.queue({k:v for k,v in self.payload.items() if k not in ['purpose','calculation_mode','confirmed_public_or_fictional']},403)
        for m,p in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:self.queue(dict(self.payload,calculation_mode=m,purpose=p),403)
        self.queue(dict(self.payload,confirmed_public_or_fictional=False),403);self.queue(dict(self.payload,dimensions=dict(width=321,height=240)),422)
        self.assertEqual(self.c.post(self.base+'/creatives:compose',json=self.payload).status_code,422);self.queue(status=422,key='short')

    def test_wrong_kind_hash_artifact_metadata_and_workspace_are_denied(self):
        self.queue(dict(self.payload,template_version=self.payload['copy_version']),404);p=copy.deepcopy(self.payload);p['copy_version']['sha256']='0'*64;self.queue(p,409);p=copy.deepcopy(self.payload);p['subject_image']['byte_length']+=1;self.queue(p,409)
        r=self.c.post('/v1/workspaces/'+self.foundation.other+'/creatives:compose',json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,404)

    def test_changed_copy_dictionary_or_template_cannot_publish_an_old_queued_context(self):
        job=self.queue();self.f.edit('New title','New body',self.copy['copy']);done=self.runjob(job);self.assertEqual(done['state'],'failed');self.assertEqual(self.count('creative'),0)

    def test_completed_image_is_historical_after_template_revision_and_cannot_silently_export(self):
        job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');data=self.result(job)['data'];old=self.template
        self.save_template(dict(self.template_payload,name='Revised',expected_version=old['version']))
        r=self.c.get(self.local+'/results/'+data['creative_version']['id']);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['applicability']['state'],'historical_inputs');self.assertEqual(self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content').status_code,409)

    def test_source_revocation_blocks_replay_result_history_and_export(self):
        key=str(uuid.uuid4());job=self.queue(key=key);self.runjob(job);data=self.result(job)['data']
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.source['version']['id'],))
        self.queue(status=403,key=key)
        for path in [self.base+'/jobs/'+job['id']+'/result',self.local+'/results/'+data['creative_version']['id'],self.base+'/artifacts/'+data['image']['version']['id']+'/content',self.local+'/images',self.local+'/images/'+self.source['version']['id']+'/content']:
            self.assertEqual(self.c.get(path).status_code,403,path)

    def test_cancellation_and_retry_keep_original_fixed_inputs(self):
        job=self.queue();r=self.c.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=job['revision']),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);done=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(done['state'],'cancelled');self.assertFalse(self.worker().run_once());self.assertEqual(self.count('creative'),0)
        r=self.c.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=done['revision']),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);retry=r.json()['data'];self.assertEqual(retry['input_versions'],job['input_versions']);self.assertEqual(self.runjob(retry)['state'],'succeeded')

    def test_running_cancel_stops_before_publication_and_expiry_blocks_an_old_context(self):
        job=self.queue();worker=self.worker();calculate=worker.creatives.calculate;cancelled=[]
        def interrupt(context,check):
            def stop():
                if not cancelled:
                    current=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];r=self.c.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=current['revision']),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,200,r.text);cancelled.append(True)
                check()
            return calculate(context,stop)
        with patch.object(worker.creatives,'calculate',side_effect=interrupt):done=self.runjob(job,worker)
        self.assertEqual(done['state'],'cancelled');self.assertEqual(self.count('creative'),0)
        with self.store.transaction() as db:
            row=db.execute('SELECT body FROM objects WHERE id=?',(self.source['version']['id'],)).fetchone()[0];value=json.loads(row);value['expires_at']='2020-01-01T00:00:00Z';db.execute('UPDATE objects SET body=? WHERE id=?',(json.dumps(value),self.source['version']['id']))
        self.queue(status=403)

    def test_two_workers_publish_once_and_output_bytes_cannot_change_under_same_reference(self):
        job=self.queue();workers=[self.worker(),self.worker()]
        with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(lambda w:w.run_once(),workers))
        self.assertEqual(sorted(out),[False,True]);self.assertEqual(self.count('creative'),1);data=self.result(job)['data']
        with self.store.transaction() as db:db.execute('UPDATE objects SET content=? WHERE id=?',(b'not PNG',data['image']['version']['id']))
        self.assertEqual(self.c.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content').status_code,409)

    def test_publication_failure_rolls_back_png_and_creative_together(self):
        job=self.queue();count=self.count('artifact');put=self.store.put
        def fail(db,w,kind,*args,**kwargs):
            value=put(db,w,kind,*args,**kwargs)
            if kind=='creative':raise RuntimeError('injected composition publication failure')
            return value
        with patch.object(self.store,'put',side_effect=fail):done=self.runjob(job)
        self.assertEqual(done['state'],'failed');self.assertEqual(self.count('creative'),0);self.assertEqual(self.count('artifact'),count)

    def test_restart_keeps_history_and_export_readable_without_requiring_font_runtime(self):
        job=self.queue();self.assertEqual(self.runjob(job)['state'],'succeeded');data=self.result(job)['data'];app=create_app(self.foundation.folder.name);client=TestClient(app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});context=client.post('/local/session').json();client.headers['Authorization']='Bearer '+context['token'];self.addCleanup(client.close)
        r=client.get(self.local+'/results/'+data['creative_version']['id']);self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['image'],data['image']);self.assertEqual(client.get(self.base+'/artifacts/'+data['image']['version']['id']+'/content').status_code,200);self.queue(status=503)


if __name__=='__main__':unittest.main()
