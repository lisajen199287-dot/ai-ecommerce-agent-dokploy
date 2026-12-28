"""Manual sentence/source statements are versioned drafts, never automatic fact approval."""
import copy
import json
import unittest
import uuid
from unittest.mock import patch
import test_copy_generation as fixture
from aiec.store import digest,encode


class CopySourceReviewTests(unittest.TestCase):
    def setUp(self):
        self.f=fixture.CopyGenerationTests('runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.w,self.base=self.f.c,self.f.w,self.f.base
        job=self.f.queue();self.assertEqual(self.f.runjob(job)['state'],'succeeded')
        self.copy=self.f.f.f.result(job)['data']['copies'][0];self.local='/local/workspaces/'+self.w+'/copy/source-reviews'
        self.path=self.local+'/context/'+self.copy['version']['id']

    def get(self,p,status=200):
        r=self.c.get(p);self.assertEqual(r.status_code,status,r.text[:600]);return r.json().get('data')

    def context(self):return self.get(self.path)

    def payload(self,ready=True):
        ctx=self.context();point=ctx['source']['selling_points'][0]['claim']
        evidence=dict(point_index=0,quote=point,position=dict(start=0,end=len(point.encode('utf-16-le'))//2,offset_unit='utf16_code_unit'))
        return dict(copy_version=self.copy['version'],selling_points_version=ctx['selling_points_version'],expected_review_version=ctx['review_version'],entries=[dict(unit_id=v['id'],disposition='supported' if ready else 'unknown',evidence=[evidence] if ready else [],note='Explicit fictional operator source assessment, not a business fact verdict') for v in ctx['units']],language_assessment='matches_request' if ready else 'unknown',style_assessment='matches_request' if ready else 'unknown',limitations_checked=ready,confirmed_local_processing=True)

    def post(self,p=None,status=200,key=None):
        r=self.c.post(self.local,json=p or self.payload(),headers={'Idempotency-Key':key or str(uuid.uuid4())});self.assertEqual(r.status_code,status,r.text[:800]);return r.json().get('data')

    def test_full_review_is_saved_with_actor_and_exact_units_then_local_draft_is_available(self):
        ctx=self.context();self.assertIsNone(ctx['review_version']);r=self.post(key='once');self.assertEqual(r['state'],'reviewed_for_local_draft')
        self.assertEqual(r['copy_version'],self.copy['version']);self.assertTrue(r['reviewed_by']);self.assertFalse(r['facts_verified']);self.assertFalse(r['advertising_approved']);self.assertFalse(r['automatic_factuality_passed'])
        self.assertEqual([e['unit'] for e in r['entries']],ctx['units'])
        self.assertEqual(self.get(self.local+'/'+r['version']['id']),r)
        draft=self.get(self.local+'/draft/'+self.copy['version']['id']);self.assertEqual(draft['copy'],self.copy);self.assertEqual(draft['review_version'],r['version']);self.assertFalse(draft['advertising_approved'])
        raw=self.c.get(self.base+'/artifacts/'+r['artifact']['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text[:300]);self.assertEqual(digest(raw.content),r['artifact']['version']['sha256'])
        self.assertEqual(raw.json()['entries'],r['entries']);self.assertEqual(self.context()['review_version'],r['version'])

    def test_unknown_unsupported_language_style_or_unchecked_limits_cannot_become_ready(self):
        for patcher in [lambda p:p['entries'][0].update(disposition='unknown'),lambda p:p['entries'][0].update(disposition='unsupported'),lambda p:p.update(language_assessment='needs_changes'),lambda p:p.update(style_assessment='unknown'),lambda p:p.update(limitations_checked=False)]:
            p=self.payload();patcher(p);r=self.post(p);self.assertEqual(r['state'],'changes_required');self.assertTrue(r['blockers']);self.get(self.local+'/draft/'+self.copy['version']['id'],409)
        ctx=self.context();self.assertEqual(len(self.get(self.local+'/history/'+self.copy['version']['id'])['items']),5)

    def test_every_unit_needs_exactly_one_statement_and_supported_needs_a_valid_fixed_quote(self):
        p=self.payload();self.post(dict(p,entries=p['entries'][:-1]),422)
        self.post(dict(p,entries=p['entries']+[p['entries'][0]]),422)
        q=copy.deepcopy(p);q['entries'][0]['evidence']=[];self.post(q,422)
        q=copy.deepcopy(p);q['entries'][0]['evidence'][0]['quote']='invented claim';self.post(q,422)
        q=copy.deepcopy(p);q['entries'][0]['evidence'][0]['point_index']=999;self.post(q,422)
        q=copy.deepcopy(p);q['entries'][0]['unit_id']='unrelated-unit';self.post(q,422)
        q=copy.deepcopy(p);q['selling_points_version']['sha256']='0'*64;self.post(q,409)
        self.assertIsNone(self.context()['review_version'])

    def test_original_key_replay_returns_original_review_but_new_key_stale_cas_conflicts(self):
        p=self.payload();r=self.post(p,key='lost');self.assertEqual(self.post(p,key='lost'),r)
        self.post(p,409);new=self.post(self.payload());self.assertNotEqual(new['version'],r['version'])
        self.assertEqual(self.post(p,key='lost'),r)
        changed=copy.deepcopy(p);changed['entries'][0]['note']='Different content';self.post(changed,409,key='lost')

    def test_edited_copy_does_not_inherit_review_and_source_withdrawal_blocks_read_draft_and_download(self):
        p=self.payload();r=self.post(p,key='reviewed');edited=self.f.c.post(self.f.local+'/copies/versions',json=dict(parent_version=self.copy['version'],headline='Edited draft',body=self.copy['body']),headers={'Idempotency-Key':'edited'}).json()['data']['copy']
        self.assertIsNone(self.get(self.local+'/context/'+edited['version']['id'])['review_version']);self.get(self.local+'/draft/'+edited['version']['id'],409)
        store=self.f.f.f.app.state.store
        with store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(p['selling_points_version']['id'],))
        self.get(self.local+'/'+r['version']['id'],403);self.get(self.local+'/draft/'+self.copy['version']['id'],403);self.post(p,403,key='reviewed')
        self.get(self.base+'/artifacts/'+r['artifact']['version']['id']+'/content',403)

    def test_other_workspace_and_tampered_copy_are_rejected_and_publication_is_atomic(self):
        p=self.payload();r=self.post(p);self.get(self.local.replace(self.w,self.f.f.f.other)+'/'+r['version']['id'],404)
        store=self.f.f.f.app.state.store
        with store.transaction() as db:
            original=db.execute('SELECT body FROM objects WHERE id=?',(self.copy['version']['id'],)).fetchone()[0];changed=json.loads(original);changed['body']='Changed behind immutable version';db.execute('UPDATE objects SET body=? WHERE id=?',(encode(changed),self.copy['version']['id']))
        self.get(self.path,409)
        with store.transaction() as db:db.execute('UPDATE objects SET body=? WHERE id=?',(original,self.copy['version']['id']))
        p=self.payload()
        with store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        put=store.put
        def fail(db,w,kind,*a,**kw):
            if kind=='copy_source_review':raise RuntimeError('injected publication failure')
            return put(db,w,kind,*a,**kw)
        with patch.object(store,'put',side_effect=fail):
            with self.assertRaisesRegex(RuntimeError,'injected'):self.post(p)
        with store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before)
        self.assertEqual(self.context()['review_version'],r['version'])

    def test_operator_rhetoric_is_explicit_and_later_unknown_overrides_ready_without_erasing_history(self):
        p=self.payload()
        for entry in p['entries']:entry.update(disposition='rhetoric',evidence=[],note='Explicit fictional test operator: nonfactual expression;not an automatic verdict')
        first=self.post(p);self.assertEqual(first['state'],'reviewed_for_local_draft')
        changed=self.payload(False);second=self.post(changed);self.assertEqual(second['state'],'changes_required')
        self.get(self.local+'/draft/'+self.copy['version']['id'],409)
        self.assertEqual(self.get(self.local+'/'+first['version']['id']),first)
        self.assertEqual(self.context()['review_version'],second['version'])

    def test_report_bytes_and_review_origin_are_rechecked_for_downloads(self):
        r=self.post();store=self.f.f.f.app.state.store;artifact=r['artifact']['version']['id']
        with store.transaction() as db:
            saved=db.execute('SELECT content FROM objects WHERE id=?',(artifact,)).fetchone()[0]
            db.execute('UPDATE objects SET content=? WHERE id=?',(b'corrupt audit',artifact))
        self.get(self.local+'/'+r['version']['id'],409);self.get(self.base+'/artifacts/'+artifact+'/content',409)
        with store.transaction() as db:
            db.execute('UPDATE objects SET content=? WHERE id=?',(saved,artifact))
            db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(r['version']['id'],))
        self.get(self.base+'/artifacts/'+artifact+'/content',403)

    def test_sentence_units_cover_unicode_decimal_empty_fields_and_each_cta_segment(self):
        from aiec.copy_source_review import units
        data=dict(headline='😀 29.90 USD!',body='First; Second。\n Third?',cta='Try it. Now!')
        values=units(data);self.assertEqual([u['quote'] for u in values],['😀 29.90 USD!','First;','Second。','Third?','Try it.','Now!'])
        self.assertEqual(len(units(dict(headline='A',body='',cta=''))),1)
        for u in values:
            p=u['position'];self.assertEqual(data[u['field']].encode('utf-16-le')[2*p['start']:2*p['end']].decode('utf-16-le'),u['quote'])

    def test_current_head_must_belong_to_the_requested_copy(self):
        first=self.copy;self.post()
        with self.f.f.f.app.state.store.connection() as db:
            row=db.execute("SELECT body FROM objects WHERE workspace=? AND kind='copy' AND id<>? ORDER BY created LIMIT 1",(self.w,first['version']['id'])).fetchone()
            second=json.loads(row[0])
        self.copy=second;self.path=self.local+'/context/'+second['version']['id'];r2=self.post()
        with self.f.f.f.app.state.store.transaction() as db:db.execute('UPDATE copy_source_review_heads SET ref=? WHERE workspace=? AND copy=?',(encode(r2['version']),self.w,first['version']['id']))
        self.get(self.local+'/context/'+first['version']['id'],409)
        self.get(self.local+'/draft/'+first['version']['id'],409)
