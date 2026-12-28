import tempfile
import unittest
import copy
import json
import time
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from pathlib import Path

from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec import pipeline

CSV = b'store,variant,title,price,quantity\r\nA,90071992547409931, Camp ,049.90,\r\nA,90071992547409931,Camp,49.90,\r\nB,90071992547409931,Other,12.00,2\r\nA,V2,Bad,wrong,3\r\nA,V3,Conflict,1.00,1\r\nA,V3,Conflict,2.00,1\r\n'


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.path = Path(self.folder.name)
        self.app = create_app(self.path)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787')
        self.client.headers['X-AIEC-Local'] = '1'
        context = self.client.post('/local/session').json()
        self.client.headers['Authorization'] = 'Bearer ' + context['token']
        self.workspace, self.other = [w['id'] for w in context['workspaces']]
        self.base = '/v1/workspaces/' + self.workspace
        self.worker = Worker(self.app.state.store)
        self.counter = 0

    def tearDown(self):
        self.client.close()
        self.folder.cleanup()

    def post(self, path, payload, status=200, key=None):
        self.counter += 1
        response = self.client.post(self.base + path, json=payload,
                                    headers={'Idempotency-Key': key or str(self.counter)})
        self.assertEqual(response.status_code, status, response.text)
        return response.json().get('data', response.json())

    def policy(self, definition):
        return self.post('/business-policies', dict(name='独立测试规则', purpose='analytics', definition=definition))['definition']['version']

    def prepare(self, content=CSV, source_fields=None):
        response = self.client.post(self.base + '/artifacts', data={'purpose': 'source_data'},
            files={'file': ('test.csv', content, 'text/csv')}, headers={'Idempotency-Key': 'file-' + str(self.counter)})
        self.assertEqual(response.status_code, 200, response.text)
        artifact = response.json()['data']['version']
        mapping = self.policy(dict(kind='field_mapping', dataset_kind='product',
            fields=[dict(source_field=(source_fields or {}).get(name, name), target=dict(id=name, label=name,
                    type='identifier' if name in ['store', 'variant'] else 'text', required=False))
                    for name in ['store', 'variant', 'title', 'price', 'quantity']], identity_fields=['store', 'variant']))
        payload = dict(name='虚构商品', dataset_kind='product', source=dict(mode='artifact', artifact_version=artifact),
                       mapping_version=mapping, purpose='analytics', maximum_records=500)
        return payload

    def imported(self):
        payload = self.prepare()
        job = self.post('/datasets', payload, 202)
        self.assertTrue(self.worker.run_once())
        return self.result(job)['snapshot']

    def result(self, job):
        response = self.client.get(self.base + '/jobs/' + job['id'] + '/result')
        if response.status_code != 200:
            self.fail(self.client.get(self.base + '/jobs/' + job['id']).text)
        return response.json()['data']

    def standard_policy(self, impute=True):
        return self.policy(dict(kind='standardization', duplicate_keys=['store', 'variant'], duplicate_mode='merge_exact',
            transformations=[dict(field_id='title', operation='trim'), dict(field_id='price', operation='parse_decimal')],
            imputations=[dict(method='constant', field_id='quantity', value=dict(type='text', value='0'))] if impute else [],
            unresolved_missing='retain_unknown'))

    def test_processing_retains_raw_values_and_exact_large_identifiers(self):
        source = self.imported()
        rule = self.standard_policy()
        job = self.post('/datasets:standardize', dict(source_versions=[source['version']], rule_version=rule,
                         calculation_mode='evaluation', purpose='analytics'), 202)
        self.assertTrue(self.worker.run_once())
        result = self.result(job)['data']
        self.assertEqual((result['input_count'], result['output_count'], result['rejected_count']), (6, 2, 3))
        quality = self.client.get(self.base + '/artifacts/' + result['changes_artifact']['version']['id'] + '/content').json()
        self.assertEqual(quality['merged_count'], 1)
        rows = self.client.get(self.base + '/datasets/' + result['dataset_version']['id'] + '/records?purpose=analytics').json()['data']['items']
        cells = {v['field_id']: v['cell'] for v in rows[0]['cells']}
        self.assertEqual(cells['variant']['value'], '90071992547409931')
        self.assertEqual(cells['price']['value'], '49.90')
        self.assertEqual(cells['quantity']['derivation'], 'imputed')
        self.assertEqual(cells['quantity']['rule_version'], rule)
        raw = self.client.get(self.base + '/datasets/' + source['version']['id'] + '/records?purpose=analytics').json()['data']['items']
        self.assertEqual(raw[0]['cells'][3]['cell']['value'], '049.90')
        self.assertEqual(raw[0]['cells'][4]['cell']['state'], 'unknown')

    def test_restart_preserves_sources_results_and_session(self):
        source = self.imported()
        with TestClient(create_app(self.path), base_url='http://127.0.0.1:8787', headers=dict(self.client.headers)) as restored:
            response = restored.get(self.base + '/datasets/' + source['version']['id'] + '?purpose=analytics')
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['data']['snapshot'], source)

    def test_changed_idempotency_payload_conflicts_and_parallel_repeat_is_one_job(self):
        payload = self.prepare()
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.client.post(self.base + '/datasets', json=payload,
                headers={'Idempotency-Key': 'same'}), range(8)))
        self.assertTrue(all(r.status_code == 202 for r in replies))
        self.assertEqual(len({r.json()['data']['id'] for r in replies}), 1)
        changed = dict(payload, name='changed')
        self.post('/datasets', changed, 409, 'same')
        self.assertTrue(self.worker.run_once())
        self.assertFalse(self.worker.run_once())

    def test_workspace_isolation_applies_to_references_and_downloads(self):
        payload = self.prepare()
        ref = payload['source']['artifact_version']
        response = self.client.get('/v1/workspaces/' + self.other + '/artifacts/' + ref['id'] + '/content')
        self.assertEqual(response.status_code, 404)
        response = self.client.post('/v1/workspaces/' + self.other + '/datasets', json=payload,
                                    headers={'Idempotency-Key': 'cross-space'})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.client.get('/v1/workspaces/' + self.other + '/datasets?purpose=analytics').json()['data']['items'], [])

    def test_cancel_queued_then_retry_preserves_original(self):
        payload = self.prepare()
        job = self.post('/datasets', payload, 202)
        cancel_path = '/jobs/' + job['id'] + ':cancel'
        receipt = self.post(cancel_path, dict(expected_revision=1), key='cancel-job-audit')
        self.assertEqual(set(receipt), {'job_id', 'workspace_id', 'request_state', 'observed_state', 'revision'})
        self.assertEqual(receipt['observed_state'], 'cancelled')
        self.assertEqual(self.post(cancel_path, dict(expected_revision=1), key='cancel-job-audit'), receipt)
        with self.app.state.store.connection() as db:
            events = db.execute('SELECT actor,workspace,target FROM audit WHERE event=?',
                                ('cancelJob:' + job['id'],)).fetchall()
            self.assertEqual([tuple(event) for event in events], [
                (self.app.state.store.context(db)['actor'], self.workspace, job['id'])
            ])
        retry = self.post('/jobs/' + job['id'] + ':retry', dict(expected_revision=receipt['revision']))
        self.assertEqual(retry['retry_of'], job['id'])
        self.assertTrue(self.worker.run_once())
        self.result(retry)
        self.assertEqual(self.client.get(self.base + '/jobs/' + job['id']).json()['data']['state'], 'cancelled')

    def test_stale_version_purpose_and_business_mode_rejected(self):
        source = self.imported()
        rule = self.standard_policy()
        body = dict(source_versions=[source['version']], rule_version=rule, calculation_mode='evaluation', purpose='analytics')
        bad = copy.deepcopy(body); bad['source_versions'][0]['sha256'] = '0' * 64
        self.post('/datasets:standardize', bad, 409)
        self.post('/datasets:standardize', dict(body, calculation_mode='business'), 403)
        self.post('/datasets:standardize', dict(body, purpose='advertising'), 403)

    def test_origin_and_auth_boundary(self):
        self.assertEqual(self.client.post('/local/session', headers={'Origin': 'https://untrusted.invalid'}).status_code, 403)
        self.assertEqual(self.client.post('/local/session', headers={'Host': 'untrusted.invalid'}).status_code, 403)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics', headers={'Authorization': ''}).status_code, 401)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=advertising').status_code, 403)
        self.assertEqual(self.client.delete('/local/session').status_code, 204)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics').status_code, 401)

    def test_expired_worker_claim_is_recovered(self):
        job = self.post('/datasets', self.prepare(), 202)
        abandoned = Worker(self.app.state.store, lease_seconds=1)
        self.assertEqual(abandoned.claim()[1]['id'], job['id'])
        self.assertFalse(self.worker.run_once())
        time.sleep(1.05)
        self.assertTrue(self.worker.run_once())
        self.result(job)

    def test_known_workspace_membership_revocation_is_enforced(self):
        source = self.imported()
        with self.app.state.store.transaction() as db:
            db.execute('UPDATE members SET active=0 WHERE workspace=?', (self.workspace,))
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics').status_code, 404)
        self.assertEqual(self.client.get(self.base + '/datasets/' + source['version']['id'] + '?purpose=analytics').status_code, 404)

    def test_bad_csv_and_oversized_upload_do_not_create_datasets(self):
        for content in [b'id,title\n1,"bad', b'id,id\n1,2', b'id\n\xff', b'id\n' + b'x' * (1024 * 1024 + 1)]:
            response = self.client.post(self.base + '/artifacts', data={'purpose': 'source_data'},
                files={'file': ('bad.csv', content)}, headers={'Idempotency-Key': 'bad'})
            self.assertIn(response.status_code, [413, 422], response.text)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics').json()['data']['items'], [])

    def test_invalid_mapping_fails_worker_without_partial_snapshot(self):
        payload = self.prepare()
        with self.app.state.store.connection() as db:
            value, _ = self.app.state.store.object(db, self.workspace, payload['mapping_version']['id'], 'policy')
        definition = value['definition']; definition['fields'][0]['source_field'] = 'missing_column'
        payload['mapping_version'] = self.policy(definition)
        job = self.post('/datasets', payload, 202)
        self.worker.run_once()
        failed = self.client.get(self.base + '/jobs/' + job['id']).json()['data']
        self.assertEqual(failed['state'], 'failed')
        self.assertIn('不存在的列', failed['problems'][0]['detail'])
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics').json()['data']['items'], [])
        self.assertEqual(self.client.get(self.base + '/jobs/' + job['id'] + '/result').status_code, 409)

    def test_pagination_is_frozen_and_scope_bound(self):
        payload = self.prepare()
        for _ in range(3):
            self.post('/datasets', payload, 202); self.worker.run_once()
        first = self.client.get(self.base + '/datasets?purpose=analytics&limit=2').json()['data']
        self.post('/datasets', payload, 202); self.worker.run_once()
        cursor = first['page']['next_cursor']
        second = self.client.get(self.base + '/datasets?purpose=analytics&limit=2&cursor=' + cursor).json()['data']
        self.assertEqual(len(second['items']), 1)
        self.assertEqual(first['page']['snapshot_version'], second['page']['snapshot_version'])
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics&limit=3&cursor=' + cursor).status_code, 409)
        self.assertEqual(self.client.get('/v1/workspaces/' + self.other + '/datasets?purpose=analytics&limit=2&cursor=' + cursor).status_code, 409)

    def test_running_cancel_fences_publication(self):
        job = self.post('/datasets', self.prepare(), 202)
        entered, resume = threading.Event(), threading.Event()
        original = pipeline.register
        def gated(*args):
            entered.set(); resume.wait(3)
            return original(*args)
        with patch('aiec.pipeline.register', gated), ThreadPoolExecutor(max_workers=1) as pool:
            running = pool.submit(self.worker.run_once)
            self.assertTrue(entered.wait(2))
            current = self.client.get(self.base + '/jobs/' + job['id']).json()['data']
            self.post('/jobs/' + job['id'] + ':cancel', dict(expected_revision=current['revision']))
            resume.set(); self.assertTrue(running.result(timeout=3))
        self.assertEqual(self.client.get(self.base + '/jobs/' + job['id']).json()['data']['state'], 'cancelled')
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics').json()['data']['items'], [])

    def test_expired_worker_cannot_publish_after_recovery(self):
        self.post('/datasets', self.prepare(), 202)
        entered, resume = threading.Event(), threading.Event()
        original = pipeline.register
        def gated(*args):
            if threading.current_thread().name.startswith('stale'):
                entered.set(); resume.wait(4)
            return original(*args)
        old_worker = Worker(self.app.state.store, lease_seconds=1)
        with patch('aiec.pipeline.register', gated), ThreadPoolExecutor(max_workers=1, thread_name_prefix='stale') as pool:
            running = pool.submit(old_worker.run_once)
            self.assertTrue(entered.wait(2)); time.sleep(1.05)
            self.assertTrue(self.worker.run_once())
            resume.set(); self.assertTrue(running.result(timeout=3))
        self.assertEqual(len(self.client.get(self.base + '/datasets?purpose=analytics').json()['data']['items']), 1)

    def test_missing_values_remain_unknown_without_imputation(self):
        source = self.imported()
        job = self.post('/datasets:standardize', dict(source_versions=[source['version']], rule_version=self.standard_policy(False),
            calculation_mode='evaluation', purpose='analytics'), 202)
        self.worker.run_once()
        result = self.result(job)['data']
        rows = self.client.get(self.base + '/datasets/' + result['dataset_version']['id'] + '/records?purpose=analytics').json()['data']['items']
        self.assertEqual(rows[0]['cells'][4]['cell']['state'], 'unknown')
        self.assertIsNone(rows[0]['cells'][4]['cell']['value'])

    def test_forged_fields_and_invalid_queries_are_rejected(self):
        payload = self.prepare()
        self.post('/datasets', dict(payload, approved=True), 422)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics&kind=invalid').status_code, 422)
        self.assertEqual(self.client.get(self.base + '/datasets?purpose=analytics&purpose=analytics').status_code, 422)
        self.assertEqual(self.client.post(self.base + '/datasets', json=payload).status_code, 422)

    def test_unverified_upload_lineage_survives_standardization(self):
        source = self.imported()
        self.assertEqual(source['provenance']['inputs'][0]['origin'], 'unverified_upload')
        self.assertIsNone(source['provenance']['inputs'][0]['external'])
        job = self.post('/datasets:standardize', dict(source_versions=[source['version']], rule_version=self.standard_policy(),
            calculation_mode='evaluation', purpose='analytics'), 202)
        self.worker.run_once()
        result = self.result(job)['data']
        self.assertEqual(result['provenance']['inputs'][0]['origin'], 'unverified_upload')
        self.assertEqual(result['provenance']['inputs'][1]['origin'], 'first_party')

    def test_fictional_origin_requires_known_fixture_bytes(self):
        from aiec.store import FIXTURE_PATH
        payload = self.prepare(FIXTURE_PATH.read_bytes(), {'store': 'store_id', 'variant': 'variant_id',
            'price': 'unit_price', 'quantity': 'inventory_quantity'})
        job = self.post('/datasets', payload, 202); self.worker.run_once()
        self.assertEqual(self.result(job)['snapshot']['provenance']['inputs'][0]['origin'], 'fictional')

    def test_job_history_pagination_retains_older_pending_tasks(self):
        payload = self.prepare()
        oldest = self.post('/datasets', payload, 202)
        for _ in range(50):self.post('/datasets', payload, 202)
        path = '/local/workspaces/' + self.workspace + '/jobs?limit=50'
        first = self.client.get(path).json()['data']
        self.assertEqual(len(first['items']), 50)
        self.worker.run_once()
        second = self.client.get(path + '&cursor=' + first['page']['next_cursor']).json()['data']
        self.assertEqual([j['id'] for j in second['items']], [oldest['id']])
        self.assertEqual(second['items'][0]['state'], 'succeeded')
        self.assertEqual(first['page']['snapshot_version'], second['page']['snapshot_version'])
        self.assertFalse(second['page']['has_more'])

    def test_legacy_source_correction_is_separate_from_immutable_snapshot(self):
        from aiec.service import Service
        original = Service.provenance
        def legacy_provenance(service, *args, **kwargs):
            value = original(service, *args, **kwargs)
            for source in value['inputs']:source['origin'] = 'fictional'
            return value
        with patch.object(Service, 'provenance', legacy_provenance):
            source = self.imported()
            derived_job = self.post('/datasets:standardize', dict(source_versions=[source['version']],
                rule_version=self.standard_policy(), calculation_mode='evaluation', purpose='analytics'), 202)
            self.worker.run_once()
            derived = self.result(derived_job)['data']
        with self.app.state.store.transaction() as db:
            db.execute('DROP TABLE origins')  # Legacy databases had no classification sidecars.
        with TestClient(create_app(self.path), base_url='http://127.0.0.1:8787', headers=dict(self.client.headers)) as restored:
            response = restored.get(self.base + '/datasets/' + source['version']['id'] + '?purpose=analytics').json()['data']
            self.assertEqual(response['snapshot'], source)
            self.assertEqual(response['snapshot']['provenance']['inputs'][0]['origin'], 'fictional')
            current = response['availability']['current_source_origins'][0]
            self.assertEqual(current['current_origin'], 'unverified_upload')
            self.assertTrue(current['corrected'])
            result = restored.get(self.base + '/jobs/' + derived_job['id'] + '/result').json()['data']['data']
            self.assertEqual(result['dataset_version'], derived['dataset_version'])
            self.assertEqual(result['provenance'], derived['provenance'])
            self.assertEqual(result['availability']['current_source_origins'][0]['current_origin'], 'unverified_upload')
            self.assertTrue(result['availability']['current_source_origins'][0]['corrected'])

    def test_batch_job_refresh_rechecks_space_and_current_revision(self):
        job = self.post('/datasets', self.prepare(), 202)
        self.worker.run_once()
        response = self.client.get('/local/workspaces/' + self.workspace + '/jobs?ids=' + job['id'])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['data']['items'][0]['state'], 'succeeded')
        self.assertGreater(response.json()['data']['items'][0]['revision'], job['revision'])
        self.assertEqual(self.client.get('/local/workspaces/' + self.other + '/jobs?ids=' + job['id']).status_code, 404)


class ApplicationTests(unittest.TestCase):
    def test_local_session_uses_persistent_workspace(self):
        with tempfile.TemporaryDirectory() as folder:
            app = create_app(Path(folder))
            with TestClient(app, base_url='http://127.0.0.1:8787') as client:
                reply = client.post('/local/session', headers={'X-AIEC-Local': '1'})
                self.assertEqual(reply.status_code, 200)
                context = reply.json()
                self.assertEqual(len(context['workspaces']), 2)
                self.assertEqual(context['mode'], 'local_test_data_only')


if __name__ == '__main__':
    unittest.main()
