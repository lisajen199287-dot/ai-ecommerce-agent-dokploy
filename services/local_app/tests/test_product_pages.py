"""Real owned HTTPS page -> canonical product -> existing model-job boundaries."""
import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from uuid import uuid4

from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.service import Service
from aiec.product_pages import PageReader, fixture_profile, parse_product, url_parts, MAX_BODY
from aiec.store import Failure, digest
from aiec.selling_points import SellingPoints
from aiec.worker import Worker
from test_selling_points import TextTransportDouble

PRODUCT = dict({'@context':'https://schema.org','@type':'Product'}, name='😀 Fictional mug', sku='0001',
    description='Body material: 304 stainless steel. A folding handle reduces packing space. For adult hikers and campers.',
    material='304 stainless steel', audience={'@type':'Audience','audienceType':'adult hikers and campers'})


def html(product=PRODUCT):
    return ('<!doctype html><script>throw new Error("DO NOT EXECUTE")</script><script type="application/ld+json">'+
        json.dumps(product, ensure_ascii=False)+'</script>').encode('utf-8')


class ProductPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert_temp=tempfile.TemporaryDirectory();cls.cert_dir=Path(cls.cert_temp.name);cls.cert_dir.chmod(0o700)
        cls.ca,cls.key=cls.cert_dir/'ca.pem',cls.cert_dir/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-keyout',str(cls.key),
            '-out',str(cls.ca),'-subj','/CN=localhost','-addext','subjectAltName=IP:127.0.0.1'],
            check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        cls.ca.chmod(0o600);cls.key.chmod(0o600)

    @classmethod
    def tearDownClass(cls):cls.cert_temp.cleanup()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.private=self.root/'private';self.private.mkdir(mode=0o700);self.profile=self.private/'pages.json'
        self.content=html();self.status=200;self.content_type='text/html; charset=utf-8';self.encoding='identity';self.calls=[];self.callback=None;self.length_delta=0
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.calls.append(dict(path=self.path, authorization=self.headers.get('Authorization'), cookie=self.headers.get('Cookie')))
                callback,owner.callback=owner.callback,None
                if callback:callback()
                self.send_response(owner.status);self.send_header('Content-Type',owner.content_type);self.send_header('Content-Encoding',owner.encoding)
                self.send_header('Content-Length',str(len(owner.content)+owner.length_delta))
                if owner.status==302:self.send_header('Location','https://127.0.0.1/admin')
                self.end_headers()
                try:self.wfile.write(owner.content)
                except (BrokenPipeError,ConnectionResetError,ssl.SSLError):pass
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.daemon_threads=True
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(self.ca,self.key)
        self.server.socket=context.wrap_socket(self.server.socket,server_side=True)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='https://127.0.0.1:'+str(self.server.server_port)+'/product?id=0001'
        self.config=dict(profile='product-page-fixture-v1',urls=[self.url],ca_file=str(self.ca));self.save()
        self.configured=patch('aiec.api.TextRunner.configured',return_value=True);self.configured.start();self.addCleanup(self.configured.stop)
        self.app=create_app(self.root/'data',product_page_profile=self.profile)
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.workspace,self.other=[w['id'] for w in session['workspaces']];self.local='/local/workspaces/'+self.workspace+'/selling-points';self.base='/v1/workspaces/'+self.workspace
        self.payload=dict(url=self.url,confirmed_public_or_fictional=True,expected_version=None)

    def save(self):self.profile.write_text(json.dumps(self.config));self.profile.chmod(0o600)
    def tearDown(self):self.client.close();self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup()
    def collect(self,payload=None,status=200,key=None,local=None):
        response=self.client.post((local or self.local)+'/url-products',json=payload or self.payload,headers={'Idempotency-Key':key or str(uuid4())})
        self.assertEqual(response.status_code,status,response.text);return response.json().get('data',response.json())
    def count(self):
        with self.app.state.store.connection() as db:return db.execute('SELECT count(*) FROM objects').fetchone()[0]

    def test_real_tls_page_snapshot_product_and_existing_async_model_chain(self):
        value=self.collect();product=value['product'];self.assertEqual(product['title'],PRODUCT['name']);self.assertEqual(product['identity']['sku'],'0001')
        self.assertEqual(product['page_receipt']['response_sha256'],digest(self.content));self.assertTrue(product['page_receipt']['tls_verified'])
        self.assertEqual(self.calls,[dict(path='/product?id=0001',authorization=None,cookie=None)])
        raw=self.client.get(self.base+'/artifacts/'+product['source_version']['id']+'/content');self.assertEqual(raw.content,self.content)
        self.assertEqual(raw.headers['content-type'],'application/octet-stream');self.assertIn('attachment',raw.headers['content-disposition'])
        setup=self.client.get(self.local+'/setup').json()['data']
        payload=dict(product_version=product['version'],model_version=setup['model_version'],details_artifact=None,product_url=self.url,purpose='analytics',calculation_mode='evaluation')
        response=self.client.post(self.base+'/products/selling-points:extract',json=payload,headers={'Idempotency-Key':'extract-page'});self.assertEqual(response.status_code,202,response.text);job=response.json()['data']
        Worker(self.app.state.store,text_runner=TextTransportDouble()).run_once()
        result=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result.status_code,200,result.text)
        points=result.json()['data']['data']['selling_points'];self.assertEqual(len(points),3)
        inputs=result.json()['data']['data']['provenance']['inputs'];observed=next(v for v in inputs if v['version']==product['details_artifact']['version'])
        self.assertEqual(observed['evidence_type'],'web_observation');self.assertEqual(observed['external']['external_id'],self.url)
        self.assertEqual(observed['origin'],'fictional')

    def test_idempotent_replay_does_not_fetch_and_key_conflict_does_not_fetch(self):
        first=self.collect(key='fixed');n=self.count();self.assertEqual(self.collect(key='fixed'),first)
        self.collect(dict(self.payload,url=self.url+'x'),409,key='fixed');self.assertEqual(len(self.calls),1);self.assertEqual(self.count(),n)

    def test_same_bytes_reuse_current_and_changed_page_requires_exact_current_version(self):
        old=self.collect();self.assertEqual(self.collect()['product']['version'],old['product']['version']);n=self.count()
        self.content=html(dict(PRODUCT,material='Fictional changed material'));self.collect(status=409);self.assertEqual(self.count(),n)
        new=self.collect(dict(self.payload,expected_version=old['product']['version']));self.assertEqual(new['head']['revision'],2)
        self.collect(dict(self.payload,expected_version=old['product']['version']),status=200) # Identical bytes do not replace current work.
        self.content=html(dict(PRODUCT,material='Another fictional change'));self.collect(dict(self.payload,expected_version=old['product']['version']),409)
        fixed=self.client.get(self.local+'/products/versions/'+old['product']['version']['id']).json()['data'];self.assertEqual(fixed['product'],old['product']);self.assertEqual(fixed['head'],new['head'])

    def test_revoked_source_hides_product_raw_details_and_cached_command(self):
        value=self.collect(key='fixed');ref=value['product']['source_version']
        with self.app.state.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('production_api',ref['id']))
        self.collect(status=403,key='fixed');self.assertEqual(len(self.calls),1)
        self.assertEqual(self.client.get(self.local+'/products/'+value['head']['product_id']).status_code,403)
        self.assertEqual(self.client.get(self.base+'/artifacts/'+ref['id']+'/content').status_code,403)

    def test_permission_revoked_during_actual_http_prevents_all_publication(self):
        n=self.count()
        def revoke():
            with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.callback=revoke;self.collect(status=404);self.assertEqual(self.count(),n)

    def test_confirmation_cross_space_and_credential_url_fail_before_network(self):
        self.collect(dict(self.payload,confirmed_public_or_fictional=False),403)
        # Both fixture workspaces may use public pages, but ownership never crosses workspace object boundaries.
        self.collect(dict(self.payload,url='https://name:password@example.com/product'),422)
        self.assertEqual(self.calls,[])
        value=self.collect()
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)+'/products/'+value['head']['product_id']).status_code,404)
        self.assertEqual(self.client.get(self.base.replace(self.workspace,self.other)+'/artifacts/'+value['product']['source_version']['id']+'/content').status_code,404)

    def test_redirect_auth_encoding_and_size_fail_without_partial_objects(self):
        n=self.count()
        for status,content_type,encoding,content,expected in [(302,'text/html','identity',html(),502),(401,'text/html','identity',html(),403),
                (429,'text/html','identity',html(),429),(200,'application/json','identity',html(),502),
                (200,'text/html','gzip',html(),502),(200,'text/html','identity',b'x'*(MAX_BODY+1),413)]:
            self.status,self.content_type,self.encoding,self.content=status,content_type,encoding,content
            self.collect(status=expected);self.assertEqual(self.count(),n)
        self.assertEqual(len(self.calls),6)

    def test_parse_ambiguity_duplicate_keys_missing_details_and_nonfinite_are_rejected(self):
        for body in [html([PRODUCT,PRODUCT]),html(dict(PRODUCT,description='')),html(dict(PRODUCT,description='x'*12001)),
                html(dict(PRODUCT,**{'@context':'https://unresolved.example/context'})),b'<script type="application/ld+json">{"name":"x","name":"y"}</script>',
                b'<script type="application/ld+json">NaN</script>',b'\xff',b'<script type="application/ld+json">{}']:
            with self.subTest(body=body[:80]),self.assertRaises(Failure):parse_product(body)

    def test_graph_and_explicit_schema_type_preserve_unicode_numeric_spelling_and_properties(self):
        data={'@context':'https://schema.org','@graph':[{'@type':'WebPage'},dict(PRODUCT,sku='900719925474099312345',additionalProperty=[dict(name='容量',value='12.300')])]}
        value=parse_product(html(data));self.assertEqual(value['fields']['sku'],'900719925474099312345');self.assertIn('容量: 12.300',value['details'])
        self.assertEqual(value['pointer'],'/scripts/0/@graph/1')
        self.assertEqual(parse_product(html(dict(PRODUCT,**{'@context':None,'@type':'https://schema.org/Product'})))['title'],PRODUCT['name'])

    def test_private_mixed_dns_multicast_and_unregistered_local_targets_never_connect(self):
        reader=PageReader()
        for addresses in [['127.0.0.1'],['169.254.169.254'],['::1'],['8.8.8.8','10.0.0.1'],['224.0.0.1'],['::ffff:127.0.0.1']]:
            resolved=[(socket.AF_INET6 if ':' in ip else socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,443)) for ip in addresses]
            with self.subTest(addresses=addresses),patch('aiec.product_pages.socket.getaddrinfo',return_value=resolved),patch('aiec.product_pages.socket.socket') as connect:
                with self.assertRaises(Failure) as failure:reader.read('https://example.com/product',lambda:None)
                self.assertEqual(failure.exception.status,403);connect.assert_not_called()

    def test_operator_fixture_changes_and_unprotected_files_fail_closed(self):
        reader=PageReader(self.profile);self.config['urls']=[self.url+'other'];self.save()
        with self.assertRaises(Failure) as failure:reader.read(self.url,lambda:None)
        self.assertEqual(failure.exception.status,409);self.profile.chmod(0o644)
        with self.assertRaises(Failure):fixture_profile(self.profile)
        for url in ['http://example.com','https://example.com/#fragment','https://example.com/\n','https://example.com:bad',None]:
            with self.assertRaises(Failure):url_parts(url)

    def test_failed_atomic_write_leaves_no_page_artifacts_or_product(self):
        n=self.count()
        original=SellingPoints.artifact;calls=[]
        def fail_second(owner,*args,**kwargs):
            calls.append(True)
            if len(calls)==2:raise Failure(413,'Explicit store limit after raw page insert')
            return original(owner,*args,**kwargs)
        with patch('aiec.selling_points.SellingPoints.artifact',new=fail_second):
            self.collect(status=413)
        self.assertEqual(len(calls),2)
        self.assertEqual(self.count(),n)

    def test_incomplete_response_is_not_accepted_even_with_complete_product_json(self):
        n=self.count();self.length_delta=10;self.collect(status=502);self.assertEqual(self.count(),n)

    def test_long_url_has_full_receipt_and_bounded_schema_valid_external_reference(self):
        self.url+='&variant='+'a'*600;self.config['urls']=[self.url];self.save()
        self.client.close();self.app=create_app(self.root/'data',product_page_profile=self.profile)
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        self.client.headers['Authorization']='Bearer '+self.client.post('/local/session').json()['token'];self.payload['url']=self.url
        value=self.collect();self.assertEqual(value['product']['page_receipt']['url'],self.url)
        with self.app.state.store.connection() as db:
            provenance=Service(self.app.state.store,Contracts()).provenance(db,self.workspace,[value['product']['source_version']])
        source=provenance['inputs'][0];Contracts().definition('common.schema.json','SourceRef',source)
        self.assertEqual(source['external']['external_id'],'url-sha256:'+digest(self.url))

    def test_restart_preserves_original_url_product_and_no_new_network_calls(self):
        value=self.collect();restored=create_app(self.root/'data',product_page_profile=self.profile)
        with TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers)) as client:
            response=client.get(self.local+'/products/'+value['head']['product_id']);self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['data'],value)
        self.assertEqual(len(self.calls),1)
