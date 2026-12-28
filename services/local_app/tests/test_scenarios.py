"""Scenario public seam and actual local transport; fictional data only."""
import unittest
import test_profiles

class ScenarioTests(unittest.TestCase):
    def setUp(self):
        self.f=test_profiles.ProfilesTests(methodName='runTest');self.f.setUp();self.addCleanup(self.f.doCleanups)
        self.c,self.app,self.w,self.base=self.f.c,self.f.app,self.f.w,self.f.base
        self.local='/local/workspaces/'+self.w+'/scenarios'

    def test_public_scenario_setup_has_explicit_evaluation_and_no_vendor_dispatch(self):
        r=self.c.get(self.local+'/setup');self.assertEqual(r.status_code,200,r.text)
        value=r.json()['data'];self.assertTrue(value['evaluation_only'])
        self.assertEqual(value['channels']['google_ads']['available'],False)

    def post(self,path,payload,status=200,key=None):
        import uuid
        r=self.c.post(self.local+path,json=payload,headers={'Idempotency-Key':key or str(uuid.uuid4())})
        self.assertEqual(r.status_code,status,r.text);return r.json().get('data',r.json())

    def inputs(self,receiver=True,events=None,channel='local_receiver',handler=None):
        import datetime,socket,threading
        from pathlib import Path
        from aiec.scenario_receiver import initialize,receiver_server,ReceiverClient
        # Keep the test snapshot fresh relative to real receiver time, without changing expiry limits.
        snapshot_time = datetime.datetime.now(datetime.timezone.utc).isoformat()
        self.profile=self.f.fixture.result(self.f.post('/profiles:refresh',self.f.setup_payload(data_as_of=snapshot_time),202))['data']['profile_snapshot']
        if receiver:
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            self.receiver_file=initialize(Path(self.f.fixture.folder.name)/'receiver',port)
            self.server=receiver_server(self.receiver_file,handler);self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
            def stop():self.server.shutdown();self.server.server_close();self.thread.join(timeout=5)
            self.addCleanup(stop)
            self.app.state.scenarios.receiver=ReceiverClient(self.receiver_file);self.app.state.scenarios.initialize()
            self.f.worker.scenarios.receiver=ReceiverClient(self.receiver_file);self.f.worker.scenarios.initialize()
        self.setup=self.c.get(self.local+'/setup').json()['data'];self.clock=datetime.datetime.now(datetime.timezone.utc)
        iso=lambda seconds:(self.clock+datetime.timedelta(seconds=seconds)).isoformat()
        event=lambda name,who,at=-60,**kw:dict(event_id=name,consumer_identity=[who],occurred_at=iso(at),country='US',context='cart_abandoned',product_id='p1',**kw)
        self.events_payload=dict(name='明确虚构的场景事件',consumer_namespace='explicit-fictional-consumers',stream_id='fictional-shop-events',as_of=iso(0),events=events or [event('e1','0001'),event('e2','900719925474099312345')],declaration='fictional_local_analysis',usage_policy_ref=self.setup['usage_policy_ref'])
        self.events=self.post('/events',self.events_payload,key='events')
        definition=dict(start=iso(-86400),end=iso(86400),timezone='America/New_York',weekdays=list(range(7)),daily_start=None,daily_end=None,countries=['US'],contexts=['cart_abandoned'],product_ids=['p1'],profile_rules=None,cooldown_seconds=600,maximum_event_age_seconds=3600,maximum_profile_age_seconds=2592000,headline='虚构场景测试',body='仅用于核对场景触发，不向消费者发送。',content_origin='operator_declared_fictional',channel=channel)
        self.rule_payload=dict(scenario_id=None,expected_version=None,name='明确虚构场景',reason='核对时间空间情境',definition=definition,processing_version=self.setup['processing_version'],usage_policy_ref=self.setup['usage_policy_ref'])
        self.rule=self.post('/rules',self.rule_payload,key='rule')
        self.payload=dict(rule_version=self.rule['version'],profile_version=self.profile,context_sources=[self.events['version']],observed_at=iso(0),calculation_mode='evaluation',purpose='analytics',usage_policy_ref=self.setup['usage_policy_ref'],receiver_version=self.setup['receiver_version'] if channel=='local_receiver' else None)
        return self.payload

    def evaluate(self,key='evaluate',payload=None):
        r=self.c.post(self.base+'/scenarios:evaluate',json=payload or self.payload,headers={'Idempotency-Key':key});self.assertEqual(r.status_code,202,r.text);job=r.json()['data']
        result=self.f.fixture.result(job)
        self.evaluation=self.c.get(self.local+'/evaluations/'+result['data']['evaluation_version']['id']).json()['data']
        self.job=job
        return self.evaluation

    def dispatch(self,key='dispatch',status=202):
        v=self.evaluation
        return self.post('/dispatches',dict(evaluation_version=v['version'],payload_sha256=v['payload_sha256'],confirmed=True),status,key)

    def receiver_count(self):
        import sqlite3
        with sqlite3.connect(self.receiver_file.with_name('receiver.sqlite3')) as db:return db.execute('SELECT count(*) FROM receipts').fetchone()[0]

    def test_guided_waiting_queue_cannot_send_early_and_can_be_cancelled(self):
        self.inputs()
        config = dict(kind='cart', product_name='旅行包', place='', delay_seconds=600, audience_name='测试会员', need='')
        rule = dict(self.rule_payload['definition'], scene=config, maximum_event_age_seconds=3600,
                    daily_start=None, daily_end=None)
        saved = self.post('/rules', dict(self.rule_payload, definition=rule))
        self.payload['rule_version'] = saved['version']
        self.assertGreater(self.evaluate()['matched_count'], 0)
        batch = self.dispatch()['items']
        self.assertTrue(all(item.get('scheduled_at') for item in batch))
        self.assertFalse(self.f.worker.scenarios.tick('test'))
        for item in batch:
            control=self.post('/deliveries/'+item['id']+':control',dict(action='cancel',expected_revision=item['revision']))
            self.assertEqual(control['state'],'cancelled')
        self.assertEqual(self.receiver_count(),0)

    def test_actual_http_receiver_ack_is_bound_durable_and_not_a_vendor_receipt(self):
        self.inputs();v=self.evaluate();report=self.c.get(self.base+'/artifacts/'+v['report']['version']['id']+'/content').json()
        self.assertEqual((report['matched_count'],report['business_effectiveness']),(2,'unknown'))
        queued=self.dispatch();self.assertEqual(len(queued['items']),2);self.assertEqual(self.receiver_count(),0)
        for item in queued['items']:
            self.assertTrue(self.f.worker.run_once());r=self.c.get(self.local+'/deliveries/'+item['id']);self.assertEqual(r.status_code,200,r.text);body=r.json()['data'];self.assertEqual(body['state'],'acknowledged');self.assertEqual(body['receipt']['payload_sha256'],body['payload_sha256']);self.assertIn('not_vendor',body['receipt']['meaning'])
        self.assertEqual(self.receiver_count(),2);self.assertEqual(self.dispatch()['items'],queued['items']);self.assertEqual(self.receiver_count(),2)

    def test_before_send_cancel_has_no_receipt_but_started_or_unknown_cannot_claim_cancel(self):
        self.inputs();self.evaluate();queued=self.dispatch()
        item=queued['items'][0];v=self.post('/deliveries/'+item['id']+':control',dict(action='cancel',expected_revision=item['revision']))
        self.assertEqual(v['state'],'cancelled');self.assertTrue(self.f.worker.run_once());self.assertEqual(self.receiver_count(),1)
        other=queued['items'][1];body=self.c.get(self.local+'/deliveries/'+other['id']).json()['data']
        self.post('/deliveries/'+other['id']+':control',dict(action='cancel',expected_revision=body['revision']),409)
        self.assertFalse(self.f.worker.run_once())

    def test_vendor_channels_are_evaluable_but_never_dispatched(self):
        self.inputs(channel='google_ads');v=self.evaluate();self.assertEqual(v['matched_count'],2);self.assertFalse(v['transport_capability']['available']);self.dispatch(status=409);self.assertEqual(self.receiver_count(),0)

    def test_default_or_advertising_context_and_cached_replay_do_not_relax_purpose(self):
        self.inputs();self.evaluate()
        for field in ['contexts','product_ids']:
            self.post('/rules',dict(self.rule_payload,definition=dict(self.rule_payload['definition'],**{field:[' ']})),422)
        for extra in [dict(calculation_mode='business'),dict(purpose='advertising')]:
            self.f.post('/scenarios:evaluate',dict(self.payload,**extra),403)
        p=dict(self.payload);p.pop('calculation_mode');p.pop('purpose');self.f.post('/scenarios:evaluate',p,403)

    def test_source_revocation_hides_results_downloads_jobs_cached_events_and_unsent_deliveries(self):
        self.inputs();v=self.evaluate();queued=self.dispatch()
        with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.events['version']['id'],))
        for path in [self.local+'/evaluations/'+v['version']['id'],self.local+'/deliveries/'+queued['items'][0]['id'],self.base+'/jobs/'+self.job['id'],self.base+'/jobs/'+self.job['id']+'/result',self.base+'/artifacts/'+v['report']['version']['id']+'/content']:
            r=self.c.get(path);self.assertEqual(r.status_code,403,(path,r.text))
        self.post('/events',self.events_payload,403,key='events');self.dispatch(status=403)
        self.assertTrue(self.f.worker.run_once());self.assertEqual(self.receiver_count(),0)
        p=self.c.get(self.local+'/evaluations').json()['data'];self.assertEqual(p['items'],[]);self.assertTrue(p['unavailable_history'])

    def test_rule_compare_and_swap_and_cached_revision_keep_original_payload(self):
        self.inputs(receiver=False);v=self.rule
        patch=dict(self.rule_payload,scenario_id=v['scenario_id'],expected_version=v['version'],reason='第二版本')
        newer=self.post('/rules',patch,key='revision');self.assertEqual(self.post('/rules',patch,key='revision'),newer)
        self.post('/rules',patch,409,key='stale-new-command')
        self.f.post('/scenarios:evaluate',self.payload,409)

    def one_event(self):
        import datetime
        at=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=30)).isoformat()
        return [dict(event_id='single',consumer_identity=['0001'],occurred_at=at,country='US',context='cart_abandoned',product_id='p1')]

    def test_actual_commit_then_socket_drop_is_unknown_query_recovers_same_durable_receipt(self):
        import socket
        dropped=[]
        def factory(base):
            class DropAfterCommit(base):
                def send_json(self,status,value):
                    if not dropped and status==200 and value.get('state')=='accepted':
                        dropped.append(value['receipt_id']);self.connection.shutdown(socket.SHUT_RDWR);self.connection.close();return
                    super().send_json(status,value)
            return DropAfterCommit
        self.inputs(events=self.one_event(),handler=factory);self.evaluate();item=self.dispatch()['items'][0]
        self.assertTrue(self.f.worker.run_once());value=self.c.get(self.local+'/deliveries/'+item['id']).json()['data'];self.assertEqual(value['state'],'unknown');self.assertEqual(self.receiver_count(),1)
        self.post('/deliveries/'+item['id']+':control',dict(action='retry',expected_revision=value['revision']),409)
        # Changing the current rule cannot prevent a read-only query of this original receipt.
        self.post('/rules',dict(self.rule_payload,scenario_id=self.rule['scenario_id'],expected_version=self.rule['version'],reason='新规则保留原回执'))
        self.post('/deliveries/'+item['id']+':control',dict(action='query',expected_revision=value['revision']))
        self.assertTrue(self.f.worker.run_once());value=self.c.get(self.local+'/deliveries/'+item['id']).json()['data'];self.assertEqual(value['state'],'acknowledged');self.assertEqual(value['receipt']['receipt_id'],dropped[0]);self.assertEqual([a['kind'] for a in value['attempts']],['post','query']);self.assertEqual(self.receiver_count(),1)

    def test_actual_receiver_lease_recovery_queries_and_fences_late_first_worker(self):
        import threading
        accepted,release=threading.Event(),threading.Event()
        def factory(base):
            class HeldResponse(base):
                def send_json(self,status,value):
                    if self.command=='POST' and status==200 and value.get('state')=='accepted':
                        accepted.set();release.wait(timeout=4)
                    super().send_json(status,value)
            return HeldResponse
        self.inputs(events=self.one_event(),handler=factory);self.evaluate();item=self.dispatch()['items'][0]
        worker=threading.Thread(target=self.f.worker.run_once);worker.start()
        try:
            self.assertTrue(accepted.wait(timeout=3))
            with self.app.state.store.transaction() as db:db.execute('UPDATE scenario_deliveries SET lease=0 WHERE id=?',(item['id'],))
            self.assertTrue(self.f.worker.scenarios.tick('recovering-owner'))
            before=self.c.get(self.local+'/deliveries/'+item['id']).json()['data'];self.assertEqual(before['state'],'acknowledged')
        finally:release.set();worker.join(timeout=5)
        after=self.c.get(self.local+'/deliveries/'+item['id']).json()['data'];self.assertEqual(after,before);self.assertEqual(self.receiver_count(),1);self.assertEqual([a['kind'] for a in after['attempts']],['post','query'])

    def test_corrupted_calculation_never_publishes_an_evaluation(self):
        from unittest.mock import patch
        self.inputs(receiver=False);original=self.f.worker.scenarios.calculate
        def corrupt(context,check):
            report=original(context,check);report['rows'][0]['identity']=['invented'];return report
        r=self.c.post(self.base+'/scenarios:evaluate',json=self.payload,headers={'Idempotency-Key':'corrupt'});self.assertEqual(r.status_code,202,r.text);job=r.json()['data']
        with patch.object(self.f.worker.scenarios,'calculate',side_effect=corrupt):self.assertTrue(self.f.worker.run_once())
        response=self.c.get(self.base+'/jobs/'+job['id']);self.assertEqual(response.status_code,200,response.text);value=response.json()['data'];self.assertEqual(value['state'],'failed');self.assertIsNone(value['output_version']);self.assertEqual(value['problems'][0]['status'],502)
        self.assertEqual(self.c.get(self.local+'/evaluations').json()['data']['items'],[])

    def test_cancel_and_retry_evaluation_preserve_fixed_inputs_without_sending(self):
        self.inputs()
        job=self.f.post('/scenarios:evaluate',self.payload,202);self.f.post('/jobs/'+job['id']+':cancel',dict(expected_revision=job['revision']))
        old=self.c.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(old['state'],'cancelled')
        retry=self.f.post('/jobs/'+job['id']+':retry',dict(expected_revision=old['revision']));self.assertEqual(retry['input_versions'],job['input_versions']);result=self.f.fixture.result(retry);self.assertEqual(result['operation_id'],'evaluateScenario');self.assertEqual(self.receiver_count(),0)

    def test_current_membership_and_foreign_space_are_enforced(self):
        self.inputs();v=self.evaluate()
        with self.app.state.store.connection() as db:context=self.app.state.store.context(db)
        other=next(w['id'] for w in context['workspaces'] if w['id']!=self.w)
        r=self.c.get('/local/workspaces/'+other+'/scenarios/evaluations/'+v['version']['id']);self.assertEqual(r.status_code,404)
        with self.app.state.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=0 WHERE workspace=?',(self.w,))
        for path in [self.local+'/setup',self.local+'/evaluations/'+v['version']['id'],self.base+'/jobs/'+self.job['id']]:self.assertEqual(self.c.get(path).status_code,403)

    def test_old_history_remains_fixed_but_new_rule_or_namespace_does_not_silently_dispatch_it(self):
        self.inputs();v=self.evaluate();original_payload=v['payload']
        newer=self.post('/rules',dict(self.rule_payload,scenario_id=self.rule['scenario_id'],expected_version=self.rule['version'],reason='修订规则'))
        saved=self.c.get(self.local+'/evaluations/'+v['version']['id']).json()['data'];self.assertEqual(saved['payload'],original_payload)
        self.dispatch(status=409);self.assertEqual(self.receiver_count(),0)
        other=self.post('/events',dict(self.events_payload,consumer_namespace='another-fictional-space'))
        self.f.post('/scenarios:evaluate',dict(self.payload,rule_version=newer['version'],context_sources=[other['version']]),422)

    def test_event_upload_accepts_complete_500_record_document_above_1MiB_but_rejects_501(self):
        import copy,json
        self.inputs(receiver=False)
        p=copy.deepcopy(self.events_payload);p['events']=[dict(p['events'][0],event_id='boundary-'+str(i),consumer_identity=['fictional-'+str(j)+'x'*240 for j in range(8)]) for i in range(500)]
        self.assertGreater(len(json.dumps(p).encode()),1024*1024)
        value=self.post('/events',p);self.assertEqual(len(value['events']),500)
        self.post('/events',dict(p,events=p['events']+[dict(p['events'][0],event_id='501')]),422)

    def test_receiver_missing_or_foreign_store_does_not_create_empty_success_history(self):
        from pathlib import Path
        import sqlite3
        from aiec.scenario_receiver import receiver_server
        from aiec.store import Failure
        self.inputs()
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=5)
        database=self.receiver_file.with_name('receiver.sqlite3');saved=database.read_bytes();database.unlink()
        with self.assertRaises(Failure):receiver_server(self.receiver_file)
        self.assertFalse(database.exists())
        database.write_bytes(saved);database.chmod(0o600)
        with sqlite3.connect(database) as db:db.execute("UPDATE receiver_identity SET id='different-receiver'")
        with self.assertRaises(Failure):receiver_server(self.receiver_file)

    def test_tampered_queued_payload_cannot_replace_the_reviewed_content_or_identity(self):
        import json
        from aiec.store import encode
        self.inputs(events=self.one_event());self.evaluate();item=self.dispatch()['items'][0]
        with self.app.state.store.transaction() as db:
            row=db.execute('SELECT body FROM scenario_deliveries WHERE id=?',(item['id'],)).fetchone();body=json.loads(row[0]);body['payload']['body']='unreviewed changed content';db.execute('UPDATE scenario_deliveries SET body=? WHERE id=?',(encode(body),item['id']))
        self.assertTrue(self.f.worker.run_once());self.assertEqual(self.receiver_count(),0)
        self.assertEqual(self.c.get(self.local+'/deliveries/'+item['id']).status_code,409)
        with self.app.state.store.connection() as db:value=json.loads(db.execute('SELECT body FROM scenario_deliveries WHERE id=?',(item['id'],)).fetchone()[0])
        self.assertEqual(value['state'],'blocked');self.assertEqual(value['attempts'],[])

    def test_revoked_source_keeps_only_control_metadata_and_allows_cancel_before_any_send(self):
        self.inputs(events=self.one_event());self.evaluate();item=self.dispatch()['items'][0]
        with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.events['version']['id'],))
        controls=self.c.get(self.local+'/delivery-controls').json()['data']['items'];self.assertEqual(len(controls),1)
        self.assertFalse({'identity','payload','receiver','input_versions','evaluation_version','event_key'}&set(controls[0]));self.assertTrue(controls[0]['can_cancel_before_send'])
        receipt=self.post('/deliveries/'+item['id']+':control',dict(action='cancel',expected_revision=controls[0]['revision']),key='cancel-revoked')
        self.assertEqual(receipt['state'],'cancelled');self.assertEqual(set(receipt),{'id','revision','state'})
        self.assertEqual(self.post('/deliveries/'+item['id']+':control',dict(action='cancel',expected_revision=controls[0]['revision']),key='cancel-revoked'),receipt)
        self.assertFalse(self.f.worker.run_once());self.assertEqual(self.receiver_count(),0)

    def test_source_withdrawn_during_cpu_loop_is_rejected_before_publication(self):
        from unittest.mock import patch
        self.inputs(receiver=False);original=self.f.worker.scenarios.calculate
        def withdrawn(context,check):
            with self.app.state.store.transaction() as db:db.execute("UPDATE origins SET origin='quarantined' WHERE id=?",(self.events['version']['id'],))
            return original(context,check)
        job=self.f.post('/scenarios:evaluate',self.payload,202)
        with patch.object(self.f.worker.scenarios,'calculate',side_effect=withdrawn):self.assertTrue(self.f.worker.run_once())
        with self.app.state.store.connection() as db:
            import json
            value=json.loads(db.execute('SELECT body FROM jobs WHERE id=?',(job['id'],)).fetchone()[0])
        self.assertEqual(value['state'],'failed');self.assertIsNone(value['output_version']);self.assertEqual(value['problems'][0]['status'],403)

    def test_rule_changed_during_cpu_loop_is_rejected_before_publication(self):
        from unittest.mock import patch
        self.inputs(receiver=False);original=self.f.worker.scenarios.calculate
        def changed(context,check):
            self.post('/rules',dict(self.rule_payload,scenario_id=self.rule['scenario_id'],expected_version=self.rule['version'],reason='计算中修订'))
            return original(context,check)
        job=self.f.post('/scenarios:evaluate',self.payload,202)
        with patch.object(self.f.worker.scenarios,'calculate',side_effect=changed):self.assertTrue(self.f.worker.run_once())
        value=self.c.get(self.base+'/jobs/'+job['id']).json()['data']
        self.assertEqual(value['state'],'failed');self.assertIsNone(value['output_version']);self.assertEqual(value['problems'][0]['status'],409)
