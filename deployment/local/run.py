#!/usr/bin/env python3
"""Run a verified local candidate with a fixed static root and loopback upstream."""
import argparse
import fcntl
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.parse import unquote, urlsplit

MAX_BODY=12_000_000+65536
HOP={'connection','keep-alive','proxy-authenticate','proxy-authorization','te','trailer','transfer-encoding','upgrade','host','origin','content-length'}


def verify(root):
    manifest=json.loads((root/'candidate-manifest.json').read_text())
    for name,item in manifest['files'].items():
        original=root/name;path=original.resolve()
        if not path.is_relative_to(root.resolve()) or not path.is_file() or original.is_symlink():raise ValueError('Candidate file path is invalid: '+name)
        if path.stat().st_size!=item['bytes'] or hashlib.sha256(path.read_bytes()).hexdigest()!=item['sha256']:raise ValueError('Candidate file differs: '+name)
    return manifest


class Gateway(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,address,static_root,api_port,source_commit):
        self.static_root=Path(static_root).resolve();self.api_port=api_port;self.source_commit=source_commit
        super().__init__(address,Handler)


class Handler(BaseHTTPRequestHandler):
    server_version='AIEC'
    sys_version=''
    def log_message(self,*args):pass

    def reply(self,status,value,kind='application/json'):
        content=json.dumps(value,ensure_ascii=False).encode() if isinstance(value,dict) else value
        self.send_response(status);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(content)));self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff');self.end_headers()
        if self.command!='HEAD':self.wfile.write(content)

    def handle_request(self):
        self.connection.settimeout(30)
        port=self.server.server_port;hosts=[f'127.0.0.1:{port}',f'localhost:{port}'];origins=['http://'+h for h in hosts]
        if len(self.headers.get_all('Host',[]))!=1 or self.headers['Host'].lower() not in hosts:
            return self.reply(403,dict(detail='候选服务仅接受当前本机端口。'))
        origin=self.headers.get_all('Origin',[])
        if len(origin)>1 or origin and origin[0] not in origins:return self.reply(403,dict(detail='请求来源与当前候选服务不一致。'))
        parsed=urlsplit(self.path)
        if parsed.scheme or parsed.netloc:return self.reply(400,dict(detail='不接受绝对请求地址。'))
        path=unquote(parsed.path)
        if '\x00' in path or '\\' in path or '..' in path.split('/'):return self.reply(403,dict(detail='文件路径不可访问。'))
        if path=='/_candidate/health' and self.command in ['GET','HEAD']:
            return self.reply(200,dict(mode='loopback_local_test',source_commit=self.server.source_commit))
        if parsed.path.startswith('/__aiec/'):
            return self.proxy(parsed.path[len('/__aiec'):]+('?' + parsed.query if parsed.query else ''))
        if self.command not in ['GET','HEAD']:return self.reply(405,dict(detail='静态文件只支持读取。'))
        target=(self.server.static_root/('index.html' if path=='/' else path.lstrip('/'))).resolve()
        if not target.is_relative_to(self.server.static_root) or not target.is_file():return self.reply(404,dict(detail='候选文件不存在。'))
        content=target.read_bytes();kind=mimetypes.guess_type(target.name)[0] or 'application/octet-stream'
        self.send_response(200);self.send_header('Content-Type',kind);self.send_header('Content-Length',str(len(content)));self.send_header('X-Content-Type-Options','nosniff');self.send_header('Referrer-Policy','no-referrer');self.send_header('Cache-Control','no-store' if target.name=='index.html' else 'public,max-age=31536000,immutable');self.end_headers()
        if self.command!='HEAD':self.wfile.write(content)

    def proxy(self,path):
        if self.headers.get_all('X-AIEC-Local',[])!=['1']:return self.reply(403,dict(detail='需要本地工作台请求标识。'))
        if self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))>1:return self.reply(400,dict(detail='需要单一明确的请求长度。'))
        try:
            raw_length=self.headers.get('Content-Length','0')
            if not raw_length.isascii() or not raw_length.isdecimal():raise ValueError()
            length=int(raw_length)
            if not 0<=length<=MAX_BODY:return self.reply(413,dict(detail='请求超过本机候选上限。'))
        except ValueError:return self.reply(400,dict(detail='请求长度无效。'))
        try:content=self.rfile.read(length)
        except TimeoutError:return self.reply(408,dict(detail='请求内容读取超时。'))
        if len(content)!=length:return self.reply(400,dict(detail='请求内容不完整。'))
        # Host and Origin have already been validated for this gateway. The
        # upstream is operator-fixed loopback, not a URL supplied by a caller.
        headers={k:v for k,v in self.headers.items() if k.lower() not in HOP};headers['Content-Length']=str(length)
        connection=http.client.HTTPConnection('127.0.0.1',self.server.api_port,timeout=120)
        sent=False
        try:
            connection.request(self.command,path,body=content,headers=headers);response=connection.getresponse();self.send_response(response.status)
            for key,value in response.getheaders():
                if key.lower() not in HOP|{'server','date'}:self.send_header(key,value)
            if response.getheader('Content-Length') is not None:self.send_header('Content-Length',response.getheader('Content-Length'))
            self.end_headers();sent=True
            if self.command!='HEAD':
                while chunk:=response.read(65536):self.wfile.write(chunk)
        except (OSError,http.client.HTTPException):
            if not sent:self.reply(502,dict(detail='候选API未连接；原输入保留。'))
        finally:connection.close()

    do_GET=handle_request
    do_HEAD=handle_request
    do_POST=handle_request
    do_PUT=handle_request
    do_PATCH=handle_request
    do_DELETE=handle_request


