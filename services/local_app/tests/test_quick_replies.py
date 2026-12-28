"""Original query, real upstream fixture producers and atomic service entry."""
import copy,json,unittest,uuid
from unittest.mock import patch
import test_meanings
from aiec.store import digest,encode
from aiec.quick_reply_presets import WORKFLOWS

class QuickReplyTests(unittest.TestCase):
    def setUp(self):
        self.h=test_meanings.MeaningTests('runTest');self.h.setUp();self.addCleanup(self.h.doCleanups);self.c,self.w,self.base,self.store=self.h.c,self.h.w,self.h.base,self.h.store;self.lib=self.h.f.app.state.quick_replies;self.local='/local/workspaces/'+self.w+'/support/quick-replies';_,self.meaning=self.h.complete();setup=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];transition=self.request(self.base+'/conversations/'+self.h.f.conversation+':transition',dict(expected_version=self.h.ctx,rule_version=setup['rule_version'],command='start',trigger_message_ids=[self.h.conversation['messages'][-1]['id']],reason='明确虚构快捷草稿服务状态',intent_update=dict(mode='use_classification',classification_version=self.h.payload['intent_version'])));self.h.ctx=transition['data']['conversation']['version'];self.rule=self.get(self.local+'/rules')['items'][0];self.knowledge=self.save('knowledge',dict(name='明确虚构绑定',active=True,conversation_version=self.h.ctx,product_version=None,confirmed_product_relation=True,confirmed_local_processing=True));self.p=dict(conversation_version=self.h.ctx,meaning_version=self.meaning['version'],rule_version=self.rule['version'],knowledge_versions=[self.knowledge['version']],calculation_mode='evaluation',purpose='analytics')
    def get(self,path,status=200):return self.h.get(path,status)
    def request(self,path,p,status=200,key=None,method='post'):return self.h.request(path,p,status,key,method)
    def save(self,kind,p,identifier=None,status=200):return self.request(self.local+'/'+kind+'/versions/'+(identifier or str(uuid.uuid4())),dict(expected_version=None,**p),status,method='put')
    def query(self,p=None,status=200):return self.request(self.base+'/quick-replies:suggest',p or self.p,status)
    def counts(self):
        with self.store.connection() as db:return {k:db.execute('SELECT count(*) FROM '+k).fetchone()[0] for k in ['commands','jobs','objects']}
    def entry(self,q=None,option=None,expected=None):
        q=q or self.query();option=option or next(v for v in q['data']['options'] if v['registered_workflow_id']==WORKFLOWS['draft']);return dict(query=self.p,query_sha256=digest(q),option_id=option['id'],confirmed_text=True,expected_draft_version=expected)
    def product(self,title='Fixture stand'):
        identifier=str(uuid.uuid4())
        with self.store.transaction() as db:
            p=self.store.put(db,self.w,'canonical_product',dict(product_id=identifier,title=title,identity={},source_version=self.h.ctx,source_record_id='explicit-fixture',source_selection={},details_artifact=None,source_url=None,selling_points_version=None,selling_points=[],created_at='2026-11-01T00:00:00Z',evaluation_only=True));db.execute('INSERT INTO product_heads VALUES(?,?,?,?)',(self.w,identifier,identifier,encode(dict(id=identifier,latest_version=p['version']))))
        return p
    def bind_product(self,product):
        k=self.save('knowledge',dict(name='虚构商品明确绑定',active=True,conversation_version=self.h.ctx,product_version=product['version'],confirmed_product_relation=True,confirmed_local_processing=True));self.p['knowledge_versions']=[k['version']];return k
    def test_native_query200_is_readonly_and_missing_variables_never_become_zero(self):
        before=self.counts();q=self.query();self.assertEqual(q['operation_id'],'suggestQuickReplies');self.assertEqual(self.counts(),before);self.assertTrue(q['data']['options']);self.assertTrue(any('condition_not_met_or_disabled' in x for x in q['data']['provenance']['gaps']));self.assertTrue(all('demo catalog' not in x['draft_text'] for x in q['data']['options']));self.assertEqual(self.h.encoder.calls,1);self.assertEqual(self.query(),q)
    def test_real_meaning_frames_are_consumed_and_not_replaced_by_manual_labels(self):
        q=self.query();self.assertTrue(any(x['label']=='继续核对问题候选' for x in q['data']['options']));self.assertEqual(q['data']['provenance']['model_version'],self.meaning['payload']['model_version']);self.assertTrue(all(self.meaning['version'] in x['input_versions'] for x in q['data']['options']))
    def test_purpose_defaults_service_or_partial_selector_deny(self):
        for p in [{k:v for k,v in self.p.items() if k not in ['calculation_mode','purpose']},dict(self.p,purpose='customer_service'),{k:v for k,v in self.p.items() if k!='purpose'}]:self.query(p,403)
    def test_exact_product_title_is_used_without_guessing_name_sku_or_stock(self):
        product=self.product('😀 Fixed original title');self.bind_product(product);q=self.query();self.assertTrue(any('😀 Fixed original title' in x['draft_text'] for x in q['data']['options']));self.assertFalse(any('our demo catalog' in x['draft_text'] for x in q['data']['options']));self.assertFalse(any(x['label']=='核对颜色或规格' for x in q['data']['options']))
    def test_ambiguous_product_relations_do_not_select_first(self):
        a=self.bind_product(self.product('Fixture A'));b=self.bind_product(self.product('Fixture B'));self.p['knowledge_versions']=[a['version'],b['version']];q=self.query();self.assertFalse(any('Fixture ' in x['draft_text'] for x in q['data']['options']));self.assertTrue(any('多个不同商品' in x for x in q['data']['provenance']['gaps']))
    def test_current_context_stale_meaning_and_new_message_fence_query(self):
        self.query(dict(self.p,meaning_version={**self.meaning['version'],'sha256':'0'*64}),409);self.h.f.signed(dict(self.h.ingestion,expected_version=self.h.ctx,messages=[self.h.f.message('new','I need an order refund.')]),key='new-query-source');self.query(status=409)
    def test_rule_cas_pause_and_engine_change_reject_new_queries_but_keep_history(self):
        p=dict(self.rule['definition'],expected_version=self.rule['version'],active=False);updated=self.request(self.local+'/rule/versions/'+self.rule['logical_id'],p,method='put');self.query(status=409);self.assertEqual(self.get(self.local+'/rule/versions/'+self.rule['version']['id'])['version'],self.rule['version']);self.request(self.local+'/rule/versions/'+self.rule['logical_id'],p,409,method='put');self.assertEqual(updated['version']['revision'],2)
    def test_unknown_placeholder_and_unregistered_workflow_are_rejected(self):
        for change in [dict(body='Hi {{secret}}'),dict(body='Hi {{broken'),dict(registered_workflow_id='refund-now')]:
            rows=copy.deepcopy(self.rule['definition']['templates']);rows[0].update(change);self.save('rule',dict(name='bad',active=True,templates=rows,confirmed_local_processing=True),status=422)
    def test_duplicate_and_excess_knowledge_or_crossconversation_fail(self):
        self.query(dict(self.p,knowledge_versions=self.p['knowledge_versions']*2),422);self.query(dict(self.p,knowledge_versions=[self.knowledge['version']]*21),413)
        with self.store.transaction() as db:
            value=self.store.object(db,self.w,self.knowledge['version']['id'])[0];value={k:v for k,v in value.items() if k!='version'};value['conversation_id']=str(uuid.uuid4());bad=self.store.put(db,self.w,'support_quick_reply_knowledge',value)
        self.query(dict(self.p,knowledge_versions=[bad['version']]),409)
    def test_entry_persists_one_draft_service_use_and_ledger_originalkey_recovery(self):
        q=self.query();p=self.entry(q);before=self.counts();value=self.request(self.local+'/options:enter',p,key='one-use');self.assertEqual(self.request(self.local+'/options:enter',p,key='one-use'),value);self.assertFalse(value['automatic_reply']);self.assertFalse(value['real_handoff']);self.assertFalse(value['refund']);use=self.get(self.local+'/use/records/'+value['use_version']['id']);service=self.get(self.local+'/service/records/'+value['service_version']['id']);self.assertEqual(use['service_version'],service['version']);context=self.request(self.local+'/services/context:read',dict(service_version=service['version']));self.assertEqual(context['action'],'review_draft');self.assertEqual(service['draft_text'],next(v['draft_text'] for v in q['data']['options'] if v['id']==p['option_id']));raw=self.c.get(self.base+'/artifacts/'+use['artifact']['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),use['artifact']['version']['sha256']);self.assertEqual(raw.json()['query_result'],q);self.assertEqual(self.request(self.local+'/commands:inspect',dict(operation='useQuickReply',key='one-use',payload=p))['value'],value);after=self.counts();self.assertEqual(after['commands'],before['commands']+1);self.assertEqual(after['jobs'],before['jobs']);self.assertEqual(after['objects'],before['objects']+3);self.assertEqual(self.get(self.local+'/drafts/'+self.h.f.conversation)['version'],service['version'])
    def test_draft_cas_retains_previous_version_and_old_use_replays_without_overwrite(self):
        p=self.entry();first=self.request(self.local+'/options:enter',p,key='first');self.request(self.local+'/options:enter',p,409,key='second');second=self.request(self.local+'/options:enter',dict(p,expected_draft_version=first['service_version']),key='second-new');self.assertEqual(self.get(self.local+'/service/records/'+second['service_version']['id'])['previous_draft_version'],first['service_version']);self.assertEqual(self.request(self.local+'/options:enter',p,key='first'),first);self.assertEqual(self.get(self.local+'/drafts/'+self.h.f.conversation)['version'],second['service_version']);self.assertEqual(self.get(self.local+'/service/records/'+first['service_version']['id'])['applicability'],'historical');self.request(self.local+'/services/context:read',dict(service_version=first['service_version']),409)
    def test_query_hash_changed_option_or_unconfirmed_input_never_mutates(self):
        p=self.entry();before=self.counts()
        for payload,status in [(dict(p,query_sha256='0'*64),409),(dict(p,option_id=str(uuid.uuid4())),409),(dict(p,confirmed_text=False),422)]:self.request(self.local+'/options:enter',payload,status)
        self.assertEqual(self.counts(),before)
    def test_atomic_rollback_after_service_insert_preserves_head_and_artifact(self):
        p=self.entry();before=self.counts();original=self.store.put
        def fail(db,w,kind,value,*a,**kw):
            if kind=='support_quick_reply_use':raise RuntimeError('Injected after service/head write')
            return original(db,w,kind,value,*a,**kw)
        with patch.object(self.store,'put',side_effect=fail):
            with self.assertRaises(RuntimeError):self.request(self.local+'/options:enter',p,key='rollback')
        self.assertEqual(self.counts(),before);self.assertIsNone(self.get(self.local+'/drafts/'+self.h.f.conversation)['version']);self.request(self.local+'/options:enter',p,key='rollback')
    def test_current_permission_source_and_crossspace_checks_apply_to_history_artifact_replay(self):
        p=self.entry();v=self.request(self.local+'/options:enter',p,key='withdraw');use=self.get(self.local+'/use/records/'+v['use_version']['id'])
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.knowledge['version']['id'],))
        self.query(status=403);self.get(self.local+'/use/records/'+v['use_version']['id'],403);self.get(self.base+'/artifacts/'+use['artifact']['version']['id']+'/content',403);self.request(self.local+'/options:enter',p,403,key='withdraw')
    def test_other_workspace_resources_and_referenced_inputs_never_leak(self):
        v=self.request(self.local+'/options:enter',self.entry());use=self.get(self.local+'/use/records/'+v['use_version']['id'])
        with self.store.connection() as db:other=next(w['id'] for w in self.store.context(db)['workspaces'] if w['id']!=self.w)
        root='/local/workspaces/'+other+'/support/quick-replies'
        for resource in ['contexts','meanings','knowledge','products','uses','services']:self.assertEqual(self.get(root+'/'+resource)['items'],[])
        self.assertEqual(len(self.get(root+'/rules')['items']),1);self.get(root+'/use/records/'+v['use_version']['id'],404);self.get('/v1/workspaces/'+other+'/artifacts/'+use['artifact']['version']['id']+'/content',404);self.request('/v1/workspaces/'+other+'/quick-replies:suggest',self.p,404)
    def test_closed_state_service_blocks_new_draft_options(self):
        state=self.get('/local/workspaces/'+self.w+'/support/setup')['state_tracking'];out=self.request(self.base+'/conversations/'+self.h.f.conversation+':transition',dict(expected_version=self.h.ctx,rule_version=state['rule_version'],command='resolve',trigger_message_ids=[self.h.conversation['messages'][-1]['id']],reason='明确虚构关闭'));self.p['conversation_version']=out['data']['conversation']['version'];q=self.query();self.assertEqual(q['data']['options'],[]);self.assertTrue(any('original_state_service_disallows_draft' in x for x in q['data']['provenance']['gaps']))
    def test_read_permission_loss_hides_query_history_and_service_and_write_loss_blocks_enter(self):
        p=self.entry();v=self.request(self.local+'/options:enter',p)
        with self.store.transaction() as db:db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'",(self.w,))
        self.query();self.request(self.local+'/options:enter',p,403);self.request(self.local+'/services/context:read',dict(service_version=v['service_version']),403)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.query(status=403);self.get(self.local+'/uses',403)
    def test_private_order_words_do_not_create_handoff_options(self):
        message=self.h.f.message('private-order','refund order only in private note',sender='agent');message['visibility']='internal';out=self.h.f.signed(dict(self.h.ingestion,expected_version=self.h.ctx,messages=[message]),key='private-key')['conversation'];self.h.ctx=out['version'];i=self.h.producer(self.h.intentlocal,'intent:classify');e=self.h.producer(self.h.entitylocal,'entities:extract');self.h.payload.update(conversation_version=self.h.ctx,intent_version=i,entity_version=e);_,m=self.h.complete();self.p.update(conversation_version=self.h.ctx,meaning_version=m['version']);q=self.query();self.assertFalse(any(x['registered_workflow_id']==WORKFLOWS['handoff'] for x in q['data']['options']))
    def test_current_raw_context_updates_options_and_old_product_relation_is_unknown(self):
        self.bind_product(self.product('Fixed phone stand'));oldq=self.query();oldinput=copy.deepcopy(self.entry(oldq));self.assertTrue(any('Fixed phone stand' in x['draft_text'] for x in oldq['data']['options']));out=self.h.f.signed(dict(self.h.ingestion,expected_version=self.h.ctx,messages=[self.h.f.message('next-order','Please check my order and refund request.')]),key='order-dynamic')['conversation'];self.h.ctx=out['version'];i=self.h.producer(self.h.intentlocal,'intent:classify');e=self.h.producer(self.h.entitylocal,'entities:extract');self.h.payload.update(conversation_version=self.h.ctx,intent_version=i,entity_version=e);_,m=self.h.complete();self.p.update(conversation_version=self.h.ctx,meaning_version=m['version']);q=self.query();self.assertFalse(any('Fixed phone stand' in x['draft_text'] for x in q['data']['options']));option=next(x for x in q['data']['options'] if x['registered_workflow_id']==WORKFLOWS['handoff']);self.request(self.local+'/options:enter',oldinput,409);v=self.request(self.local+'/options:enter',self.entry(q,option));self.assertFalse(v['draft_replaced']);context=self.request(self.local+'/services/context:read',dict(service_version=v['service_version']));self.assertEqual(context['action'],'prepare_handoff_review');self.assertFalse(context['real_handoff']);self.assertTrue(any('旧原话' in x for x in q['data']['provenance']['gaps']))
    def test_expanded_text_is_omitted_instead_of_truncated(self):
        self.bind_product(self.product('x'*300));rows=copy.deepcopy(self.rule['definition']['templates']);rows[0].update(body='{{product_name}}'*20,condition='product');new=self.save('rule',dict(name='有界替换',active=True,templates=rows,confirmed_local_processing=True));self.p['rule_version']=new['version'];q=self.query();self.assertFalse(any(x['id']==rows[0]['id'] for x in q['data']['options']));self.assertTrue(any('expanded_text_exceeds4000' in x for x in q['data']['provenance']['gaps']))
    def test_inspection_distinguishes_unrecorded_current_stale_and_fingerprint_conflicts(self):
        p=self.entry();pending=dict(operation='useQuickReply',key='inspect',payload=p);self.assertEqual(self.request(self.local+'/commands:inspect',pending)['state'],'not_recorded_retry_original');v=self.request(self.local+'/options:enter',p,key='other-writer');self.assertEqual(self.request(self.local+'/commands:inspect',pending)['state'],'not_recorded_stale_input');self.assertIsNotNone(v['service_version']);self.request(self.local+'/commands:inspect',dict(pending,key='other-writer',payload={**p,'query_sha256':'0'*64}),409)
    def test_rule_save_original_key_recovery_and_knowledge_pause(self):
        identifier=str(uuid.uuid4());p=dict(expected_version=None,name='恢复规则',active=True,templates=self.rule['definition']['templates'],confirmed_local_processing=True);v=self.request(self.local+'/rule/versions/'+identifier,p,key='saved-rule',method='put');self.assertEqual(self.request(self.local+'/commands:inspect',dict(operation='saveQuickReply:rule:'+identifier,key='saved-rule',payload=p))['value'],v);self.assertEqual(self.request(self.local+'/rule/versions/'+identifier,p,key='saved-rule',method='put'),v);self.request(self.local+'/knowledge/versions/'+self.knowledge['logical_id'],dict(self.knowledge['definition'],active=False,expected_version=self.knowledge['version']),method='put');self.query(status=409)
    def test_initialization_does_not_require_or_regrant_revoked_write_permissions(self):
        with self.store.transaction() as db:
            db.execute("DELETE FROM quick_reply_heads WHERE workspace=? AND kind='rule'",(self.w,));db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.draft'",(self.w,));db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.prepare'",(self.w,))
        self.lib.initialize();self.assertEqual(self.get(self.local+'/rules')['items'],[]);self.assertFalse(self.get(self.local+'/setup')['can_write'])
    def test_native_query_does_not_write_audit_events(self):
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM audit').fetchone()[0]
        self.query()
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
    def test_artifact_and_native_query_read_while_another_writer_is_pending(self):
        p=self.entry();value=self.request(self.local+'/options:enter',p);use=self.get(self.local+'/use/records/'+value['use_version']['id'])
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM audit').fetchone()[0]
        with self.store.connection() as writer:
            writer.execute('BEGIN IMMEDIATE');writer.execute("UPDATE settings SET value=value WHERE key='local_support_bootstrap_v1'")
            raw=self.c.get(self.base+'/artifacts/'+use['artifact']['version']['id']+'/content');self.assertEqual(raw.status_code,200,raw.text);self.assertEqual(digest(raw.content),use['artifact']['version']['sha256']);self.query();writer.rollback()
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM audit').fetchone()[0],before)
