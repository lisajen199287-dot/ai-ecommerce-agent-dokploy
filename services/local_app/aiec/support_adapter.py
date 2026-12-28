"""Protected, signed owned-loopback fixture transport; never a Zendesk identity."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import time
from urllib.parse import urlsplit
import uuid
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

import httpx

from .store import Failure, encode, uid

PROTOCOL='aiec-support-fixture-v1'
MAX_BYTES=8*1024*1024
MAX_RESPONSE=MAX_BYTES+65536
SIGNATURE=re.compile(r'v1=(\d{10}):([0-9a-f]{64})\Z')


def unique_pairs(values):
    result={}
    for key,value in values:
        if key in result:raise ValueError('Duplicate profile key')
        result[key]=value
    return result


def loopback(value):
    u=urlsplit(value)
    if (u.scheme!='http' or u.hostname!='127.0.0.1' or u.username is not None
            or u.password is not None or u.path or u.query or u.fragment
            or u.port is None or not 1024<=u.port<=65535):
        raise ValueError('Literal owned loopback endpoint required')
    return value


def load_profile(path):
    if path is None:return None
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,'rb') as stream:
            info=os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_size>32768:
                raise ValueError('Protected local profile required')
            value=json.loads(stream.read(32769),object_pairs_hook=unique_pairs)
        if set(value)!={'protocol','adapter_id','base_url','api_base_url','secret','bindings'} or value['protocol']!=PROTOCOL:
            raise ValueError('Unknown local fixture protocol')
        uuid.UUID(value['adapter_id']);loopback(value['base_url']);loopback(value['api_base_url'])
        if value['base_url']==value['api_base_url'] or not isinstance(value['secret'],str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',value['secret']):
            raise ValueError('Invalid fixture endpoint or authentication')
        bindings=value['bindings']
        if not isinstance(bindings,list) or not 1<=len(bindings)<=10:raise ValueError('Invalid fixture bindings')
        for binding in bindings:
            if set(binding)!={'workspace_id','organization_id','connection_id','account_id'}:raise ValueError('Unknown fixture binding')
            for name in ['workspace_id','organization_id','connection_id']:uuid.UUID(binding[name])
            if binding['account_id']!='aiec-owned-fixture:'+binding['connection_id']:raise ValueError('Unbound fixture account')
        if len({b['workspace_id'] for b in bindings})!=len(bindings) or len({b['connection_id'] for b in bindings})!=len(bindings):
            raise ValueError('Duplicate fixture binding')
        return value
    except (OSError,ValueError,TypeError,KeyError,UnicodeError,AttributeError,OverflowError):
        raise Failure(503,'本机测试适配器配置未核验；未读取或披露密钥。','capability_unverified') from None


def descriptor(config):
    if config is None:return None
    return {k:v for k,v in config.items() if k!='secret'}|{'fixture_only':True,'vendor_verified':False,'content_origin':'unverified_upload'}


def sign(config,method,path,raw,stamp=None,key=''):
    stamp=str(int(time.time()) if stamp is None else stamp)
    content=encode([PROTOCOL,config['adapter_id'],stamp,method,path,key,hashlib.sha256(raw).hexdigest()]).encode()
    return 'v1='+stamp+':'+hmac.new(config['secret'].encode(),content,hashlib.sha256).hexdigest()


def authenticate(path,method,raw,headers,profile_file):
    config=load_profile(profile_file)
    if config is None:raise Failure(403,'需要已核验的渠道适配器；运营会话不能代替来源认证。','forbidden')
    supplied=headers.get('X-AIEC-Support-Signature','');match=SIGNATURE.fullmatch(supplied)
    if (not match or abs(time.time()-int(match[1]))>300 or headers.get('Host')!=urlsplit(config['api_base_url']).netloc
            or headers.get('X-AIEC-Support-Adapter')!=config['adapter_id']
            or not hmac.compare_digest(supplied,sign(config,method,path,raw,int(match[1]),key=headers.get('Idempotency-Key','')))):
        raise Failure(403,'本机消息来源签名未核验。','forbidden')
    return config


def initialize(directory,data_dir,port,api_port):
    directory=Path(directory)
    if not all(isinstance(p,int) and 1024<=p<=65535 for p in [port,api_port]) or port==api_port:raise ValueError('Distinct local ports required')
    with sqlite3.connect((Path(data_dir)/'application.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
        workspaces=list(db.execute('SELECT id,org FROM workspaces ORDER BY id'))
    if not 1<=len(workspaces)<=10:raise ValueError('Existing local test workspaces required')
    bindings=[]
    for workspace,organization in workspaces:
        connection=uid();bindings.append(dict(workspace_id=workspace,organization_id=organization,connection_id=connection,account_id='aiec-owned-fixture:'+connection))
    config=dict(protocol=PROTOCOL,adapter_id=uid(),base_url='http://127.0.0.1:'+str(port),api_base_url='http://127.0.0.1:'+str(api_port),secret=secrets.token_urlsafe(32),bindings=bindings)
    directory.mkdir(mode=0o700,parents=True,exist_ok=False);path=directory/'profile.json'
    with open(path,'x',opener=lambda p,flags:os.open(p,flags,0o600)) as stream:stream.write(encode(config))
    load_profile(path)
    return path


def bounded_json(base,path,raw,headers,timeout):
    """No environment proxy, redirect or arbitrary hostname resolution."""
    with httpx.Client(trust_env=False,follow_redirects=False,timeout=timeout) as client:
        with client.stream('POST',base+path,content=raw,headers=headers) as response:
            body=bytearray()
            for chunk in response.iter_bytes():
                body.extend(chunk)
                if len(body)>MAX_RESPONSE:raise ValueError('Oversize fixture response')
            return response.status_code,json.loads(bytes(body),object_pairs_hook=unique_pairs)


def forward(config,workspace,conversation,payload,key):
    path='/v1/workspaces/'+workspace+'/conversations/'+conversation+'/messages:ingest';raw=encode(payload).encode()
    headers={'Content-Type':'application/json','X-AIEC-Local':'1','Idempotency-Key':key,
        'X-AIEC-Support-Adapter':config['adapter_id'],'X-AIEC-Support-Signature':sign(config,'POST',path,raw,key=key)}
    try:
        status,value=bounded_json(config['api_base_url'],path,raw,headers,20)
        if status==200:
            result=value['data'];data=result['data'];c=data['conversation']
            if (result['requirement_id']!='REQ-040' or result['operation_id']!='ingestConversationMessages'
                    or c['workspace_id']!=workspace or c['connection_id']!=payload['connection_id']
                    or any(m['conversation_id']!=conversation for m in c['messages'])):
                raise ValueError('Unbound API result')
            return dict(state='received',public_status=200,result=result,detail='本机接入已提交；内容来源仍未核验。')
        if status in [400,401,403,404,409,413,422]:
            return dict(state='rejected',public_status=status,result=None,detail=value.get('detail','接入被拒绝，原消息未覆盖。'))
        raise ValueError('Unverified API outcome')
    except (httpx.HTTPError,ValueError,KeyError,TypeError):
        return dict(state='unknown',public_status=None,result=None,detail='接入结果未确认；保留原提交标识并重查同一次接入。')


class AdapterClient:
    def __init__(self,profile_file):self.profile_file=profile_file

    def request(self,workspace,conversation,payload,key,expected=None):
        config=load_profile(self.profile_file)
        if config is None:raise Failure(503,'本机测试适配器未配置。','capability_unverified')
        if expected is not None and config!=expected:raise Failure(409,'本机适配器登记已改变，未改发其他实例。','version_conflict')
        raw=encode(dict(workspace_id=workspace,conversation_id=conversation,payload=payload)).encode()
        headers={'Authorization':'Bearer '+config['secret'],'X-AIEC-Support-Fixture':'1',
            'Content-Type':'application/json','Idempotency-Key':key}
        try:
            status,value=bounded_json(config['base_url'],'/v1/fixtures/messages',raw,headers,25)
            if status!=200 or value.get('state') not in ['received','rejected','unknown']:
                raise ValueError('Unverified adapter outcome')
            return value
        except (httpx.HTTPError,ValueError,KeyError,TypeError):
            return dict(state='unknown',public_status=None,result=None,detail='本机适配器连接或回执未确认；原提交内容和标识应保留。')


def adapter_server(profile_file,handler_class=None):
    config=load_profile(profile_file)
    if config is None:raise Failure(503,'需要已登记的本机适配器配置。','capability_unverified')
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass

        def send_json(self,status,value):
            raw=encode(value).encode();self.send_response(status)
            for name,value in [('Content-Type','application/json'),('Content-Length',str(len(raw))),
                    ('Cache-Control','no-store'),('X-Content-Type-Options','nosniff')]:self.send_header(name,value)
            self.end_headers();self.wfile.write(raw)

        def do_POST(self):
            self.connection.settimeout(10)
            if (any(len(self.headers.get_all(n,[]))!=1 for n in ['Host','Authorization','X-AIEC-Support-Fixture','Content-Length','Idempotency-Key'])
                    or self.headers.get('Host')!=urlsplit(config['base_url']).netloc
                    or self.headers.get('Transfer-Encoding') is not None
                    or self.headers.get('X-AIEC-Support-Fixture')!='1'
                    or not hmac.compare_digest(self.headers.get('Authorization',''),'Bearer '+config['secret'])):
                self.send_json(403,dict(error='owned_fixture_authorization_required'));return
            if self.path!='/v1/fixtures/messages':self.send_json(404,dict(error='not_found'));return
            try:
                length=int(self.headers['Content-Length']);key=self.headers['Idempotency-Key']
                if not 0<length<=MAX_BYTES or not 1<=len(key)<=200:raise ValueError('Invalid bounds')
                value=json.loads(self.rfile.read(length),object_pairs_hook=unique_pairs)
                if set(value)!={'workspace_id','conversation_id','payload'}:raise ValueError('Unknown fixture input')
                workspace=value['workspace_id'];conversation=value['conversation_id'];payload=value['payload']
                uuid.UUID(workspace);uuid.UUID(conversation)
                binding=next((b for b in config['bindings'] if b['workspace_id']==workspace),None)
                if binding is None or payload['connection_id']!=binding['connection_id']:raise ValueError('Unbound fixture')
            except (OSError,ValueError,TypeError,KeyError,AttributeError):
                self.send_json(422,dict(error='invalid_owned_fixture_payload'));return
            self.send_json(200,forward(config,workspace,conversation,payload,key))
    server=ThreadingHTTPServer(('127.0.0.1',urlsplit(config['base_url']).port),handler_class(Handler) if handler_class else Handler)
    server.daemon_threads=True;return server


def main():
    import argparse
    p=argparse.ArgumentParser(description='Owned signed loopback fixture adapter; not Zendesk')
    p.add_argument('mode',choices=['init','serve']);p.add_argument('--directory',type=Path)
    p.add_argument('--data-dir',type=Path);p.add_argument('--port',type=int,default=8945)
    p.add_argument('--api-port',type=int,default=8817);p.add_argument('--profile-file',type=Path);args=p.parse_args()
    if args.mode=='init':
        if args.directory is None or args.data_dir is None:p.error('init needs new directory and existing data-dir')
        print(initialize(args.directory,args.data_dir,args.port,args.api_port))
    else:
        if args.profile_file is None:p.error('serve needs existing protected profile-file')
        server=adapter_server(args.profile_file)
        try:server.serve_forever(poll_interval=.2)
        finally:server.server_close()


if __name__=='__main__':main()
