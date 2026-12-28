"""Native source publication, exact windows and persistent report lifecycle."""
import json,unittest
from datetime import datetime,timezone,timedelta
from unittest.mock import patch
from uuid import uuid4
import test_dashboards

from aiec.worker import Worker
from aiec.store import Failure,encode
from aiec.api import create_app

class ReportTests(unittest.TestCase):
    setUp=test_dashboards.DashboardTests.setUp
    tearDown=test_dashboards.DashboardTests.tearDown
    make_source=test_dashboards.DashboardTests.make_source
    metric=test_dashboards.DashboardTests.metric
    widget=test_dashboards.DashboardTests.widget
    save=test_dashboards.DashboardTests.save
    def ready(self,schedule=None,label_type='timestamp',labels=None):
        self.lib=self.app.state.reports;self.time=datetime(2026,11,1,0,0,tzinfo=timezone.utc);self.lib.clock=lambda:self.time;self.lib.sources.clock=lambda:self.time
        if label_type!='timestamp':self.input['source_version']=self.make_source(label_type=label_type,labels=labels or ['A','B','C','D'])
        self.metric_ref=self.metric()['metric_version'];self.board=self.save(dict(name='自动报告看板',widgets=[self.widget(self.metric_ref),dict(self.widget(self.metric_ref,'table'),y=2)],expected_version=None))['data']['dashboard_version'] if label_type=='timestamp' else self.save(dict(name='分类报告',widgets=[self.widget(self.metric_ref,'bar')],expected_version=None))['data']['dashboard_version']
        self.report_base='/local/workspaces/'+self.w+'/reports';self.source_id=str(uuid4());self.source_body=dict(name='明确金额来源',metric_version=self.metric_ref,active=True,expected_version=None)
        self.rs=self.mutate('/sources/'+self.source_id,self.source_body,method='put')
        self.bounds=dict(start='2026-11-01T00:00:00Z',end='2026-11-01T00:00:01Z',time_zone='UTC',market='fictional');self.pub=self.pub_source(self.input['source_version'],stat=self.bounds if label_type!='timestamp' else None)
        self.model=self.client.get(self.report_base+'/model').json()['data'];self.p=dict(dashboard_version=self.board,evidence_versions=[self.rs['version']],window=self.bounds,schedule=schedule or dict(frequency='manual',time_zone='Asia/Shanghai'),model_version=self.model['version'])
        self.worker=Worker(self.store,report_clock=lambda:self.time);self.actor=None
        with self.store.connection() as db:self.actor=self.store.context(db)['actor']
    def mutate(self,path,p,status=200,method='post',key=None):
        r=getattr(self.client,method)(self.report_base+path,json=p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def pub_source(self,ref,stat=None,status=200,key=None,expected='latest'):
        if expected=='latest':
            values=self.client.get(self.report_base+'/sources/'+self.source_id+'/publications').json()['data']['items'];expected=values[0]['version'] if values else None
        return self.mutate('/sources/'+self.source_id+'/publications',dict(source_version=self.rs['version'],dataset_version=ref,expected_publication=expected,statistical_window=stat),status,key=key)
    def submit(self,p=None,status=202,key=None):
        r=self.client.post(self.base+'/reports',json=p or self.p,headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==202 else r.json()
    def finish(self,job,success=True):
        self.worker.run_once();r=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(r['state'],'succeeded' if success else 'failed',r)
        return self.client.get(self.base+'/jobs/'+job['id']+'/result').json()['data'] if success else r
    def test_manual_native_contract_exact_values_and_actual_svg(self):
        self.ready();job=self.submit();result=self.finish(job);report=result['data']['report'];self.assertTrue(any('无渠道回执' in gap for gap in result['data']['provenance']['gaps']));self.assertEqual(report['window'],self.bounds);self.assertIn('9007199254740993.00000',report['sections'][1]['text']);self.assertIn('完整总量未知',report['sections'][1]['text'])
        artifact=report['sections'][1]['charts'][0];r=self.client.get(self.base+'/artifacts/'+artifact['version']['id']+'/content');self.assertEqual(r.status_code,200);self.assertIn(b'<svg',r.content);self.assertEqual(r.content.count(b'<circle'),3);self.assertEqual(r.content.count(b'<line'),1);self.assertNotIn(b'<script',r.content)
        record=self.client.get(self.report_base+'/versions/'+report['version']['id']).json()['data'];self.assertEqual(record['report'],report)
    def test_future_publication_not_leaked_and_old_job_stays_frozen(self):
        self.ready();job=self.submit(key='once');old=self.pub['version'];self.time+=timedelta(seconds=2);new=self.make_source(values=['5','6'],labels=['2026-11-01T00:00:00Z','2026-11-01T00:00:00.5Z']);pub=self.pub_source(new)
        with self.store.transaction() as db:
            at=self.lib.sources.resolve(db,self.actor,self.w,self.rs['version'],'2026-11-01T00:00:01Z')[0];self.assertEqual(at['version'],old)
        result=self.finish(job);self.assertIn(old,result['data']['report']['source_versions']);self.assertNotIn(pub['version'],result['data']['report']['source_versions']);self.assertEqual(self.submit(key='once')['id'],job['id'])
        next_job=self.submit();next_result=self.finish(next_job);self.assertIn('11',next_result['data']['report']['sections'][1]['text'])
    def test_periodic_next_slot_refreshes_new_data_and_exact_window(self):
        self.ready(dict(frequency='hourly',time_zone='UTC',local_time='00:01'));job=self.submit();self.finish(job)
        plans=self.client.get(self.report_base+'/plans').json()['data']['items'];self.assertEqual(len(plans),1);plan=plans[0];self.assertEqual(plan['next_due_at'],'2026-11-01T00:01:00+00:00')
        self.time+=timedelta(seconds=50);self.pub_source(self.make_source(values=['12','13'],labels=['2026-11-01T00:01:00Z','2026-11-01T00:01:00.5Z']));self.time+=timedelta(seconds=10);self.worker.run_once()
        plan=self.client.get(self.report_base+'/plans').json()['data']['items'][0];self.assertNotEqual(plan['last_job'],job['id']);result=self.client.get(self.base+'/jobs/'+plan['last_job']+'/result').json()['data'];self.assertEqual(result['data']['report']['window']['start'],'2026-11-01T00:01:00Z');self.assertIn('25 USD',result['data']['report']['sections'][1]['text']);self.assertEqual(plan['next_due_at'],'2026-11-01T01:01:00+00:00')
        self.assertEqual(self.lib.tick(),0);create_app(self.root);self.assertEqual(self.client.get(self.report_base+'/plans').json()['data']['items'][0],plan)
    def test_pause_fences_queued_and_retains_history(self):
        self.ready(dict(frequency='daily',time_zone='Asia/Shanghai',local_time='08:01'));job=self.submit();plan=self.client.get(self.report_base+'/plans').json()['data']['items'][0]
        self.mutate('/plans/'+plan['id']+'/pause',dict(expected_revision=1));self.worker.run_once();value=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(value['state'],'cancelled');self.assertEqual(self.lib.tick(),0);self.mutate('/plans/'+plan['id']+'/pause',dict(expected_revision=1),409)
    def test_source_pause_stops_pending_but_keeps_successful_old_report(self):
        self.ready();job=self.submit();old=self.finish(job);pending=self.submit();self.mutate('/sources/'+self.source_id,dict(self.source_body,active=False,expected_version=self.rs['version']),method='put');self.finish(pending,False);self.submit(status=409)
        self.assertEqual(self.client.get(self.report_base+'/versions/'+old['data']['report']['version']['id']).status_code,200)
    def test_withdrawal_denies_report_artifact_and_cached_receipt(self):
        self.ready();job=self.submit(key='replay');result=self.finish(job);artifact=result['data']['report']['sections'][0]['charts'][0]
        with self.store.transaction() as db:db.execute("UPDATE origins SET origin='revoked' WHERE id=?",(self.source['id'],))
        for path in [self.report_base+'/history',self.base+'/artifacts/'+artifact['version']['id']+'/content',self.base+'/jobs/'+job['id']+'/result']:self.assertEqual(self.client.get(path).status_code,403,path)
        self.submit(status=403,key='replay')
    def test_category_window_mismatch_explicit_gap_no_stale_values(self):
        self.ready(label_type='text');self.p['window']=dict(start='2026-11-02T00:00:00Z',end='2026-11-03T00:00:00Z',time_zone='UTC',market='fictional');r=self.finish(self.submit());section=r['data']['report']['sections'][1];self.assertIn('观测记录0条',section['text']);self.assertTrue(any('统计窗口' in g for g in section['gaps']));self.assertNotIn('900719',section['text'])
    def test_no_publication_wrong_bindings_units_windows_and_source_cas(self):
        self.ready();self.pub_source(self.source,expected=None,status=409);self.submit(dict(self.p,evidence_versions=[self.metric_ref]),404);self.submit(dict(self.p,window=dict(start='2026-11-01T00:00:00-00:00',end=self.bounds['end'],time_zone='UTC',market='fictional')),422)
        incompatible=self.make_source(units=['EUR']*4);self.pub_source(incompatible,status=422)
        self.mutate('/sources/'+self.source_id,self.source_body,409,method='put')
    def test_source_dataset_tampering_and_artifact_digest_failure(self):
        self.ready();job=self.submit();result=self.finish(job);a=result['data']['report']['sections'][0]['charts'][0]
        with self.store.transaction() as db:
            row=db.execute('SELECT body FROM objects WHERE id=?',(self.pub['version']['id'],)).fetchone();v=json.loads(row[0]);v['published_at']='2025-01-01T00:00:00Z';db.execute('UPDATE objects SET body=? WHERE id=?',(encode(v),self.pub['version']['id']))
        self.assertEqual(self.client.get(self.base+'/artifacts/'+a['version']['id']+'/content').status_code,409);self.submit(status=409)
    def test_report_publication_failure_is_atomic_and_retry_keeps_frozen_old_data(self):
        self.ready();job=self.submit();original=self.store.put
        def fail(db,w,kind,*a,**kw):
            v=original(db,w,kind,*a,**kw)
            if kind=='report':raise RuntimeError('after report write')
            return v
        with self.store.connection() as db:before=db.execute("SELECT count(*) FROM objects WHERE kind='artifact'").fetchone()[0]
        with patch.object(self.store,'put',side_effect=fail):failed=self.finish(job,False)
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='artifact'").fetchone()[0],before);self.assertEqual(db.execute("SELECT count(*) FROM report_artifacts").fetchone()[0],0)
        self.time+=timedelta(seconds=2);self.pub_source(self.make_source(values=['5'],labels=['2026-11-01T00:00:00Z']))
        r=self.client.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=failed['revision']),headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,200,r.text);retry=r.json()['data'];result=self.finish(retry);self.assertIn(self.pub['version'],result['data']['report']['source_versions']);self.assertIn('9007199254740993.00000',result['data']['report']['sections'][1]['text'])
    def test_algorithm_change_fences_old_queued_plan_and_old_result_still_readable(self):
        self.ready();old=self.finish(self.submit());job=self.submit()
        with patch('aiec.reports.signature',return_value='0'*64):self.finish(job,False)
        self.assertEqual(self.client.get(self.report_base+'/versions/'+old['data']['report']['version']['id']).status_code,200)
    def test_role_revoke_and_cross_workspace(self):
        self.ready();r=self.finish(self.submit());identifier=r['data']['report']['version']['id'];self.assertEqual(self.client.get('/local/workspaces/'+self.other+'/reports/versions/'+identifier).status_code,404)
        with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.read'",(self.w,))
        self.assertEqual(self.client.get(self.report_base+'/versions/'+identifier).status_code,403)
    def test_boundary_half_open_nanoseconds_unknown_not_zero(self):
        self.ready();self.p['window']=dict(start='2026-11-01T00:00:00.000000002Z',end='2026-11-01T00:00:00.000000004Z',time_zone='UTC',market='fictional');r=self.finish(self.submit());text=r['data']['report']['sections'][1]['text'];self.assertIn('观测记录2条',text);self.assertIn('数值已知1条',text);self.assertIn('-0.12300',text)
    def test_two_workers_only_one_scheduled_occurrence_and_skip_audit(self):
        from concurrent.futures import ThreadPoolExecutor
        self.ready(dict(frequency='hourly',time_zone='UTC',local_time='00:01'));self.finish(self.submit());self.time+=timedelta(hours=3,minutes=1)
        other=Worker(self.store,report_clock=lambda:self.time)
        with ThreadPoolExecutor(2) as pool:results=list(pool.map(lambda worker:worker.reports.tick(),[self.worker,other]))
        self.assertEqual(sum(results),1);plan=self.client.get(self.report_base+'/plans').json()['data']['items'][0];self.assertEqual(plan['skipped_slots'],3)
