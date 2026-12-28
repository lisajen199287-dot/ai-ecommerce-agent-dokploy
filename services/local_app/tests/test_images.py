import copy
import io
import json
import os
import tempfile
import subprocess
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from PIL import Image
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.image_codec import decode, png, inspect_output, Rejected
from aiec.images import LOCK, VERSIONS, Images
from aiec.image_runner import ImageRunner
from aiec.store import Failure, digest, now
from aiec.worker import Worker

ROOT=Path(__file__).resolve().parents[3]
PYTHON = Path(os.environ.get('AIEC_IMAGE_PYTHON', ROOT / '.scratch/background-runtime-20261030/venv/bin/python'))
ASSETS = Path(os.environ.get('AIEC_IMAGE_ASSETS_DIR', ROOT / '.scratch/background-runtime-20261030/raw'))


class FakeImageRunner:
    """Deterministic transport/publication double, never counted as a real model run."""
    def run(self,value,check):
        check();source=decode(value['content']);image=source.image.copy();image.paste((0,0,0,0),(0,0,image.width//2,image.height));alpha=image.getchannel('A');check()
        return dict(transparent=png(image),alpha=png(alpha),started_at=now(),observation=dict(algorithm='birefnet-lite-fixed-cpu-v1',source_sha256=digest(value['content']),model_sha256=LOCK['sha256'],provider='CPUExecutionProvider',runtime_versions=VERSIONS,inference_seconds=.01,load_seconds=.01,total_seconds=.02,peak_rss_kib=123))


class NativeImageTests(unittest.TestCase):
    def setUp(self):
        folder=tempfile.TemporaryDirectory();self.addCleanup(folder.cleanup);self.folder=Path(folder.name)
        self.app=create_app(self.folder,image_python=PYTHON,image_assets_dir=ASSETS);self.c=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        self.addCleanup(self.c.close);s=self.c.post('/local/session').json();self.w=s['workspaces'][0]['id'];self.other=s['workspaces'][1]['id'];self.c.headers['Authorization']='Bearer '+s['token'];self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/images'
        self.setup=self.c.get(self.local+'/setup').json()['data'];self.data=png(Image.new('RGBA',(20,16),(100,120,140,255)));self.source=self.upload(self.data)
        self.payload=dict(source_image=self.source,model_version=self.setup['model_version'],quality_policy_version=self.setup['quality_policy_version'],calculation_mode='evaluation',purpose='analytics')

    def upload(self,data,name='image.png',status=200):
        r=self.c.post(self.base+'/artifacts',data={'purpose':'image'},files={'file':(name,data,'text/plain')},headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text)
        return r.json().get('data')

    def authorize(self,key=None,status=200,payload=None):
        r=self.c.post(self.local+'/authorizations',json=dict(payload or self.payload,confirmed_public_or_fictional=True),headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def queue(self,payload=None,key=None,status=202):
        r=self.c.post(self.base+'/images:remove-background',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json().get('data')

    def run_job(self,job,runner=None):
        worker=Worker(self.app.state.store,image_runner=runner or FakeImageRunner());self.assertTrue(worker.run_once());return self.c.get(self.base+'/jobs/'+job['id']).json()['data']

    def object_count(self):
        with self.app.state.store.connection() as db:return db.execute('SELECT count(*) FROM objects').fetchone()[0]

    def test_native_background_endpoint_accepts_fixed_model_source_and_quality_context(self):
        self.authorize();job=self.queue(key='fixed');self.assertEqual(job['id'],self.queue(key='fixed')['id']);done=self.run_job(job);self.assertEqual(done['state'],'succeeded')
        r=self.c.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);result=r.json()['data']['data'];self.assertTrue(result['review_required']);self.assertEqual(result['dimensions'],dict(width=20,height=16));artifact=result['transparent_image'];content=self.c.get(self.base+'/artifacts/'+artifact['version']['id']+'/content').content;self.assertEqual(digest(content),artifact['version']['sha256'])
        image=Image.open(io.BytesIO(content));self.assertEqual(image.getpixel((0,0)),(0,0,0,0));self.assertEqual(image.getpixel((19,0)),(100,120,140,255));self.assertEqual(next(q for q in result['quality'] if q['key']=='subject_completeness')['value']['state'],'unknown')
        self.assertEqual(self.c.get('/local/workspaces/'+self.other+'/images/results').json()['data']['items'],[])

    def test_upload_checks_real_format_and_preserves_source_classification(self):
        self.assertEqual(self.source['media_type'],'image/png');source=self.c.get(self.local+'/sources/'+self.source['version']['id']).json()['data'];self.assertEqual(source['source_classification'],'unverified_upload');self.assertEqual(source['dimensions'],dict(width=20,height=16))
        self.upload(b'<svg/>',name='looks-valid.png',status=422);self.upload(b'broken',status=422)
        gif=io.BytesIO();Image.new('RGB',(10,10)).save(gif,format='GIF');self.upload(gif.getvalue(),name='disguised.jpg',status=422)
        apng=io.BytesIO();Image.new('RGB',(10,10),'red').save(apng,format='PNG',save_all=True,append_images=[Image.new('RGB',(10,10),'blue')]);self.upload(apng.getvalue(),status=422)
        self.upload(png(Image.new('RGBA',(10,10),(0,0,0,0))),status=422)

    def test_business_advertising_and_missing_local_attestation_do_not_queue(self):
        before=self.object_count();self.queue(status=403)
        for mode,purpose in [('business','advertising'),('business','analytics'),('evaluation','advertising')]:
            self.queue(dict(self.payload,calculation_mode=mode,purpose=purpose),status=403)
        r=self.c.post(self.local+'/authorizations',json=dict(self.payload,confirmed_public_or_fictional=False),headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,403);self.assertEqual(self.object_count(),before)

    def test_wrong_reference_metadata_cross_space_and_client_internal_context_fail(self):
        self.authorize();wrong=copy.deepcopy(self.payload);wrong['source_image']['byte_length']+=1;self.queue(wrong,status=409)
        wrong=copy.deepcopy(self.payload);wrong['source_image']['version']['sha256']='a'*64;self.queue(wrong,status=409)
        self.queue(dict(self.payload,_image_authorization=self.setup['model_version']),status=422)
        r=self.c.post('/v1/workspaces/'+self.other+'/images:remove-background',json=self.payload,headers={'Idempotency-Key':str(uuid.uuid4())});self.assertEqual(r.status_code,404)

    def test_revocation_and_renewal_cannot_replay_previous_grants_or_jobs(self):
        auth=self.authorize(key='grant');job=self.queue(key='frozen');r=self.c.post(self.local+'/authorizations/'+auth['version']['id']+':revoke',headers={'Idempotency-Key':'revoke'});self.assertEqual(r.status_code,200)
        self.authorize(key='grant',status=409);self.queue(key='frozen',status=403);self.authorize();self.queue(key='frozen',status=409)
        self.assertEqual(self.run_job(job)['state'],'failed');self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,409)

    def test_revoked_during_processing_cannot_publish_partial_outputs(self):
        auth=self.authorize();job=self.queue();before=self.object_count();outer=self
        class RevokeRunner(FakeImageRunner):
            def run(self,value,check):
                prepared=super().run(value,check);outer.c.post(outer.local+'/authorizations/'+auth['version']['id']+':revoke',headers={'Idempotency-Key':'during'});check();return prepared
        self.assertEqual(self.run_job(job,RevokeRunner())['state'],'failed');self.assertEqual(before,self.object_count())

    def test_contract_or_invalid_output_failure_rolls_back_all_published_artifacts(self):
        self.authorize();job=self.queue();before=self.object_count();original=Contracts.definition
        def fail(instance,file,name,value):
            if name=='removeImageBackgroundResult':raise Failure(500,'Injected contract failure','internal_error')
            return original(instance,file,name,value)
        with patch.object(Contracts,'definition',new=fail):self.assertEqual(self.run_job(job)['state'],'failed')
        self.assertEqual(before,self.object_count());job=self.queue()
        class InvalidRunner(FakeImageRunner):
            def run(self,value,check):
                p=super().run(value,check);p['transparent']=value['content'];return p
        self.assertEqual(self.run_job(job,InvalidRunner())['state'],'failed');self.assertEqual(before,self.object_count())

    def test_cancel_retry_and_restart_preserve_inputs_and_history(self):
        auth=self.authorize();job=self.queue();r=self.c.post(self.base+'/jobs/'+job['id']+':cancel',json={'expected_revision':job['revision']},headers={'Idempotency-Key':'cancel'});self.assertEqual(r.status_code,200)
        cancelled=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(cancelled['state'],'cancelled')
        r=self.c.post(self.base+'/jobs/'+job['id']+':retry',json={'expected_revision':cancelled['revision']},headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,200,r.text);retry=r.json()['data'];self.assertEqual(retry['retry_of'],job['id']);self.assertEqual(self.run_job(retry)['state'],'succeeded')
        restored=create_app(self.folder,image_python=PYTHON,image_assets_dir=ASSETS);client=TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.c.headers));self.addCleanup(client.close)
        self.assertEqual(client.get(self.local+'/results').json()['data']['items'][0]['result']['operation_id'],'removeImageBackground');self.assertEqual(client.get(self.base+'/jobs/'+retry['id']+'/result').status_code,200)

        self.c.post(self.local+'/authorizations/'+auth['version']['id']+':revoke',headers={'Idempotency-Key':'revoke-after-retry'})
        r=self.c.post(self.base+'/jobs/'+job['id']+':retry',json={'expected_revision':cancelled['revision']},headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,403,r.text)

    def test_image_history_and_job_pages_are_workspace_and_scope_bound(self):
        self.authorize();job=self.queue();self.run_job(job);self.upload(self.data,'second.png')
        page=self.c.get(self.local+'/sources?limit=1').json()['data'];self.assertTrue(page['page']['has_more']);cursor=page['page']['next_cursor'];tail=self.c.get(self.local+'/sources?limit=1&cursor='+cursor);self.assertEqual(tail.status_code,200)
        self.assertEqual(self.c.get('/local/workspaces/'+self.other+'/images/sources?limit=1&cursor='+cursor).status_code,409)
        self.assertEqual(self.c.get('/local/workspaces/'+self.w+'/images/jobs?ids='+job['id']).json()['data']['items'][0]['operation_id'],'removeImageBackground')
        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.w,))
        self.assertEqual(self.c.get(self.base+'/jobs/'+job['id']+'/result').status_code,404)

    def test_repeated_confirmation_reuses_active_context_and_is_readable_after_refresh(self):
        first=self.authorize();before=self.object_count();second=self.authorize();self.assertEqual(first['version'],second['version']);self.assertEqual(before,self.object_count())
        current=self.c.get(self.local+'/sources/'+self.source['version']['id']).json()['data'];self.assertEqual(current['processing_authorization']['version'],first['version'])

    def test_stop_during_running_model_cannot_publish_outputs(self):
        self.authorize();job=self.queue();before=self.object_count();outer=self
        class CancelRunner(FakeImageRunner):
            def run(self,value,check):
                p=super().run(value,check);current=outer.c.get(outer.base+'/jobs/'+job['id']).json()['data'];r=outer.c.post(outer.base+'/jobs/'+job['id']+':cancel',json={'expected_revision':current['revision']},headers={'Idempotency-Key':'running-stop'});outer.assertEqual(r.status_code,200);check();return p
        self.assertEqual(self.run_job(job,CancelRunner())['state'],'cancelled');self.assertEqual(before,self.object_count())

    def test_wrong_runtime_receipt_and_dead_model_process_never_publish(self):
        self.authorize();job=self.queue();before=self.object_count()
        class WrongRunner(FakeImageRunner):
            def run(self,value,check):
                p=super().run(value,check);p['observation']['provider']='wrong';return p
        self.assertEqual(self.run_job(job,WrongRunner())['state'],'failed');self.assertEqual(before,self.object_count())
        job=self.queue();self.assertEqual(self.run_job(job,ImageRunner(Path('/bin/false'),ASSETS))['state'],'failed');self.assertEqual(before,self.object_count())

    def test_model_timeout_terminates_only_its_owned_process(self):
        self.authorize();job=self.queue();before=self.object_count();script=self.folder/'slow-model.py';script.write_text('import time\ntime.sleep(10)\n')
        created=[];real_popen=subprocess.Popen
        def launch(*args,**kwargs):
            process=real_popen(*args,**kwargs);created.append(process);return process
        with patch('aiec.image_runner.RUNNER',script),patch('aiec.image_runner.subprocess.Popen',side_effect=launch):
            result=self.run_job(job,ImageRunner(PYTHON,ASSETS,timeout=.1));self.assertEqual(result['state'],'failed');self.assertEqual(result['problems'][0]['status'],504)
        self.assertEqual(len(created),1);self.assertIsNotNone(created[0].poll());self.assertEqual(before,self.object_count())


