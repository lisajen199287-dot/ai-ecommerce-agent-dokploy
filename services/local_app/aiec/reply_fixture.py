"""Signed, persistent owned-loopback reply receiver; never a vendor or person."""
from pathlib import Path
import base64
import hashlib
import hmac
import io
import json
import sqlite3
import time
import uuid
import wave
from urllib.parse import urlsplit

import httpx
from PIL import Image
from jsonschema.exceptions import ValidationError

from .support_adapter import load_profile,adapter_server,sign,SIGNATURE,unique_pairs,MAX_BYTES,PROTOCOL
from .store import Failure,digest,encode,now,uid
from .contracts import Contracts

PATHS=dict(capabilities='/v1/fixtures/reply-capabilities',deliver='/v1/fixtures/replies:deliver',inspect='/v1/fixtures/replies:inspect')


def capabilities(value):
    keys={'id','revision','formats','image_types','voice_types','maximum_bytes'}
    if not isinstance(value,dict) or set(value)!=keys:raise ValueError('Unknown owned capability')
    uuid.UUID(value['id'])
    if not isinstance(value['revision'],int) or isinstance(value['revision'],bool) or value['revision']<1 or not isinstance(value['maximum_bytes'],int) or not 1024<=value['maximum_bytes']<=MAX_BYTES:raise ValueError('Invalid capability bounds')
    for name,allowed in [('formats',['text','image','voice']),('image_types',['image/png','image/jpeg','image/webp']),('voice_types',['audio/wav'])]:
        v=value[name]
        if not isinstance(v,list) or len(v)>len(allowed) or any(x not in allowed for x in v) or len(set(v))!=len(v):raise ValueError('Invalid capability forms')
    if not value['formats']:raise ValueError('No owned capability')
    body=dict(value,fixture_only=True,vendor_verified=False,real_consumer_delivery=False)
    return dict(version=dict(id=value['id'],revision=value['revision'],sha256=digest(body)),definition=body)


class ReplyFixtureClient:
    def __init__(self,profile_file=None):self.profile_file=profile_file
    def config(self):
        v=load_profile(self.profile_file)
        if v is None:raise Failure(503,'自有本机回复实例未配置，真实渠道能力仍待核验。','capability_unverified')
        return v
    def descriptor(self,w,connection):
        cfg=self.config();binding=next((b for b in cfg['bindings'] if b['workspace_id']==w and b['connection_id']==connection),None)
        if binding is None:raise Failure(403,'回复实例未绑定当前测试空间及连接。','forbidden')
        return dict(adapter_id=cfg['adapter_id'],base_url=cfg['base_url'],api_base_url=cfg['api_base_url'],binding=binding,profile_sha256=digest(cfg),fixture_only=True,vendor_verified=False)
    def request(self,mode,w,connection,payload,key,expected):
        cfg=self.config()
        if self.descriptor(w,connection)!=expected:raise Failure(409,'自有回复实例登记已改变，未改发另一实例。','version_conflict')
        path=PATHS[mode];body=dict(workspace_id=w,connection_id=connection,request=payload);raw=encode(body).encode()
        if len(raw)>MAX_BYTES:raise Failure(413,'完整媒体提交超过8MiB，未截取或拆成多次发送。')
        headers={'Authorization':'Bearer '+cfg['secret'],'X-AIEC-Support-Fixture':'1','Content-Type':'application/json','Idempotency-Key':key}
        try:
            with httpx.Client(trust_env=False,follow_redirects=False,timeout=5) as client:
                with client.stream('POST',cfg['base_url']+path,content=raw,headers=headers) as response:
                    content=bytearray()
                    for block in response.iter_bytes():
                        content.extend(block)
                        if len(content)>131072:raise ValueError('Owned reply response too large')
                    value=json.loads(content,object_pairs_hook=unique_pairs)
            if not isinstance(value,dict) or set(value)!={'data','signature'}:raise ValueError('Unsigned reply response')
            data=value['data'];match=SIGNATURE.fullmatch(value['signature'])
            if not match or abs(time.time()-int(match[1]))>300 or not hmac.compare_digest(value['signature'],sign(cfg,'RESPONSE',path,encode(data).encode(),int(match[1]),key=key)):raise ValueError('Invalid reply response signature')
            if data.get('workspace_id')!=w or data.get('connection_id')!=connection or data.get('request_key')!=key or data.get('fixture_only') is not True or data.get('vendor_verified') is not False:raise ValueError('Foreign owned reply response')
            if response.status_code!=200:raise Failure(response.status_code,'自有测试实例明确拒绝提交；原版本和正文保留。','version_conflict' if response.status_code==409 else 'capability_unverified')
            return data
        except Failure:raise
        except (httpx.HTTPError,ValueError,TypeError,KeyError,UnicodeError):raise Failure(503,'自有回复实例回执未确认；保留原提交标识，先核对原收件结果。','outcome_unknown') from None


