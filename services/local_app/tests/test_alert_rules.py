"""Original native rule configuration, live publications and durable transition behavior."""
import copy,json,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from uuid import uuid4
import test_dashboards
from aiec.worker import Worker
from aiec.store import Failure,encode
from aiec.api import create_app

class AlertTests(unittest.TestCase):
    setUp=test_dashboards.DashboardTests.setUp
    tearDown=test_dashboards.DashboardTests.tearDown
    make_source=test_dashboards.DashboardTests.make_source
    metric=test_dashboards.DashboardTests.metric
    def ready(self,category='competitor',enabled=True,publish=True,values=None):
        self.lib=self.app.state.alerts;self.time=datetime(2026,11,1,0,0,tzinfo=timezone.utc);self.lib.clock=lambda:self.time;self.lib.sources.clock=lambda:self.time;self.app.state.reports.sources.clock=lambda:self.time
        self.input['source_version']=self.make_source(values=values or ['20'],labels=['A'],label_type='text');self.ref=self.metric()['metric_version'];self.bound=dict(start='2026-10-31T00:00:00Z',end='2026-11-01T00:00:00Z',market='fictional',time_zone='UTC')
        self.sid=str(uuid4());self.rroot='/local/workspaces/'+self.w+'/reports';self.aroot='/local/workspaces/'+self.w+'/alerts';self.identifier=str(uuid4())
        r=self.client.put(self.rroot+'/sources/'+self.sid,json=dict(name='明确指标来源',metric_version=self.ref,active=True,expected_version=None),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text);self.src=r.json()['data'];self.pub=None
        if publish:self.publish()
        self.policy=self.post('/policies',dict(category=category,bindings=[dict(metric_version=self.ref,source_version=self.src['version'])],window=self.bound,maximum_age_seconds=60))
        def rules(op,v):return dict(combine='and',groups=[dict(combine='and',conditions=[dict(field=self.ref['id'],operator=op,value=v,negated=False)])],missing='unknown')
        self.payload=dict(name='中文😀 | 预警',metric_versions=[self.ref],condition=rules('gte','15'),resolve_condition=rules('lte','8'),dedup_policy_version=self.policy['version'],enabled=enabled,expected_version=None)
        self.rule=self.save_alert();self.worker=Worker(self.store,alert_clock=lambda:self.time)
        with self.store.connection() as db:self.actor=self.store.context(db)['actor']
    def post(self,path,p,status=200,key=None):
        r=self.client.post(self.aroot+path,json=p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def save_alert(self,p=None,status=200,identifier=None,key=None):
        r=self.client.put(self.base+'/alert-rules/'+(identifier or self.identifier)+'/versions',json=p or self.payload,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data']['data']['rule_version'] if status==200 else r.json()
    def publish(self,values=None,stat=None):
        dataset=self.input['source_version'] if values is None else self.make_source(values=values,labels=['A']*len(values),label_type='text')
        r=self.client.post(self.rroot+'/sources/'+self.sid+'/publications',json=dict(source_version=self.src['version'],dataset_version=dataset,expected_publication=self.pub['version'] if self.pub else None,statistical_window=stat or self.bound),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text);self.pub=r.json()['data'];return self.pub
    def check(self,status=200,key=None):return self.post('/rules/'+self.identifier+'/check',dict(rule_version=self.rule),status,key)
    def events(self):return self.client.get(self.aroot+'/events').json()['data']['items']
    def test_native_exact_pair_conditions_duplicate_resolution_reopen_and_restart(self):
        self.ready();first=self.check();self.assertEqual(first['evaluation']['kind'],'firing');self.assertEqual(first['evaluation']['observations'][0]['value'],'20')
        self.assertTrue(self.check()['duplicate']);self.assertEqual(len(self.events()),1)
        self.time+=timedelta(seconds=1);self.publish(['18']);self.assertEqual(self.check()['evaluation']['kind'],'continued');self.assertEqual(len(self.events()),1)
        self.time+=timedelta(seconds=1);self.publish(['10']);self.assertEqual(self.check()['evaluation']['kind'],'held')
        self.time+=timedelta(seconds=1);self.publish(['8']);self.assertEqual(self.check()['evaluation']['kind'],'resolved');self.assertEqual(self.events()[0]['state'],'resolved')
        self.time+=timedelta(seconds=1);self.publish(['15']);self.assertEqual(self.check()['evaluation']['kind'],'firing');self.assertEqual(len(self.events()),2)
        app=create_app(self.root);lib=app.state.alerts
        with self.store.connection() as db:self.assertEqual(lib.event(db,self.actor,self.w,first['event_id'])['state'],'resolved')
    def test_three_categories_and_below_direction_exact_large_decimals(self):
        for cat in ['competitor','trend','supply_chain']:
            if hasattr(self,'rule'):self.tearDown();self.setUp()
            self.ready(cat,values=['9007199254740993.12300'])
            p=copy.deepcopy(self.payload);p['condition']['groups'][0]['conditions'][0].update(operator='lte',value='9007199254740993.12300');p['resolve_condition']['groups'][0]['conditions'][0].update(operator='gte',value='9007199254740993.12301');p['expected_version']=self.rule;self.rule=self.save_alert(p)
            result=self.check();self.assertEqual(result['evaluation']['category'],cat);self.assertEqual(result['evaluation']['kind'],'firing');self.assertEqual(result['evaluation']['observations'][0]['value'],'9007199254740993.12300')
    def test_unknown_not_connected_stale_and_conflict_do_not_resolve(self):
        self.ready(publish=False);self.assertEqual(self.check()['evaluation']['observations'][0]['state'],'not_connected')
        self.publish();self.assertEqual(self.check()['evaluation']['kind'],'firing');self.publish([None]);r=self.check();self.assertEqual(r['evaluation']['kind'],'unknown');self.assertEqual(self.events()[0]['state'],'firing')
        self.time+=timedelta(seconds=61);self.assertEqual(self.check()['evaluation']['observations'][0]['state'],'stale');self.assertEqual(self.events()[0]['state'],'firing')
        p=copy.deepcopy(self.payload);p['resolve_condition']=p['condition'];p['expected_version']=self.rule;self.rule=self.save_alert(p);self.publish(['20']);self.assertEqual(self.check()['evaluation']['kind'],'conflict')
    def test_rule_cas_history_old_event_pause_manual_close_and_read_not_resolution(self):
        self.ready();e=self.check()['event_id'];p=dict(self.payload,expected_version=self.rule,enabled=False);old=self.rule;self.rule=self.save_alert(p);self.check(409)
        history=self.client.get(self.aroot+'/rules/'+self.identifier+'/versions').json()['data']['items'];self.assertEqual(len(history),2)
        event=self.post('/events/'+e+'/read',{});self.assertEqual(event['state'],'firing');self.assertFalse(event['is_current_rule']);self.assertIsNotNone(event['read_at'])
        self.post('/events/'+e+'/close',dict(reason='',expected_transition=event['transitions'][-1]['version']),422)
        closed=self.post('/events/'+e+'/close',dict(reason='业务负责人另行核实，人工关闭',expected_transition=event['transitions'][-1]['version']));self.assertEqual(closed['state'],'manual_closed');self.assertEqual(len(closed['transitions']),2)
        self.save_alert(dict(self.payload,expected_version=old),409)
    def test_policy_and_rule_validation_cross_workspace_and_key_target_scope(self):
        self.ready()
        self.save_alert(dict(self.payload,metric_versions=[self.ref,self.ref]),422)
        self.save_alert(dict(self.payload,name=' '),422)
        for value in [True,1.5,'NaN','1e20']:
            p=copy.deepcopy(self.payload);p['condition']['groups'][0]['conditions'][0]['value']=value;self.save_alert(p,422)
        self.post('/policies',dict(category=[],bindings=[],window=self.bound,maximum_age_seconds=60),422)
        key=str(uuid4());a=self.save_alert(identifier=str(uuid4()),key=key);b=self.save_alert(identifier=str(uuid4()),key=key);self.assertNotEqual(a['id'],b['id'])
        result=self.client.get('/local/workspaces/'+self.other+'/alerts/rules/'+self.identifier);self.assertEqual(result.status_code,404)
        result=self.client.get('/local/workspaces/'+self.other+'/alerts/events');self.assertEqual(result.json()['data']['items'],[])
    def test_role_and_source_withdrawal_also_rechecks_cached_reply(self):
        self.ready();key=str(uuid4());self.check(key=key)
        with self.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=0 WHERE actor=? AND workspace=? AND capability=?',(self.actor,self.w,'policy.execute'))
        self.check(403,key=key)
        with self.store.transaction() as db:db.execute('UPDATE policy_permissions SET active=1 WHERE actor=? AND workspace=? AND capability=?',(self.actor,self.w,'policy.execute'));db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',self.input['source_version']['id']))
        self.check(403,key=key);self.assertEqual(self.client.get(self.aroot+'/events').status_code,403)
    def test_atomic_transition_rollback_retry_and_two_workers_deduplicate(self):
        self.ready();original=self.lib.transition
        def fail(*a,**kw):original(*a,**kw);raise Failure(503,'实际写入后故障')
        with patch.object(self.lib,'transition',side_effect=fail):self.check(503)
        self.assertEqual(self.events(),[])
        self.worker.run_once();other=Worker(self.store,alert_clock=lambda:self.time);other.run_once()
        self.assertEqual(len(self.events()),1)
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM alert_evaluations').fetchone()[0],1)
    def test_worker_new_publication_auto_trigger_duplicate_clear_and_failure_state(self):
        self.ready();self.worker.run_once();self.assertEqual(len(self.events()),1);self.time+=timedelta(seconds=6);self.worker.run_once()
        self.assertEqual(len(self.events()),1);self.publish(['0']);self.time+=timedelta(seconds=6);self.worker.run_once();self.assertEqual(self.events()[0]['state'],'resolved')
        p=dict(name='来源暂停',metric_version=self.ref,active=False,expected_version=self.src['version']);self.client.put(self.rroot+'/sources/'+self.sid,json=p,headers={'Idempotency-Key':str(uuid4())})
        self.time+=timedelta(seconds=6);self.worker.run_once();current=self.client.get(self.aroot+'/rules/'+self.identifier).json()['data'];self.assertEqual(current['last_error']['status'],409);self.assertIn('来源',current['last_error']['detail'])
    def test_window_market_conflict_and_capacity_no_partial_write(self):
        self.ready();self.publish(['8'],dict(self.bound,market='different'));self.check(422);self.assertEqual(self.events(),[])
        self.publish(['20'])
        with patch('aiec.alert_rules.MAX_EVALUATIONS',0):self.check(413)
        self.assertEqual(self.events(),[])
    def test_temporal_window_preserves_nanoseconds_and_empty_unknown(self):
        self.ready()
        # New temporal metric/source/policy; the temporal observations have four distinct ns instants.
        self.input['source_version']=self.make_source();self.ref=self.metric()['metric_version'];self.sid=str(uuid4());self.src=self.client.put(self.rroot+'/sources/'+self.sid,json=dict(name='纳秒来源',metric_version=self.ref,active=True,expected_version=None),headers={'Idempotency-Key':str(uuid4())}).json()['data']
        self.pub=None;self.client.post(self.rroot+'/sources/'+self.sid+'/publications',json=dict(source_version=self.src['version'],dataset_version=self.input['source_version'],expected_publication=None,statistical_window=None),headers={'Idempotency-Key':str(uuid4())})
        bounds=dict(self.bound,start='2026-11-01T00:00:00.000000001Z',end='2026-11-01T00:00:00.000000002Z')
        self.policy=self.post('/policies',dict(category='trend',bindings=[dict(metric_version=self.ref,source_version=self.src['version'])],window=bounds,maximum_age_seconds=60))
        p=copy.deepcopy(self.payload);p.update(expected_version=None,dedup_policy_version=self.policy['version'],metric_versions=[self.ref])
        for rules in [p['condition'],p['resolve_condition']]:rules['groups'][0]['conditions'][0]['field']=self.ref['id']
        self.identifier=str(uuid4());self.rule=self.save_alert(p);self.assertEqual(self.check()['evaluation']['observations'][0]['value'],'9007199254740993.12300')

    def test_engine_change_stops_execution_but_history_remains_readable(self):
        self.ready();event=self.check()['event_id']
        with patch.object(self.lib,'signature',return_value='changed'):
            self.check(409)
            self.assertEqual(self.client.get(self.aroot+'/events/'+event).status_code,200)
    def test_hysteresis_rejects_overlap_and_cached_publication_withdrawal(self):
        self.ready();bad=copy.deepcopy(self.payload);bad['resolve_condition']['groups'][0]['conditions'][0]['value']='15';self.save_alert(bad,422)
        key=str(uuid4());self.check(key=key);self.publish(['19']);second_key=str(uuid4());self.check(key=second_key)
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',self.pub['dataset_version']['id']))
        self.check(403,key=second_key)

    def test_invalid_monitor_binding_and_check_payload_are_client_errors(self):
        self.ready()
        self.post('/rules/'+self.identifier+'/check',{},422)
        self.post('/rules/'+self.identifier+'/check',dict(rule_version='invalid'),422)
        self.post('/policies',dict(category='trend',bindings=[dict(metric_version=self.ref,source_version='invalid')],window=self.bound,maximum_age_seconds=60),422)

    def test_paused_rule_does_not_claim_background_checks(self):
        self.ready(enabled=False);self.worker.run_once();self.time+=timedelta(seconds=10);self.worker.run_once()
        current=self.client.get(self.aroot+'/rules/'+self.identifier).json()['data'];self.assertIsNone(current['last_checked'])
        self.assertEqual(self.events(),[])

if __name__=='__main__':unittest.main()