class ImageCodecTests(unittest.TestCase):
    def test_exif_orientation_and_output_metadata_are_explicit(self):
        image=Image.new('RGB',(12,8),(20,30,40));exif=Image.Exif();exif[274]=6;stream=io.BytesIO();image.save(stream,format='JPEG',exif=exif);source=decode(stream.getvalue());self.assertTrue(source.oriented);self.assertEqual(source.image.size,(8,12));self.assertFalse(Image.open(io.BytesIO(png(source.image))).getexif())

    def test_byte_and_pixel_limits_fail_without_truncating(self):
        content=png(Image.new('RGB',(10,10)))
        with self.assertRaises(Rejected):decode(content,maximum=5)
        with patch('aiec.image_codec.MAX_IMAGE_PIXELS',10):
            with self.assertRaises(Rejected):decode(content)

    def test_hidden_rgb_visible_color_and_alpha_changes_are_rejected(self):
        source=decode(png(Image.new('RGBA',(4,4),(10,20,30,128))))
        for output in [Image.new('RGBA',(4,4),(10,20,30,0)),Image.new('RGBA',(4,4),(50,20,30,128)),Image.new('RGBA',(4,4),(10,20,30,255))]:
            with self.assertRaises(Rejected):inspect_output(source,png(output),png(output.getchannel('A')))

    def test_validated_alpha_statistics_are_observations_not_confidence(self):
        source=decode(png(Image.new('RGBA',(4,4),(10,20,30,255))));output=source.image.copy();output.paste((0,0,0,0),(0,0,2,4));image,q=inspect_output(source,png(output),png(output.getchannel('A')));self.assertEqual(q['transparent_fraction'],.5);self.assertEqual(q['foreground_fraction_at_128'],.5);self.assertNotIn('confidence',q)
