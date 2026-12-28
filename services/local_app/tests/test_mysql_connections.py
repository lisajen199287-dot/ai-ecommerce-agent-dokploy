"""MySQL job boundary tests use an explicit transport; real SQL is separately exercised."""
import copy
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

from fastapi.testclient import TestClient
from jsonschema.exceptions import ValidationError
from aiec.api import create_app
from aiec.contracts import Contracts
from aiec.mysql_records import MysqlRecordsReader, PROFILE, profile, quoted, scalar
from aiec.store import Failure, now
from aiec.worker import Worker


class MysqlConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        private=self.root/'private';private.mkdir(mode=0o700);self.path=private/'source.json'
        self.ca=private/'ca.pem';self.ca.write_text('EXPLICIT TEST DOUBLE CERTIFICATE');self.ca.chmod(0o600)
        self.config=dict(profile=PROFILE,name='虚构数据库商品',host='127.0.0.1',port=33071,database='fictional',table='商品`表',
            order_by=['id'],user='fixture_reader',password='FICTIONAL-PASSWORD-12345',ca_file=str(self.ca),
            account=dict(platform='mysql',account_id='local-db',resource_type='table',external_id='fictional.products'),
            dataset_kind='product',fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='id' else 'text',required=k=='id'))
                for k in ['id','title','price','stock','note']],identity_fields=['id'],origin='fictional',evaluation_only=True)
        self.save();self.rows=[dict(id='0001',title='Fictional cup',price=Decimal('12.300'),stock=None,note=None),
            dict(id='900719925474099312345',title='Fictional bag',price=Decimal('0.000'),stock=3,note='line\nnext')]
        self.calls=0;self.callback=None;self.failure=None
        def transport(config,maximum,check):
            self.calls+=1;callback,self.callback=self.callback,None
            if callback:callback()
            check()
            if self.failure:raise self.failure
            if len(self.rows)>maximum:raise Failure(413,'MySQL来源超过行数上限，未截断。')
            return copy.deepcopy(self.rows),dict(readonly_transaction=True,completed_at=now(),transport='explicit_test_double')
        self.reader=MysqlRecordsReader(transport)
        self.app=create_app(self.root/'data',mysql_profiles=[self.path]);self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.workspace,self.other=[w['id'] for w in session['workspaces']];self.base='/v1/workspaces/'+self.workspace
        self.local='/local/workspaces/'+self.workspace+'/api-sources';self.identifier=str(uuid4());self.counter=0
        self.setup=self.state();self.worker=Worker(self.app.state.store,mysql_records_reader=self.reader)

    def save(self):self.path.write_text(json.dumps(self.config));self.path.chmod(0o600)
    def tearDown(self):self.client.close();self.temp.cleanup()
    def state(self):
        r=self.client.get(self.local);self.assertEqual(r.status_code,200,r.text);return r.json()['data']['items'][0]
    def command(self,path,payload,code=200,method='post',base=None):
        self.counter+=1;r=getattr(self.client,method)((base or self.base)+path,json=payload,headers={'Idempotency-Key':'mysql-'+str(self.counter)})
        self.assertEqual(r.status_code,code,r.text);return r.json().get('data',r.json())
    def configure(self,payload=None):return self.command('/connections/'+self.identifier,payload or self.setup['profile'],method='put')['data']['connection']
    def probe(self,revision=1):return self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=revision,required_capabilities=['read_records']),202)
    def job(self,job):return self.client.get(self.base+'/jobs/'+job['id']).json()['data']
    def result(self,job):
        r=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def verified(self):
        self.configure();job=self.probe();self.worker.run_once();return self.result(job)['connection']
    def read(self,connection,maximum=500):return self.command('/datasets',dict(name='MySQL只读商品',dataset_kind='product',source=dict(mode='connection',
        connection_id=self.identifier,expected_connection_revision=connection['revision'],resource_key=self.setup['resource_key'],window=None),
        mapping_version=self.setup['profile']['mapping_version'],purpose='analytics',maximum_records=maximum),202)
    def observations(self):
        with self.app.state.store.connection() as db:return db.execute('SELECT count(*) FROM source_observations').fetchone()[0]

    def test_probe_read_preserves_identifiers_decimal_null_and_database_provenance(self):
        connection=self.verified();job=self.read(connection);self.worker.run_once();snapshot=self.result(job)['snapshot'];ref=snapshot['version']
        self.assertEqual(snapshot['accepted_count']['value'],2)
        items=self.client.get(self.base+'/datasets/'+ref['id']+'/records?purpose=analytics&limit=100').json()['data']['items']
        cells=[{v['field_id']:v['cell'] for v in r['cells']} for r in items]
        self.assertEqual(cells[0]['id']['value'],'0001');self.assertEqual(cells[1]['id']['value'],'900719925474099312345')
        self.assertEqual(cells[0]['price']['value'],'12.300');self.assertEqual(cells[0]['stock']['state'],'unknown');self.assertEqual(cells[1]['note']['value'],'line\nnext')
        source=snapshot['provenance']['inputs'][0];self.assertEqual((source['origin'],source['evidence_type'],source['external']['platform']),('fictional','database_read','mysql'))
        for patch in [dict(origin='production_api'),dict(external={**source['external'],'platform':'http'})]:
            with self.assertRaises(ValidationError):Contracts().definition('common.schema.json','SourceRef',{**source,**patch})
        capability=copy.deepcopy(connection['capabilities'][0]);capability['evidence']['evidence_type']='api_response'
        with self.assertRaises(ValidationError):Contracts().definition('common.schema.json','Capability',capability)
        self.assertEqual(self.state()['latest_dataset']['version'],ref)
        with self.app.state.store.connection() as db:
            public=''.join(str(dict(v)) for v in db.execute('SELECT * FROM objects'))+''.join(str(dict(v)) for v in db.execute('SELECT * FROM jobs'))
        for value in [self.config['password'],str(self.path),str(self.ca)]:self.assertNotIn(value,public)
        restored=create_app(self.root/'data',mysql_profiles=[self.path]);client=TestClient(restored,base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(client.get(self.local).json()['data']['items'][0],self.state());client.close()
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)).json()['data']['items'],[])
        for patch in [dict(environment='production'),dict(capabilities=[dict(connection['capabilities'][0],name='read_products')])]:
            with self.assertRaises(ValidationError):Contracts().definition('common.schema.json','Connection',{**connection,**patch})

    def test_wrong_target_connector_scope_and_workspace_do_not_read(self):
        for key,value in [('host','example.com'),('database','other'),('tables',['other'])]:
            bad=copy.deepcopy(self.setup['profile']);bad['source'][key]=value;self.command('/connections/'+self.identifier,bad,403,method='put')
        bad=copy.deepcopy(self.setup['profile']);bad['connector']='api';self.command('/connections/'+self.identifier,bad,422,method='put')
        self.command('/connections/'+self.identifier,self.setup['profile'],404,method='put',base='/v1/workspaces/'+self.other)
        self.configure();self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_products']),403)
        self.assertEqual(self.calls,0)

    def test_mapping_is_checked_and_changes_require_new_verification(self):
        connection=self.verified();current=self.state()['profile'];mapping=dict(kind='field_mapping',dataset_kind='product',fields=copy.deepcopy(self.config['fields']),identity_fields=['id'])
        mapping['fields'][2]['target']['id']='price_raw'
        rule=self.command('/business-policies',dict(name='价格保留原文',purpose='analytics',definition=mapping))['definition']['version']
        current['mapping_version']=rule;connection=self.configure(current)
        self.command('/datasets',dict(name='未重新验证',dataset_kind='product',source=dict(mode='connection',connection_id=self.identifier,
            expected_connection_revision=connection['revision'],resource_key=self.setup['resource_key'],window=None),mapping_version=rule,purpose='analytics',maximum_records=500),403)
        job=self.probe(connection['revision']);self.worker.run_once();self.setup['profile']['mapping_version']=rule
        job=self.read(self.state()['connection']);self.worker.run_once();self.assertIn('price_raw',[v['id'] for v in self.result(job)['snapshot']['fields']])
        mapping['fields'][0]['source_field']='absent';bad=self.command('/business-policies',dict(name='错误映射',purpose='analytics',definition=mapping))['definition']['version']
        current=self.state()['profile'];current['mapping_version']=bad;self.command('/connections/'+self.identifier,current,422,method='put')

    def test_failure_does_not_replace_history_or_publish_partial_records(self):
        connection=self.verified();first=self.read(connection);self.worker.run_once();version=self.result(first)['snapshot']['version'];count=self.observations()
        for failure in [Failure(403,'MySQL拒绝凭据。','forbidden'),Failure(422,'MySQL字段不匹配。'),Failure(502,'MySQL连接未完成。','source_stale')]:
            self.failure=failure;job=self.read(self.state()['connection']);self.worker.run_once()
            self.assertEqual(self.job(job)['state'],'failed');self.assertEqual(self.state()['latest_dataset']['version'],version);self.assertEqual(self.observations(),count)
            self.failure=None;job=self.probe(self.state()['connection']['revision']);self.worker.run_once();count=self.observations()
        job=self.read(self.state()['connection'],1);self.worker.run_once();self.assertEqual(self.job(job)['state'],'failed')
        self.assertEqual(self.state()['latest_dataset']['version'],version);self.assertEqual(self.observations(),count)

    def test_stale_definition_and_profile_changes_are_rejected_before_transport(self):
        self.configure();job=self.probe();current=self.state()['profile'];current['name']='新定义';self.configure(current);self.worker.run_once()
        self.assertEqual(self.job(job)['state'],'failed');self.assertEqual(self.calls,0)
        self.config['table']='changed';self.save();self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=2,required_capabilities=['read_records']),409)
        self.config['table']='商品`表';self.save();self.ca.write_text('CHANGED CA');self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=2,required_capabilities=['read_records']),409)

    def test_cancel_during_read_keeps_no_observation_and_retry_is_linked(self):
        self.configure();job=self.probe()
        self.callback=lambda:self.command('/jobs/'+job['id']+':cancel',dict(expected_revision=self.job(job)['revision']))
        self.worker.run_once();self.assertEqual(self.job(job)['state'],'cancelled');self.assertEqual(self.observations(),0)
        retry=self.command('/jobs/'+job['id']+':retry',dict(expected_revision=self.job(job)['revision']))
        self.worker.run_once();self.assertEqual(self.job(retry)['state'],'succeeded');self.assertEqual(retry['retry_of'],job['id'])

    def test_revocation_during_transport_prevents_publication(self):
        self.configure();job=self.probe()
        def revoke():
            with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.callback=revoke;self.worker.run_once()
        with self.app.state.store.connection() as db:self.assertEqual(json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])['state'],'failed')
        self.assertEqual(self.observations(),0)

    def test_malformed_binary_nonfinite_or_credential_echo_rows_are_rejected(self):
        original=copy.deepcopy(self.rows);_,public=profile(self.path)
        for patch in [dict(note=b'bytes'),dict(price=Decimal('NaN')),dict(note='x'*10001),dict(note='\0'),dict(note=self.config['password']),dict(extra='x')]:
            self.rows=copy.deepcopy(original);self.rows[0].update(patch)
            with self.subTest(keys=list(patch)),self.assertRaises(Failure):self.reader.read(self.path,500,lambda:None,public)
        self.rows=[];self.assertEqual(self.reader.read(self.path,500,lambda:None,public)['csv'],b'id,title,price,stock,note\n')

    def test_protected_registration_rejects_network_root_and_production(self):
        original=copy.deepcopy(self.config)
        for patch in [dict(host='remote.test'),dict(port=True),dict(user='root'),dict(origin='production_api'),dict(table='bad\nname'),dict(order_by=['absent'])]:
            self.config={**original,**patch};self.save()
            with self.subTest(patch=patch),self.assertRaises(Failure):profile(self.path)
        self.config=original;self.save();self.path.chmod(0o644)
        with self.assertRaises(Failure):profile(self.path)

    def test_identifier_quoting_never_interprets_sql_or_loses_unicode(self):
        self.assertEqual(quoted('商品`表'),'`商品``表`');self.assertEqual(quoted('x; DROP TABLE y'),'`x; DROP TABLE y`')
        for value in ['',None,'x\0']:
            with self.assertRaises(Failure):quoted(value)
        self.assertEqual(scalar(Decimal('12.300')),'12.300')


if __name__=='__main__':unittest.main()
