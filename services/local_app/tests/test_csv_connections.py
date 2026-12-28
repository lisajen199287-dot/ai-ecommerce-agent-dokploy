"""Uploaded files remain fixed file evidence across saved connection jobs and restores."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from jsonschema.exceptions import ValidationError
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.worker import Worker


class CsvConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory();self.root = Path(self.temp.name)
        self.app = create_app(self.root);self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local':'1'})
        session = self.client.post('/local/session').json();self.client.headers['Authorization'] = 'Bearer '+session['token']
        self.workspace, self.other = [w['id'] for w in session['workspaces']];self.base = '/v1/workspaces/'+self.workspace
        self.counter = 0;self.identifier = str(uuid4());self.worker = Worker(self.app.state.store)
        self.content = b'id,title,price,note\n0001,Fictional cup,12.300,\n900719925474099312345,Fictional bag,0.00,"line\nnext"\n'
        uploaded = self.client.post(self.base+'/artifacts', data={'purpose':'source_data'}, files={'file':('fictional.csv',self.content,'text/csv')}, headers={'Idempotency-Key':'csv-file'})
        self.assertEqual(uploaded.status_code,200,uploaded.text);self.file = uploaded.json()['data']
        self.mapping = self.command('/business-policies',dict(name='CSV原始映射',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='product',
            fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='id' else 'text',required=k=='id')) for k in ['id','title','price','note']],identity_fields=['id'])))['definition']['version']
        self.payload = dict(name='明确虚构CSV商品',connector='csv',account=None,credential_binding_id=None,mapping_version=self.mapping,expected_version=None,
            source=dict(kind='csv',file=self.file,encoding='utf-8',delimiter=',',header=True))

    def tearDown(self):
        self.client.close();self.temp.cleanup()

    def command(self,path,payload,code=200,method='post',base=None):
        self.counter += 1;r = getattr(self.client,method)((base or self.base)+path,json=payload,headers={'Idempotency-Key':'csv-'+str(self.counter)})
        self.assertEqual(r.status_code,code,r.text);return r.json().get('data',r.json())

    def state(self):
        r=self.client.get('/local/workspaces/'+self.workspace+'/api-sources');self.assertEqual(r.status_code,200,r.text);return r.json()['data']['items'][0]

    def configure(self,payload=None):
        return self.command('/connections/'+self.identifier,payload or self.payload,method='put')['data']['connection']

    def probe(self,revision=1):
        return self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=revision,required_capabilities=['read_uploaded_records']),202)

    def job(self,job):
        return self.client.get(self.base+'/jobs/'+job['id']).json()['data']

    def result(self,job):
        r=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def verified(self):
        self.configure();job=self.probe();self.worker.run_once();self.assertEqual(self.job(job)['state'],'succeeded',self.job(job));return self.result(job)['connection']

    def read(self,revision,maximum=500):
        return self.command('/datasets',dict(name='固定CSV读取',dataset_kind='product',source=dict(mode='connection',connection_id=self.identifier,
            expected_connection_revision=revision,resource_key='records',window=None),mapping_version=self.mapping,purpose='analytics',maximum_records=maximum),202)

    def test_saved_file_probe_read_reuse_and_restore_preserve_values_and_origin(self):
        connection=self.verified();cap=connection['capabilities'][0];self.assertEqual(cap['name'],'read_uploaded_records')
        self.assertEqual(cap['evidence']['origin'],'unverified_upload');self.assertEqual(cap['evidence']['evidence_type'],'file_read')
        first=self.read(connection['revision']);self.worker.run_once();snapshot=self.result(first)['snapshot'];self.assertEqual(snapshot['accepted_count']['value'],2)
        r=self.client.get(self.base+'/datasets/'+snapshot['version']['id']+'/records?purpose=analytics&limit=100').json()['data']['items']
        cells=[{c['field_id']:c['cell'] for c in row['cells']} for row in r]
        self.assertEqual(cells[0]['id']['value'],'0001');self.assertEqual(cells[0]['price']['value'],'12.300');self.assertEqual(cells[0]['note']['state'],'unknown')
        self.assertEqual(cells[1]['id']['value'],'900719925474099312345');self.assertEqual(cells[1]['note']['value'],'line\nnext')
        self.assertEqual(snapshot['provenance']['inputs'][0]['origin'],'unverified_upload')
        state=self.state();second=self.read(state['connection']['revision']);self.worker.run_once();next_snapshot=self.result(second)['snapshot']
        self.assertNotEqual(snapshot['version']['id'],next_snapshot['version']['id']);self.assertEqual(next_snapshot['accepted_count'],snapshot['accepted_count'])
        self.assertEqual(self.client.get('/local/workspaces/'+self.other+'/api-sources').json()['data']['items'],[])
        restored=create_app(self.root);client=TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(client.get('/local/workspaces/'+self.workspace+'/api-sources').json()['data']['items'][0],self.state());client.close()

    def test_file_proof_cannot_become_channel_api_or_production_capability(self):
        connection=self.verified();contracts=Contracts()
        for changed in [dict(environment='production'),dict(capabilities=[dict(connection['capabilities'][0],name='read_products')]),
                        dict(capabilities=[dict(connection['capabilities'][0],evidence=dict(connection['capabilities'][0]['evidence'],external=dict(platform='shopify',account_id='x',resource_type='shop',external_id='x')))])]:
            with self.subTest(changed=changed),self.assertRaises(ValidationError):contracts.definition('common.schema.json','Connection',{**connection,**changed})
        evidence=connection['capabilities'][0]['evidence']
        for patch in [dict(origin='production_api'),dict(external=None)]:
            with self.assertRaises(ValidationError):contracts.definition('common.schema.json','SourceRef',{**evidence,**patch})
        contracts.definition('common.schema.json','SourceRef',{**evidence,'origin':'fictional'})

    def test_corrupted_file_bytes_cannot_reuse_the_saved_digest(self):
        with self.app.state.store.transaction() as db:db.execute('UPDATE objects SET content=? WHERE id=?',(self.content.replace(b'12.300',b'13.300'),self.file['version']['id']))
        self.command('/connections/'+self.identifier,self.payload,409,method='put')

    def test_source_reclassification_after_queue_is_rechecked_before_publication(self):
        self.configure();job=self.probe()
        with self.app.state.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('production_api',self.file['version']['id']))
        self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed');self.assertIn('生产用途',self.job(job)['problems'][0]['detail'])
        self.assertEqual(self.state()['origin'],'production_api');self.assertEqual(self.state()['connection']['capabilities'],[])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)

    def test_metadata_format_and_foreign_file_rejected_without_new_connection(self):
        for patch in [dict(source={**self.payload['source'],'header':False}),dict(source={**self.payload['source'],'delimiter':';'}),
                      dict(source={**self.payload['source'],'file':{**self.file,'byte_length':len(self.content)+1}})]:
            self.configure_bad={**self.payload,**patch};self.command('/connections/'+self.identifier,self.configure_bad,422 if 'file' not in patch['source'] or patch['source']['file']==self.file else 409,method='put')
        self.command('/connections/'+self.identifier,self.payload,404,method='put',base='/v1/workspaces/'+self.other)

    def test_mapping_mismatch_fails_probe_without_publishing_file_evidence(self):
        bad=self.command('/business-policies',dict(name='不存在字段',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='product',
            fields=[dict(source_field='missing',target=dict(id='id',label='ID',type='identifier',required=True))],identity_fields=['id'])))['definition']['version']
        self.configure({**self.payload,'mapping_version':bad});job=self.probe();self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed')
        self.assertIn('不存在',self.job(job)['problems'][0]['detail']);self.assertIsNone(self.state()['latest_dataset'])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)

    def test_unverified_read_scope_revision_and_active_job_are_checked(self):
        self.configure();self.command('/datasets',dict(name='未验证',dataset_kind='product',source=dict(mode='connection',connection_id=self.identifier,
            expected_connection_revision=1,resource_key='records',window=None),mapping_version=self.mapping,purpose='analytics',maximum_records=500),403)
        self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_products']),403)
        job=self.probe();self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_uploaded_records']),409)
        changed=copy.deepcopy(self.state()['profile']);changed['name']='新的名称';self.configure(changed);self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed')
        self.assertEqual(self.state()['connection']['capabilities'],[])

    def test_limit_failure_preserves_previous_dataset_and_retry_is_linked(self):
        connection=self.verified();first=self.read(connection['revision']);self.worker.run_once();version=self.result(first)['snapshot']['version']
        bad=self.read(self.state()['connection']['revision'],1);self.worker.run_once();self.assertEqual(self.job(bad)['state'],'failed')
        self.assertEqual(self.state()['latest_dataset']['version'],version)
        job=self.probe(self.state()['connection']['revision']);self.command('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']));self.worker.run_once()
        self.assertEqual(self.job(job)['state'],'cancelled');retry=self.command('/jobs/'+job['id']+':retry',dict(expected_revision=self.job(job)['revision']))
        self.assertEqual(retry['retry_of'],job['id']);self.worker.run_once();self.assertEqual(self.job(retry)['state'],'succeeded')

    def test_member_revocation_before_worker_prevents_observation(self):
        self.configure();job=self.probe()
        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.worker.run_once()
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)
            self.assertEqual(json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])['state'],'failed')


if __name__=='__main__':unittest.main()
