import tempfile
import unittest
import sys
import json
from unittest.mock import patch
from jsonschema import FormatChecker
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker


class RawDataTests(unittest.TestCase):
    def setUp(self):
        self.folder=tempfile.TemporaryDirectory()
        self.app=create_app(self.folder.name,forecast_python=sys.executable)
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'})
        session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token']
        self.workspace,self.other=[w['id'] for w in session['workspaces']]
        self.base='/v1/workspaces/'+self.workspace;self.counter=0;self.worker=Worker(self.app.state.store)

    def tearDown(self):
        self.client.close();self.folder.cleanup()

    def post(self,path,value,status=200):
        self.counter+=1;r=self.client.post(self.base+path,json=value,headers={'Idempotency-Key':'raw-data-test-'+str(self.counter)})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def imported(self,kind='product',content='id,at\n900719925474099312345,2026-10-30T12:00:00+08:00\n'):
        self.counter+=1;r=self.client.post(self.base+'/artifacts',files={'file':('test.csv',content,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'raw-data-upload-'+str(self.counter)})
        self.assertEqual(r.status_code,200,r.text);artifact=r.json()['data']['version']
        mapping=self.post('/business-policies',dict(name='虚构资料映射',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind=kind,fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier' if k=='id' else 'text',required=False)) for k in ['id','at']],identity_fields=['id'])))['definition']['version']
        job=self.post('/datasets',dict(name='虚构 '+kind,dataset_kind=kind,source=dict(mode='artifact',artifact_version=artifact),mapping_version=mapping,purpose='analytics',maximum_records=500),202)
        self.worker.run_once();return self.result(job)['snapshot']

    def result(self,job):
        r=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def standardize(self,source):
        rule=self.post('/business-policies',dict(name='明确时间转换',purpose='analytics',definition=dict(kind='standardization',duplicate_keys=['id'],duplicate_mode='merge_exact',transformations=[dict(field_id='at',operation='parse_timestamp')],imputations=[],unresolved_missing='retain_unknown')))['definition']['version']
        job=self.post('/datasets:standardize',dict(source_versions=[source['version']],rule_version=rule,calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();return self.result(job)['data']

    def test_order_source_and_standardized_result_preserve_actual_base_kind(self):
        source=self.imported('order');self.assertEqual(source['kind'],'order');self.assertEqual(source['base_kind'],'order')
        result=self.standardize(source);r=self.client.get(self.base+'/datasets/'+result['dataset_version']['id']+'?purpose=analytics')
        self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['snapshot']['base_kind'],'order')

    def test_timestamp_with_offset_seconds_is_rejected_as_record_not_published_known(self):
        source=self.imported(content='id,at\n900719925474099312345,2026-10-30T12:00:00+08:00:01\n')
        result=self.standardize(source);self.assertEqual(result['output_count'],0);self.assertEqual(result['rejected_count'],1)
        quality=self.client.get(self.base+'/artifacts/'+result['changes_artifact']['version']['id']+'/content').json()
        self.assertEqual(quality['rows'][0]['before'][1]['cell']['value'],'2026-10-30T12:00:00+08:00:01')
        self.assertTrue(quality['rows'][0]['reasons'][0].startswith('at: '))

    def test_timestamp_precision_unknown_offset_and_unknown_cell_are_preserved(self):
        content='id,at\n01,2026-10-30t12:00:00.123456789z\n02,2026-10-30T12:00:00-00:00\n03,\n04,2026-W44-5T12:00:00+08:00\n'
        result=self.standardize(self.imported(content=content));self.assertEqual((result['output_count'],result['rejected_count']),(3,1))
        rows=self.client.get(self.base+'/datasets/'+result['dataset_version']['id']+'/records?purpose=analytics').json()['data']['items']
        values={r['cells'][0]['cell']['value']:r['cells'][1]['cell'] for r in rows}
        self.assertEqual(values['01']['value'],'2026-10-30T12:00:00.123456789+00:00')
        self.assertEqual(values['02']['value'],'2026-10-30T12:00:00-00:00')
        self.assertEqual(values['03']['state'],'unknown');self.assertEqual(values['03']['type'],'timestamp')

    def test_missing_format_dependencies_stop_application_startup(self):
        with patch.dict(FormatChecker.checkers,{},clear=True):
            with self.assertRaisesRegex(RuntimeError,'Contract format validators unavailable'):
                create_app(self.folder.name)

    def test_data_task_history_excludes_model_tasks_and_has_a_separate_cursor_scope(self):
        self.imported('order')
        model_input=self.client.get('/local/workspaces/'+self.workspace+'/forecast/setup').json()['data']['input']
        job=self.post('/forecasts',model_input,202)
        path='/local/workspaces/'+self.workspace+'/data/jobs'
        r=self.client.get(path);self.assertEqual(r.status_code,200,r.text)
        items=r.json()['data']['items'];self.assertEqual(len(items),1);self.assertEqual(items[0]['operation_id'],'registerDataset')
        self.assertEqual(self.client.get(path+'?ids='+job['id']).status_code,404)
        self.assertEqual(self.client.get('/local/workspaces/'+self.workspace+'/jobs').json()['data']['items'][0]['id'],job['id'])

    def test_all_raw_kinds_keep_kind_identity_origin_and_analytics_only_use(self):
        from aiec.contracts import Contracts
        kinds=Contracts().documents['resources.schema.json']['$defs']['RawDatasetKind']['enum']
        for kind in kinds:
            with self.subTest(kind=kind):
                source=self.imported(kind)
                self.assertEqual((source['kind'],source['base_kind']),(kind,kind));self.assertTrue(source['evaluation_only']);self.assertEqual(source['created_for'],'analytics')
                self.assertEqual(source['provenance']['inputs'][0]['origin'],'unverified_upload')
                processed=self.standardize(source);snapshot=self.client.get(self.base+'/datasets/'+processed['dataset_version']['id']+'?purpose=analytics').json()['data']['snapshot']
                self.assertEqual((snapshot['kind'],snapshot['base_kind']),('standardized',kind))
                rows=self.client.get(self.base+'/datasets/'+processed['dataset_version']['id']+'/records?purpose=analytics').json()['data']['items']
                self.assertEqual(rows[0]['cells'][0]['cell']['value'],'900719925474099312345')
        source=self.imported('consumer')
        self.post('/datasets',dict(name='类型不符',dataset_kind='order',source=dict(mode='artifact',artifact_version=source['input_versions'][0]),mapping_version=source['mapping_version'],purpose='analytics',maximum_records=500),422)
        self.post('/datasets',dict(name='不可据类型获广告用途',dataset_kind='consumer',source=dict(mode='artifact',artifact_version=source['input_versions'][0]),mapping_version=source['mapping_version'],purpose='advertising',maximum_records=500),403)

    def test_foreign_identifier_does_not_split_a_conflicting_unique_key_group(self):
        content='id,foreign_id\n0001,C001\n0001,C002\n'
        r=self.client.post(self.base+'/artifacts',files={'file':('test.csv',content,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'foreign-identity-csv'});self.assertEqual(r.status_code,200,r.text)
        mapping=self.post('/business-policies',dict(name='外键不参与唯一键',purpose='analytics',definition=dict(kind='field_mapping',dataset_kind='order',fields=[dict(source_field=k,target=dict(id=k,label=k,type='identifier',required=False)) for k in ['id','foreign_id']],identity_fields=['id'])))['definition']['version']
        job=self.post('/datasets',dict(name='虚构订单身份冲突',dataset_kind='order',source=dict(mode='artifact',artifact_version=r.json()['data']['version']),mapping_version=mapping,purpose='analytics',maximum_records=500),202);self.worker.run_once();source=self.result(job)['snapshot']
        identity=self.client.get('/local/workspaces/'+self.workspace+'/datasets/'+source['version']['id']+'/identity?purpose=analytics').json()['data'];self.assertEqual(identity['identity_fields'],['id'])
        rule=self.post('/business-policies',dict(name='按唯一键核对冲突',purpose='analytics',definition=dict(kind='standardization',duplicate_keys=['id'],duplicate_mode='merge_exact',transformations=[],imputations=[],unresolved_missing='retain_unknown')))['definition']['version']
        job=self.post('/datasets:standardize',dict(source_versions=[source['version']],rule_version=rule,calculation_mode='evaluation',purpose='analytics'),202);self.worker.run_once();value=self.result(job)['data']
        self.assertEqual((value['output_count'],value['rejected_count']),(0,2))

    def test_data_history_cursors_cannot_be_replayed_into_the_global_task_history(self):
        source=self.imported('consumer');self.standardize(source)
        data='/local/workspaces/'+self.workspace+'/data/jobs';global_path='/local/workspaces/'+self.workspace+'/jobs'
        page=self.client.get(data+'?limit=1').json()['data'];self.assertTrue(page['page']['has_more']);cursor=page['page']['next_cursor']
        self.assertEqual(self.client.get(global_path+'?limit=1&cursor='+cursor).status_code,409)
        self.assertEqual(self.client.get(data+'?limit=1&cursor='+cursor).status_code,200)
