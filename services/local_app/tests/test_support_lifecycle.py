"""Public lifecycle seam; the original transition oracle predates this runtime."""
import unittest
import test_support_context


class SupportLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.f=test_support_context.SupportContextTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups);self.f.configured();self.c=self.f.c;self.w=self.f.w;self.local=self.f.local;self.base=self.f.base
        value=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message()],expected_version=None))['conversation'];self.conversation=value;self.context=self.f.context(value)['context']

    def test_setup_discloses_fixed_local_rule_and_no_verified_model_classification(self):
        response=self.c.get(self.local+'/setup');self.assertEqual(response.status_code,200,response.text);setup=response.json()['data'];self.assertIn('state_tracking',setup);tracking=setup['state_tracking'];self.assertIn('rule_version',tracking);self.assertFalse(tracking['model_classification_verified'])

    def test_public_start_binds_latest_consumer_message_and_previous_context(self):
        setup=self.c.get(self.local+'/setup').json()['data'];rule=setup.get('state_tracking',{}).get('rule_version') or self.context['processing_version']
        payload=dict(expected_version=self.conversation['version'],command='start',trigger_message_ids=[self.conversation['messages'][-1]['id']],rule_version=rule,reason='核对当前虚构原话后开始本机处理。')
        response=self.c.post(self.base+'/conversations/'+self.f.conversation+':transition',json=payload,headers={'Idempotency-Key':'lifecycle-start'});self.assertEqual(response.status_code,200,response.text)
        data=response.json()['data']['data'];self.assertEqual(data['conversation']['lifecycle'],'active');self.assertEqual(data['previous_version'],self.conversation['version']);self.assertEqual(data['transition']['source'],'operator_review');self.assertEqual(data['transition']['command'],'start');self.assertEqual(data['transition']['trigger_message_ids'],payload['trigger_message_ids'])

    def apply(self,conversation,command,key=None,status=200,**patch):
        setup=self.c.get(self.local+'/setup').json()['data'];payload=dict(expected_version=conversation['version'],command=command,trigger_message_ids=[next(m['id'] for m in reversed(conversation['messages']) if m['sender']=='consumer' and m['visibility']=='public')],rule_version=setup['state_tracking']['rule_version'],reason='明确虚构：人工核对原话后'+command,**patch)
        response=self.c.post(self.base+'/conversations/'+self.f.conversation+':transition',json=payload,headers={'Idempotency-Key':key or command});self.assertEqual(response.status_code,status,response.text)
        return response.json()['data']['data'] if status==200 else response.json()

    def test_independent_start_active_closing_closed_reopen_oracle_preserves_raw_history(self):
        current=self.conversation;self.assertEqual(current['lifecycle'],'new');original=current['messages']
        steps=[('start','active'),('update_topic','active'),('resolve','closing'),('close','closed'),('reopen','active')]
        for command,expected in steps:
            extra=dict(topic='人工复核的虚构售后问题',intent_update=dict(mode='operator_review',labels=['complaint'])) if command=='update_topic' else {}
            data=self.apply(current,command,**extra);self.assertEqual(data['transition']['previous_lifecycle'],current['lifecycle']);self.assertEqual(data['conversation']['lifecycle'],expected);self.assertEqual(data['conversation']['messages'],original);self.assertEqual(data['conversation']['ownership'],'assistant');self.assertEqual(data['conversation']['assistant_frozen'],expected=='closed');self.assertEqual(data['conversation']['version']['revision'],current['version']['revision']+1)
            current=data['conversation']
        self.assertEqual(current['intent_state']['source'],'operator_review');self.assertIsNone(current['intent_state']['model_version']);self.assertEqual(current['intent_state']['labels'],['complaint'])
        old=self.f.context(self.conversation)['conversation'];self.assertEqual(old['lifecycle'],'new');self.assertEqual(old['messages'],original)

    def test_closed_new_message_does_not_reopen_and_old_intent_requires_new_review(self):
        active=self.apply(self.conversation,'start',intent_update=dict(mode='operator_review',labels=['query']))['conversation'];closing=self.apply(active,'resolve')['conversation'];closed=self.apply(closing,'close')['conversation']
        value=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[self.f.message('new','🙂后续虚构问题，尚未授权重开。')],expected_version=closed['version']),key='new-after-close')['conversation'];self.assertEqual(value['lifecycle'],'closed');self.assertTrue(value['assistant_frozen']);self.assertFalse(value['intent_state']['current']);self.assertEqual(len(value['messages']),2)
        reopened=self.apply(value,'reopen')['conversation'];self.assertEqual(reopened['lifecycle'],'active');self.assertFalse(reopened['assistant_frozen']);self.assertFalse(reopened['intent_state']['current'])
        reviewed=self.apply(reopened,'update_topic',intent_update=dict(mode='operator_review',labels=['query']))['conversation'];self.assertTrue(reviewed['intent_state']['current']);self.assertEqual(reviewed['intent_state']['trigger_message_ids'],[value['messages'][-1]['id']])

    def test_illegal_and_stale_commands_roll_back_then_original_command_replay_is_stable(self):
        self.apply(self.conversation,'close',status=409)
        first=self.apply(self.conversation,'start',key='same-original');current=first['conversation'];self.apply(self.conversation,'start',key='stale-version',status=409)
        repeated=self.apply(self.conversation,'start',key='same-original');self.assertEqual(repeated,first)
        self.apply(self.conversation,'start',key='same-original',status=409,topic='改变原输入')
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_transitions').fetchone()[0],2)
        self.assertEqual(self.f.context(current)['conversation']['version'],current['version'])

    def test_unverified_classifier_and_revoked_review_role_do_not_create_events_or_replay_data(self):
        current=self.apply(self.conversation,'start',key='permitted')['conversation'];rule=self.c.get(self.local+'/setup').json()['data']['state_tracking']['rule_version']
        self.apply(current,'update_topic',status=503,intent_update=dict(mode='use_classification',classification_version=rule))
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE support_state_permissions SET active=0 WHERE workspace=?',(self.w,))
        self.apply(self.conversation,'start',key='permitted',status=403)
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_transitions').fetchone()[0],2)

    def test_source_withdrawal_blocks_current_state_and_old_transition_command_receipt(self):
        self.apply(self.conversation,'start',key='original-source')
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.conversation['messages'][0]['source']['id'],))
        self.assertEqual(self.c.get(self.local+'/conversations/'+self.f.conversation).status_code,403)
        self.apply(self.conversation,'start',key='original-source',status=403)

    def test_state_event_index_cannot_point_to_another_valid_event(self):
        from aiec.store import encode
        data=self.apply(self.conversation,'start');current=data['conversation'];wrong=self.conversation['latest_transition']
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE support_transitions SET ref=? WHERE workspace=? AND context=?',(encode(wrong),self.w,current['version']['id']))
        response=self.c.get(self.local+'/conversations/'+self.f.conversation);self.assertEqual(response.status_code,409,response.text)

    def test_restart_keeps_fixed_rule_event_and_revoked_state_permission(self):
        from aiec.api import create_app
        setup=self.c.get(self.local+'/setup').json()['data'];rule=setup['state_tracking']['rule_version'];current=self.apply(self.conversation,'start')['conversation']
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE support_state_permissions SET active=0 WHERE workspace=?',(self.w,))
        restarted=create_app(self.f.f.path,support_adapter_profile=self.f.profile_file)
        with restarted.state.store.connection() as db:
            actor=restarted.state.store.context(db)['actor'];tracking=restarted.state.support_lifecycle.setup(db,actor,self.w);self.assertEqual(tracking['rule_version'],rule);self.assertEqual(db.execute('SELECT active FROM support_state_permissions WHERE workspace=?',(self.w,)).fetchone()[0],0)
            value,_=restarted.state.support_context.read(db,actor,self.w,self.f.conversation);self.assertEqual(value,current)

    def test_fixed_state_history_pages_do_not_mix_new_events_and_bind_query_and_scope(self):
        active=self.apply(self.conversation,'start')['conversation'];closing=self.apply(active,'resolve')['conversation']
        path=self.base+'/conversations/'+self.f.conversation+'/transitions';r=self.c.get(path+'?limit=1');self.assertEqual(r.status_code,200,r.text);first=r.json()['data'];self.assertEqual(first['items'][0]['command'],'import');self.assertEqual(first['page']['snapshot_version'],closing['version']);cursor=first['page']['next_cursor'];self.assertTrue(cursor)
        closed=self.apply(closing,'close')['conversation'];r=self.c.get(path+'?limit=1&cursor='+cursor);self.assertEqual(r.status_code,200,r.text);second=r.json()['data'];self.assertEqual(second['items'][0]['command'],'start');self.assertEqual(second['page']['snapshot_version'],closing['version'])
        r=self.c.get(path+'?limit=1&cursor='+second['page']['next_cursor']);self.assertEqual(r.status_code,200,r.text);third=r.json()['data'];self.assertEqual(third['items'][0]['command'],'resolve');self.assertFalse(third['page']['has_more'])
        self.assertEqual(self.c.get(path+'?limit=2&cursor='+cursor).status_code,409)
        self.assertEqual(self.c.get(path+'?version='+str(closing['version']['revision'])+'&limit=1&cursor='+cursor).status_code,409)
        r=self.c.get(path+'?version='+str(closing['version']['revision']));self.assertEqual(r.status_code,200,r.text);self.assertEqual([v['command'] for v in r.json()['data']['items']],['import','start','resolve'])
        self.assertEqual(closed['lifecycle'],'closed')

    def test_followup_service_consumes_current_state_and_records_version_then_refuses_stale_basis(self):
        path=self.local+'/conversations/'+self.f.conversation+'/service-context';new=self.c.get(path);self.assertEqual(new.status_code,200,new.text);self.assertFalse(new.json()['data']['can_prepare_manual_reply'])
        active=self.apply(self.conversation,'start')['conversation'];r=self.c.get(path+'?context_version='+active['version']['id']);self.assertEqual(r.status_code,200,r.text);value=r.json()['data'];self.assertTrue(value['can_prepare_manual_reply']);self.assertFalse(value['automatic_reply_allowed']);self.assertFalse(value['model_classification_verified']);self.assertEqual(value['latest_transition'],active['latest_transition'])
        closed=self.apply(self.apply(active,'resolve')['conversation'],'close')['conversation'];r=self.c.get(path);self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['data']['can_prepare_manual_reply']);self.assertTrue(r.json()['data']['assistant_frozen']);self.assertEqual(r.json()['data']['context_version'],closed['version'])
        self.assertEqual(self.c.get(path+'?context_version='+active['version']['id']).status_code,409)
        with self.f.app.state.store.connection() as db:
            rows=list(db.execute("SELECT * FROM audit WHERE event='support.service_state_consumed'"));self.assertEqual(len(rows),3)

    def test_withdrawn_prior_transition_blocks_dependent_current_state_and_paged_history(self):
        active=self.apply(self.conversation,'start')['conversation'];closing=self.apply(active,'resolve')['conversation'];path=self.base+'/conversations/'+self.f.conversation+'/transitions';first=self.c.get(path+'?limit=1');self.assertEqual(first.status_code,200,first.text);cursor=first.json()['data']['page']['next_cursor']
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(active['latest_transition']['id'],))
        self.assertEqual(self.c.get(self.local+'/conversations/'+self.f.conversation).status_code,403)
        self.assertEqual(self.c.get(path+'?limit=1&cursor='+cursor).status_code,403)
        self.apply(closing,'close',status=403)

    def test_stop_before_recording_seals_original_key_and_refuses_late_transition(self):
        rule=self.c.get(self.local+'/setup').json()['data']['state_tracking']['rule_version'];payload=dict(expected_version=self.conversation['version'],command='start',trigger_message_ids=[self.conversation['messages'][0]['id']],rule_version=rule,reason='明确虚构的待核对原操作。');stop=self.local+'/conversations/'+self.f.conversation+'/state-commands:stop'
        response=self.c.post(stop,json=dict(submission_key='stop-original',payload=payload));self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['data']['state'],'stopped_before_recorded');self.assertTrue(response.json()['data']['can_create_another'])
        r=self.c.post(self.base+'/conversations/'+self.f.conversation+':transition',json=payload,headers={'Idempotency-Key':'stop-original'});self.assertEqual(r.status_code,409,r.text)
        repeat=self.c.post(stop,json=dict(submission_key='stop-original',payload=payload));self.assertEqual(repeat.status_code,200,repeat.text);self.assertEqual(repeat.json()['data']['state'],'stopped_before_recorded')
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_transitions').fetchone()[0],1)

    def test_stop_after_recording_cannot_claim_to_undo_the_committed_state(self):
        current=self.apply(self.conversation,'start',key='recorded-first')['conversation'];rule=self.c.get(self.local+'/setup').json()['data']['state_tracking']['rule_version'];payload=dict(expected_version=self.conversation['version'],command='start',trigger_message_ids=[self.conversation['messages'][0]['id']],rule_version=rule,reason='明确虚构：人工核对原话后start')
        response=self.c.post(self.local+'/conversations/'+self.f.conversation+'/state-commands:stop',json=dict(submission_key='recorded-first',payload=payload));self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['data']['state'],'already_recorded');self.assertFalse(response.json()['data']['can_create_another']);self.assertEqual(self.f.context(current)['conversation']['lifecycle'],'active')

    def test_withdrawn_latest_state_event_hides_list_and_bound_manual_draft(self):
        current=self.apply(self.conversation,'start')['conversation'];draft=self.c.post(self.local+'/drafts',json=dict(conversation_id=self.f.conversation,context_version=current['version'],body='明确虚构人工稿，只引用本机状态。',confirmed=True),headers={'Idempotency-Key':'state-bound-draft'});self.assertEqual(draft.status_code,200,draft.text)
        with self.f.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(current['latest_transition']['id'],))
        response=self.c.get(self.local+'/conversations');self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['data']['items'],[]);self.assertTrue(response.json()['data']['unavailable_history'])
        response=self.c.get(self.local+'/drafts/'+draft.json()['data']['version']['id']);self.assertEqual(response.status_code,403,response.text)

    def test_lifecycle_reopen_never_releases_human_ownership_in_the_projection_oracle(self):
        from aiec import support_state
        # Future handoff producer is unavailable: this is an explicit pure domain input,
        # not evidence of a live human handoff or a fabricated persisted channel state.
        previous=dict(support_state.initial('已核对的虚构问题'),lifecycle='closed',ownership='human',manual_assistant_frozen=True)
        after=support_state.transition(previous,'reopen');value=support_state.public_fields(after);self.assertEqual(value['lifecycle'],'active');self.assertEqual(value['ownership'],'human');self.assertTrue(value['assistant_frozen'])
        self.apply(self.conversation,'start',status=422,ownership='assistant')

    def test_two_actual_organizations_isolate_events_same_key_and_history_cursor(self):
        from aiec.store import encode
        from aiec.support_adapter import sign
        a=self.apply(self.conversation,'start',key='same-key')['conversation'];other=next(x for x in self.f.config['bindings'] if x['workspace_id']!=self.w);w=other['workspace_id'];message=self.f.message(text='组织B单独原话');message['external']['account_id']=other['account_id'];ingest=dict(connection_id=other['connection_id'],messages=[message],expected_version=None);path='/v1/workspaces/'+w+'/conversations/'+self.f.conversation+'/messages:ingest';raw=encode(ingest).encode();key='org-B-ingest';response=self.c.post(path,content=raw,headers={'Content-Type':'application/json','Idempotency-Key':key,'X-AIEC-Support-Adapter':self.f.config['adapter_id'],'X-AIEC-Support-Signature':sign(self.f.config,'POST',path,raw,key=key)});self.assertEqual(response.status_code,200,response.text);b=response.json()['data']['data']['conversation'];rule=self.c.get('/local/workspaces/'+w+'/support/setup').json()['data']['state_tracking']['rule_version'];payload=dict(expected_version=b['version'],command='start',trigger_message_ids=[b['messages'][0]['id']],rule_version=rule,reason='组织B核对当前原话开始处理。');path_b='/v1/workspaces/'+w+'/conversations/'+self.f.conversation
        response=self.c.post(path_b+':transition',json=payload,headers={'Idempotency-Key':'same-key'});self.assertEqual(response.status_code,200,response.text);b2=response.json()['data']['data']['conversation'];self.assertNotEqual(b2['latest_transition'],a['latest_transition']);self.assertEqual(b2['workspace_id'],w);self.assertEqual(b2['messages'][0]['text'],'组织B单独原话')
        history=self.c.get(self.base+'/conversations/'+self.f.conversation+'/transitions?limit=1');self.assertEqual(history.status_code,200,history.text);cursor=history.json()['data']['page']['next_cursor'];self.assertEqual(self.c.get(path_b+'/transitions?limit=1&cursor='+cursor).status_code,409)
        with self.f.app.state.store.transaction() as db:db.execute('UPDATE organization_members SET active=0 WHERE org=?',(self.f.binding['organization_id'],))
        denied_payload=dict(expected_version=self.conversation['version'],command='start',trigger_message_ids=[self.conversation['messages'][0]['id']],rule_version=self.context['state_rule_version'],reason='明确虚构：人工核对原话后start')
        denied=self.c.post(self.base+'/conversations/'+self.f.conversation+':transition',json=denied_payload,headers={'Idempotency-Key':'same-key'});self.assertEqual(denied.status_code,404,denied.text)
        response=self.c.get('/local/workspaces/'+w+'/support/conversations/'+self.f.conversation);self.assertEqual(response.status_code,200,response.text);self.assertEqual(response.json()['data']['conversation']['version'],b2['version'])

    def test_racing_stop_and_start_choose_one_durable_outcome_without_an_undo_claim(self):
        from concurrent.futures import ThreadPoolExecutor
        rule=self.c.get(self.local+'/setup').json()['data']['state_tracking']['rule_version'];payload=dict(expected_version=self.conversation['version'],command='start',trigger_message_ids=[self.conversation['messages'][0]['id']],rule_version=rule,reason='明确虚构的并发操作。');key='race-start-stop'
        with ThreadPoolExecutor(max_workers=2) as pool:
            execute=pool.submit(self.c.post,self.base+'/conversations/'+self.f.conversation+':transition',json=payload,headers={'Idempotency-Key':key});stop=pool.submit(self.c.post,self.local+'/conversations/'+self.f.conversation+'/state-commands:stop',json=dict(submission_key=key,payload=payload));a,b=execute.result(),stop.result()
        self.assertEqual(b.status_code,200,b.text);state=b.json()['data']['state']
        if state=='already_recorded':self.assertEqual(a.status_code,200,a.text);expected=2
        else:self.assertEqual(state,'stopped_before_recorded');self.assertEqual(a.status_code,409,a.text);expected=1
        with self.f.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM support_transitions').fetchone()[0],expected);self.assertEqual(db.execute('SELECT count(*) FROM support_transition_commands').fetchone()[0],1)

    def test_unbound_persisted_projection_is_not_treated_as_verified_state(self):
        from aiec.store import encode
        with self.f.app.state.store.transaction() as db:
            old=self.context
            body={k:v for k,v in old.items() if k not in ['version','state_event_id','state_transition_sha','state_rule_version']};bad=self.f.app.state.store.put(db,self.w,'support_context',body,origin='unverified_upload');db.execute('UPDATE support_heads SET ref=? WHERE workspace=? AND conversation=?',(encode(bad['version']),self.w,self.f.conversation))
        response=self.c.get(self.local+'/conversations/'+self.f.conversation);self.assertEqual(response.status_code,409,response.text)

    def test_agent_or_internal_note_does_not_reactivate_a_closing_conversation(self):
        active=self.apply(self.conversation,'start')['conversation'];closing=self.apply(active,'resolve')['conversation']
        note=dict(self.f.message('agent-note','明确虚构坐席回复：正在完成收尾。','agent'),visibility='internal');value=self.f.signed(dict(connection_id=self.f.binding['connection_id'],messages=[note],expected_version=closing['version']),key='agent-closing')['conversation'];self.assertEqual(value['lifecycle'],'closing');self.assertFalse(value['assistant_frozen'])
        closed=self.apply(value,'close')['conversation'];self.assertEqual(closed['lifecycle'],'closed')
