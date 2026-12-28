"""Real owned HTTP transport with explicitly synthetic image/audio test bytes."""
import base64
import copy
import io
import json
from pathlib import Path
import secrets
import socket
import sqlite3
import tempfile
import threading
import unittest
import uuid
import wave
from PIL import Image

from aiec.reply_fixture import receiver,ReplyFixtureClient
from aiec.store import digest,Failure


def uid():return str(uuid.uuid4())
def version():return dict(id=uid(),revision=1,sha256='a'*64)
def asset(raw,mime):return dict(version=dict(id=uid(),revision=1,sha256=digest(raw)),media_type=mime,byte_length=len(raw),download_state='ready',expires_at=None,source_versions=[])
def test_wave():
    out=io.BytesIO()
    with wave.open(out,'wb') as f:f.setnchannels(1);f.setsampwidth(2);f.setframerate(22050);f.writeframes(b'\x01\x00'*100)
    return out.getvalue()


class ReplyFixtureTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
        self.w,self.other,self.connection,self.other_connection,self.org=uid(),uid(),uid(),uid(),uid()
        bindings=[dict(workspace_id=w,organization_id=self.org,connection_id=c,account_id='aiec-owned-fixture:'+c) for w,c in [(self.w,self.connection),(self.other,self.other_connection)]]
        cfg=dict(protocol='aiec-support-fixture-v1',adapter_id=uid(),base_url='http://127.0.0.1:'+str(port),api_base_url='http://127.0.0.1:8993',secret=secrets.token_urlsafe(36),bindings=bindings)
        self.profile=self.root/'profile.json';self.profile.write_text(json.dumps(cfg));self.profile.chmod(0o600)
        self.capfile=self.root/'capabilities.json';self.capability=dict(id=uid(),revision=1,formats=['text','image','voice'],image_types=['image/png','image/webp','image/jpeg'],voice_types=['audio/wav'],maximum_bytes=8*1024*1024);self.capfile.write_text(json.dumps(self.capability));self.state=self.root/'state';self.server=receiver(self.profile,self.state,self.capfile);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start();self.client=ReplyFixtureClient(self.profile);self.descriptor=self.client.descriptor(self.w,self.connection);self.cap=self.call('capabilities',{},uid())['capability']
        out=io.BytesIO();Image.new('RGB',(2,2),(50,60,70)).save(out,format='PNG');self.image=out.getvalue();self.audio=test_wave();image=asset(self.image,'image/png');voice=asset(self.audio,'audio/wav')
        self.payload=dict(kind='deliver_reply',conversation_version=version(),reply_version=version(),recipient_id=uid(),visibility='public',text='Synthetic local transport test, not an actual consumer.',attachments=[image,voice]);self.request=dict(payload=self.payload,formats=['text','image','voice'],media=[dict(artifact=image,base64=base64.b64encode(self.image).decode()),dict(artifact=voice,base64=base64.b64encode(self.audio).decode())],capability_version=self.cap['version'])
    def tearDown(self):self.server.shutdown();self.server.server_close();self.thread.join(5);self.temp.cleanup()
    def call(self,mode,p,key):return self.client.request(mode,self.w,self.connection,p,key,self.descriptor)
    def count(self):
        with sqlite3.connect(self.state/'reply-inbox.sqlite3') as db:return db.execute('SELECT count(*) FROM received').fetchone()[0]
    def test_signed_three_forms_and_original_key_receive_once_then_inspect(self):
        key=uid();value=self.call('deliver',self.request,key);self.assertEqual(value['state'],'received');receipt=value['receipt'];self.assertFalse(receipt['real_consumer_delivery']);self.assertFalse(receipt['vendor_verified']);self.assertEqual([v['version'] for v in receipt['assets']],[v['version'] for v in self.payload['attachments']]);self.assertEqual(self.call('deliver',self.request,key)['receipt'],receipt);self.assertEqual(self.count(),1);self.assertEqual(self.call('inspect',dict(delivery_key=key,payload_sha256=digest(self.payload)),uid())['receipt'],receipt)
    def test_changed_payload_same_key_rejected_without_overwriting_receipt(self):
        key=uid();receipt=self.call('deliver',self.request,key)['receipt'];changed=copy.deepcopy(self.request);changed['payload']['text']='Changed text'
        with self.assertRaises(Failure) as failure:self.call('deliver',changed,key)
        self.assertEqual(failure.exception.status,409);self.assertEqual(self.count(),1);self.assertEqual(self.call('inspect',dict(delivery_key=key,payload_sha256=digest(self.payload)),uid())['receipt'],receipt)
    def test_same_key_is_scoped_to_owned_workspace_and_connection(self):
        key=uid();first=self.call('deliver',self.request,key)['receipt'];other=self.client.descriptor(self.other,self.other_connection);value=self.client.request('inspect',self.other,self.other_connection,dict(delivery_key=key,payload_sha256=digest(self.payload)),uid(),other);self.assertEqual(value['state'],'not_received');second=self.client.request('deliver',self.other,self.other_connection,self.request,key,other)['receipt'];self.assertEqual(second['workspace_id'],self.other);self.assertNotEqual(first['id'],second['id']);self.assertEqual(self.count(),2)
    def test_corrupt_image_or_wave_or_mime_is_rejected_without_partial_inbox(self):
        cases=[dict(self.request,media=self.request['media'][:1])]
        for index,mime,raw in [(0,'image/png',b'not an image'),(1,'audio/wav',b'not a wave'),(0,'image/jpeg',self.image)]:
            value=copy.deepcopy(self.request);ref=asset(raw,mime);value['media'][index]=dict(artifact=ref,base64=base64.b64encode(raw).decode());value['payload']['attachments'][index]=ref;cases.append(value)
        for p in cases:
            with self.assertRaises(Failure):self.call('deliver',p,uid())
        self.assertEqual(self.count(),0)
    def test_changed_capability_blocks_new_send_but_original_receipt_survives(self):
        key=uid();receipt=self.call('deliver',self.request,key)['receipt'];self.capability.update(revision=2,formats=['text']);self.capfile.write_text(json.dumps(self.capability));new=self.call('capabilities',{},uid());self.assertEqual(new['capability']['version']['revision'],2)
        with self.assertRaises(Failure) as failure:self.call('deliver',self.request,uid())
        self.assertEqual(failure.exception.status,409);self.assertEqual(self.count(),1);self.assertEqual(self.call('deliver',self.request,key)['receipt'],receipt)
    def test_actual_saved_receipt_TCP_loss_recovers_by_original_key_query(self):
        parent=self.server.RequestHandlerClass;dropped=[]
        class Lost(parent):
            def signed(self,status,key,w,c,data):
                if self.path.endswith('replies:deliver') and status==200 and not dropped:
                    dropped.append(data);self.close_connection=True
                    try:self.connection.shutdown(socket.SHUT_RDWR)
                    except OSError:pass
                    self.connection.close();return
                return super().signed(status,key,w,c,data)
        self.server.RequestHandlerClass=Lost;key=uid()
        with self.assertRaises(Failure) as failure:self.call('deliver',self.request,key)
        self.assertEqual(failure.exception.code,'outcome_unknown');self.assertEqual(self.count(),1);query=self.call('inspect',dict(delivery_key=key,payload_sha256=digest(self.payload)),uid());self.assertEqual(query['state'],'received');self.assertEqual(query['receipt'],dropped[0]['receipt']);self.assertEqual(self.count(),1)
