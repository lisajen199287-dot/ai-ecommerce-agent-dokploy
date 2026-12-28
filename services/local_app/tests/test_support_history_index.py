"""Derived index parity, precision, migration, rollback and source-guard seams."""
import unittest
from unittest.mock import patch
import test_support_history as fixture


class HistoryIndexTests(unittest.TestCase):
    def setUp(self):
        self.h=fixture.SupportHistoryTests(methodName='runTest');self.h.setUp();self.addCleanup(self.h.doCleanups)
        self.store=self.h.store;self.history=self.h.f.app.state.support_history

    def test_actual_fts_and_time_index_disclosed_and_literal_queries_match_original_text(self):
        setup=self.h.c.get(self.h.local+'/setup').json()['data'];self.assertEqual(setup['search_index']['engine'],'sqlite_fts5_trigram')
        texts=['🙂中文 与 100%_ 和 O\'Reilly，"quoted": NEAR OR * colon:   Straße café。','Only another unrelated sentence.']
        values=[]
        for text in texts:
            conversation=self.h.conversation(text=text);self.h.archive(conversation);values.append(conversation)
        for word in ['🙂中文','中文','🙂','100%_',"o'reilly",'"quoted"','NEAR OR *','colon:','   ','STRASSE','café','不存在']:
            result=self.h.search(self.h.search_payload(keywords=word))['data']['items']
            expected={v['version']['id'] for v,t in zip(values,texts) if word.casefold() in t.casefold()}
            self.assertEqual({v['version']['id'] for v in result},expected,word)
        with self.store.connection() as db:
            plan=[tuple(v) for v in db.execute('EXPLAIN QUERY PLAN SELECT archive FROM support_history_index_rows WHERE workspace=? AND connection=? AND time_key>=? AND time_key<?',
                (self.h.w,self.h.f.binding['connection_id'],'0','9'))]
        self.assertTrue(any('support_history_time_scope' in v[-1] for v in plan),plan)

    def test_nanosecond_half_open_window_and_equivalent_offsets_are_not_float_rounded(self):
        conversation=self.h.conversation(messages=[dict(self.h.f.message(text='Exact one nanosecond.'),occurred_at='2026-10-30T10:00:00.000000001Z')])
        self.h.archive(conversation)
        window=dict(start='2026-10-30T18:00:00.000000001+08:00',end='2026-10-30T10:00:00.000000002Z',time_zone='UTC',market='fictional')
        self.assertEqual(self.h.search(self.h.search_payload(window=window))['data']['items'],[conversation])
        window.update(start='2026-10-30T10:00:00Z',end='2026-10-30T10:00:00.000000001Z')
        self.assertEqual(self.h.search(self.h.search_payload(window=window))['data']['items'],[])

    def test_warm_unmatched_query_does_not_materialize_every_raw_conversation(self):
        for n in range(3):
            conversation=self.h.conversation(text='Distinct history source '+str(n));self.h.archive(conversation)
        with patch.object(self.history.context,'raw_messages',side_effect=AssertionError('warm query reloaded raw text')):
            self.assertEqual(self.h.search(self.h.search_payload(keywords='nothing-matches-here'))['data']['items'],[])
        original=self.history.context.raw_messages
        with patch.object(self.history.context,'raw_messages',wraps=original) as calls:
            self.assertEqual(len(self.h.search(self.h.search_payload(keywords='source 1'))['data']['items']),1)
            self.assertEqual(calls.call_count,1)

    def test_legacy_archives_backfill_index_without_rewriting_archive_or_source(self):
        conversation=self.h.conversation(text='Legacy source keeps 0001.');ref=self.h.archive(conversation)['data']['archive_version'];before=self.h.read(ref)
        with self.store.transaction() as db:
            db.execute("INSERT INTO support_history_fts(support_history_fts) VALUES('delete-all')")
            db.execute('DELETE FROM support_history_index_rows');db.execute('DELETE FROM support_history_index_heads')
        self.assertEqual(self.h.search(self.h.search_payload(keywords='0001'))['data']['items'],[conversation])
        self.assertEqual(self.h.read(ref),before)
        self.assertEqual(self.h.count(),1)

    def test_incomplete_index_rebuilds_without_false_empty_results(self):
        conversation=self.h.conversation(text='Complete source phrase.');self.h.archive(conversation)
        with self.store.transaction() as db:db.execute('DELETE FROM support_history_index_rows')
        self.assertEqual(self.h.search(self.h.search_payload(keywords='source phrase'))['data']['items'],[conversation])

    def test_index_publication_fault_rolls_back_archive_rows_and_token_postings(self):
        conversation=self.h.conversation(text='Atomic fictional keyword.');write=self.history.index.write
        def fault(*args):
            write(*args);raise RuntimeError('index publication fault')
        with patch.object(self.history.index,'write',side_effect=fault),self.assertRaisesRegex(RuntimeError,'index publication fault'):
            self.h.archive(conversation)
        self.assertEqual(self.h.count(),0)
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM support_history_index_rows').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM support_history_index_heads').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM support_history_fts WHERE support_history_fts MATCH ?',('"Atomic"',)).fetchone()[0],0)
        self.h.archive(conversation);self.assertEqual(len(self.h.search()['data']['items']),1)

    def test_index_budget_rejects_whole_new_archive_without_truncating_prior_data(self):
        first=self.h.conversation(text='a');self.h.archive(first);second=self.h.conversation(text='Too many characters.')
        with patch('aiec.support_history_index.MAX_CHARACTERS',3):self.h.archive(second,413)
        self.assertEqual(self.h.count(),1)
        self.assertEqual(self.h.search()['data']['items'],[first])

    def test_even_unmatched_warm_index_rechecks_current_source_permission(self):
        conversation=self.h.conversation(text='Immutable indexed source.');self.h.archive(conversation)
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(conversation['version']['id'],))
        self.h.search(self.h.search_payload(keywords='does-not-match'),403)

    def test_unknown_absolute_query_offset_is_an_explicit_input_error(self):
        payload=self.h.search_payload();payload['window']['start']='2026-10-30T00:00:00-00:00'
        self.h.search(payload,422)

    def test_unknown_source_offset_rejects_whole_ingress_and_allows_corrected_retry(self):
        payload=dict(connection_id=self.h.f.binding['connection_id'],messages=[self.h.f.message(),
            dict(self.h.f.message('m2'),occurred_at='2026-10-30T10:00:00-00:00')],expected_version=None)
        self.h.f.signed(payload,status=422,key='offset-retry')
        with self.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM support_heads WHERE workspace=?',(self.h.w,)).fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM support_ingest_commands WHERE workspace=?',(self.h.w,)).fetchone()[0],0)
        payload['messages'][1]['occurred_at']='2026-10-30T10:00:00Z'
        conversation=self.h.f.signed(payload,key='offset-retry')['conversation']
        self.assertEqual(len(conversation['messages']),2)

    def test_time_only_fallback_and_return_to_fts_keep_matching_behavior(self):
        conversation=self.h.conversation(text='Fallback literal 🙂 record.');self.h.archive(conversation)
        self.history.index.fts=False
        self.assertEqual(self.h.search(self.h.search_payload(keywords='literal 🙂'))['data']['items'],[conversation])
        self.history.index.fts=True
        self.assertEqual(self.h.search(self.h.search_payload(keywords='literal 🙂'))['data']['items'],[conversation])


if __name__=='__main__':unittest.main()