def write_private(path,value):
    temp=path.with_suffix('.tmp');temp.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n');temp.chmod(0o600);os.replace(temp,path)


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--data-dir',type=Path,required=True);parser.add_argument('--python',type=Path,default=Path(sys.executable));parser.add_argument('--ui-port',type=int,default=5175);parser.add_argument('--api-port',type=int,default=8787);parser.add_argument('--restore-from',type=Path);parser.add_argument('--forecast-python',type=Path);parser.add_argument('--image-python',type=Path);parser.add_argument('--image-assets-dir',type=Path);parser.add_argument('--shopify-credentials-file',type=Path);parser.add_argument('--emotion-python',type=Path);parser.add_argument('--emotion-assets-dir',type=Path);parser.add_argument('--meaning-python',type=Path);parser.add_argument('--meaning-assets-dir',type=Path);parser.add_argument('--intent-python',type=Path);parser.add_argument('--intent-assets-dir',type=Path);parser.add_argument('--entity-python',type=Path);parser.add_argument('--entity-assets-dir',type=Path);parser.add_argument('--review-python',type=Path);parser.add_argument('--review-assets-dir',type=Path);parser.add_argument('--content-python',type=Path);parser.add_argument('--content-assets-dir',type=Path);parser.add_argument('--text-python',type=Path);parser.add_argument('--text-assets-dir',type=Path);parser.add_argument('--creative-font-assets-dir',type=Path)
    parser.add_argument('--api-profile-file',type=Path,action='append',default=[])
    parser.add_argument('--mysql-profile-file',type=Path,action='append',default=[])
    parser.add_argument('--scenario-receiver-profile',type=Path)
    parser.add_argument('--notification-receiver-profile',type=Path)
    parser.add_argument('--risk-news-fixture-profile',type=Path)
    parser.add_argument('--support-adapter-profile',type=Path)
    parser.add_argument('--product-page-fixture-profile',type=Path)
    parser.add_argument('--speech-python',type=Path);parser.add_argument('--speech-library',type=Path);parser.add_argument('--speech-data-dir',type=Path)
    parser.add_argument('--package-authority-profile',type=Path,help='Operator-only protected source export approval records')
    args=parser.parse_args()
    if not all(1<=p<=65535 for p in [args.ui_port,args.api_port]) or args.ui_port==args.api_port:parser.error('Two different valid loopback ports are required')
    root=Path(__file__).resolve().parents[2];manifest=verify(root);data=args.data_dir.resolve()
    if data==root or data.is_relative_to(root):parser.error('Keep mutable data outside the immutable candidate directory')
    data.mkdir(mode=0o700,parents=True,exist_ok=True)
    if data.stat().st_mode&0o077:parser.error('Use a private data directory with mode0700; existing permissions were not changed')
    lock_path=data/'.candidate.lock';lock=lock_path.open('a');lock_path.chmod(0o600)
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:parser.error('A candidate currently holds this data-directory lock')
    marker=data/'candidate-runtime.json';database=data/'application.sqlite3'
    if args.restore_from:
        if database.exists():parser.error('Restore requires a fresh destination; existing data was not overwritten')
        with sqlite3.connect(args.restore_from.resolve().as_uri()+'?mode=ro',uri=True) as source,sqlite3.connect(database) as target:
            if source.execute('PRAGMA quick_check').fetchone()[0]!='ok':parser.error('Backup failed SQLite quick_check')
            source.backup(target)
    elif database.exists() and not marker.exists():parser.error('Existing data has no candidate marker; back it up and explicitly restore to a fresh directory')
    environment=dict(os.environ,PYTHONPATH=str(root/'services/local_app'),PYTHONNOUSERSITE='1',PYTHONUNBUFFERED='1');processes=[];server=None;stopped=threading.Event();log=(data/'candidate-processes.log').open('ab')
    def stop(*_):stopped.set()
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    try:
        for port in [args.ui_port,args.api_port]:
            with socket.socket() as probe:
                probe.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
                probe.bind(('127.0.0.1',port))
        api=[str(args.python.absolute()),'-m','aiec','api','--data-dir',str(data),'--port',str(args.api_port)]
        for flag in ['forecast_python','image_python','image_assets_dir','emotion_python','emotion_assets_dir','meaning_python','meaning_assets_dir','intent_python','intent_assets_dir','entity_python','entity_assets_dir','review_python','review_assets_dir','content_python','content_assets_dir','text_python','text_assets_dir','speech_python','speech_library','speech_data_dir','creative_font_assets_dir','shopify_credentials_file','scenario_receiver_profile','notification_receiver_profile','risk_news_fixture_profile','support_adapter_profile','package_authority_profile']:
            value=getattr(args,flag)
            if value:api+=['--'+flag.replace('_','-'),str(value.absolute())]
        for path in args.api_profile_file:api+=['--api-profile-file',str(path.absolute())]
        for path in args.mysql_profile_file:api+=['--mysql-profile-file',str(path.absolute())]
        if args.product_page_fixture_profile:api+=['--product-page-fixture-profile',str(args.product_page_fixture_profile.absolute())]
        processes.append(subprocess.Popen(api,cwd=root,env=environment,stdin=subprocess.DEVNULL,stdout=log,stderr=log))
        until=time.monotonic()+20
        while time.monotonic()<until:
            if processes[0].poll() is not None:raise RuntimeError('Candidate API exited before readiness; inspect the private process log')
            try:
                c=http.client.HTTPConnection('127.0.0.1',args.api_port,timeout=1);c.request('GET','/local/session',headers={'X-AIEC-Local':'1'});r=c.getresponse();ready=r.status==405;r.read();c.close()
                if ready:break
            except OSError:pass
            if stopped.wait(.1):raise RuntimeError('Stopped during startup')
        else:raise RuntimeError('Candidate API did not become ready')
        worker=[str(args.python.absolute()),'-m','aiec','worker','--data-dir',str(data)]
        for flag in ['forecast_python','image_python','image_assets_dir','emotion_python','emotion_assets_dir','meaning_python','meaning_assets_dir','intent_python','intent_assets_dir','entity_python','entity_assets_dir','review_python','review_assets_dir','content_python','content_assets_dir','text_python','text_assets_dir','speech_python','speech_library','speech_data_dir','creative_font_assets_dir','scenario_receiver_profile','notification_receiver_profile','risk_news_fixture_profile','product_page_fixture_profile','support_adapter_profile','package_authority_profile']:
            value=getattr(args,flag)
            if value:worker+=['--'+flag.replace('_','-'),str(value.absolute())]
        processes.append(subprocess.Popen(worker,cwd=root,env=environment,stdin=subprocess.DEVNULL,stdout=log,stderr=log))
        server=Gateway(('127.0.0.1',args.ui_port),root/'apps/design-workbench/dist',args.api_port,manifest['source_commit']);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        record=dict(source_commit=manifest['source_commit'],supervisor_pid=os.getpid(),api_pid=processes[0].pid,worker_pid=processes[1].pid,ui_url=f'http://127.0.0.1:{args.ui_port}',api_url=f'http://127.0.0.1:{args.api_port}',mode='loopback_local_test',started_at_unix=time.time())
        write_private(marker,record);print(json.dumps(record),flush=True)
        while not stopped.wait(.3):
            if any(p.poll() is not None for p in processes):raise RuntimeError('A candidate child exited; stopping the owned candidate')
    finally:
        if server:server.shutdown();server.server_close()
        for process in reversed(processes):
            if process.poll() is None:process.terminate()
        for process in reversed(processes):
            waiting_since=time.monotonic();reported=False
            while process.poll() is None:
                try:process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    if not reported and time.monotonic()-waiting_since>150:
                        print(json.dumps(dict(state='draining_owned_child',pid=process.pid)),flush=True);reported=True
        if database.exists():database.chmod(0o600)
        log.close();lock.close()


if __name__=='__main__':main()