def receiver(profile_file,state_dir,capability_file):
    cfg=load_profile(profile_file)
    if cfg is None:raise ValueError('Owned profile required')
    state=Path(state_dir);state.mkdir(parents=True,exist_ok=True,mode=0o700)
    database=state/'reply-inbox.sqlite3'
    with sqlite3.connect(database) as db:db.execute('CREATE TABLE IF NOT EXISTS received(adapter TEXT,workspace TEXT,connection TEXT,key TEXT,fingerprint TEXT,body TEXT,receipt TEXT,PRIMARY KEY(adapter,workspace,connection,key))')
    database.chmod(0o600);contracts=Contracts()
    def wrap(parent):
        class Handler(parent):
            def signed(self,status,key,w,connection,data):
                value=dict(data,workspace_id=w,connection_id=connection,request_key=key,fixture_only=True,vendor_verified=False)
                self.send_json(status,dict(data=value,signature=sign(cfg,'RESPONSE',self.path,encode(value).encode(),key=key)))
            def do_POST(self):
                if self.path not in PATHS.values():return super().do_POST()
                self.connection.settimeout(10)
                if (any(len(self.headers.get_all(n,[]))!=1 for n in ['Host','Authorization','X-AIEC-Support-Fixture','Content-Length','Idempotency-Key']) or self.headers.get('Host')!=urlsplit(cfg['base_url']).netloc or self.headers.get('Transfer-Encoding') is not None or self.headers.get('X-AIEC-Support-Fixture')!='1' or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+cfg['secret'])):return self.send_json(403,dict(error='owned_fixture_authorization_required'))
                key=self.headers['Idempotency-Key'];w=connection=''
                try:
                    length=int(self.headers['Content-Length'])
                    if not 0<length<=MAX_BYTES or not 1<=len(key)<=200:raise ValueError('Invalid owned request')
                    value=json.loads(self.rfile.read(length),object_pairs_hook=unique_pairs)
                    if set(value)!={'workspace_id','connection_id','request'}:raise ValueError('Unknown owned request')
                    w=value['workspace_id'];connection=value['connection_id'];binding=next((b for b in cfg['bindings'] if b['workspace_id']==w and b['connection_id']==connection),None)
                    if binding is None:raise ValueError('Foreign owned binding')
                    p=value['request'];cap=capabilities(json.loads(Path(capability_file).read_bytes(),object_pairs_hook=unique_pairs))
                    if self.path==PATHS['capabilities']:
                        if p!={}:raise ValueError('Unknown capability request')
                        return self.signed(200,key,w,connection,dict(capability=cap,observed_at=now(),real_consumer_delivery=False))
                    if self.path==PATHS['inspect']:
                        if not isinstance(p,dict) or set(p)!={'delivery_key','payload_sha256'}:raise ValueError('Unknown receipt query')
                        with sqlite3.connect(database) as db:row=db.execute('SELECT receipt FROM received WHERE adapter=? AND workspace=? AND connection=? AND key=?',(cfg['adapter_id'],w,connection,p['delivery_key'])).fetchone()
                        receipt=json.loads(row[0]) if row else None
                        if receipt and receipt['payload_sha256']!=p['payload_sha256']:return self.signed(409,key,w,connection,dict(state='rejected',receipt=None))
                        return self.signed(200,key,w,connection,dict(state='received' if receipt else 'not_received',receipt=receipt,real_consumer_delivery=False))
                    if not isinstance(p,dict) or set(p)!={'payload','formats','media','capability_version'}:raise ValueError('Unknown delivery request')
                    contracts.definition('common.schema.json','ReplyDeliveryPayload',p['payload'])
                    if p['payload']['visibility']!='public' or not isinstance(p['formats'],list) or not p['formats'] or len(set(p['formats']))!=len(p['formats']) or any(x not in ['text','image','voice'] for x in p['formats']):raise ValueError('Invalid delivery forms')
                    fingerprint=digest(p)
                    with sqlite3.connect(database) as db:
                        db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT fingerprint,receipt FROM received WHERE adapter=? AND workspace=? AND connection=? AND key=?',(cfg['adapter_id'],w,connection,key)).fetchone()
                        if row:
                            if row[0]!=fingerprint:return self.signed(409,key,w,connection,dict(state='rejected',receipt=None))
                            return self.signed(200,key,w,connection,dict(state='received',receipt=json.loads(row[1]),real_consumer_delivery=False))
                        if p['capability_version']!=cap['version'] or any(x not in cap['definition']['formats'] for x in p['formats']):return self.signed(409,key,w,connection,dict(state='rejected',receipt=None))
                        if len(encode(value).encode())>cap['definition']['maximum_bytes'] or not isinstance(p['media'],list) or len(p['media'])>2:raise ValueError('Media bounds')
                        if [v['artifact'] for v in p['media']]!=p['payload']['attachments']:raise ValueError('Media metadata mismatch')
                        actual=[]
                        for media in p['media']:
                            if not isinstance(media,dict) or set(media)!={'artifact','base64'}:raise ValueError('Unknown media')
                            ref=media['artifact'];contracts.definition('common.schema.json','ArtifactRef',ref);raw=base64.b64decode(media['base64'],validate=True)
                            if len(raw)!=ref['byte_length'] or hashlib.sha256(raw).hexdigest()!=ref['version']['sha256']:raise ValueError('Media bytes mismatch')
                            mime=ref['media_type']
                            if mime.startswith('image/'):
                                if 'image' not in p['formats'] or mime not in cap['definition']['image_types'] or len(raw)>2*1024*1024:raise ValueError('Image not supported')
                                with Image.open(io.BytesIO(raw)) as image:
                                    if image.format not in ['PNG','JPEG','WEBP'] or Image.MIME.get(image.format)!=mime or getattr(image,'n_frames',1)!=1 or image.width*image.height>16000000:raise ValueError('Image mismatch')
                                    image.verify()
                            elif mime=='audio/wav':
                                if 'voice' not in p['formats'] or mime not in cap['definition']['voice_types'] or len(raw)>3*1024*1024:raise ValueError('Voice not supported')
                                with wave.open(io.BytesIO(raw),'rb') as audio:
                                    if audio.getcomptype()!='NONE' or audio.getnchannels()!=1 or audio.getsampwidth()!=2 or not 8000<=audio.getframerate()<=48000 or not 0<audio.getnframes()<=audio.getframerate()*90 or len(audio.readframes(audio.getnframes()+1))!=audio.getnframes()*2:raise ValueError('Voice mismatch')
                            else:raise ValueError('Unknown media type')
                            actual.append(dict(version=ref['version'],media_type=mime,byte_length=len(raw)))
                        if sum(v['media_type'].startswith('image/') for v in actual)!=int('image' in p['formats']) or sum(v['media_type']=='audio/wav' for v in actual)!=int('voice' in p['formats']):raise ValueError('Missing requested media')
                        receipt=dict(id=uid(),workspace_id=w,connection_id=connection,delivery_key=key,payload_sha256=digest(p['payload']),request_sha256=fingerprint,conversation_version=p['payload']['conversation_version'],recipient_id=p['payload']['recipient_id'],formats=p['formats'],assets=actual,capability_version=cap['version'],observed_at=now(),state='owned_fixture_received',fixture_only=True,vendor_verified=False,real_consumer_delivery=False)
                        db.execute('INSERT INTO received VALUES(?,?,?,?,?,?,?)',(cfg['adapter_id'],w,connection,key,fingerprint,encode(p),encode(receipt)));db.commit()
                    return self.signed(200,key,w,connection,dict(state='received',receipt=receipt,real_consumer_delivery=False))
                except (OSError,ValueError,TypeError,KeyError,UnicodeError,OverflowError,Failure,wave.Error,EOFError,ValidationError):return self.signed(422,key,w,connection,dict(state='rejected',receipt=None,real_consumer_delivery=False))
        return Handler
    return adapter_server(profile_file,wrap)


def main():
    import argparse
    p=argparse.ArgumentParser(description='Owned loopback multimodal reply fixture, not Zendesk or real delivery');p.add_argument('--profile-file',type=Path,required=True);p.add_argument('--state-dir',type=Path,required=True);p.add_argument('--capability-file',type=Path,required=True);args=p.parse_args();receiver(args.profile_file,args.state_dir,args.capability_file).serve_forever()


if __name__=='__main__':main()
