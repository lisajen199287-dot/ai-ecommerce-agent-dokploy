"""Public multi-turn context seam and verified local fixture adapter boundary."""
import datetime
import unittest
import uuid
import test_application


class SupportContextTests(unittest.TestCase):
    def setUp(self):
        self.f=test_application.WorkflowTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.tearDown)
        self.c=self.f.client;self.w=self.f.workspace;self.base=self.f.base
        self.local='/local/workspaces/'+self.w+'/support'

    def test_setup_discloses_local_analysis_and_no_vendor_adapter_before_configuration(self):
        r=self.c.get(self.local+'/setup');self.assertEqual(r.status_code,200,r.text)
        value=r.json()['data'];self.assertTrue(value['evaluation_only']);self.assertIsNone(value['fixture_adapter'])
        self.assertFalse(value['zendesk_vendor_verified'])

    def test_operator_session_cannot_impersonate_verified_channel_adapter(self):
        message=dict(external=dict(platform='http',account_id='owned-fictional-adapter',resource_type='message',external_id='m1'),external_actor_id='consumer-0001',sender='consumer',visibility='public',text='请核对虚构订单ORD-0001。',attachments=[],occurred_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),source_event_id='event-0001')
        r=self.c.post(self.base+'/conversations/'+str(uuid.uuid4())+'/messages:ingest',json=dict(connection_id=str(uuid.uuid4()),messages=[message],expected_version=None),headers={'Idempotency-Key':'operator-cannot-be-adapter'})
        self.assertEqual(r.status_code,403,r.text)

    def configured(self):
        from pathlib import Path
        from fastapi.testclient import TestClient
        from aiec.api import create_app
        from aiec.support_adapter import initialize,load_profile
        self.profile_file=initialize(Path(self.f.folder.name)/'support-fixture',self.f.path,8945,8787)
        self.config=load_profile(self.profile_file)
        self.binding=next(b for b in self.config['bindings'] if b['workspace_id']==self.w)
        self.app=create_app(self.f.path,support_adapter_profile=self.profile_file)
        self.c=TestClient(self.app,base_url='http://127.0.0.1:8787');self.addCleanup(self.c.close)
        self.c.headers['X-AIEC-Local']='1'
        self.c.headers['Authorization']=self.f.client.headers['Authorization']
        self.conversation=str(uuid.uuid4())

    def signed(self,payload,status=200,key='ingest-1'):
        from aiec.store import encode
        from aiec.support_adapter import sign
        path=self.base+'/conversations/'+self.conversation+'/messages:ingest';raw=encode(payload).encode()
        r=self.c.post(path,content=raw,headers={'Content-Type':'application/json','Idempotency-Key':key,'X-AIEC-Support-Adapter':self.config['adapter_id'],'X-AIEC-Support-Signature':sign(self.config,'POST',path,raw,key=key)})
        self.assertEqual(r.status_code,status,r.text);value=r.json().get('data',r.json());return value['data'] if status==200 else value

    def message(self,identifier='m1',text='请核对虚构订单ORD-0001，商品SKU-A1。',sender='consumer'):
        return dict(external=dict(platform='http',account_id=self.binding['account_id'],resource_type='message',external_id=identifier),external_actor_id='0001',sender=sender,visibility='public',text=text,attachments=[],occurred_at='2026-10-30T10:00:00Z',source_event_id='event-'+identifier)

    def test_signed_two_turn_ingest_preserves_originals_and_context_version(self):
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None)
        first=self.signed(p);self.assertEqual((first['accepted'],first['duplicates']),(1,0));a=first['conversation']
        second=self.signed(dict(p,messages=[self.message('m2','请继续核对前述订单，暂时不要更改地址。')],expected_version=a['version']),key='ingest-2');c=second['conversation']
        self.assertEqual(len(c['messages']),2);self.assertEqual([m['text'] for m in c['messages']],[self.message()['text'],'请继续核对前述订单，暂时不要更改地址。'])
        self.assertNotEqual(c['version'],a['version']);self.assertEqual(c['consumer_id'],a['consumer_id']);self.assertEqual(c['workspace_id'],self.w)
        self.assertEqual(c['messages'][0]['source']['origin'],'unverified_upload')
        self.assertEqual(self.signed(p),first)

    def test_fixture_setup_never_discloses_another_organizations_binding(self):
        self.configured();v=self.c.get(self.local+'/setup').json()['data']['fixture_adapter']
        self.assertNotIn('secret',v);self.assertEqual([b['workspace_id'] for b in v['bindings']],[self.w]);self.assertFalse(v['vendor_verified'])

    def test_duplicate_event_alias_cannot_later_be_reassigned_to_another_message(self):
        self.configured();m=self.message();p=dict(connection_id=self.binding['connection_id'],messages=[m],expected_version=None)
        first=self.signed(p);ref=first['conversation']['version']
        duplicate=self.signed(dict(p,expected_version=ref,messages=[dict(m,source_event_id='duplicate-alias')]),key='alias')
        self.assertEqual((duplicate['accepted'],duplicate['duplicates']),(0,1));self.assertEqual(duplicate['conversation']['version'],ref)
        self.signed(dict(p,expected_version=ref,messages=[dict(self.message('m2'),source_event_id='duplicate-alias')]),409,key='alias-conflict')

    def context(self,conversation):
        r=self.c.get(self.local+'/conversations/'+self.conversation+'/versions/'+conversation['version']['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']

    def test_signature_binds_body_key_target_and_time_without_accepting_operator_fallback(self):
        import time
        from aiec.store import encode
        from aiec.support_adapter import sign
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None)
        path=self.base+'/conversations/'+self.conversation+'/messages:ingest';raw=encode(p).encode()
        cases=[(raw+b' ',sign(self.config,'POST',path,raw,key='key')),(raw,sign(self.config,'POST',path,raw,key='different-key')),(raw,sign(self.config,'POST',path,raw,stamp=int(time.time())-301,key='key'))]
        for content,signature in cases:
            r=self.c.post(path,content=content,headers={'Content-Type':'application/json','Idempotency-Key':'key','X-AIEC-Support-Adapter':self.config['adapter_id'],'X-AIEC-Support-Signature':signature})
            self.assertEqual(r.status_code,403,r.text)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_heads').fetchone()[0],0)

    def test_context_quotes_have_unicode_source_offsets_and_internal_notes_are_not_public_facts(self):
        self.configured();m1=self.message(text='🙂核对 ORD-0001 与 SKU-A1。');m2=self.message('m2','请稍等，我保留原问题。','agent');m3=dict(self.message('m3','内部备注 ORD-9999。','agent'),visibility='internal')
        value=self.signed(dict(connection_id=self.binding['connection_id'],messages=[m1,m2,m3],expected_version=None))['conversation'];ctx=self.context(value)['context'];observed=ctx['observations']
        self.assertEqual([e['value'] for e in observed['entities']],['ORD-0001','SKU-A1']);self.assertEqual(observed['topic']['value'],m1['text'])
        for entity in observed['entities']:
            original=next(m for m in value['messages'] if m['id']==entity['message_id']);self.assertEqual(original['text'][entity['start']:entity['end']],entity['value']);self.assertEqual(entity['offset_unit'],'unicode_codepoint');self.assertEqual(entity['ownership'],'unverified')
        self.assertEqual(len(value['messages']),3);self.assertEqual(value['messages'][2]['visibility'],'internal')

    def test_new_message_stales_manual_draft_but_preserves_old_context_and_text(self):
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None);first=self.signed(p)['conversation']
        draft_payload=dict(conversation_id=self.conversation,context_version=first['version'],body='明确虚构人工草稿，仅在本机复核原问题。',confirmed=True)
        r=self.c.post(self.local+'/drafts',json=draft_payload,headers={'Idempotency-Key':'draft-1'});self.assertEqual(r.status_code,200,r.text);draft=r.json()['data'];self.assertEqual(draft['state'],'current_local_draft');self.assertFalse(draft['model_generated']);self.assertFalse(draft['sent'])
        second=self.signed(dict(p,messages=[self.message('m2','改为核对 ORD-0002，之前原话仍保留。')],expected_version=first['version']),key='new-message')['conversation']
        old=self.context(first);self.assertEqual(len(old['conversation']['messages']),1);self.assertEqual(old['conversation']['version'],first['version']);self.assertNotEqual(second['version'],first['version'])
        r=self.c.get(self.local+'/drafts/'+draft['version']['id']);self.assertEqual(r.status_code,200,r.text);v=r.json()['data'];self.assertEqual(v['state'],'stale_context');self.assertEqual(v['body'],draft_payload['body']);self.assertFalse(v['sent'])
        r=self.c.post(self.local+'/drafts',json=draft_payload,headers={'Idempotency-Key':'draft-1'});self.assertEqual(r.status_code,409,r.text)

    def test_stale_cas_and_changed_idempotency_key_content_do_not_overwrite_originals(self):
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None);first=self.signed(p)['conversation']
        self.signed(dict(p,messages=[self.message(text='改写原消息')]),409)
        self.signed(dict(p,messages=[self.message('m2')]),409,key='stale-head')
        second=self.signed(dict(p,messages=[dict(self.message('m2','第二条到达，但来源时钟更早。'),occurred_at='2026-10-29T01:00:00Z')],expected_version=first['version']),key='fresh-head')['conversation']
        self.assertEqual([m['external']['external_id'] for m in second['messages']],['m1','m2']);self.assertEqual(second['messages'][1]['occurred_at'],'2026-10-29T01:00:00Z')
        self.assertEqual(self.signed(p)['conversation'],first)

    def test_source_withdrawal_hides_history_and_cached_ingress_receipt(self):
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None);v=self.signed(p)['conversation']
        with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(v['messages'][0]['source']['id'],))
        r=self.c.get(self.local+'/conversations/'+self.conversation+'/versions/'+v['version']['id']);self.assertEqual(r.status_code,403,r.text)
        self.signed(p,403)
        r=self.c.get(self.local+'/conversations');self.assertEqual(r.status_code,200,r.text);self.assertEqual(r.json()['data']['items'],[]);self.assertTrue(r.json()['data']['unavailable_history'])

    def test_same_external_ids_in_two_organizations_keep_distinct_histories_and_membership(self):
        from aiec.store import encode
        from aiec.support_adapter import sign
        self.configured();p=dict(connection_id=self.binding['connection_id'],messages=[self.message(text='组织A原话')],expected_version=None);a=self.signed(p)['conversation']
        binding=next(b for b in self.config['bindings'] if b['workspace_id']!=self.w);m=self.message(text='组织B原话');m['external']['account_id']=binding['account_id'];payload=dict(p,connection_id=binding['connection_id'],messages=[m]);path='/v1/workspaces/'+binding['workspace_id']+'/conversations/'+self.conversation+'/messages:ingest';raw=encode(payload).encode()
        r=self.c.post(path,content=raw,headers={'Content-Type':'application/json','Idempotency-Key':'orgB','X-AIEC-Support-Adapter':self.config['adapter_id'],'X-AIEC-Support-Signature':sign(self.config,'POST',path,raw,key='orgB')});self.assertEqual(r.status_code,200,r.text);other=r.json()['data']['data']['conversation'];self.assertNotEqual(a['consumer_id'],other['consumer_id']);self.assertNotEqual(a['messages'][0]['id'],other['messages'][0]['id'])
        self.assertEqual(self.c.get(self.local+'/conversations/'+self.conversation+'/versions/'+other['version']['id']).status_code,404)
        with self.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0 WHERE org=?',(binding['organization_id'],))
        otherlocal='/local/workspaces/'+binding['workspace_id']+'/support/conversations/'+self.conversation+'/versions/'+other['version']['id'];self.assertEqual(self.c.get(otherlocal).status_code,404)
        self.assertEqual(self.context(a)['conversation']['messages'][0]['text'],'组织A原话')

    def test_large_valid100_message_body_is_accepted_and101_rejected_atomically(self):
        import json
        self.configured();messages=[self.message('large-'+str(i),'明确虚构'*1200) for i in range(100)];p=dict(connection_id=self.binding['connection_id'],messages=messages,expected_version=None)
        self.assertGreater(len(json.dumps(p,ensure_ascii=False).encode()),1024*1024)
        v=self.signed(p)['conversation'];self.assertEqual(len(v['messages']),100)
        self.signed(dict(p,expected_version=v['version'],messages=messages+[self.message('too-many')]),422,key='reject-101')
        self.assertEqual(len(self.context(v)['conversation']['messages']),100)

    def test_invalid_derived_quote_rolls_back_the_entire_ingress(self):
        from unittest.mock import patch
        from aiec import support_compute
        self.configured();original=support_compute.observe
        def corrupt(messages):
            value=original(messages);value['entities'][0]['value']='ORD-INVENTED';return value
        with self.app.state.store.connection() as db:before=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        with patch.object(support_compute,'observe',side_effect=corrupt):self.signed(dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None),502)
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM objects').fetchone()[0],before);self.assertEqual(db.execute('SELECT count(*) FROM support_heads').fetchone()[0],0);self.assertEqual(db.execute('SELECT count(*) FROM support_ingest_commands').fetchone()[0],0)

    def test_full1000_message_boundary_and_restart_preserve_history_without_reactivating_access(self):
        from aiec.api import create_app
        self.configured();ref=None;first=None
        for batch in range(10):
            v=self.signed(dict(connection_id=self.binding['connection_id'],messages=[self.message('bound-'+str(batch*100+i),'虚构第'+str(batch*100+i)+'轮原话。') for i in range(100)],expected_version=ref),key='batch-'+str(batch))['conversation']
            ref=v['version'];first=first or v
        self.assertEqual(len(v['messages']),1000)
        self.signed(dict(connection_id=self.binding['connection_id'],messages=[self.message('overflow')],expected_version=ref),413,key='reject-1001')
        self.assertEqual(len(self.context(v)['conversation']['messages']),1000)
        r=self.c.get(self.local+'/conversations/'+self.conversation+'/history?limit=3');self.assertEqual(r.status_code,200,r.text);page=r.json()['data'];self.assertEqual(len(page['items']),3);self.assertTrue(page['page']['has_more'])
        cursor=page['page']['next_cursor'];r=self.c.get(self.local+'/conversations/'+self.conversation+'/history?limit=3&cursor='+cursor);self.assertEqual(r.status_code,200,r.text);self.assertTrue(set(x['version']['id'] for x in page['items']).isdisjoint(x['version']['id'] for x in r.json()['data']['items']))
        restarted=create_app(self.f.path,support_adapter_profile=self.profile_file)
        with restarted.state.store.connection() as db:
            actor=self.f.app.state.store.context(db)['actor'];value,_=restarted.state.support_context.read(db,actor,self.w,self.conversation,first['version']['id']);self.assertEqual(len(value['messages']),100)
        with restarted.state.store.transaction() as db:db.execute('UPDATE support_connections SET active=0 WHERE id=?',(self.binding['connection_id'],))
        again=create_app(self.f.path,support_adapter_profile=self.profile_file)
        with again.state.store.connection() as db:self.assertEqual(db.execute('SELECT active FROM support_connections WHERE id=?',(self.binding['connection_id'],)).fetchone()[0],0)
        self.assertEqual(self.c.get(self.local+'/conversations/'+self.conversation+'/versions/'+v['version']['id']).status_code,404)

    def test_dedicated_fixture_permission_is_checked_before_any_http_and_not_regranted_on_restart(self):
        from unittest.mock import patch
        from aiec.api import create_app
        self.configured();payload=dict(conversation_id=self.conversation,ingestion=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None),confirmed=True)
        with self.app.state.store.transaction() as db:db.execute("UPDATE support_permissions SET active=0 WHERE workspace=? AND capability='support.ingest_fixture'",(self.w,))
        with patch('aiec.support_adapter.AdapterClient.request') as transport:
            r=self.c.post(self.local+'/fixtures/ingest',json=payload,headers={'Idempotency-Key':'revoked'});self.assertEqual(r.status_code,403,r.text);transport.assert_not_called()
        restarted=create_app(self.f.path,support_adapter_profile=self.profile_file)
        with restarted.state.store.connection() as db:self.assertEqual(db.execute("SELECT active FROM support_permissions WHERE workspace=? AND capability='support.ingest_fixture'",(self.w,)).fetchone()[0],0)

    def test_literal_quote_cannot_claim_verified_ownership_or_semantic_topic(self):
        from unittest.mock import patch
        from aiec import support_compute
        self.configured();original=support_compute.observe
        def corrupt(messages):
            value=original(messages);value['entities'][0]['ownership']='verified';return value
        with patch.object(support_compute,'observe',side_effect=corrupt):self.signed(dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None),502)

    def test_profile_permissions_and_duplicate_authentication_headers_fail_closed(self):
        import os
        from aiec.store import Failure,encode
        from aiec.support_adapter import load_profile,sign
        self.configured();os.chmod(self.profile_file,0o644)
        with self.assertRaises(Failure):load_profile(self.profile_file)
        os.chmod(self.profile_file,0o600)
        payload=dict(connection_id=self.binding['connection_id'],messages=[self.message()],expected_version=None);raw=encode(payload).encode();path=self.base+'/conversations/'+self.conversation+'/messages:ingest';signature=sign(self.config,'POST',path,raw,key='dup')
        r=self.c.post(path,content=raw,headers=[('Idempotency-Key','dup'),('X-AIEC-Support-Adapter',self.config['adapter_id']),('X-AIEC-Support-Signature',signature),('X-AIEC-Support-Signature',signature)]);self.assertEqual(r.status_code,403,r.text)

    def test_attachment_metadata_cannot_relabel_fixed_bytes_or_create_partial_message(self):
        self.configured();r=self.c.post(self.base+'/artifacts',data={'purpose':'source_data'},files={'file':('fictional.csv',b'item\nfictional\n','text/csv')},headers={'Idempotency-Key':'attachment'});self.assertEqual(r.status_code,200,r.text);a=r.json()['data'];m=dict(self.message(),attachments=[dict(a,byte_length=a['byte_length']+1)])
        self.signed(dict(connection_id=self.binding['connection_id'],messages=[m],expected_version=None),409)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_heads').fetchone()[0],0)
