"""Public reply feedback, identity separation, denominator and recovery checks."""
import copy
import json
import unittest
import uuid
from unittest.mock import patch
from aiec.store import encode
from aiec.support_adapter import sign
import test_support_context as fixture


class ReplyEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixture.SupportContextTests(methodName='runTest')
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.configured()
        self.c, self.w, self.base = self.f.c, self.f.w, self.f.base
        self.local = self.f.local + '/evaluation'
        self.store = self.f.app.state.store
        messages = [self.f.message('q', 'Does this work with model A?'),
            dict(self.f.message('a', '🙂 Please confirm the exact model before purchase.', 'assistant'), occurred_at='2026-10-30T10:01:00Z'),
            dict(self.f.message('f', 'This answered my question.'), occurred_at='2026-10-30T10:02:00Z')]
        self.conv = self.f.signed(dict(connection_id=self.f.binding['connection_id'], messages=messages, expected_version=None))['conversation']
        self.ref = self.observe()['version']

    def post(self, path, payload, status=200, key=None):
        r = self.c.post(path, json=payload, headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(r.status_code, status, r.text)
        return r.json().get('data')

    def observe(self, message=None, status=200, key=None):
        return self.post(self.local+'/replies', dict(context_version=self.conv['version'], message_id=message or self.conv['messages'][1]['id']), status, key)

    def payload(self, **changes):
        p = dict(reply_version=self.ref, rating='positive', comment='Operator reviewed the answer.', context_message_id=self.conv['messages'][0]['id'])
        p.update(changes)
        return p

    def native(self, p=None, status=200, key=None):
        return self.post(self.base+'/reply-feedback', p or self.payload(), status, key)

    def review(self, rating='positive', relevance='negative', key=None):
        return self.post(self.local+'/reviews', dict(feedback=self.payload(rating=rating), relevance=relevance), key=key)['data']['feedback']

    def signed(self, p=None, status=200, key=None):
        p = p or self.payload(comment=self.conv['messages'][2]['text'], context_message_id=self.conv['messages'][2]['id'])
        path = self.base+'/reply-feedback'
        raw, key = encode(p).encode(), key or str(uuid.uuid4())
        r = self.c.post(path, content=raw, headers={'Content-Type':'application/json','Idempotency-Key':key,
            'X-AIEC-Support-Adapter':self.f.config['adapter_id'], 'X-AIEC-Support-Signature':sign(self.f.config,'POST',path,raw,key=key)})
        self.assertEqual(r.status_code, status, r.text)
        return r.json().get('data')

    def summary(self, start='2020-01-01T00:00:00Z', end='2090-01-01T00:00:00Z', zone='UTC', status=200):
        return self.post(self.local+'/summary', dict(window=dict(start=start,end=end,time_zone=zone,market='unverified_local_support')), status)

    def count(self, kind):
        with self.store.connection() as db:
            return db.execute('SELECT count(*) FROM objects WHERE kind=?', (kind,)).fetchone()[0]

    def test_reply_observation_keeps_exact_public_quote_and_deduplicates_new_keys(self):
        v = self.observe()
        self.assertEqual(v['version'], self.ref)
        self.assertEqual(v['source_message']['text'], '🙂 Please confirm the exact model before purchase.')
        self.assertFalse(v['model_generation_verified'])
        self.assertFalse(v['delivery_verified'])
        self.observe(self.conv['messages'][0]['id'], 422)
        self.assertEqual(self.count('support_evaluation_reply'), 1)

    def test_no_feedback_is_unknown_and_operator_cannot_become_consumer(self):
        before = self.summary()
        for field in ['quality','relevance','satisfaction']:
            self.assertIsNone(before[field]['ratio'])
        f = self.native()['data']['feedback']
        self.assertEqual(f['actor'], 'reviewer')
        self.assertEqual(self.summary()['satisfaction']['rated'], 0)
        self.native(self.payload(actor='consumer'), 422)
        self.native(self.payload(source={'origin':'production_api'}), 422)

    def test_native_contract_idempotency_and_changed_body_conflict(self):
        first = self.native(key='feedback-once')
        self.assertEqual(self.native(key='feedback-once'), first)
        self.native(self.payload(rating='negative'), 409, 'feedback-once')
        self.assertEqual(self.count('support_evaluation_feedback'), 1)

    def test_review_quality_and_relevance_latest_revision_with_missing_score_unknown(self):
        first = self.review()
        r = self.summary()
        self.assertEqual((r['quality']['positive'],r['quality']['rated'],r['quality']['ratio']), (1,1,'1'))
        self.assertEqual((r['relevance']['positive'],r['relevance']['rated'],r['relevance']['ratio']), (0,1,'0'))
        self.native(self.payload(rating='unrated'))
        r = self.summary()
        self.assertIsNone(r['quality']['ratio'])
        self.assertEqual(r['quality']['unrated'], 1)
        self.assertIsNone(r['relevance']['ratio'])
        self.assertEqual(self.c.get(self.local+'/feedback/'+first['version']['id']).status_code, 200)

    def test_signed_consumer_feedback_counts_separately_and_duplicate_event_alias_is_not_new_vote(self):
        self.review()
        first = self.signed(key='consumer-once')
        self.assertEqual(first['data']['feedback']['actor'], 'consumer')
        self.assertEqual(self.signed(key='consumer-once'), first)
        self.assertEqual(self.signed(key='same-event-new-key'), first)
        self.assertEqual(self.count('support_evaluation_feedback'), 2)
        r = self.summary()
        self.assertEqual((r['satisfaction']['positive'],r['satisfaction']['rated'],r['satisfaction']['ratio']), (1,1,'1'))
        self.assertEqual(r['quality']['rated'], 1)
        self.assertFalse(r['consumer_identity_verified'])
        p = self.payload(rating='negative', comment=self.conv['messages'][2]['text'], context_message_id=self.conv['messages'][2]['id'])
        self.signed(p, 409)

    def test_signed_feedback_rejects_operator_text_internal_or_agent_messages_and_wrong_signature(self):
        self.signed(self.payload(), 403)
        self.signed(self.payload(comment='rewritten', context_message_id=self.conv['messages'][2]['id']), 403)
        self.signed(self.payload(comment=self.conv['messages'][1]['text'], context_message_id=self.conv['messages'][1]['id']), 403)
        p = self.payload(comment=self.conv['messages'][2]['text'], context_message_id=self.conv['messages'][2]['id'])
        path = self.base+'/reply-feedback'
        raw = encode(p).encode()
        r = self.c.post(path, content=raw, headers={'Content-Type':'application/json','Idempotency-Key':'bad',
            'X-AIEC-Support-Adapter':self.f.config['adapter_id'],'X-AIEC-Support-Signature':sign(self.f.config,'POST',path,raw,key='other')})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.count('support_evaluation_feedback'), 0)

    def add_consumer(self, identity, stamp, text, rating):
        current = self.c.get(self.f.local+'/conversations/'+self.f.conversation).json()['data']['conversation']
        message = dict(self.f.message(identity,text), occurred_at=stamp)
        conv = self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[message],expected_version=current['version']),key='message-'+identity)['conversation']
        raw = next(m for m in conv['messages'] if m['external']['external_id'] == identity)
        return self.signed(self.payload(rating=rating,comment=text,context_message_id=raw['id']))

    def test_half_open_exact_fraction_window_and_late_event_does_not_replace_later_source_time(self):
        self.signed()
        self.add_consumer('later','2026-10-30T10:03:00.000000002Z','Not useful now.','negative')
        self.add_consumer('late','2026-10-30T10:03:00.000000001Z','Earlier positive.','positive')
        r = self.summary('2026-10-30T10:03:00.000000001Z','2026-10-30T10:03:00.000000002Z')
        self.assertEqual(r['satisfaction']['ratio'], '1')
        r = self.summary('2026-10-30T10:02:00Z','2026-10-30T10:04:00Z')
        self.assertEqual(r['satisfaction']['ratio'], '0')
        self.assertEqual(sum(v['included'] for v in r['ledger']), 1)

    def test_same_source_time_conflicting_ratings_stay_unknown(self):
        self.signed()
        self.add_consumer('tie','2026-10-30T10:02:00Z','Contradictory feedback at same time.','negative')
        r = self.summary('2026-10-30T10:02:00Z','2026-10-30T10:03:00Z')
        self.assertIsNone(r['satisfaction']['ratio'])
        self.assertTrue(r['groups'][0]['conflict'])
        self.assertEqual({v['reason'] for v in r['ledger']}, {'conflicting_same_time'})

    def test_source_withdrawal_hides_receipts_summaries_pages_and_improvement(self):
        f = self.review(key='review-cached')
        plan = self.post(self.local+'/improvements',dict(feedback_version=f['version'],reason='Response needs a direct answer.',action='Review source knowledge and compare the next independently rated reply.'),key='plan-once')
        self.assertEqual(plan['state'], 'planned')
        with self.store.transaction() as db:
            db.execute("UPDATE origins SET origin='quarantined' WHERE id=?", (self.conv['messages'][1]['source']['id'],))
        self.assertEqual(self.c.get(self.local+'/feedback/'+f['version']['id']).status_code, 403)
        self.assertEqual(self.c.get(self.local+'/improvements/'+plan['version']['id']).status_code, 403)
        self.post(self.local+'/reviews',dict(feedback=self.payload(),relevance='negative'),403,key='review-cached')
        self.assertEqual(self.c.get(self.local+'/feedback').json()['data']['items'], [])
        r = self.summary()
        self.assertEqual(r['unavailable_count'], 1)
        self.assertIsNone(r['quality']['ratio'])

    def test_improvement_exact_feedback_reason_action_persist_and_retry(self):
        f = self.review()
        p = dict(feedback_version=f['version'],reason='The answer did not resolve compatibility.',action='Update the compatibility knowledge and independently review a new answer.')
        first = self.post(self.local+'/improvements',p,key='plan')
        self.assertEqual(self.post(self.local+'/improvements',p,key='plan'), first)
        self.assertEqual(self.count('support_evaluation_improvement'), 1)
        self.post(self.local+'/improvements',dict(p,action=''),422)
        value = self.c.get(self.local+'/improvements/'+first['version']['id']).json()['data']
        self.assertEqual(value['input_versions'], [f['version']])
        self.assertEqual(value['action'], p['action'])

    def test_page_is_snapshot_bound_and_other_workspace_cannot_read_or_vote(self):
        self.review()
        self.native(self.payload(rating='negative'))
        first = self.c.get(self.local+'/feedback?limit=1').json()['data']
        self.native(self.payload(rating='unrated'))
        tail = self.c.get(self.local+'/feedback?limit=1&cursor='+first['page']['next_cursor']).json()['data']
        self.assertEqual(len(tail['items']), 1)
        self.assertEqual(tail['items'][0]['feedback']['rating'], 'positive')
        other = self.f.f.other
        r = self.c.get('/local/workspaces/'+other+'/support/evaluation/replies/'+self.ref['id'])
        self.assertEqual(r.status_code, 404)
        self.post('/v1/workspaces/'+other+'/reply-feedback',self.payload(),404)

    def test_permission_revocation_blocks_new_writes_but_keeps_readable_original_receipt(self):
        first = self.native(key='original')
        with self.store.transaction() as db:
            db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'", (self.w,))
        self.assertEqual(self.native(key='original'), first)
        self.native(status=403)
        with self.store.transaction() as db:
            db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.read'", (self.w,))
        self.native(status=403,key='original')

    def test_invalid_window_timezone_query_and_transaction_rollback(self):
        self.summary(zone='No/SuchZone',status=422)
        self.summary(start='2026-11-01T00:00:00Z',end='2026-10-01T00:00:00Z',status=422)
        self.assertEqual(self.c.get(self.local+'/feedback?limit=1&limit=2').status_code, 422)
        original = self.f.app.state.reply_evaluation.contracts.definition
        def reject_feedback(file, name, value):
            if name == 'Feedback':
                raise RuntimeError('rollback after source and feedback insertion')
            return original(file, name, value)
        with patch.object(self.f.app.state.reply_evaluation.contracts,'definition',side_effect=reject_feedback):
            with self.assertRaises(RuntimeError):
                self.native()
        self.assertEqual(self.count('support_evaluation_feedback'), 0)
        self.assertEqual(self.count('support_evaluation_source'), 0)

    def test_three_replies_have_independent_two_of_three_denominators(self):
        self.review(rating='positive',relevance='negative')
        self.signed()
        for index, rating in enumerate(['negative','positive']):
            current = self.c.get(self.f.local+'/conversations/'+self.f.conversation).json()['data']['conversation']
            messages = [dict(self.f.message('answer-'+str(index),'A second explicit answer '+str(index),'assistant'),occurred_at='2026-10-30T11:00:00Z'),
                dict(self.f.message('rating-'+str(index),'Consumer response '+str(index)),occurred_at='2026-10-30T11:01:00Z')]
            self.conv = self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=messages,expected_version=current['version']),key='three-'+str(index))['conversation']
            self.ref = self.observe(self.conv['messages'][-2]['id'])['version']
            self.review(rating=rating,relevance='positive')
            self.signed(self.payload(rating=rating,comment=self.conv['messages'][-1]['text'],context_message_id=self.conv['messages'][-1]['id']))
        summary = self.summary()
        for field in ['quality','relevance','satisfaction']:
            self.assertEqual((summary[field]['positive'],summary[field]['rated'],summary[field]['ratio']), (2,3,'2/3'))
        self.assertEqual(summary['feedback_versions_in_window'], 6)


if __name__ == '__main__':
    unittest.main()
