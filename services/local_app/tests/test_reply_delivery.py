"""Original upstream APIs + real owned HTTP; speech and neural calls explicitly doubled."""
import base64
import copy
import io
import json
import socket
import sqlite3
import threading
import unittest
from unittest.mock import patch
from PIL import Image

import test_reply_generation
from test_reply_fixture import test_wave
from aiec.reply_fixture import receiver
from aiec.speech_runtime import sha
from aiec.store import digest,encode,uid
from aiec.worker import Worker,LostLease


class SpeechDouble:
    configured=True
    def __init__(self):self.calls=0;self.runtime=dict(method='explicit_speech_process_double',library='/synthetic/lib',data_dir='/synthetic/data',python_executable='/synthetic/python');self.hook=None
    def describe(self):return self.runtime
    def render(self,text,check):
        self.calls+=1;check()
        if self.hook:self.hook(check)
        raw=test_wave();return dict(content=raw,receipt=dict(runtime=self.runtime,source_text_sha256=sha(text.encode()),sample_rate=22050,frames=100,channels=1,sample_width=2,codec='pcm_s16le',wave_sha256=sha(raw)))


class ReplyDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.h=test_reply_generation.ReplyGenerationTests('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups);self.c,self.w,self.base,self.store=self.h.c,self.h.w,self.h.base,self.h.store;self.root='/local/workspaces/'+self.w+'/support/reply-delivery';self.lib=self.h.app.state.reply_delivery;self.speech=SpeechDouble();self.mock=patch('aiec.reply_delivery.descriptor',lambda *args:self.speech.describe());self.mock.start();self.addCleanup(self.mock.stop);self.lib.speech=self.speech
        self.profile=self.h.h.f.profile_file
        with socket.socket() as probe:probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
        cfg=json.loads(self.profile.read_text());cfg['base_url']='http://127.0.0.1:'+str(port);self.profile.write_text(json.dumps(cfg));self.lib.initialize(True)
        self.capfile=self.profile.parent/'reply-capabilities.json';self.cap=dict(id=uid(),revision=1,formats=['text','image','voice'],image_types=['image/png'],voice_types=['audio/wav'],maximum_bytes=8*1024*1024);self.capfile.write_text(json.dumps(self.cap));self.state=self.profile.parent/'reply-inbox';self.server=receiver(self.profile,self.state,self.capfile);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.addCleanup(self.stop)
        self.worker=Worker(self.store,speech_renderer=self.speech,support_adapter_profile=self.profile);_,self.reply=self.h.complete();self.replyref=self.reply['reply']['version'];self.connection=self.h.h.f.binding['connection_id'];self.capvalue=self.post('/connections/'+self.connection+':inspect-capabilities',dict(confirmed_owned_fixture=True));out=io.BytesIO();Image.new('RGB',(3,3),(60,70,80)).save(out,format='PNG');self.image=out.getvalue();self.media_payload=dict(metadata=dict(product_version=self.h.payload['product_versions'][0],declared_identity={},source_url='https://example.com/public-capture.png',confirmed_product_association=True,confirmed_reference_only=True),content_base64=base64.b64encode(self.image).decode());self.media=self.post('/media',self.media_payload);self.policy_id=uid();self.pp=dict(expected_version=None,name='明确合成回归形式规则',active=True,reply_version=self.replyref,connection_id=self.connection,capability_version=self.capvalue['version'],media_version=self.media['version'],profile_selection=None,allow_text_fallback=True,confirmed_fixture_scope=True);self.policy=self.post('/policies/'+self.policy_id,self.pp,method='put');self.payload=dict(reply_version=self.replyref,connection_id=self.connection,requested_formats=['text','image','voice'],fallback_policy_version=self.policy['version'],render_model_version=self.get('/setup')['model']['version'],calculation_mode='evaluation',purpose='analytics');self.native=self.base+'/replies/'+self.replyref['id']+':prepare-delivery'
    def stop(self):self.server.shutdown();self.server.server_close();self.thread.join(5)
    def get(self,path,status=200):return self.h.get(path if path.startswith(('/v1/','/local/')) else self.root+path,status)
    def post(self,path,p,status=200,key=None,method='post'):return self.h.post(path if path.startswith(('/v1/','/local/')) else self.root+path,p,status,key,method)
    def complete(self,p=None):
        job=self.post(self.native,p or self.payload,202);self.assertTrue(self.worker.run_once());job=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(job['state'],'succeeded',job['problems']);return job,self.get('/results/'+job['output_version']['id'])
    def approve(self,plan):
        proposal=plan['proposal'];p=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256'],decision='approved',confirmed_owned_fixture=True);r=self.post('/proposals/'+proposal['version']['id']+':review',p);return dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256'],review_id=r['id'],confirmed_owned_fixture=True)
    def execute(self,plan):return self.post('/proposals/'+plan['proposal']['version']['id']+':execute',self.approve(plan))
    def count(self):
        with sqlite3.connect(self.state/'reply-inbox.sqlite3') as db:return db.execute('SELECT count(*) FROM received').fetchone()[0]
    def test_three_formats_native_async_exact_media_and_partial_owned_ack(self):
        job,plan=self.complete();self.assertEqual(self.speech.calls,1);self.assertEqual(plan['selected_formats'],['text','image','voice']);self.assertEqual(len(plan['result']['data']['rendered_assets']),2);self.assertIn('Reference image only',plan['proposal']['payload']['text']);self.assertEqual(self.get(self.base+'/jobs/'+job['id']+'/result'),plan['result']);execution=self.execute(plan);self.assertEqual(execution['state'],'queued');self.assertEqual(self.count(),0);self.worker.run_once();view=self.get('/executions/'+execution['id']);self.assertEqual(view['execution']['state'],'partial');self.assertEqual(view['execution']['receipts'][0]['status'],'partial');self.assertFalse(view['delivery']['real_consumer_delivery']);self.assertEqual(self.count(),1);self.assertEqual(self.speech.calls,1)
    def test_text_only_signed_capability_falls_back_without_speech(self):
        self.cap.update(revision=2,formats=['text']);self.capfile.write_text(json.dumps(self.cap));cap=self.post('/connections/'+self.connection+':inspect-capabilities',dict(confirmed_owned_fixture=True));policy=self.post('/policies/'+self.policy_id,dict(self.pp,expected_version=self.policy['version'],capability_version=cap['version']),method='put');_,plan=self.complete(dict(self.payload,fallback_policy_version=policy['version']));self.assertEqual(plan['selected_formats'],['text']);self.assertEqual(plan['result']['data']['rendered_assets'],[]);self.assertEqual(self.speech.calls,0);self.assertTrue(any('不支持' in x for x in plan['fallback_reasons']))
    def test_original_job_key_recovery_no_duplicate_plan_or_speech(self):
        job=self.post(self.native,self.payload,202,key='prepare-original');self.assertEqual(self.post(self.native,self.payload,202,key='prepare-original'),job);self.assertEqual(self.post('/commands:inspect',dict(operation='prepareReplyDelivery',key='prepare-original',payload=self.payload))['value'],job);self.worker.run_once();self.assertEqual(self.speech.calls,1);self.assertEqual(len(self.get('/results')['items']),1)
    def test_lease_recovery_reuses_recorded_speech_once(self):
        job=self.post(self.native,self.payload,202)
        with patch.object(self.worker.reply_delivery,'publish',side_effect=LostLease()):self.worker.run_once()
        with self.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
        self.worker.run_once();self.assertEqual(self.speech.calls,1);self.assertEqual(self.get(self.base+'/jobs/'+job['id'])['state'],'succeeded');self.assertEqual(len(self.get('/attempts')['items']),1)
    def test_actual_lost_http_receipt_reconciles_original_key_without_resend(self):
        _,plan=self.complete();execution=self.execute(plan);parent=self.server.RequestHandlerClass;lost=[]
        class Drop(parent):
            def signed(self,status,key,w,c,data):
                if self.path.endswith('replies:deliver') and status==200 and not lost:
                    lost.append(data);self.close_connection=True;self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                return super().signed(status,key,w,c,data)
        self.server.RequestHandlerClass=Drop;self.worker.run_once();view=self.get('/executions/'+execution['id']);self.assertEqual(view['execution']['state'],'reconciling');self.assertEqual(self.count(),1);self.post('/executions/'+execution['id']+':control',dict(action='retry',expected_revision=view['delivery']['revision']),409);self.post('/executions/'+execution['id']+':control',dict(action='query',expected_revision=view['delivery']['revision']));self.worker.run_once();view=self.get('/executions/'+execution['id']);self.assertEqual(view['execution']['state'],'partial');self.assertEqual(view['delivery']['last_response']['receipt'],lost[0]['receipt']);self.assertEqual(self.count(),1)
    def test_capability_change_between_approval_and_wire_does_not_send(self):
        _,plan=self.complete();execution=self.execute(plan);self.cap.update(revision=2,formats=['text']);self.capfile.write_text(json.dumps(self.cap));self.worker.run_once();view=self.get('/executions/'+execution['id']);self.assertEqual(view['execution']['state'],'failed');self.assertFalse(view['delivery']['wire_started']);self.assertEqual(self.count(),0)
    def test_revoked_then_restored_review_epoch_blocks_old_approval(self):
        _,plan=self.complete();execution=self.execute(plan)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.review'",(self.w,));db.execute("UPDATE policy_permissions SET active=1 WHERE workspace=? AND capability='policy.review'",(self.w,))
        self.worker.run_once();self.assertEqual(self.get('/executions/'+execution['id'])['execution']['state'],'failed');self.assertEqual(self.count(),0)
    def test_readonly_writer_lock_and_permission_withdrawal_cover_ledger_media_job(self):
        job,plan=self.complete();execution=self.execute(plan);paths=['/results/'+plan['version']['id'],'/executions/'+execution['id'],self.base+'/jobs/'+job['id'],self.base+'/artifacts/'+plan['artifact']['version']['id']+'/content',self.base+'/artifacts/'+plan['result']['data']['rendered_assets'][1]['version']['id']+'/content']
        with self.store.connection() as db:
            before=db.execute('SELECT count(*) FROM audit').fetchone()[0];db.execute('BEGIN IMMEDIATE');db.execute('UPDATE settings SET value=value')
            for path in paths:
                if path.endswith('/content'):
                    r=self.c.get(path);self.assertEqual(r.status_code,200,r.text[:200]);self.assertTrue(r.content)
                else:self.get(path)
            db.rollback();self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        for path in paths:self.get(path,403)
    def test_default_purpose_wrong_path_and_stale_policy_are_denied(self):
        self.post(self.native,{k:v for k,v in self.payload.items() if k not in ['calculation_mode','purpose']},403);self.post(self.base+'/replies/'+uid()+':prepare-delivery',self.payload,409);self.post('/policies/'+self.policy_id,self.pp,409,method='put');self.post('/media',dict(self.media_payload,metadata=dict(self.media_payload['metadata'],declared_identity={'wrong':'product'})),409)
    def test_cancel_before_send_and_space_isolation(self):
        _,plan=self.complete();execution=self.execute(plan);view=self.get('/executions/'+execution['id']);self.post('/executions/'+execution['id']+':control',dict(action='cancel',expected_revision=view['delivery']['revision']));self.worker.run_once();self.assertEqual(self.count(),0);self.assertEqual(self.get('/executions/'+execution['id'])['execution']['state'],'cancelled')
        with self.store.connection() as db:other=next(w['id'] for w in self.store.context(db)['workspaces'] if w['id']!=self.w)
        root='/local/workspaces/'+other+'/support/reply-delivery'
        for r in ['results','jobs','policies','executions','media']:self.assertEqual(self.get(root+'/'+r)['items'],[])
        self.get(root+'/results/'+plan['version']['id'],404);self.get(root+'/executions/'+execution['id'],404)
    def test_permission_epoch_change_during_wire_retains_response_then_query_only(self):
        _,plan=self.complete();execution=self.execute(plan);original=self.worker.reply_delivery.client.request
        def changed(mode,*args,**kw):
            value=original(mode,*args,**kw)
            if mode=='deliver':
                with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.execute'",(self.w,));db.execute("UPDATE policy_permissions SET active=1 WHERE workspace=? AND capability='policy.execute'",(self.w,))
            return value
        with patch.object(self.worker.reply_delivery.client,'request',side_effect=changed):self.worker.run_once()
        view=self.get('/executions/'+execution['id']);self.assertEqual(view['execution']['state'],'reconciling');self.assertEqual(self.count(),1);self.assertEqual(view['delivery']['last_response']['state'],'received');self.post('/executions/'+execution['id']+':control',dict(action='query',expected_revision=view['delivery']['revision']));self.worker.run_once();self.assertEqual(self.get('/executions/'+execution['id'])['execution']['state'],'partial');self.assertEqual(self.count(),1)
    def test_failed_renderer_keeps_job_failed_without_placeholder_media(self):
        from aiec.store import Failure
        job=self.post(self.native,self.payload,202)
        with patch.object(self.speech,'render',side_effect=Failure(503,'Explicit synthetic renderer failure','capability_unverified')):self.worker.run_once()
        current=self.get(self.base+'/jobs/'+job['id']);self.assertEqual(current['state'],'failed');self.assertIsNone(current['output_version']);self.assertEqual(self.get('/results')['items'],[]);self.assertEqual(self.get('/attempts')['items'],[])
