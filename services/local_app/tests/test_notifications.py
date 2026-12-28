"""Real local inbox, frozen action commands and owned transport reconciliation."""
from datetime import datetime,timezone,timedelta
import copy,json,socket,threading,unittest
from unittest.mock import patch
from uuid import uuid4
import test_alert_rules
from aiec.worker import Worker
from aiec.store import Failure,encode
from aiec.scenario_receiver import initialize,receiver_server,ReceiverClient

class NotificationTests(unittest.TestCase):
    setUp=test_alert_rules.AlertTests.setUp
    make_source=test_alert_rules.AlertTests.make_source
    metric=test_alert_rules.AlertTests.metric
    post=test_alert_rules.AlertTests.post
    save_alert=test_alert_rules.AlertTests.save_alert
    publish=test_alert_rules.AlertTests.publish
    check=test_alert_rules.AlertTests.check
    events=test_alert_rules.AlertTests.events
    def tearDown(self):
        if getattr(self,'receiver_server',None):self.receiver_server.shutdown();self.receiver_server.server_close();self.receiver_thread.join(3)
        test_alert_rules.AlertTests.tearDown(self)
    def ready(self,sms=False):
        test_alert_rules.AlertTests.ready(self);self.time=datetime.now(timezone.utc);self.publish(['20']);event=self.check();self.event=self.events()[0]['event']['version'];self.nlib=self.app.state.notifications;self.nroot='/local/workspaces/'+self.w+'/notifications';self.profile=None
        if sms:
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            self.profile=initialize(self.root/'owned-notification-test',port);self.receiver_server=receiver_server(self.profile);self.receiver_thread=threading.Thread(target=self.receiver_server.serve_forever,daemon=True);self.receiver_thread.start();self.nlib.receiver=ReceiverClient(self.profile)
        self.template=self.npost('/templates',dict(name='明确虚构模板😀',prefix='本人预警'))
        self.p=dict(event_version=self.event,recipient_id=self.actor,channels=['in_app','sms'] if sms else ['in_app'],template_version=self.template['version'])
        self.nworker=Worker(self.store,alert_clock=lambda:self.time,notification_receiver_profile=self.profile)
    def npost(self,path,p,status=200,key=None):
        r=self.client.post(self.nroot+path,json=p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def prepare(self,p=None,status=200,key=None):
        r=self.client.post(self.base+'/notifications:prepare',json=p or self.p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def review_execute(self,proposal,decision='approved',execute_status=200):
        common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256']);path=self.base+'/actions/'+proposal['version']['id']
        r=self.client.post(path+'/reviews',json=dict(common,decision=decision),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text);review=r.json()['data']
        p=dict(common,review_id=review['id']);r=self.client.post(path+'/executions',json=p,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,execute_status,r.text);return r.json()['data'] if execute_status==200 else r.json()
    def test_native_prepare_review_execute_inbox_exact_text_dedup_and_existing_actions_read(self):
        self.ready();a=self.prepare();b=self.prepare();self.assertEqual(a,b);proposal=a['data']['proposals'][0]
        self.assertEqual(self.client.get(self.base+'/actions/'+proposal['version']['id']).json()['data'],proposal)
        execution=self.review_execute(proposal);self.assertEqual(execution['state'],'confirmed')
        self.assertEqual(self.client.get(self.base+'/executions/'+execution['id']).json()['data'],execution)
        inbox=self.client.get(self.nroot+'/inbox').json()['data']['items'];self.assertEqual(len(inbox),1);self.assertIn('20 USD',inbox[0]['message']['text']);self.assertIn('中文😀',inbox[0]['message']['text'])
        self.npost('/inbox/'+inbox[0]['id']+'/read',{});self.assertIsNotNone(self.client.get(self.nroot+'/inbox').json()['data']['items'][0]['read_at'])
    def test_invalid_recipient_template_and_cross_workspace(self):
        self.ready();self.prepare(dict(self.p,recipient_id=str(uuid4())),403);self.prepare(dict(self.p,template_version=self.ref),404)
        notice=self.prepare()['data']['notices'][0];self.assertEqual(self.client.get('/local/workspaces/'+self.other+'/notifications/notices/'+notice['id']).status_code,404)
        for p in [{},dict(name='x',prefix='')]:self.npost('/templates',p,422)
    def test_sms_not_connected_prepare_is_not_delivery(self):
        self.ready();a=self.prepare(dict(self.p,channels=['sms']));self.assertEqual(a['data']['notices'][0]['state'],'proposed')
        proposal=a['data']['proposals'][0];common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256'],decision='approved');r=self.client.post(self.base+'/actions/'+proposal['version']['id']+'/reviews',json=common,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,503)
        self.assertEqual(self.client.get(self.nroot+'/setup').json()['data']['sms'],'not_connected')
    def test_owned_sms_receipt_is_submitted_never_carrier_delivered(self):
        self.ready(True);a=self.prepare();proposal=a['data']['proposals'][1];execution=self.review_execute(proposal);self.assertEqual(execution['state'],'queued');self.nworker.run_once()
        n=self.client.get(self.nroot+'/notices/'+a['data']['notices'][1]['id']).json()['data'];self.assertEqual(n['notice']['state'],'submitting');self.assertEqual(n['notice']['receipt']['status'],'submitted');self.assertEqual(n['execution']['state'],'partial');self.assertFalse(n['actual_carrier_delivery'])
    def test_unknown_requires_reconciliation_and_does_not_resend(self):
        self.ready(True);a=self.prepare();proposal=a['data']['proposals'][1];self.review_execute(proposal);receiver=self.nworker.notifications.receiver;original=receiver.request
        def dropped(delivery,query=False):
            value=original(delivery,query)
            return dict(state='unknown',receipt=None,reason='drop_after_actual_accept') if not query else value
        with patch.object(receiver,'request',side_effect=dropped):self.nworker.run_once()
        identifier=a['data']['notices'][1]['id'];value=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(value['notice']['state'],'unknown')
        self.npost('/notices/'+identifier+'/control',dict(action='retry',expected_revision=value['delivery']['revision']),409)
        self.npost('/notices/'+identifier+'/control',dict(action='query',expected_revision=value['delivery']['revision']));self.nworker.run_once()
        value=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(value['delivery']['state'],'acknowledged');self.assertEqual([a['kind'] for a in value['delivery']['attempts']],['post','query'])
    def test_rejected_review_source_withdrawal_and_expired_review_do_not_send(self):
        self.ready();a=self.prepare();self.review_execute(a['data']['proposals'][0],decision='rejected',execute_status=409)
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',self.pub['dataset_version']['id']))
        self.prepare(status=403);self.assertEqual(self.client.get(self.nroot+'/inbox').json()['data']['items'],[])
    def test_auto_subscription_starts_at_current_cursor_and_delivers_new_event_once(self):
        self.ready();identifier=str(uuid4());p=dict(rule_version=self.rule,template_version=self.template['version'],channels=['in_app'],enabled=True,expected_version=None,authorization='self_and_owned_receiver_zero_cost')
        r=self.client.put(self.nroot+'/subscriptions/'+identifier,json=p,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text);plan=r.json()['data']
        self.nworker.run_once();self.assertEqual(self.client.get(self.nroot+'/inbox').json()['data']['items'],[])
        self.time=datetime.now(timezone.utc);self.publish(['8']);self.check();self.nworker.run_once();inbox=self.client.get(self.nroot+'/inbox').json()['data']['items'];self.assertEqual(len(inbox),1);self.assertIn('数据已解除',inbox[0]['message']['text']);self.nworker.run_once();self.assertEqual(len(self.client.get(self.nroot+'/inbox').json()['data']['items']),1)
        with self.store.connection() as db:context=json.loads(db.execute('SELECT context FROM notification_reviews').fetchone()[0]);self.assertEqual(context['standing_subscription'],plan['version'])
    def test_atomic_inbox_failure_rolls_back_message_receipt_and_execution(self):
        self.ready();proposal=self.prepare()['data']['proposals'][0];original=self.nlib.receipt
        def fail(*a,**k):original(*a,**k);raise Failure(503,'actual midway write')
        with patch.object(self.nlib,'receipt',side_effect=fail):self.review_execute(proposal,execute_status=503)
        self.assertEqual(self.client.get(self.nroot+'/inbox').json()['data']['items'],[])
        self.review_execute(proposal);self.assertEqual(len(self.client.get(self.nroot+'/inbox').json()['data']['items']),1)

    def test_expired_latest_review_and_template_runtime_change_reject_execution(self):
        self.ready();proposal=self.prepare()['data']['proposals'][0];common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256']);path=self.base+'/actions/'+proposal['version']['id']
        review=self.client.post(path+'/reviews',json=dict(common,decision='approved'),headers={'Idempotency-Key':str(uuid4())}).json()['data']
        with self.store.transaction() as db:
            row=db.execute('SELECT context FROM notification_reviews WHERE id=?',(review['id'],)).fetchone();context=json.loads(row[0]);context['expires']=0;db.execute('UPDATE notification_reviews SET context=? WHERE id=?',(encode(context),review['id']))
        r=self.client.post(path+'/executions',json=dict(common,review_id=review['id']),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,409)
        with patch.object(self.nlib,'signature',return_value='changed'):
            r=self.client.post(path+'/reviews',json=dict(common,decision='approved'),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,409)
        self.assertEqual(self.client.get(self.nroot+'/inbox').json()['data']['items'],[])
    def test_permission_withdrawal_after_actual_send_preserves_unknown_without_publish(self):
        self.ready(True);a=self.prepare();self.review_execute(a['data']['proposals'][1]);receiver=self.nworker.notifications.receiver;original=receiver.request
        def withdrawn(delivery,query=False):
            value=original(delivery,query)
            with self.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=0 WHERE actor=? AND workspace=? AND capability=?',(self.actor,self.w,'policy.execute'))
            return value
        with patch.object(receiver,'request',side_effect=withdrawn):self.nworker.run_once()
        n=self.client.get(self.nroot+'/notices/'+a['data']['notices'][1]['id']).json()['data'];self.assertEqual(n['delivery']['state'],'unknown');self.assertEqual(n['notice']['state'],'unknown');self.assertEqual(n['execution']['state'],'reconciling')
        self.assertEqual(len(n['delivery']['attempts']),1)
    def test_sms_not_received_query_then_retry_has_one_accepted_request(self):
        self.ready(True);a=self.prepare();self.review_execute(a['data']['proposals'][1]);receiver=self.nworker.notifications.receiver
        with patch.object(receiver,'request',return_value=dict(state='unknown',receipt=None,reason='not_sent')):self.nworker.run_once()
        identifier=a['data']['notices'][1]['id'];view=self.client.get(self.nroot+'/notices/'+identifier).json()['data']
        self.npost('/notices/'+identifier+'/control',dict(action='query',expected_revision=view['delivery']['revision']));self.nworker.run_once();view=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(view['delivery']['state'],'not_received')
        self.npost('/notices/'+identifier+'/control',dict(action='retry',expected_revision=view['delivery']['revision']));self.nworker.run_once();view=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(view['delivery']['state'],'acknowledged')
        self.assertEqual([x['kind'] for x in view['delivery']['attempts']],['post','query','post'])
    def test_reconciliation_after_manual_event_close_does_not_send_again(self):
        self.ready(True);a=self.prepare();self.review_execute(a['data']['proposals'][1]);receiver=self.nworker.notifications.receiver;original=receiver.request
        def dropped(d,query=False):value=original(d,query);return dict(state='unknown',receipt=None,reason='drop') if not query else value
        with patch.object(receiver,'request',side_effect=dropped):self.nworker.run_once()
        event=self.events()[0];self.post('/events/'+event['event']['version']['id']+'/close',dict(reason='手工关闭，继续核对原回执',expected_transition=event['transitions'][-1]['version']))
        identifier=a['data']['notices'][1]['id'];view=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.npost('/notices/'+identifier+'/control',dict(action='query',expected_revision=view['delivery']['revision']));self.nworker.run_once();view=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(view['delivery']['state'],'acknowledged');self.assertEqual(len(view['delivery']['attempts']),2)
    def test_paused_subscription_does_not_send_and_invalid_plan_is_client_error(self):
        self.ready();identifier=str(uuid4());p=dict(rule_version=self.rule,template_version=self.template['version'],channels=['in_app'],enabled=False,expected_version=None,authorization='self_and_owned_receiver_zero_cost')
        r=self.client.put(self.nroot+'/subscriptions/'+identifier,json=p,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text)
        self.time=datetime.now(timezone.utc);self.publish(['8']);self.check();self.nworker.run_once();self.assertEqual(self.client.get(self.nroot+'/inbox').json()['data']['items'],[])
        r=self.client.put(self.nroot+'/subscriptions/'+str(uuid4()),json=dict(p,channels=[{}]),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,422)

    def test_two_workers_do_not_post_the_same_queued_notification_twice(self):
        self.ready(True);a=self.prepare();self.review_execute(a['data']['proposals'][1]);receiver=self.nworker.notifications.receiver;original=receiver.request;started=threading.Event();release=threading.Event();errors=[]
        def held(d,query=False):
            started.set()
            if not release.wait(5):raise RuntimeError('test release missing')
            return original(d,query)
        def run():
            try:self.nworker.run_once()
            except Exception as error:errors.append(error)
        with patch.object(receiver,'request',side_effect=held):
            thread=threading.Thread(target=run);thread.start();self.assertTrue(started.wait(5))
            other=Worker(self.store,alert_clock=lambda:self.time,notification_receiver_profile=self.profile);other.run_once();release.set();thread.join(5)
        self.assertFalse(thread.is_alive());self.assertEqual(errors,[])
        identifier=a['data']['notices'][1]['id'];view=self.client.get(self.nroot+'/notices/'+identifier).json()['data'];self.assertEqual(view['delivery']['state'],'acknowledged');self.assertEqual(len(view['delivery']['attempts']),1)

    def test_withdrawn_subscription_is_blocked_without_crashing_worker(self):
        self.ready();identifier=str(uuid4());p=dict(rule_version=self.rule,template_version=self.template['version'],channels=['in_app'],enabled=True,expected_version=None,authorization='self_and_owned_receiver_zero_cost')
        response=self.client.put(self.nroot+'/subscriptions/'+identifier,json=p,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(response.status_code,200);plan=response.json()['data']
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',plan['version']['id']))
        self.nworker.run_once()
        with self.store.connection() as db:error=json.loads(db.execute('SELECT last_error FROM notification_subscriptions WHERE id=?',(identifier,)).fetchone()[0]);self.assertEqual(error['status'],403)
    def test_missing_owned_receiver_profile_is_explicit_unavailable(self):
        self.ready(True);self.profile.rename(self.profile.with_name('withdrawn-profile.json'))
        response=self.client.get(self.nroot+'/setup');self.assertEqual(response.status_code,503)
        self.assertNotIn(str(self.profile),response.text)

    def test_rejected_review_after_queue_prevents_actual_receiver_post(self):
        self.ready(True);a=self.prepare();proposal=a['data']['proposals'][1];self.review_execute(proposal)
        common=dict(proposal_version=proposal['version'],payload_sha256=proposal['payload_sha256'],decision='rejected');r=self.client.post(self.base+'/actions/'+proposal['version']['id']+'/reviews',json=common,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200)
        self.nworker.run_once();view=self.client.get(self.nroot+'/notices/'+a['data']['notices'][1]['id']).json()['data'];self.assertEqual(view['delivery']['state'],'blocked');self.assertEqual(view['delivery']['attempts'],[])

if __name__=='__main__':unittest.main()
