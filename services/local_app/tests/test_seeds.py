"""Actual upload/API/worker/persistence boundaries; all consumers are fictional."""
import copy
import json
import unittest
from unittest.mock import patch

import test_application
from aiec.api import create_app
from aiec.seeds import Seeds, processing_definition
from aiec.store import Failure


class SeedImportTests(unittest.TestCase):
    def setUp(self):
        self.f = test_application.WorkflowTests()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.c, self.w, self.base = self.f.client, self.f.workspace, self.f.base
        self.local = '/local/workspaces/' + self.w + '/seeds'

    def prepare(self, content=b'person\n0001\n 0001 \n900719925474099312345\n""\nbad\tid\n'):
        setup = self.c.get(self.local + '/setup')
        self.assertEqual(setup.status_code, 200, setup.text)
        authority = setup.json()['data']['usage_policy_ref']
        kb = self.c.post(self.local + '/knowledge-bases', json=dict(name='Fictional high-value seed inputs',
            consumer_namespace='synthetic-customers-v1', identity_fields=['consumer_id'], usage_policy_ref=authority),
            headers={'Idempotency-Key': 'seed-kb'})
        self.assertEqual(kb.status_code, 200, kb.text)
        kb = kb.json()['data']
        mapping = self.f.policy(dict(kind='field_mapping', dataset_kind='consumer',
            fields=[dict(source_field='person', target=dict(id='consumer_id', label='Consumer ID',
                type='identifier', required=True))], identity_fields=['consumer_id']))
        upload = self.c.post(self.base + '/artifacts', data={'purpose': 'seed'},
            files={'file': ('fictional-seeds.csv', content, 'text/csv')},
            headers={'Idempotency-Key': 'seed-file'})
        self.assertEqual(upload.status_code, 200, upload.text)
        self.kb, self.file = kb, upload.json()['data']
        self.payload = dict(file=self.file, mapping_version=mapping,
            usage_policy_ref=authority, knowledge_base_version=kb['version'], calculation_mode='evaluation', purpose='analytics')
        return self.payload

    def test_native_import_keeps_row_ledger_and_persists_to_the_designated_knowledge_base(self):
        payload = self.prepare()
        job = self.f.post('/seed-imports', payload, 202, 'seed-import')
        self.assertEqual(self.f.post('/seed-imports', payload, 202, 'seed-import')['id'], job['id'])
        self.assertTrue(self.f.worker.run_once())
        result = self.f.result(job)['data']
        self.assertEqual((result['valid'], result['duplicates'], result['rejected']), (2, 1, 2))
        saved = self.c.get(self.local + '/versions/' + result['seed_version']['id'])
        self.assertEqual(saved.status_code, 200, saved.text)
        seed = saved.json()['data']
        self.assertEqual(seed['job_id'], job['id'])
        self.assertEqual(seed['knowledge_base_version'], self.kb['version'])
        self.assertEqual(seed['consumer_namespace'], 'synthetic-customers-v1')
        self.assertEqual(seed['identities'], [['0001'], ['900719925474099312345']])
        self.assertTrue(seed['evaluation_only'])
        self.assertEqual(seed['advertising_eligibility'], 'unverified')
        ledger = self.c.get(self.base + '/artifacts/' + result['error_artifact']['version']['id'] + '/content').json()
        self.assertEqual([r['disposition'] for r in ledger['rows']], ['valid', 'duplicate', 'valid', 'rejected', 'rejected'])
        self.assertEqual(ledger['rows'][1]['raw_identity'], [' 0001 '])
        self.assertEqual(ledger['rows'][1]['duplicate_of'], 1)
        history = self.c.get(self.local + '/knowledge-bases/' + self.kb['version']['id'] + '/imports').json()['data']
        self.assertEqual([x['version'] for x in history['items']], [result['seed_version']])
        self.assertEqual(self.c.get(self.base + '/artifacts/' + self.file['version']['id'] + '/content').content,
            b'person\n0001\n 0001 \n900719925474099312345\n""\nbad\tid\n')

    def test_missing_destination_is_rejected_and_never_silently_selects_a_knowledge_base(self):
        payload = self.prepare(b'person\n0001\n')
        payload.pop('knowledge_base_version')
        self.f.post('/seed-imports', payload, 422)
        with self.f.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0], 0)

    def run_import(self, payload=None, key=None):
        job = self.f.post('/seed-imports', self.payload if payload is None else payload, 202, key)
        self.assertTrue(self.f.worker.run_once())
        done = self.c.get(self.base + '/jobs/' + job['id'])
        self.assertEqual(done.status_code, 200, done.text)
        return job, done.json()['data']

    def count(self, kind):
        with self.f.app.state.store.connection() as db:
            return db.execute('SELECT COUNT(*) FROM objects WHERE kind=?', (kind,)).fetchone()[0]

    def test_all_invalid_rows_keep_a_failed_attempt_ledger_without_a_knowledge_base_member(self):
        self.prepare(b'person\n""\ninvalid\tid\n')
        job, done = self.run_import()
        self.assertEqual(done['state'], 'failed', done)
        self.assertIsNone(done['output_version'])
        self.assertEqual(self.count('seed_collection'), 0)
        attempt = self.c.get(self.local + '/attempts/' + job['id']).json()['data']
        self.assertEqual(attempt['state'], 'failed')
        report = self.c.get(self.base + '/artifacts/' + attempt['report']['version']['id'] + '/content').json()
        self.assertEqual((report['valid'], report['rejected']), (0, 2))

    def test_csv_syntax_and_missing_columns_fail_as_jobs_without_partially_saving_valid_prefixes(self):
        for index, content in enumerate([b'person\n0001\n"unterminated', b'other\n0001\n']):
            with self.subTest(content=content):
                if index == 0:
                    self.prepare(content)
                    payload = self.payload
                else:
                    upload = self.c.post(self.base + '/artifacts', data={'purpose': 'seed'},
                        files={'file': ('missing.csv', content, 'text/csv')}, headers={'Idempotency-Key': 'missing-column-file'})
                    self.assertEqual(upload.status_code, 200, upload.text)
                    payload = dict(self.payload, file=upload.json()['data'])
                job, done = self.run_import(payload)
                self.assertEqual(done['state'], 'failed')
                self.assertEqual(done['problems'][0]['status'], 422)
                self.assertEqual(self.count('seed_collection'), 0)

    def test_current_source_withdrawal_blocks_cached_imports_raw_files_reports_results_and_histories(self):
        self.prepare(b'person\n0001\n')
        job, done = self.run_import(key='fixed-seed-submit')
        self.assertEqual(done['state'], 'succeeded')
        data = self.f.result(job)['data']
        with self.f.app.state.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (self.file['version']['id'],))
        self.f.post('/seed-imports', self.payload, 403, 'fixed-seed-submit')
        replay = self.c.post(self.base + '/artifacts', data={'purpose': 'seed'},
            files={'file': ('fictional-seeds.csv', b'person\n0001\n', 'text/csv')},
            headers={'Idempotency-Key': 'seed-file'})
        self.assertEqual(replay.status_code, 403, replay.text)
        paths = [self.local + '/versions/' + data['seed_version']['id'],
            self.local + '/attempts/' + job['id'],
            '/local/workspaces/' + self.w + '/jobs',
            '/local/workspaces/' + self.w + '/jobs?ids=' + job['id'],
            self.base + '/jobs/' + job['id'], self.base + '/jobs/' + job['id'] + '/result',
            self.base + '/artifacts/' + data['error_artifact']['version']['id'] + '/content',
            self.base + '/artifacts/' + self.file['version']['id'] + '/content']
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(self.c.get(path).status_code, 403)
        controls = self.c.get(self.local + '/jobs').json()['data']['items']
        self.assertEqual(controls[0]['id'], job['id'])
        for key in ['input_versions', 'output_version', 'identities', 'file', 'valid']:
            self.assertNotIn(key, controls[0])
        history = self.c.get(self.local + '/knowledge-bases/' + self.kb['version']['id'] + '/imports').json()['data']
        self.assertEqual(history['items'], [])
        self.assertTrue(history['unavailable_history'])

    def test_cross_space_references_wrong_hashes_wrong_mapping_kinds_and_forged_artifact_metadata_are_rejected(self):
        self.prepare(b'person\n0001\n')
        other = '/v1/workspaces/' + self.f.other
        response = self.c.post(other + '/seed-imports', json=self.payload, headers={'Idempotency-Key': 'cross-space-seed'})
        self.assertEqual(response.status_code, 404, response.text)
        changed = copy.deepcopy(self.payload)
        changed['knowledge_base_version']['sha256'] = '0' * 64
        self.f.post('/seed-imports', changed, 409)
        changed = copy.deepcopy(self.payload)
        changed['file']['byte_length'] += 1
        self.f.post('/seed-imports', changed, 409)
        self.f.post('/seed-imports', dict(self.payload, mapping_version=self.kb['version']), 404)
        self.f.post('/seed-imports', dict(self.payload, usage_policy_ref=self.payload['mapping_version']), 404)
        for section in ['/knowledge-bases/' + self.kb['version']['id'], '/versions/' + self.kb['version']['id']]:
            self.assertEqual(self.c.get('/local/workspaces/' + self.f.other + '/seeds' + section).status_code, 404)

    def test_seed_source_cannot_be_replaced_by_an_unregistered_general_attachment(self):
        self.prepare(b'person\n0001\n')
        upload = self.c.post(self.base + '/artifacts', data={'purpose': 'source_data'},
            files={'file': ('general.csv', b'person\n0001\n', 'text/csv')}, headers={'Idempotency-Key': 'general-file'})
        self.assertEqual(upload.status_code, 200, upload.text)
        self.f.post('/seed-imports', dict(self.payload, file=upload.json()['data']), 422)

    def test_cancellation_during_parsing_never_publishes_a_partial_seed_collection(self):
        self.prepare(b'person\n0001\n0002\n0003\n')
        job = self.f.post('/seed-imports', self.payload, 202)
        original = self.f.worker.seeds.calculate
        calls = []
        def calculate(context, check):
            def checking():
                calls.append(1)
                if len(calls) == 2:
                    current = self.c.get(self.base + '/jobs/' + job['id']).json()['data']
                    self.f.post('/jobs/' + job['id'] + ':cancel', dict(expected_revision=current['revision']))
                check()
            return original(context, checking)
        with patch.object(self.f.worker.seeds, 'calculate', side_effect=calculate):
            self.assertTrue(self.f.worker.run_once())
        done = self.c.get(self.base + '/jobs/' + job['id']).json()['data']
        self.assertEqual(done['state'], 'cancelled')
        self.assertEqual(self.count('seed_collection'), 0)
        self.assertEqual(self.c.get(self.local + '/attempts/' + job['id']).json()['data']['state'], 'cancelled')

    def test_transient_failure_is_retryable_while_preserving_the_original_failed_attempt(self):
        self.prepare(b'person\n0001\n')
        with patch.object(self.f.worker.seeds, 'calculate', side_effect=Failure(502, 'Injected local processing failure')):
            job, failed = self.run_import()
        self.assertEqual(failed['state'], 'failed')
        retry = self.f.post('/jobs/' + job['id'] + ':retry', dict(expected_revision=failed['revision']))
        self.assertEqual(retry['input_versions'], job['input_versions'])
        self.assertTrue(self.f.worker.run_once())
        self.assertEqual(self.c.get(self.base + '/jobs/' + retry['id']).json()['data']['state'], 'succeeded')
        self.assertEqual(self.c.get(self.local + '/attempts/' + job['id']).json()['data']['state'], 'failed')

    def test_publication_failure_rolls_back_membership_but_preserves_validation_for_a_retry(self):
        self.prepare(b'person\n0001\n')
        original = self.f.worker.seeds.publish
        def fail_after_publish(*args):
            original(*args)
            raise Failure(502, 'Injected failure after transactional seed writes')
        with patch.object(self.f.worker.seeds, 'publish', side_effect=fail_after_publish):
            job, failed = self.run_import()
        self.assertEqual(self.count('seed_collection'), 0)
        before = self.c.get(self.local + '/attempts/' + job['id']).json()['data']
        self.assertEqual(before['state'], 'failed')
        self.assertIsNotNone(before['report'])
        retry = self.f.post('/jobs/' + job['id'] + ':retry', dict(expected_revision=failed['revision']))
        self.assertTrue(self.f.worker.run_once())
        self.assertEqual(self.count('seed_collection'), 1)
        self.assertEqual(self.c.get(self.local + '/attempts/' + job['id']).json()['data'], before)
        self.assertEqual(self.f.result(retry)['data']['valid'], 1)

    def test_processing_revision_is_fixed_at_submission_and_old_successes_remain_readable(self):
        self.prepare(b'person\n0001\n')
        first, _ = self.run_import()
        saved = self.f.result(first)['data']['seed_version']
        queued = self.f.post('/seed-imports', self.payload, 202)
        original = processing_definition()
        # An explicit definition double emulates a source revision; it does not substitute row processing.
        with patch('aiec.seeds.processing_definition', return_value=dict(original, revision_witness='changed-source')):
            Seeds(self.f.app.state.store, self.f.worker.service.contracts).initialize()
            self.assertTrue(self.f.worker.run_once())
            failed = self.c.get(self.base + '/jobs/' + queued['id']).json()['data']
            self.assertEqual(failed['state'], 'failed')
            self.f.post('/jobs/' + queued['id'] + ':retry', dict(expected_revision=failed['revision']), 409)
            self.assertEqual(self.c.get(self.local + '/versions/' + saved['id']).status_code, 200)
            current = self.c.get(self.local + '/setup').json()['data']['processing_version']
            job, done = self.run_import(dict(self.payload, processing_version=current))
            self.assertEqual(done['state'], 'succeeded')

    def test_knowledge_base_history_is_destination_scoped_and_uses_a_stable_paging_snapshot(self):
        self.prepare(b'person\n0001\n')
        first, _ = self.run_import()
        second, _ = self.run_import()
        path = self.local + '/knowledge-bases/' + self.kb['version']['id'] + '/imports?limit=1'
        page = self.c.get(path).json()['data']
        third, _ = self.run_import()
        next_page = self.c.get(path + '&cursor=' + page['page']['next_cursor']).json()['data']
        self.assertEqual(next_page['items'][0]['version'], self.f.result(first)['data']['seed_version'])
        self.assertFalse(next_page['page']['has_more'])
        another = self.c.post(self.local + '/knowledge-bases', json=dict(name='Another destination',
            consumer_namespace='another-fictional-scope', identity_fields=['consumer_id'],
            usage_policy_ref=self.payload['usage_policy_ref']), headers={'Idempotency-Key': 'another-kb'}).json()['data']
        items = self.c.get(self.local + '/knowledge-bases/' + another['version']['id'] + '/imports').json()['data']['items']
        self.assertEqual(items, [])

    def test_current_policy_read_permission_is_not_reactivated_by_restart_and_blocks_old_receipts(self):
        self.prepare(b'person\n0001\n')
        job, _ = self.run_import(key='before-revoke')
        with self.f.app.state.store.transaction() as db:
            db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'", (self.w,))
        create_app(self.f.path)
        self.assertEqual(self.c.get(self.local + '/setup').status_code, 403)
        self.f.post('/seed-imports', self.payload, 403, 'before-revoke')
        self.assertEqual(self.c.get(self.base + '/jobs/' + job['id'] + '/result').status_code, 403)

    def test_invented_intermediate_identity_is_recorded_but_not_published_as_a_seed(self):
        self.prepare(b'person\n0001\n')
        original = self.f.worker.seeds.calculate
        def corrupt(context, check):
            value = original(context, check)
            value['identities'] = [['INVENTED']]
            return value
        with patch.object(self.f.worker.seeds, 'calculate', side_effect=corrupt):
            job, failed = self.run_import()
        self.assertEqual(failed['state'], 'failed')
        self.assertEqual(self.count('seed_collection'), 0)
        attempt = self.c.get(self.local + '/attempts/' + job['id']).json()['data']
        report = self.c.get(self.base + '/artifacts/' + attempt['report']['version']['id'] + '/content').json()
        self.assertEqual(report['identities'], [['INVENTED']])
        self.assertEqual(report['rows'][0]['identity'], ['0001'])

    def test_same_length_storage_corruption_does_not_keep_the_old_file_version_usable(self):
        self.prepare(b'person\n0001\n')
        with self.f.app.state.store.transaction() as db:
            db.execute('UPDATE objects SET content=? WHERE id=?', (b'person\n0002\n', self.file['version']['id']))
        self.f.post('/seed-imports', self.payload, 409)
        self.assertEqual(self.c.get(self.base + '/artifacts/' + self.file['version']['id'] + '/content').status_code, 409)

    def test_knowledge_base_metadata_rejects_blank_nul_and_invalid_unicode_inputs(self):
        authority = self.c.get(self.local + '/setup').json()['data']['usage_policy_ref']
        for name in [' ', 'a\0b', '\ud800']:
            payload = dict(name=name, consumer_namespace='synthetic', identity_fields=['consumer_id'], usage_policy_ref=authority)
            response = self.c.post(self.local + '/knowledge-bases', content=json.dumps(payload, ensure_ascii=True),
                headers={'Content-Type': 'application/json', 'Idempotency-Key': 'invalid-kb-name'})
            self.assertEqual(response.status_code, 422, response.text)
        self.assertEqual(self.count('seed_knowledge_base'), 0)

    def test_non_ready_and_expired_attachments_cannot_be_reused_even_with_current_metadata(self):
        self.prepare(b'person\n0001\n')
        for changed in [dict(download_state='expired'), dict(download_state='ready', expires_at='2000-01-01T00:00:00Z')]:
            with self.subTest(changed=changed):
                value = dict(self.file, **changed)
                with self.f.app.state.store.transaction() as db:
                    db.execute('UPDATE objects SET body=? WHERE id=?', (json.dumps(value), self.file['version']['id']))
                self.f.post('/seed-imports', dict(self.payload, file=value), 409)
                self.assertEqual(self.c.get(self.base + '/artifacts/' + self.file['version']['id'] + '/content').status_code, 409)
        self.assertEqual(self.count('seed_collection'), 0)

    def test_default_business_and_other_purposes_cannot_fall_back_to_local_analysis(self):
        self.prepare(b'person\n0001\n')
        self.f.post('/seed-imports', {k: v for k, v in self.payload.items() if k not in ['calculation_mode', 'purpose']}, 403)
        for mode, purpose in [('business', 'advertising'), ('business', 'analytics'), ('evaluation', 'advertising'), ('evaluation', 'customer_service'), ('evaluation', 'model_training')]:
            self.f.post('/seed-imports', dict(self.payload, calculation_mode=mode, purpose=purpose), 403)
        with self.f.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0], 0)

    def test_unavailable_old_versions_do_not_block_new_inputs_or_leak_through_shared_history_checks(self):
        self.prepare(b'person\n0001\n')
        self.run_import()
        self.run_import()
        with self.f.app.state.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (self.file['version']['id'],))
        path = self.local + '/knowledge-bases/' + self.kb['version']['id'] + '/imports'
        self.assertEqual(self.c.get(path).json()['data']['items'], [])
        upload = self.c.post(self.base + '/artifacts', data={'purpose': 'seed'},
            files={'file': ('another.csv', b'person\nNEW-ID\n', 'text/csv')}, headers={'Idempotency-Key': 'another-seed-file'})
        self.assertEqual(upload.status_code, 200, upload.text)
        job, done = self.run_import(dict(self.payload, file=upload.json()['data']))
        self.assertEqual(done['state'], 'succeeded')
        page = self.c.get(path).json()['data']
        self.assertEqual([v['version'] for v in page['items']], [self.f.result(job)['data']['seed_version']])
        self.assertTrue(page['unavailable_history'])
