"""Fixed semantic history reports, distinct from service-performance metrics."""
import copy
import unittest
import uuid
from unittest.mock import patch
import test_meanings
from aiec.store import encode


class HistoryAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.f=test_meanings.MeaningTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.store=self.f.c,self.f.w,self.f.store
        self.local='/local/workspaces/'+self.w+'/support/history'
        self.setup=self.f.get(self.local+'/setup')
        self.payload=dict(connection_ids=[self.f.f.binding['connection_id']],
            window=dict(start='2026-10-30T00:00:00Z',end='2026-10-31T00:00:00Z',time_zone='UTC',market='fictional'),
            keywords=None,retention_policy_ref=self.setup['retention_policy_ref'])

    def archive(self,ctx=None):
        return self.f.request(self.f.base+'/conversation-history:archive',dict(conversation_version=ctx or self.f.ctx,
            retention_policy_ref=self.setup['retention_policy_ref'],access_policy_ref=self.setup['access_policy_ref']))['data']['archive_version']

    def analyse(self,p=None,key=None,status=200):
        return self.f.request(self.local+'/analyses',p or self.payload,status,key)

    def test_fixed_report_reuses_producers_deduplicates_contexts_and_has_quote_evidence(self):
        _,meaning=self.f.complete()
        newer=self.f.f.signed(dict(self.f.ingestion,expected_version=self.f.ctx,messages=[self.f.f.message('third','Another question.')]),key='newer')['conversation']
        self.archive(newer['version']);self.archive()
        # A late archive of an older version must not become the selected context.
        r=self.analyse(key='fixed-report');a=r['analysis']
        self.assertEqual(a['counts'],dict(matched_archives=2,selected_conversations=1,analyzed_conversations=0,unknown_conversations=1))
        self.assertEqual(a['conversations'][0]['context_version'],newer['version'])
        self.assertEqual(len(a['superseded_archives']),1)
        self.assertEqual(r,self.analyse(key='fixed-report'))
        self.assertEqual(self.f.encoder.calls,1)
        p=dict(self.payload,keywords='Paris');r2=self.analyse(p)
        self.assertEqual(r2['analysis']['counts']['unknown_conversations'],1)
        self.assertFalse(r2['verified_facts'])

    def test_successful_semantic_report_is_fixed_after_new_messages_and_downloadable(self):
        _,meaning=self.f.complete();ref=self.archive();r=self.analyse(key='report-once')
        a=r['analysis'];self.assertEqual(a['counts']['analyzed_conversations'],1)
        self.assertTrue(a['topics']);self.assertTrue(a['entities']);self.assertTrue(a['cooccurrences'])
        self.assertEqual(a['conversations'][0]['semantic']['meaning_version'],meaning['version'])
        entity=a['entities'][0];self.assertEqual(entity['conversation_count'],1)
        self.assertEqual(entity['evidence'][0]['archive_version'],ref)
        saved=self.f.get(self.local+'/analyses/'+r['version']['id']);self.assertEqual(saved,r)
        content=self.c.get(self.f.base+'/artifacts/'+r['artifact']['version']['id']+'/content')
        self.assertEqual(content.status_code,200,content.text);self.assertEqual(content.json()['analysis'],a)
        self.f.f.signed(dict(self.f.ingestion,expected_version=self.f.ctx,messages=[self.f.f.message('new','Not the same question.')]),key='after-report')
        self.assertEqual(self.f.get(self.local+'/analyses/'+r['version']['id']),saved)
        self.assertEqual(self.analyse(key='report-once'),saved)
        self.assertEqual(self.f.encoder.calls,1)

    def test_withdrawn_source_hides_saved_report_artifact_and_cached_command(self):
        self.f.complete();self.archive();r=self.analyse(key='revoked')
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.f.payload['entity_version']['id'],))
        self.f.get(self.local+'/analyses/'+r['version']['id'],403)
        self.f.get(self.f.base+'/artifacts/'+r['artifact']['version']['id']+'/content',403)
        self.analyse(key='revoked',status=403)

    def test_unknown_empty_invalid_scope_and_atomic_publication(self):
        r=self.analyse();self.assertEqual(r['analysis']['counts']['selected_conversations'],0)
        self.assertEqual(r['analysis']['topics'],[])
        self.archive();r=self.analyse();self.assertEqual(r['analysis']['counts']['unknown_conversations'],1)
        self.analyse(dict(self.payload,connection_ids=self.payload['connection_ids']*2),status=422)
        self.analyse(dict(self.payload,keywords='bad\x00'),status=422)
        original=self.store.put
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        def fail(db,w,kind,*a,**kw):
            if kind=='support_history_analysis':raise RuntimeError('injected publication failure')
            return original(db,w,kind,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):
            with self.assertRaisesRegex(RuntimeError,'injected'):self.analyse()
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
        other=next(x['id'] for x in self.c.post('/local/session').json()['workspaces'] if x['id']!=self.w)
        self.f.get(self.local.replace(self.w,other)+'/analyses/'+r['version']['id'],404)

    def test_internal_messages_excluded_and_partial_analysis_coverage_has_denominator(self):
        self.f.complete();self.archive()
        old=self.f.f.conversation;self.f.f.conversation=str(uuid.uuid4())
        c=self.f.f.signed(dict(self.f.ingestion,expected_version=None,messages=[self.f.f.message('other','Unknown corpus'),dict(self.f.f.message('private','PRIVATE-ONLY', 'agent'),visibility='internal')]),key='other-corpus')['conversation']
        self.archive(c['version']);self.f.f.conversation=old
        r=self.analyse();a=r['analysis'];self.assertEqual(a['counts']['selected_conversations'],2)
        self.assertEqual(a['counts']['analyzed_conversations'],1);self.assertEqual(a['counts']['unknown_conversations'],1)
        self.assertNotIn('PRIVATE-ONLY',encode(a));self.assertTrue(all(x['analyzed_denominator']==1 for x in a['topics']+a['entities']))

    def test_two_analyzed_conversations_are_counted_once_each_and_pages_remain_fixed(self):
        self.f.complete();self.archive()
        self.f.f.conversation=str(uuid.uuid4())
        self.f.conversation=self.f.f.signed(dict(self.f.ingestion,expected_version=None),key='second-analyzed')['conversation']
        self.f.ctx=self.f.conversation['version'];self.f.payload.update(conversation_version=self.f.ctx,
            intent_version=self.f.producer(self.f.intentlocal,'intent:classify'),entity_version=self.f.producer(self.f.entitylocal,'entities:extract'))
        self.f.complete();self.archive();r=self.analyse()
        self.assertEqual(r['analysis']['counts']['analyzed_conversations'],2)
        self.assertTrue(any(x['conversation_count']==2 for x in r['analysis']['entities']))
        self.assertTrue(all(x['conversation_count']<=x['analyzed_denominator']==2 for x in r['analysis']['cooccurrences']))
        self.analyse();first=self.f.get(self.local+'/analyses?limit=1');self.assertTrue(first['page']['has_more'])
        self.analyse();cursor=first['page']['next_cursor']
        second=self.f.get(self.local+'/analyses?limit=1&cursor='+cursor)
        self.assertEqual(first['page']['snapshot_version'],second['page']['snapshot_version'])
        self.assertFalse(second['page']['has_more']);self.assertNotEqual(first['items'][0]['version'],second['items'][0]['version'])
        self.assertNotIn('analysis',first['items'][0])

    def test_report_integrity_and_current_read_permission_are_rechecked(self):
        self.f.complete();self.archive();r=self.analyse()
        with self.store.transaction() as db:
            saved=db.execute('SELECT body FROM objects WHERE id=?',(r['version']['id'],)).fetchone()[0]
            changed=copy.deepcopy(r);changed['analysis']['counts']['analyzed_conversations']=99
            db.execute('UPDATE objects SET body=? WHERE id=?',(encode(changed),r['version']['id']))
        self.f.get(self.local+'/analyses/'+r['version']['id'],409)
        with self.store.transaction() as db:
            db.execute('UPDATE objects SET body=? WHERE id=?',(saved,r['version']['id']))
            db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.read'",(self.w,))
        self.f.get(self.local+'/analyses/'+r['version']['id'],403)
        self.f.get(self.f.base+'/artifacts/'+r['artifact']['version']['id']+'/content',403)
