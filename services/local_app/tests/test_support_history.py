"""History through signed ingress, public contracts, current policy and stable cursors."""
import copy
import unittest
import uuid
from unittest.mock import patch
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.store import encode
import test_support_context as fixture


class SupportHistoryTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SupportContextTests(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.configured()
        self.c, self.w, self.base = self.f.c, self.f.w, self.f.base
        self.local = self.f.local + '/history'
        self.setup = self.c.get(self.local + '/setup').json()['data']
        self.store = self.f.app.state.store

    def conversation(self, text='🙂 Order ORD-0001, keep the original wording.', messages=None):
        self.f.conversation = str(uuid.uuid4())
        return self.f.signed(dict(connection_id=self.f.binding['connection_id'],
            messages=messages or [self.f.message(text=text)], expected_version=None), key=str(uuid.uuid4()))['conversation']

    def archive_payload(self, conversation):
        return dict(conversation_version=conversation['version'],
            retention_policy_ref=self.setup['retention_policy_ref'], access_policy_ref=self.setup['access_policy_ref'])

    def archive(self, conversation, status=200, key=None, payload=None):
        response = self.c.post(self.base + '/conversation-history:archive',
            json=payload or self.archive_payload(conversation), headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(response.status_code, status, response.text)
        return response.json().get('data')

    def search_payload(self, **changes):
        value = dict(connection_ids=[self.f.binding['connection_id']],
            window=dict(start='2026-10-30T00:00:00Z', end='2026-10-31T00:00:00Z', time_zone='UTC', market='fictional'),
            keywords=None, page=dict(limit=20, cursor=None), retention_policy_ref=self.setup['retention_policy_ref'])
        value.update(changes)
        return value

    def search(self, payload=None, status=200):
        response = self.c.post(self.base + '/conversation-history:search', json=payload or self.search_payload())
        self.assertEqual(response.status_code, status, response.text)
        return response.json().get('data')

    def read(self, ref, status=200):
        response = self.c.get(self.local + '/archives/' + ref['id'])
        self.assertEqual(response.status_code, status, response.text)
        return response.json().get('data')

    def count(self):
        with self.store.connection() as db:
            return db.execute("SELECT count(*) FROM objects WHERE kind='support_archive'").fetchone()[0]

    def test_archive_deduplicates_exact_versions_and_preserves_source_and_identity(self):
        messages = [self.f.message(text='🙂原话 ORD-0001'),
            dict(self.f.message('m2', '内部备注 0001', 'agent'), visibility='internal')]
        conversation = self.conversation(messages=messages)
        archived = self.archive(conversation, key='archive-once')['data']
        self.assertEqual(self.archive(conversation, key='archive-once')['data'], archived)
        self.assertEqual(self.archive(conversation)['data']['archive_version'], archived['archive_version'])
        self.assertEqual(self.count(), 1)
        value = self.read(archived['archive_version'])
        self.assertEqual(value['conversation'], conversation)
        self.assertEqual(value['archive']['consumer_id'], conversation['consumer_id'])
        self.assertEqual(value['analysis']['sender_counts'], dict(consumer=1, agent=1, assistant=0, system=0))
        self.assertEqual(value['analysis']['internal_messages'], 1)
        self.assertFalse(value['analysis']['consumer_identity_verified'])
        self.assertEqual(self.search()['data']['items'], [conversation])

    def test_new_messages_do_not_rewrite_saved_archive_or_historical_search(self):
        first = self.conversation()
        ref = self.archive(first)['data']['archive_version']
        second = self.f.signed(dict(connection_id=self.f.binding['connection_id'],
            messages=[self.f.message('m2', 'Second fixed message.')], expected_version=first['version']), key='new-turn')['conversation']
        self.assertEqual(self.read(ref)['conversation'], first)
        self.assertEqual(self.search()['data']['items'], [first])
        self.archive(second)
        self.assertEqual({v['version']['id'] for v in self.search()['data']['items']},
            {first['version']['id'], second['version']['id']})

    def test_time_and_keyword_must_match_the_same_message_and_half_open_window(self):
        conversation = self.conversation(messages=[self.f.message(text='At start.'),
            dict(self.f.message('m2', 'Outside keyword.'), occurred_at='2026-10-30T11:00:00Z')])
        self.archive(conversation)
        window = dict(start='2026-10-30T10:00:00Z', end='2026-10-30T11:00:00Z', time_zone='Asia/Shanghai', market='fictional')
        self.assertEqual(self.search(self.search_payload(window=window, keywords='start'))['data']['items'], [conversation])
        self.assertEqual(self.search(self.search_payload(window=window, keywords='Outside'))['data']['items'], [])

    def test_literal_unicode_keyword_empty_result_and_invalid_query(self):
        conversation = self.conversation(text='🙂 Keep 100%_ and O\'Reilly literal. 0001')
        self.archive(conversation)
        for word in ['🙂', '100%_', "o'reilly", '0001']:
            self.assertEqual(len(self.search(self.search_payload(keywords=word))['data']['items']), 1)
        value = self.search(self.search_payload(keywords='no-such-message'))['data']
        self.assertEqual(value['items'], [])
        self.assertFalse(value['page']['has_more'])
        self.search(self.search_payload(keywords='bad\x00query'), 422)
        self.search(self.search_payload(window=dict(start='2026-10-31T00:00:00Z', end='2026-10-30T00:00:00Z', time_zone='UTC', market='fictional')), 422)
        payload = self.search_payload()
        payload['window']['time_zone'] = 'Unknown/Zone'
        self.search(payload, 422)
        self.search(self.search_payload(connection_ids=[self.f.binding['connection_id']]*2), 422)

    def test_cursor_freezes_archive_membership_and_binds_filters_and_space(self):
        conversations = [self.conversation(text='Fictional history ' + str(n)) for n in range(3)]
        for conversation in conversations:
            self.archive(conversation)
        payload = self.search_payload(page=dict(limit=1, cursor=None))
        first = self.search(payload)['data']
        seen = list(first['items'])
        self.archive(self.conversation(text='New after first page.'))
        cursor = first['page']['next_cursor']
        while cursor:
            current = self.search(dict(payload, page=dict(limit=1, cursor=cursor)))['data']
            self.assertEqual(current['page']['snapshot_version'], first['page']['snapshot_version'])
            seen += current['items']
            cursor = current['page']['next_cursor']
        self.assertEqual({v['version']['id'] for v in seen}, {v['version']['id'] for v in conversations})
        stale = dict(payload, page=dict(limit=1, cursor=first['page']['next_cursor']))
        self.search(dict(stale, keywords='changed'), 409)
        self.search(dict(stale, page=dict(limit=2, cursor=first['page']['next_cursor'])), 409)
        response = self.c.post('/v1/workspaces/' + self.f.f.other + '/conversation-history:search', json=stale)
        self.assertIn(response.status_code, [403, 404])

    def test_source_revocation_blocks_archive_read_search_and_cached_command(self):
        conversation = self.conversation()
        ref = self.archive(conversation, key='original')['data']['archive_version']
        with self.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (conversation['version']['id'],))
        self.read(ref, 403)
        self.search(status=403)
        self.archive(conversation, 403, key='original')

    def test_archive_revocation_also_blocks_cached_result(self):
        conversation = self.conversation()
        ref = self.archive(conversation, key='original')['data']['archive_version']
        with self.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (ref['id'],))
        self.read(ref, 403)
        self.archive(conversation, 403, key='original')

    def test_policy_change_and_permission_withdrawal_do_not_replay_prior_success(self):
        conversation = self.conversation()
        ref = self.archive(conversation, key='same')['data']['archive_version']
        with self.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (self.setup['retention_policy_ref']['id'],))
        self.search(status=403)
        self.read(ref, 403)
        self.archive(conversation, 403, key='same')

    def test_read_permission_is_separate_from_archive_write_and_cross_space(self):
        conversation = self.conversation()
        ref = self.archive(conversation)['data']['archive_version']
        with self.store.transaction() as db:
            db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'", (self.w,))
        self.read(ref)
        self.archive(conversation, 403)
        self.assertEqual(self.c.get('/local/workspaces/' + self.f.f.other + '/support/history/archives/' + ref['id']).status_code, 404)
        with self.store.transaction() as db:
            db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.read'", (self.w,))
        self.search(status=403)
        self.read(ref, 403)

    def test_unknown_platform_retention_cannot_be_promoted_to_fixture_permission(self):
        conversation = self.conversation()
        with self.store.transaction() as db:
            row = db.execute('SELECT ref FROM support_connections WHERE id=?', (self.f.binding['connection_id'],)).fetchone()
            import json
            old = self.store.object(db, self.w, json.loads(row[0])['id'], 'support_connection')[0]
            body = {k:copy.deepcopy(v) for k,v in old.items() if k!='version'}
            body['definition']['fixture_only'] = False
            replacement = self.store.put(db, self.w, 'support_connection', body)
            db.execute('UPDATE support_connections SET ref=? WHERE id=?', (encode(replacement['version']), self.f.binding['connection_id']))
        self.archive(conversation, 403)
        self.search(status=403)
        self.assertEqual(self.count(), 0)

    def test_publication_failure_rolls_back_archive_and_retry_keeps_exact_context(self):
        conversation = self.conversation()
        put = self.store.put
        def fail(db,w,kind,*args,**kwargs):
            if kind=='support_archive':
                raise RuntimeError('archive publication fault')
            return put(db,w,kind,*args,**kwargs)
        with patch.object(self.store, 'put', side_effect=fail):
            with TestClient(self.f.app, base_url='http://127.0.0.1:8787', headers=dict(self.c.headers), raise_server_exceptions=False) as client:
                response=client.post(self.base+'/conversation-history:archive', json=self.archive_payload(conversation), headers={'Idempotency-Key':'retry'})
                self.assertEqual(response.status_code,500)
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.read(self.archive(conversation, key='retry')['data']['archive_version'])['conversation'], conversation)

    def test_restart_keeps_archives_policies_and_original_messages(self):
        conversation = self.conversation()
        ref = self.archive(conversation)['data']['archive_version']
        before = self.read(ref)
        app = create_app(self.f.f.path, support_adapter_profile=self.f.profile_file)
        with TestClient(app, base_url='http://127.0.0.1:8787', headers=dict(self.c.headers)) as client:
            response = client.get(self.local + '/archives/' + ref['id'])
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()['data'], before)


if __name__ == '__main__':
    unittest.main()
