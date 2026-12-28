"""Actual owned TLS feed -> original async detection -> versioned risk and real self inbox."""
import copy,json,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from uuid import uuid4
from fastapi.testclient import TestClient
import test_product_pages
from aiec.api import create_app
from aiec.risk_news import RiskNewsReader,parse_news,SCHEMA
from aiec.risk_plans import RiskPlans
from aiec.worker import Worker
from aiec.store import Failure,encode

class SupplyRiskTests(unittest.TestCase):
    setUpClass=classmethod(test_product_pages.ProductPageTests.setUpClass.__func__)
    tearDownClass=classmethod(test_product_pages.ProductPageTests.tearDownClass.__func__)
    save=test_product_pages.ProductPageTests.save
    tearDown=test_product_pages.ProductPageTests.tearDown
    def setUp(self):
        test_product_pages.ProductPageTests.setUp(self);self.client.close()
        self.content_type='application/json; charset=utf-8'
        self.risk_profile=self.private/'risk.json';self.risk_profile.write_text(json.dumps(dict(profile='risk-news-fixture-v1',urls=[self.url],ca_file=str(self.ca))));self.risk_profile.chmod(0o600)
        self.app=create_app(self.root/'risk-data',risk_news_profile=self.risk_profile);self.store=self.app.state.store;self.lib=self.app.state.supply_risks
        self.client=TestClient(self.app,base_url='http://127.0.0.1:8787',headers={'X-AIEC-Local':'1'});session=self.client.post('/local/session').json();self.client.headers['Authorization']='Bearer '+session['token'];self.w,self.other=[x['id'] for x in session['workspaces']]
        self.base='/v1/workspaces/'+self.w;self.local='/local/workspaces/'+self.w+'/supply-risks';self.nlocal='/local/workspaces/'+self.w+'/notifications';self.time=datetime.now(timezone.utc)
        with self.store.connection() as db:self.actor=self.store.context(db)['actor']
        self.window=dict(start=(self.time-timedelta(days=1)).isoformat(),end=(self.time-timedelta(seconds=1)).isoformat(),market='明确虚构港口市场',time_zone='UTC')
        self.feed=dict(schema=SCHEMA,provider='fictional-port-authority',window=self.window,as_of=self.time.isoformat(),news=[self.news()])
        self.template=self.post('/templates',dict(name='风险本人通知',prefix='风险通知'),root=self.nlocal)
        self.sid,self.mid=str(uuid4()),str(uuid4());self.source=self.put('/sources/'+self.sid,dict(name='虚构港口明确状态源',provider=self.feed['provider'],url=self.url,active=True,confirmed_public_or_fictional=True,expected_version=None))
        self.mp=dict(name='虚构目的地/航线监控😀',source_version=self.source['version'],destination='DEST-X',route='ROUTE-甲',risk_types=['port_closure'],minimum_severity='medium',schedule=dict(frequency='manual',time_zone='UTC'),market=self.window['market'],time_zone='UTC',maximum_source_age_seconds=86400,enabled=True,notification_template=self.template['version'],channels=['in_app'],authorize_self_notifications=True,expected_version=None)
        self.monitor=self.put('/monitors/'+self.mid,self.mp)
        self.worker=Worker(self.store,risk_news_reader=RiskNewsReader(self.risk_profile))
    def news(self,revision=1,status='active',severity='high',seconds=100,**kw):
        return dict(id='NEWS-0001😀',revision=revision,incident_id='INCIDENT-0001',title='明确虚构：港口暂停装卸',quote='虚构港口公告：受天气影响暂停装卸。',source_ref='https://fictional.example.test/news/0001',location='虚构港',destination='DEST-X',route='ROUTE-甲',risk_type='port_closure',severity=severity,status=status,published_at=(self.time-timedelta(seconds=seconds+10)).isoformat(),collected_at=(self.time-timedelta(seconds=seconds)).isoformat(),impact_start=None,**kw)
    def post(self,path,p,status=200,key=None,root=None):
        r=self.client.post((root or self.local)+path,json=p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status in [200,202] else r.json()
    def put(self,path,p,status=200,key=None):
        r=self.client.put(self.local+path,json=p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def capture(self,key=None,status=200):
        self.content=json.dumps(self.feed,ensure_ascii=False).encode();return self.post('/snapshots',dict(source_version=self.source['version']),status,key)
    def detect(self):
        self.snapshot=self.capture();p=dict(news_snapshot=self.snapshot['version'],monitor_version=self.monitor['version'],rule_version=self.monitor['rule_version'],window=self.window)
        self.job=self.post('/supply-chain-risks:detect',p,202,root=self.base);self.worker.run_once()
        r=self.client.get(self.base+'/jobs/'+self.job['id']);self.assertEqual(r.status_code,200,r.text);j=r.json()['data'];self.assertEqual(j['state'],'succeeded',j)
        r=self.client.get(self.base+'/jobs/'+self.job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def event(self,ref,revision=None):
        r=self.client.get(self.base+'/supply-chain-risks/'+ref['id'],params=dict(version=revision) if revision else None);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def inbox(self):return self.client.get(self.nlocal+'/inbox').json()['data']['items']
    def test_tls_native_async_projection_and_actual_atomic_inbox(self):
        result=self.detect();ref=result['data']['events'][0];event=self.event(ref);self.assertEqual(event['version'],ref);self.assertEqual(event['status'],'active');self.assertEqual(event['evidence'][0]['quote'],self.feed['news'][0]['quote'])
        self.assertEqual(len(event['notification_proposal_ids']),1);self.assertEqual(len(self.inbox()),1);self.assertIn('港口暂停装卸',self.inbox()[0]['message']['text']);self.assertIn('\n',self.inbox()[0]['message']['text'])
        r=self.client.get(self.base+'/artifacts/'+self.snapshot['raw_artifact']['version']['id']+'/content');self.assertEqual(r.content,self.content)
        self.assertEqual(self.calls,[dict(path='/product?id=0001',authorization=None,cookie=None)])
    def test_duplicate_empty_unknown_low_and_explicit_clear_reopen_fixed_history(self):
        first=self.detect()['data']['events'][0];original=self.event(first);self.detect();self.assertEqual(len(self.inbox()),1)
        for news in [[],[self.news(2,'unknown',None,80)],[self.news(3,'active','low',70)]]:
            self.feed['news']=news;self.detect();self.assertEqual(self.event(first)['version'],first)
        self.feed['news']=[self.news(4,'cleared',None,60)];cleared=self.detect()['data']['events'][0];self.assertEqual(self.event(cleared)['status'],'cleared')
        self.feed['news']=[self.news(5,'active','high',50)];new=self.detect()['data']['events'][0];self.assertEqual(new['id'],first['id']);self.assertEqual(new['revision'],3);self.assertEqual(len(self.inbox()),3)
        self.assertEqual(self.event(first,1),original)
        path=self.base+'/supply-chain-risks/'+first['id']+'/changes';r=self.client.get(path,params=dict(version=3,limit=1));self.assertEqual(r.status_code,200,r.text);page=r.json()['data'];self.assertEqual(page['items'][0]['kind'],'reopened')
        second=self.client.get(path,params=dict(version=3,limit=1,cursor=page['page']['next_cursor']));self.assertEqual(second.status_code,200);self.assertEqual(second.json()['data']['items'][0]['kind'],'cleared')
        self.assertEqual(self.client.get(path,params=dict(version=2,limit=1,cursor=page['page']['next_cursor'])).status_code,409)
    def test_manual_ack_is_version_specific_and_does_not_clear(self):
        first=self.detect()['data']['events'][0];e=self.post('/events/'+first['id']+'/acknowledge',dict(event_version=first,reason='已核对，仍待来源恢复'));self.assertEqual(e['status'],'active');self.assertIsNotNone(e['acknowledgement'])
        self.feed['news']=[self.news(2,'active','high',80)];new=self.detect()['data']['events'][0];self.assertIsNone(self.event(new)['acknowledgement']);self.assertIsNotNone(self.event(first,1)['acknowledgement'])
    def test_conflicting_revision_same_instant_unknown_times_and_future_are_held(self):
        first=self.detect()['data']['events'][0]
        bad=copy.deepcopy(self.feed['news'][0]);bad['status']='cleared';self.feed['news']=[self.feed['news'][0],bad];self.detect();self.assertEqual(self.event(first)['version'],first)
        a=self.news(2,'active','high',80);b=self.news(3,'cleared',None,80);b['collected_at']=datetime.fromisoformat(b['collected_at']).astimezone(timezone(timedelta(hours=8))).isoformat();self.feed['news']=[a,b];self.detect();self.assertEqual(self.event(first)['version'],first)
        for key,value in [('collected_at',None),('published_at',None),('collected_at',(self.time+timedelta(days=1)).isoformat()),('collected_at','2026-11-01T00:00:00-00:00')]:
            n=self.news(4,'cleared',None,40);n[key]=value;self.feed['news']=[n];self.detect();self.assertEqual(self.event(first)['version'],first)
        self.assertEqual(len(self.inbox()),1)
    def test_historical_fact_conflict_old_revision_and_backwards_observation_do_not_overwrite(self):
        first=self.detect()['data']['events'][0];self.feed['news']=[self.news(2,'active','high',80)];second=self.detect()['data']['events'][0]
        for n in [self.news(1,'cleared',None,60),self.news(3,'cleared',None,120)]:
            self.feed['news']=[n];self.detect();self.assertEqual(self.event(first)['version'],second)
    def test_wrong_scope_window_stale_source_and_invalid_monitor_are_explicit(self):
        for patcher in [dict(destination='other'),dict(route='other'),dict(risk_type='other')]:
            n=self.news();n.update(patcher);self.feed['news']=[n];self.assertEqual(self.detect()['data']['events'],[])
        for patcher in [dict(risk_types=[]),dict(channels=[{}]),dict(maximum_source_age_seconds=0),dict(minimum_severity={}),dict(schedule={})]:
            self.put('/monitors/'+str(uuid4()),dict(self.mp,**patcher),422)
        self.feed['as_of']=(self.time-timedelta(days=2)).isoformat();self.capture(status=422)
    def test_role_or_source_withdrawal_hides_raw_event_result_and_cached_capture(self):
        first=self.detect()['data']['events'][0];raw=self.snapshot['raw_artifact']['version']['id'];snapshot=self.capture(key='cache')
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',self.source['version']['id']))
        for path in [self.base+'/artifacts/'+raw+'/content',self.base+'/supply-chain-risks/'+first['id'],self.base+'/jobs/'+self.job['id']+'/result']:self.assertEqual(self.client.get(path).status_code,403)
        self.capture('cache',403);self.assertEqual(self.client.get('/local/workspaces/'+self.other+'/supply-risks/events/'+first['id']).status_code,404)
    def test_pause_during_real_tls_read_does_not_publish_partial_snapshot(self):
        with self.store.connection() as db:before=db.execute('SELECT count(*) FROM risk_news_publications').fetchone()[0]
        self.callback=lambda:self.put('/sources/'+self.sid,dict(name='暂停来源',provider=self.feed['provider'],url=self.url,active=False,confirmed_public_or_fictional=True,expected_version=self.source['version']))
        self.capture(status=409)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM risk_news_publications').fetchone()[0],before)
    def test_atomic_notification_failure_rolls_back_risk_change_facts_and_proposals(self):
        with patch.object(self.worker.notifications,'execute',side_effect=Failure(503,'intentional publication failure')):
            self.snapshot=self.capture();p=dict(news_snapshot=self.snapshot['version'],monitor_version=self.monitor['version'],rule_version=self.monitor['rule_version'],window=self.window);job=self.post('/supply-chain-risks:detect',p,202,root=self.base);self.worker.run_once()
        with self.store.connection() as db:
            for table in ['risk_event_heads','risk_changes','risk_facts','risk_decisions','risk_change_notices','notification_inbox']:self.assertEqual(db.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        self.post('/jobs/'+job['id']+':retry',dict(expected_revision=self.client.get(self.base+'/jobs/'+job['id']).json()['data']['revision']),200,root=self.base);self.worker.run_once();self.assertEqual(len(self.inbox()),1)
    def test_periodic_real_tls_capture_no_duplicate_pause_and_restart(self):
        self.lib.clock=lambda:self.time-timedelta(hours=1)
        self.mp.update(schedule=dict(frequency='hourly',time_zone='UTC',local_time='00:'+f'{self.time.minute:02}'),expected_version=self.monitor['version'],authorize_self_notifications=False)
        self.monitor=self.put('/monitors/'+self.mid,self.mp);self.content=json.dumps(self.feed,ensure_ascii=False).encode();self.worker.run_once()
        self.assertEqual(len(self.calls),1)
        with self.store.connection() as db:
            plan=RiskPlans(self.lib).get(db,self.w,self.mid)[1];self.assertIsNone(plan['active_job']);self.assertIsNone(plan['last_error']);self.assertIsNotNone(plan['last_job'])
        self.worker.run_once();self.assertEqual(len(self.calls),1)
        self.mp.update(enabled=False,expected_version=self.monitor['version']);self.put('/monitors/'+self.mid,self.mp);Worker(self.store,risk_news_reader=RiskNewsReader(self.risk_profile)).run_once();self.assertEqual(len(self.calls),1)
    def test_capture_idempotency_bad_mime_redirect_duplicate_json_and_profile_change(self):
        a=self.capture('same');self.assertEqual(self.capture('same'),a);self.assertEqual(len(self.calls),1)
        for status in [302,500]:
            self.status=status;self.capture(status=502)
        self.status=200;self.content_type='text/html';self.capture(status=502);self.content_type='application/json'
        self.risk_profile.write_text('{}');self.risk_profile.chmod(0o600);self.capture(status=503)
    def test_same_clock_duplicate_rows_unknown_impact_and_safe_integer_validation(self):
        self.feed['news']*=2;first=self.detect()['data']['events'][0];self.assertEqual(len(self.inbox()),1)
        raw=copy.deepcopy(self.feed);raw['news'][0]['revision']=9007199254740992
        with self.assertRaises(Failure):parse_news(json.dumps(raw).encode(),self.time.isoformat())
        for value in [b'{"schema":"x","schema":"y"}',b'{}']:
            with self.assertRaises(Failure):parse_news(value,self.time.isoformat())
    def test_periodic_capture_failure_resume_and_two_worker_fence(self):
        self.lib.clock=lambda:self.time-timedelta(hours=1);self.mp.update(schedule=dict(frequency='hourly',time_zone='UTC',local_time='00:'+f'{self.time.minute:02}'),expected_version=self.monitor['version'],authorize_self_notifications=False);self.monitor=self.put('/monitors/'+self.mid,self.mp)
        self.content=json.dumps(self.feed).encode();self.status=500;self.worker.run_once()
        with self.store.connection() as db:p=RiskPlans(self.lib).get(db,self.w,self.mid)[1];self.assertIsNotNone(p['last_error']);self.assertIsNone(p['active_job'])
        self.worker.run_once();self.assertEqual(len(self.calls),1);self.status=200
        self.post('/monitors/'+self.mid+'/resume',dict(monitor_version=self.monitor['version']))
        import threading
        entered=threading.Event();release=threading.Event();errors=[]
        def held():
            entered.set()
            if not release.wait(5):raise RuntimeError('missing release')
        self.callback=held
        def first():
            try:self.worker.run_once()
            except Exception as error:errors.append(error)
        thread=threading.Thread(target=first);thread.start();self.assertTrue(entered.wait(5))
        other=Worker(self.store,risk_news_reader=RiskNewsReader(self.risk_profile));self.assertFalse(other.risk_plans.tick(other.owner,30));release.set();thread.join(10);self.assertFalse(thread.is_alive());self.assertEqual(errors,[]);self.assertEqual(len(self.calls),2)
    def test_monitor_pause_during_periodic_capture_and_runtime_change_hold_old_history(self):
        first=self.detect()['data']['events'][0]
        self.lib.clock=lambda:self.time-timedelta(hours=1);self.mp.update(schedule=dict(frequency='hourly',time_zone='UTC',local_time='00:'+f'{self.time.minute:02}'),expected_version=self.monitor['version']);self.monitor=self.put('/monitors/'+self.mid,self.mp)
        self.content=json.dumps(self.feed).encode()
        def pause():
            self.mp.update(enabled=False,expected_version=self.monitor['version']);self.put('/monitors/'+self.mid,self.mp)
        self.callback=pause;self.worker.run_once();self.assertEqual(self.event(first)['version'],first);self.assertEqual(len(self.inbox()),1)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM risk_monitor_runs').fetchone()[0],0)
    def test_long_evidence_keeps_full_original_and_notification_points_to_it(self):
        self.feed['news'][0]['quote']='完整风险原文😀'*1200;result=self.detect();ref=result['data']['events'][0];self.assertEqual(self.event(ref)['evidence'][0]['quote'],self.feed['news'][0]['quote']);self.assertIn('完整原文见固定事件证据',self.inbox()[0]['message']['text']);self.assertLess(len(self.inbox()[0]['message']['text']),4000)
    def test_private_projection_link_tampering_is_rejected(self):
        ref=self.detect()['data']['events'][0]
        with self.store.transaction() as db:
            row=db.execute('SELECT body FROM risk_changes').fetchone();body=json.loads(row[0]);body['reason']='unauthorized mutation';db.execute('UPDATE risk_changes SET body=?',(encode(body),))
        self.assertEqual(self.client.get(self.base+'/supply-chain-risks/'+ref['id']).status_code,409)
        notice=self.client.get(self.nlocal+'/notices').json()['data']['items'][0]
        self.assertEqual(self.client.get(self.nlocal+'/notices/'+notice['id']).status_code,409)
    def test_permission_epoch_change_and_sms_unconfigured_do_not_auto_send(self):
        self.put('/monitors/'+str(uuid4()),dict(self.mp,channels=['in_app','sms']),503)
        self.snapshot=self.capture();p=dict(news_snapshot=self.snapshot['version'],monitor_version=self.monitor['version'],rule_version=self.monitor['rule_version'],window=self.window)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=active WHERE actor=? AND workspace=? AND capability='policy.execute'",(self.actor,self.w))
        self.post('/supply-chain-risks:detect',p,409,root=self.base);self.assertEqual(self.inbox(),[])
    def test_job_result_tampering_and_cross_space_event_are_rejected(self):
        ref=self.detect()['data']['events'][0]
        self.assertEqual(self.client.get('/v1/workspaces/'+self.other+'/supply-chain-risks/'+ref['id']).status_code,404)
        with self.store.transaction() as db:
            row=db.execute('SELECT result FROM jobs WHERE id=?',(self.job['id'],)).fetchone();v=json.loads(row[0]);v['data']['events']=[];db.execute('UPDATE jobs SET result=? WHERE id=?',(encode(v),self.job['id']))
        self.assertEqual(self.client.get(self.base+'/jobs/'+self.job['id']+'/result').status_code,409)
    def test_actual_source_age_and_null_ack_version_are_not_inferred(self):
        snapshot=self.capture();self.lib.clock=lambda:self.time+timedelta(days=2)
        self.post('/supply-chain-risks:detect',dict(news_snapshot=snapshot['version'],monitor_version=self.monitor['version'],rule_version=self.monitor['rule_version'],window=self.window),409,root=self.base)
        self.post('/events/'+str(uuid4())+'/acknowledge',dict(event_version=None,reason='不允许猜测版本'),422)
    def test_risk_standing_owned_sms_unknown_then_query_after_pause_has_no_second_post(self):
        import socket,threading
        from aiec.scenario_receiver import initialize,receiver_server,ReceiverClient
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        profile=initialize(self.root/'owned-risk-notification-interface',port);server=receiver_server(profile);thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            self.app.state.notifications.receiver=ReceiverClient(profile);self.worker.notifications.receiver=ReceiverClient(profile)
            self.mp.update(channels=['in_app','sms'],expected_version=self.monitor['version']);self.monitor=self.put('/monitors/'+self.mid,self.mp);self.detect();self.assertEqual(len(self.inbox()),1)
            receiver=self.worker.notifications.receiver;original=receiver.request
            def lost(d,query=False):
                value=original(d,query)
                return dict(state='unknown',receipt=None,reason='actual accepted response lost') if not query else value
            with patch.object(receiver,'request',side_effect=lost):self.worker.run_once()
            items=self.client.get(self.nlocal+'/notices').json()['data']['items'];sms=next(n for n in items if n['channel']=='sms')
            self.mp.update(enabled=False,expected_version=self.monitor['version']);self.put('/monitors/'+self.mid,self.mp)
            view=self.client.get(self.nlocal+'/notices/'+sms['id']).json()['data'];self.assertEqual(view['delivery']['state'],'unknown')
            self.post('/notices/'+sms['id']+'/control',dict(action='query',expected_revision=view['delivery']['revision']),root=self.nlocal);self.worker.run_once()
            view=self.client.get(self.nlocal+'/notices/'+sms['id']).json()['data'];self.assertEqual(view['delivery']['state'],'acknowledged');self.assertEqual([a['kind'] for a in view['delivery']['attempts']],['post','query']);self.assertFalse(view['actual_carrier_delivery'])
        finally:server.shutdown();server.server_close();thread.join(3)
