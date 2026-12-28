import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.connections import Connections
from aiec.shopify import ShopifyReader, CLIENT_ID, DOMAIN, SHOP_ID
from aiec.store import encode
from aiec.worker import Worker


class Vendor:
    def __init__(self):
        self.scope = 'read_products'
        self.calls = []
        self.callback = None
        self.error = None
        self.fixture = json.loads((Path(__file__).resolve().parents[3] / 'fixtures/shopify-api-20261030/products-api-response.json').read_text())

    def __call__(self, path, content, headers):
        self.calls.append(path)
        if self.error:
            raise RuntimeError(self.error)
        if path.endswith('access_token'):
            return dict(access_token='TEST-TOKEN-PRIVATE', scope=self.scope, expires_in=86399), dict(status=200)
        if self.callback:
            callback, self.callback = self.callback, None
            callback()
        return dict(data=dict(shop=self.fixture['shop'], products=dict(nodes=self.fixture['products'],
            pageInfo=dict(hasNextPage=False, endCursor=None)))), dict(status=200, api_version='2026-10', request_id='TEST-REQUEST')


class ConnectionsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.root = Path(self.temp.name)
        secret_dir = self.root / 'private'; secret_dir.mkdir(mode=0o700)
        self.credentials = secret_dir / 'shopify.env'
        self.credentials.write_text("SHOPIFY_SHOP_DOMAIN='" + DOMAIN + "'\nSHOPIFY_CLIENT_ID='" + CLIENT_ID + "'\nSHOPIFY_CLIENT_SECRET='PRIVATE-TEST-SECRET-12345'\n")
        self.credentials.chmod(0o600)
        self.app = create_app(self.root / 'data', self.credentials)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local':'1'})
        session = self.client.post('/local/session').json(); self.client.headers['Authorization'] = 'Bearer ' + session['token']
        self.workspace, self.other = [w['id'] for w in session['workspaces']]
        self.base = '/v1/workspaces/' + self.workspace
        self.vendor = Vendor(); self.worker = Worker(self.app.state.store, shopify_reader=ShopifyReader(self.vendor))
        self.identifier = str(uuid4()); self.counter = 0
        self.setup = self.client.get('/local/workspaces/' + self.workspace + '/shopify').json()['data']

    def tearDown(self):
        self.client.close(); self.temp.cleanup()

    def command(self, path, payload, code=200, method='post', key=None, base=None):
        self.counter += 1
        r = getattr(self.client, method)((base or self.base) + path, json=payload,
            headers={'Idempotency-Key': key or 'connection-test-' + str(self.counter)})
        self.assertEqual(r.status_code, code, r.text)
        return r.json().get('data', r.json())

    def configure(self, payload=None):
        return self.command('/connections/' + self.identifier, payload or self.setup['profile'], method='put')['data']['connection']

    def submit_probe(self, revision=1):
        return self.command('/connections/' + self.identifier + ':test',
            dict(expected_connection_revision=revision, required_capabilities=['read_products']), 202)

    def result(self, job):
        r = self.client.get(self.base + '/jobs/' + job['id'] + '/result'); self.assertEqual(r.status_code, 200, r.text)
        return r.json()['data']

    def verified(self):
        self.configure(); job = self.submit_probe(); self.assertTrue(self.worker.run_once())
        return self.result(job)['connection']

    def source_payload(self, connection):
        return dict(name='Shopify native test', dataset_kind='product', source=dict(mode='connection',
            connection_id=self.identifier, expected_connection_revision=connection['revision'], resource_key='products', window=None),
            mapping_version=self.setup['profile']['mapping_version'], purpose='analytics', maximum_records=500)

    def test_native_configuration_probe_read_and_persistent_evidence(self):
        connection = self.verified()
        self.assertEqual(connection['phase'], 'verified'); self.assertEqual(connection['revision'], 2)
        job = self.command('/datasets', self.source_payload(connection), 202); self.assertTrue(self.worker.run_once())
        result = self.result(job); self.assertEqual(result['snapshot']['accepted_count']['value'], 26)
        self.assertEqual(result['snapshot']['provenance']['inputs'][0]['origin'], 'vendor_test_api')
        self.assertEqual(result['snapshot']['provenance']['inputs'][0]['evidence_type'], 'api_response')
        ref = result['snapshot']['version']
        records = self.client.get(self.base + '/datasets/' + ref['id'] + '/records?purpose=analytics&limit=100').json()['data']['items']
        self.assertTrue(all(next(c['cell'] for c in r['cells'] if c['field_id']=='inventory_quantity')['value'] is None for r in records))
        restored = create_app(self.root / 'data'); client = TestClient(restored, base_url='http://127.0.0.1:8787', headers=dict(self.client.headers))
        state = client.get('/local/workspaces/' + self.workspace + '/shopify').json()['data']; client.close()
        self.assertEqual(state['latest_dataset']['version'], ref); self.assertEqual(state['connection']['revision'], 3)
        observed_at = state['latest_dataset']['observed_at']
        probe = self.submit_probe(3); self.worker.run_once()
        updated = self.client.get('/local/workspaces/' + self.workspace + '/shopify').json()['data']
        self.assertEqual(updated['latest_dataset']['observed_at'], observed_at)
        self.assertEqual(updated['latest_dataset']['version'], ref)
        self.assertNotEqual(self.result(probe)['connection']['last_success_at'], observed_at)
        with self.app.state.store.connection() as db:
            exported = ''.join(str(dict(r)) for r in db.execute('SELECT * FROM objects')) + ''.join(str(dict(r)) for r in db.execute('SELECT * FROM jobs'))
        self.assertNotIn('PRIVATE-TEST-SECRET', exported); self.assertNotIn('TEST-TOKEN-PRIVATE', exported)
        self.assertNotIn(str(self.credentials), json.dumps(state))

    def test_scope_expansion_fails_without_graphql_or_verified_state(self):
        self.configure(); self.vendor.scope='read_products,write_products'; job=self.submit_probe(); self.worker.run_once()
        state=self.client.get(self.base+'/jobs/'+job['id']).json()['data']; self.assertEqual(state['state'],'failed')
        self.assertEqual(len(self.vendor.calls),1)
        self.assertEqual(self.client.get('/local/workspaces/'+self.workspace+'/shopify').json()['data']['connection']['phase'],'failed')

    def test_optional_sku_is_preserved_without_becoming_a_required_dedup_key(self):
        connection = self.verified()
        job = self.command('/datasets', self.source_payload(connection), 202); self.worker.run_once()
        raw = self.result(job)['snapshot']
        path = '/local/workspaces/' + self.workspace + '/datasets/' + raw['version']['id'] + '/identity'
        identity = self.client.get(path + '?purpose=analytics').json()['data']
        self.assertEqual(identity['mapping_version'], raw['mapping_version'])
        self.assertEqual(identity['identity_fields'], ['store_id', 'product_id', 'variant_id'])
        self.assertEqual(self.client.get(path + '?purpose=advertising').status_code, 403)
        self.assertEqual(self.client.get(path.replace(self.workspace, self.other) + '?purpose=analytics').status_code, 404)
        rule = self.command('/business-policies', dict(name='Mapped identity only', purpose='analytics', definition=dict(
            kind='standardization', duplicate_keys=identity['identity_fields'], duplicate_mode='merge_exact',
            transformations=[dict(field_id='unit_price', operation='parse_decimal'), dict(field_id='updated_at', operation='parse_timestamp')],
            imputations=[], unresolved_missing='retain_unknown')))['definition']['version']
        standardized = self.command('/datasets:standardize', dict(source_versions=[raw['version']], rule_version=rule,
            calculation_mode='evaluation', purpose='analytics'), 202); self.worker.run_once()
        result = self.result(standardized)['data']
        self.assertEqual(result['output_count'], 26); self.assertEqual(result['rejected_count'], 0)
        records = self.client.get(self.base + '/datasets/' + result['dataset_version']['id'] + '/records?purpose=analytics&limit=100').json()['data']['items']
        self.assertEqual(sum(next(c['cell'] for c in r['cells'] if c['field_id']=='sku')['state']=='unknown' for r in records), 23)

    def test_space_credential_and_connection_isolation(self):
        self.assertFalse(self.client.get('/local/workspaces/'+self.other+'/shopify').json()['data']['enabled'])
        self.command('/connections/'+str(uuid4()), self.setup['profile'],404,method='put',base='/v1/workspaces/'+self.other)
        self.configure(); self.command('/connections/'+self.identifier+':test',dict(expected_connection_revision=1,required_capabilities=['read_products']),404,base='/v1/workspaces/'+self.other)
        self.assertFalse(self.vendor.calls)

    def test_arbitrary_url_or_query_not_accepted(self):
        p=copy.deepcopy(self.setup['profile']);p['source']['base_url']='https://127.0.0.1'
        self.command('/connections/'+self.identifier,p,403,method='put')
        p=copy.deepcopy(self.setup['profile']);p['source']['query']='mutation { something }'
        self.command('/connections/'+self.identifier,p,422,method='put');self.assertFalse(self.vendor.calls)

    def test_changed_definition_fences_inflight_result_and_old_retry(self):
        self.configure();job=self.submit_probe()
        def change():
            state=self.client.get('/local/workspaces/'+self.workspace+'/shopify').json()['data'];state['profile']['name']='Changed'
            self.configure(state['profile'])
        self.vendor.callback=change;self.worker.run_once()
        state=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(state['state'],'failed')
        self.command('/jobs/'+job['id']+':retry',dict(expected_revision=state['revision']),409)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='connection_receipt'").fetchone()[0],0)

    def test_cancel_or_membership_loss_during_response_does_not_publish(self):
        for membership in [False,True]:
            with self.subTest(membership=membership):
                # Each subtest creates a fresh configuration and restores local test membership.
                with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=1 WHERE workspace=?',(self.workspace,))
                state=self.client.get('/local/workspaces/'+self.workspace+'/shopify').json()['data'];self.configure(state['profile'])
                state=self.client.get('/local/workspaces/'+self.workspace+'/shopify').json()['data'];job=self.submit_probe(state['connection']['revision'])
                def interrupt():
                    if membership:
                        with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
                    else:
                        fresh=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.command('/jobs/'+job['id']+':cancel',dict(expected_revision=fresh['revision']))
                self.vendor.callback=interrupt;self.worker.run_once()
                with self.app.state.store.connection() as db:
                    self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='connection_receipt'").fetchone()[0],0)

    def test_duplicate_submission_and_active_connection_guard(self):
        self.configure();p=dict(expected_connection_revision=1,required_capabilities=['read_products']);path='/connections/'+self.identifier+':test'
        first=self.command(path,p,202,key='stable-connection-request');second=self.command(path,p,202,key='stable-connection-request')
        self.assertEqual(first['id'],second['id']);self.command(path,p,409);self.worker.run_once();self.assertEqual(len(self.vendor.calls),2)

    def test_limit_is_not_silently_truncated_and_retry_uses_same_definition(self):
        connection=self.verified();payload=self.source_payload(connection);payload['maximum_records']=2
        job=self.command('/datasets',payload,202);self.worker.run_once();state=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(state['state'],'failed')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='dataset'").fetchone()[0],0)
        retry=self.command('/jobs/'+job['id']+':retry',dict(expected_revision=state['revision']));self.assertEqual(retry['retry_of'],job['id'])

    def test_historical_probe_receipt_survives_current_failure_and_secret_error_is_sanitized(self):
        self.configure();first=self.submit_probe();self.worker.run_once();historic=self.result(first)
        self.vendor.error='PRIVATE-TEST-SECRET-12345 TEST-TOKEN-PRIVATE';second=self.submit_probe(2);self.worker.run_once()
        self.assertEqual(self.result(first),historic)
        body=self.client.get(self.base+'/jobs/'+second['id']).text;self.assertNotIn('PRIVATE-TEST',body)

    def test_wrong_store_does_not_publish_vendor_evidence(self):
        self.configure(); self.vendor.fixture['shop']['id']='gid://shopify/Shop/999'
        job=self.submit_probe();self.worker.run_once()
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM origins WHERE origin='vendor_test_api'").fetchone()[0],0)

    def test_nested_variant_and_product_pagination_keeps_long_ids(self):
        template=copy.deepcopy(self.vendor.fixture['products'][0]);long_id='90071992547409931'
        def page(nodes,more=False,cursor=None):return dict(nodes=nodes,pageInfo=dict(hasNextPage=more,endCursor=cursor))
        first=copy.deepcopy(template);first['id']='gid://shopify/Product/'+long_id
        variant=copy.deepcopy(first['variants']['nodes'][0]);variant['id']='gid://shopify/ProductVariant/'+long_id
        first['variants']=page([variant],True,'variant-page-2')
        second=copy.deepcopy(template);second['id']='gid://shopify/Product/2';second['variants']=page([dict(variant,id='gid://shopify/ProductVariant/3')])
        def transport(path,content,headers):
            if path.endswith('access_token'):return dict(access_token='TEST-TOKEN',scope='read_products',expires_in=86399),dict(status=200)
            variables=json.loads(content)['variables']
            if 'id' in variables:
                data=dict(shop=self.vendor.fixture['shop'],product=dict(id=first['id'],variants=page([dict(variant,id='gid://shopify/ProductVariant/2')])))
            elif variables['after'] is None:data=dict(shop=self.vendor.fixture['shop'],products=page([first],True,'product-page-2'))
            else:data=dict(shop=self.vendor.fixture['shop'],products=page([second]))
            return dict(data=data),dict(status=200,api_version='2026-10')
        self.worker.shopify_reader=ShopifyReader(transport);connection=self.verified()
        job=self.command('/datasets',self.source_payload(connection),202);self.worker.run_once();result=self.result(job)
        records=self.client.get(self.base+'/datasets/'+result['snapshot']['version']['id']+'/records?purpose=analytics').json()['data']['items']
        self.assertEqual(len(records),3)
        self.assertIn(long_id,[c['cell']['value'] for row in records for c in row['cells'] if c['field_id']=='variant_id'])

    def test_credential_permissions_rechecked_for_every_read(self):
        self.configure();self.credentials.chmod(0o644);job=self.submit_probe();self.worker.run_once()
        self.assertFalse(self.vendor.calls);self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')

    def test_cumulative_limit_counts_received_bytes_including_json_whitespace(self):
        def transport(path, content, headers):
            if path.endswith('access_token'):
                return dict(access_token='TEST-TOKEN', scope='read_products', expires_in=86399), dict(status=200)
            cursor = json.loads(content)['variables']['after']
            value = dict(data=dict(shop=self.vendor.fixture['shop'], products=dict(nodes=[],
                pageInfo=dict(hasNextPage=cursor is None, endCursor='second-page' if cursor is None else None))))
            return value, dict(status=200, api_version='2026-10', response_bytes=1100000)
        self.worker.shopify_reader = ShopifyReader(transport)
        self.configure(); job = self.submit_probe(); self.worker.run_once()
        state = self.client.get(self.base + '/jobs/' + job['id']).json()['data']
        self.assertEqual(state['state'], 'failed'); self.assertEqual(state['problems'][0]['status'], 413)
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM origins WHERE origin='vendor_test_api'").fetchone()[0], 0)


if __name__=='__main__':unittest.main()
