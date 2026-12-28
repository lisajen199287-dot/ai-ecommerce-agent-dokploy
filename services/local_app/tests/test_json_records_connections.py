"""Real local TLS source -> application commands -> independent worker -> fixed dataset."""
import copy
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import tempfile
import threading
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.contracts import Contracts
from jsonschema.exceptions import ValidationError
from aiec.json_records import JsonRecordsReader, profile, PROFILE, MAX_BODY
from aiec.store import Failure
from aiec.worker import Worker


class JsonRecordsConnectionsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cert_temp = tempfile.TemporaryDirectory();cls.cert_dir = Path(cls.cert_temp.name)
        cls.cert_dir.chmod(0o700);cls.ca = cls.cert_dir/'ca.pem';key = cls.cert_dir/'key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1',
            '-keyout',str(key),'-out',str(cls.ca),'-subj','/CN=localhost',
            '-addext','subjectAltName=IP:127.0.0.1'],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        key.chmod(0o600);cls.ca.chmod(0o600)

    @classmethod
    def tearDownClass(cls):
        cls.cert_temp.cleanup()

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        private=self.root/'private';private.mkdir(mode=0o700);self.path=private/'api.json'
        self.source_body=br'[{"id":900719925474099312345,"title":"Fictional cup","price":12.300,"available":true,"note":null},{"id":"0002","title":"Quoted \"cup\"","price":"0.00","available":false,"note":"line\nnext"}]'
        self.source_status=200;self.source_type='application/json';self.calls=[];self.callback=None;self.expected_auth='Bearer FICTIONAL-TEST-TOKEN-12345'
        owner=self
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.calls.append(self.path)
                if owner.expected_auth and self.headers.get('Authorization') != owner.expected_auth:
                    self.send_response(401);self.end_headers();return
                callback,owner.callback=owner.callback,None
                if callback:callback()
                self.send_response(owner.source_status)
                self.send_header('Content-Type',owner.source_type)
                if owner.source_status==302:self.send_header('Location','https://example.invalid/do-not-follow')
                self.end_headers()
                try:self.wfile.write(owner.source_body)
                except (BrokenPipeError,ConnectionResetError,ssl.SSLError):pass
            def log_message(self,*args):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler);self.server.daemon_threads=True
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(self.ca,self.cert_dir/'key.pem')
        self.server.socket=context.wrap_socket(self.server.socket,server_side=True)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.config=dict(profile=PROFILE,name='明确虚构API商品',base_url='https://127.0.0.1:'+str(self.server.server_port),
            resource_path='/records',authentication='credential_binding',bearer_token='FICTIONAL-TEST-TOKEN-12345',
            ca_file=str(self.ca),account=dict(platform='http',account_id='local-api',resource_type='dataset',external_id='products'),
            dataset_kind='product',selector=None,fields=[dict(source_field=k,target=dict(id=k,label=k,
                type='identifier' if k=='id' else 'text',required=k=='id')) for k in ['id','title','price','available','note']],
            identity_fields=['id'],origin='fictional',evaluation_only=True)
        self.save_profile()
        self.app=create_app(self.root/'data',api_profiles=[self.path])
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.workspace,self.other=[w['id'] for w in session['workspaces']];self.base='/v1/workspaces/'+self.workspace
        self.local='/local/workspaces/'+self.workspace+'/api-sources';self.identifier=str(uuid4());self.counter=0
        self.setup=self.state()['items'][0];self.worker=Worker(self.app.state.store)

    def save_profile(self):
        self.path.write_text(json.dumps(self.config));self.path.chmod(0o600)

    def tearDown(self):
        self.client.close();self.server.shutdown();self.server.server_close();self.thread.join(2);self.temp.cleanup()

    def state(self):
        r=self.client.get(self.local);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def command(self,path,payload,code=200,method='post',key=None,base=None):
        self.counter+=1;r=getattr(self.client,method)((base or self.base)+path,json=payload,
            headers={'Idempotency-Key':key or 'api-records-'+str(self.counter)})
        self.assertEqual(r.status_code,code,r.text);return r.json().get('data',r.json())

    def configure(self,payload=None):
        return self.command('/connections/'+self.identifier,payload or self.setup['profile'],method='put')['data']['connection']

    def probe(self,revision=1):
        return self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=revision,required_capabilities=['read_records']),202)

    def result(self,job):
        r=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def verified(self):
        self.configure();job=self.probe();self.assertTrue(self.worker.run_once());return self.result(job)['connection']

    def read(self,connection,maximum=500):
        return self.command('/datasets',dict(name='API固定测试资料',dataset_kind='product',source=dict(mode='connection',
            connection_id=self.identifier,expected_connection_revision=connection['revision'],resource_key='records',window=None),
            mapping_version=self.setup['profile']['mapping_version'],purpose='analytics',maximum_records=maximum),202)

    def job(self,job):
        return self.client.get(self.base+'/jobs/'+job['id']).json()['data']

    def test_real_tls_probe_read_exact_cells_provenance_and_restore(self):
        connection=self.verified();self.assertEqual(connection['capabilities'][0]['name'],'read_records')
        job=self.read(connection);self.worker.run_once();snapshot=self.result(job)['snapshot'];ref=snapshot['version']
        self.assertEqual(snapshot['accepted_count']['value'],2)
        records=self.client.get(self.base+'/datasets/'+ref['id']+'/records?purpose=analytics&limit=100').json()['data']['items']
        cells=[{v['field_id']:v['cell'] for v in r['cells']} for r in records]
        self.assertEqual(cells[0]['id']['value'],'900719925474099312345');self.assertEqual(cells[1]['id']['value'],'0002')
        self.assertEqual(cells[0]['price']['value'],'12.300');self.assertEqual(cells[0]['available']['value'],'true')
        self.assertEqual(cells[0]['note']['state'],'unknown');self.assertEqual(cells[1]['note']['value'],'line\nnext')
        self.assertEqual(snapshot['provenance']['inputs'][0]['origin'],'fictional')
        self.assertEqual(snapshot['provenance']['inputs'][0]['evidence_type'],'api_response')
        for patch in [dict(environment='production'),dict(capabilities=[dict(connection['capabilities'][0],name='read_products')])]:
            with self.assertRaises(ValidationError):Contracts().definition('common.schema.json','Connection',{**connection,**patch})
        state=self.state();self.assertEqual(state['items'][0]['latest_dataset']['version'],ref)
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)).json()['data']['items'],[])
        with self.app.state.store.connection() as db:
            public=''.join(str(dict(v)) for v in db.execute('SELECT * FROM objects'))+''.join(str(dict(v)) for v in db.execute('SELECT * FROM jobs'))
        self.assertNotIn('FICTIONAL-TEST-TOKEN',public);self.assertNotIn(str(self.path),public);self.assertNotIn(str(self.ca),public)
        self.assertIn(hashlib.sha256(self.source_body).hexdigest(),public)
        restored=create_app(self.root/'data',api_profiles=[self.path]);client=TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(client.get(self.local).json()['data'],state);client.close()

    def test_bad_credentials_are_terminal_without_publication(self):
        self.configure();self.config['bearer_token']='FICTIONAL-WRONG-TOKEN-12345';self.save_profile()
        job=self.probe();self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed')
        self.assertIn('凭据',self.job(job)['problems'][0]['detail']);self.assertIsNone(self.state()['items'][0]['latest_dataset'])

    def test_source_fields_mismatch_preserves_saved_version(self):
        connection=self.verified();first=self.read(connection);self.worker.run_once();saved=self.result(first)['snapshot']['version']
        self.source_body=b'[{"id":"3","unexpected":"field"}]';current=self.state()['items'][0]['connection'];job=self.read(current);self.worker.run_once()
        self.assertEqual(self.job(job)['state'],'failed');self.assertIn('字段',self.job(job)['problems'][0]['detail'])
        self.assertEqual(self.state()['items'][0]['latest_dataset']['version'],saved)

    def test_redirect_bad_media_duplicate_keys_nested_and_oversize_fail(self):
        for body,status,kind in [(b'[]',302,'application/json'),(b'[]',200,'text/plain'),
                (b'[{"id":1,"id":2}]',200,'application/json'),(b'[{"id":NaN}]',200,'application/json'),
                (json.dumps([{**{k:'x' for k in ['id','title','price','available','note']},'note':{}}]).encode(),200,'application/json'),
                (b' '*(MAX_BODY+1),200,'application/json')]:
            with self.subTest(status=status,kind=kind,size=len(body)):
                self.source_body=body;self.source_status=status;self.source_type=kind
                private,public=profile(self.path)
                with self.assertRaises(Failure):JsonRecordsReader().read(self.path,500,lambda:None,public)
        self.assertEqual(len(self.calls),6)

    def test_limit_is_complete_and_does_not_publish_prefix(self):
        connection=self.verified();job=self.read(connection,maximum=1);self.worker.run_once()
        self.assertEqual(self.job(job)['state'],'failed');self.assertIsNone(self.state()['items'][0]['latest_dataset'])

    def test_wrong_target_scope_and_workspace_never_contact_source(self):
        bad=copy.deepcopy(self.setup['profile']);bad['source']['resource_path']='/other'
        self.command('/connections/'+self.identifier,bad,403,method='put')
        self.command('/connections/'+self.identifier,self.setup['profile'],404,method='put',base='/v1/workspaces/'+self.other)
        self.configure();self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_customers']),403)
        self.assertEqual(self.calls,[])

    def test_revision_change_before_execution_rejects_old_job(self):
        self.configure();job=self.probe();changed=copy.deepcopy(self.state()['items'][0]['profile']);changed['name']='新的连接名'
        self.configure(changed);self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed');self.assertEqual(self.calls,[])

    def test_member_revoked_during_real_request_cannot_publish(self):
        self.configure();job=self.probe()
        def revoke():
            with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.callback=revoke;self.worker.run_once()
        with self.app.state.store.connection() as db:
            self.assertEqual(json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])['state'],'failed')
            self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)

    def test_profile_mutation_or_unsafe_mode_blocks_new_reads(self):
        self.configure();self.config['resource_path']='/changed';self.save_profile()
        self.assertEqual(self.state()['items'][0]['profile']['source']['resource_path'],'/records')
        self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_records']),409)
        self.config['resource_path']='/records';self.save_profile();self.path.chmod(0o644)
        self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_records']),503)
        self.assertEqual(self.state()['items'][0]['connection']['revision'],1);self.assertEqual(self.calls,[])

    def test_authentication_echo_is_not_saved_even_when_json_escaped(self):
        self.configure();self.source_body=br'[{"id":"1","title":"FICTIONAL-TEST-TOKEN-1234\u0035","price":"0","available":true,"note":null}]'
        job=self.probe();self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)

    def test_cancel_during_response_retains_no_partial_observation_then_retry(self):
        self.configure();job=self.probe()
        def cancel():
            self.command('/jobs/'+job['id']+':cancel',{'expected_revision':self.job(job)['revision']})
        self.callback=cancel;self.worker.run_once();self.assertEqual(self.job(job)['state'],'cancelled')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)
        retry=self.command('/jobs/'+job['id']+':retry',dict(expected_revision=self.job(job)['revision']))
        self.worker.run_once();self.assertEqual(self.job(retry)['state'],'succeeded');self.assertEqual(retry['retry_of'],job['id'])

    def test_field_mapping_change_is_explicit_and_checked_before_network(self):
        rule=self.command('/business-policies',dict(name='错误映射',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='product',
            fields=[dict(source_field='missing',target=dict(id='id',label='ID',type='identifier',required=True))],identity_fields=['id'])))
        bad=copy.deepcopy(self.setup['profile']);bad['mapping_version']=rule['definition']['version']
        self.command('/connections/'+self.identifier,bad,422,method='put');self.assertEqual(self.calls,[])

    def test_invalid_source_definitions_are_rejected(self):
        for patch in [dict(base_url='http://127.0.0.1'),dict(base_url='https://user:pass@example.com'),
                dict(resource_path='//elsewhere.test/'),dict(resource_path='/path\r\nInjected: value'),
                dict(origin='production_api'),dict(authentication='none')]:
            with self.subTest(patch=patch):
                self.config.update(patch);self.save_profile()
                with self.assertRaises(Failure):profile(self.path)
                # Each mutation starts from the original registered public profile.
                self.config=json.loads(self.path.read_text());self.config.update(base_url='https://127.0.0.1:'+str(self.server.server_port),
                    resource_path='/records',origin='fictional',authentication='credential_binding')

    def test_no_auth_single_array_selector_and_no_ignored_pagination(self):
        self.expected_auth=None;configuration=copy.deepcopy(self.config);configuration['authentication']='none'
        del configuration['bearer_token'];configuration['selector']='rows';path=self.path.parent/'public-api.json'
        path.write_text(json.dumps(configuration));path.chmod(0o600)
        self.source_body=b'{"rows":'+self.source_body+b'}';_,public=profile(path)
        result=JsonRecordsReader().read(path,500,lambda:None,public);self.assertEqual(result['raw']['receipt']['status'],200)
        self.assertIn(b'900719925474099312345',result['csv'])
        self.source_body=self.source_body[:-1]+b',"next":"not silently followed"}'
        with self.assertRaises(Failure):JsonRecordsReader().read(path,500,lambda:None,public)


if __name__=='__main__':unittest.main()
