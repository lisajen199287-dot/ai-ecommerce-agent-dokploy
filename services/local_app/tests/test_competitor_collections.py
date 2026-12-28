"""Owned TLS, original jobs, schedule/retry fencing and immutable observations."""
from datetime import datetime, timedelta, timezone
from collections import Counter
import json
import unittest
from unittest.mock import patch
from uuid import uuid4
from aiec.competitor_collections import extract_metrics
from aiec.product_pages import PageReader
from aiec.store import Failure, digest
from aiec.worker import Worker
import test_product_pages as page_fixtures
html,PRODUCT=page_fixtures.html,page_fixtures.PRODUCT

class CompetitorCollectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        page_fixtures.ProductPageTests.setUpClass();cls.ca,cls.key=page_fixtures.ProductPageTests.ca,page_fixtures.ProductPageTests.key
    @classmethod
    def tearDownClass(cls):page_fixtures.ProductPageTests.tearDownClass()
    save=page_fixtures.ProductPageTests.save
    tearDown=page_fixtures.ProductPageTests.tearDown
    def setUp(self):
        page_fixtures.ProductPageTests.setUp(self);self.store=self.app.state.store;self.lib=self.app.state.competitor_collections
        self.identifier=str(uuid4());self.ticktime=datetime(2026,11,1,0,0,tzinfo=timezone.utc)
        self.lib.clock=lambda:self.ticktime
        self.content=html(dict(PRODUCT,offers={'@type':'Offer','price':'12.300','priceCurrency':'USD','sku':'0001'},review=[{'@type':'Review','reviewBody':'😀 真实原话\nline2','datePublished':'2026-10-31','reviewRating':{'ratingValue':4,'bestRating':5}}]))
        self.config=dict(target_url=self.url,external_store=None,metrics=['price','reviews','sales','rank'],schedule=dict(frequency='hourly',time_zone='UTC',local_time='00:15'),enabled=True,expected_version=None)
        self.ref=self.configure(self.config)
    def configure(self,payload):
        r=self.client.put(self.base+'/competitor-monitors/'+self.identifier,json=payload,headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,200,r.text);return r.json()['data']['data']['configuration_version']
    def activation(self,active=True,expected=None,status=200,key=None):
        r=self.client.put('/local/workspaces/'+self.workspace+'/competitor-collections/'+self.identifier+'/activation',json=dict(configuration_version=self.ref,expected_version=expected,source_url=self.url,confirmed_public_or_fictional=True,active=active),headers={'Idempotency-Key':key or str(uuid4())})
        self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==200 else r.json()
    def submit(self,policy,status=202,key=None):
        r=self.client.post(self.base+'/competitor-collections',json=dict(configuration_version=self.ref,source_policy_version=policy),headers={'Idempotency-Key':key or str(uuid4())});self.assertEqual(r.status_code,status,r.text);return r.json()['data'] if status==202 else r.json()
    def work(self):return Worker(self.store,product_page_reader=PageReader(self.profile),competitor_clock=lambda:self.ticktime).run_once()
    def job(self,job):return self.client.get(self.base+'/jobs/'+job['id']).json()['data']
    def result(self,job):
        r=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def test_real_tls_original_async_result_unknowns_and_exact_bytes(self):
        plan=self.activation();job=self.submit(plan['policy_version'],key='native');self.assertEqual(self.submit(plan['policy_version'],key='native'),job);self.work();self.assertEqual(self.job(job)['state'],'succeeded')
        result=self.result(job);value=self.lib_read(result['data']['snapshot']);self.assertEqual(result['data']['collected'],1);self.assertEqual(result['data']['failed'],0)
        metrics=value['observation']['metrics'];self.assertEqual(metrics[0]['value'][0]['price'],'12.300');self.assertEqual(metrics[0]['value'][0]['sku'],'0001');self.assertEqual(metrics[1]['value'][0]['body'],'😀 真实原话\nline2');self.assertIsNone(metrics[2]['value']);self.assertEqual(metrics[2]['state'],'unknown')
        raw=self.client.get(self.base+'/artifacts/'+value['raw_artifact']['version']['id']+'/content');self.assertEqual(raw.content,self.content);self.assertEqual(value['receipt']['response_sha256'],digest(self.content));self.assertEqual(len(self.calls),1);self.assertIsNone(self.calls[0]['authorization']);self.assertIsNone(self.calls[0]['cookie'])
        self.assertEqual(result['data']['provenance']['inputs'][-1]['evidence_type'],'web_observation')
    def lib_read(self,ref):
        r=self.client.get('/local/workspaces/'+self.workspace+'/competitor-collections/snapshots/'+ref['id']);self.assertEqual(r.status_code,200,r.text);return r.json()['data']
    def test_no_legacy_enabled_config_automatically_activated_and_due_slots_unique(self):
        self.ticktime+=timedelta(hours=2);self.assertFalse(self.work());self.assertEqual(self.calls,[])
        p=self.activation();self.assertEqual(p['next_due_at'],'2026-11-01T02:15:00+00:00');self.work();self.assertEqual(self.calls,[])
        self.ticktime+=timedelta(hours=2,minutes=15);self.work();self.assertEqual(len(self.calls),1);self.work();self.assertEqual(len(self.calls),1)
        with self.store.connection() as db:
            runs=db.execute('SELECT * FROM competitor_collection_runs').fetchall();self.assertEqual(len(runs),1);self.assertEqual(runs[0]['slot'],'2026-11-01T04:15:00+00:00');self.assertTrue(db.execute("SELECT 1 FROM audit WHERE event='competitor.collection.skipped_slots:2'").fetchone())
    def test_failed_task_requires_explicit_retry_and_preserves_attempts(self):
        p=self.activation();j=self.submit(p['policy_version']);self.status=429;self.work();old=self.job(j);self.assertEqual(old['state'],'failed');self.assertEqual(old['problems'][0]['status'],429)
        self.ticktime+=timedelta(days=1);self.work();self.assertEqual(len(self.calls),1)
        self.status=200;r=self.client.post(self.base+'/jobs/'+j['id']+':retry',json=dict(expected_revision=old['revision']),headers={'Idempotency-Key':'retry'});self.assertEqual(r.status_code,200,r.text);j2=r.json()['data'];self.work();self.assertEqual(self.job(j2)['state'],'succeeded');self.assertEqual(self.job(j)['state'],'failed')
        with self.store.connection() as db:self.assertEqual([r[0] for r in db.execute('SELECT attempt FROM competitor_collection_runs ORDER BY attempt')],[1,2])
    def test_pause_fences_running_capture_and_old_cached_activation(self):
        p=self.activation(key='activate');j=self.submit(p['policy_version']);self.callback=lambda:self.activation(False,p['policy_version']);self.work();self.assertEqual(self.job(j)['state'],'cancelled')
        with self.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='competitor_snapshot'").fetchone()[0],0)
        self.activation(key='activate',status=409);self.submit(p['policy_version'],409,key='native-old')
    def test_changed_configuration_fails_queued_and_old_result_immutable(self):
        p=self.activation();j=self.submit(p['policy_version']);self.work();before=self.lib_read(self.result(j)['data']['snapshot']);j2=self.submit(p['policy_version'])
        self.ref=self.configure(dict(self.config,expected_version=self.ref,metrics=['reviews']));self.work();self.assertEqual(self.job(j2)['state'],'failed');self.assertEqual(self.lib_read(before['version']),before);self.assertEqual(len(self.calls),1)
    def test_source_withdrawal_denies_snapshot_job_result_and_artifact(self):
        p=self.activation();j=self.submit(p['policy_version']);self.work();snap=self.lib_read(self.result(j)['data']['snapshot'])
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',p['policy_version']['id']))
        for path in [self.base+'/jobs/'+j['id']+'/result',self.base+'/artifacts/'+snap['raw_artifact']['version']['id']+'/content','/local/workspaces/'+self.workspace+'/competitor-collections/snapshots/'+snap['version']['id']]:self.assertEqual(self.client.get(path).status_code,403)
    def test_mid_fetch_role_revocation_and_database_rollback(self):
        p=self.activation();j=self.submit(p['policy_version'])
        def revoke():
            with self.store.transaction() as db:db.execute("UPDATE policy_permissions SET active=0 WHERE workspace=? AND capability='policy.execute'",(self.workspace,))
        self.callback=revoke;self.work();self.assertEqual(self.job(j)['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM competitor_collection_artifacts').fetchone()[0],0)
    def test_publish_exception_rolls_back_raw_metadata_and_snapshot(self):
        p=self.activation();j=self.submit(p['policy_version']);worker=Worker(self.store,product_page_reader=PageReader(self.profile),competitor_clock=lambda:self.ticktime);original=self.store.put
        def fail(db,w,kind,*args,**kwargs):
            if kind=='competitor_snapshot':raise Failure(500,'injected')
            return original(db,w,kind,*args,**kwargs)
        with patch.object(self.store,'put',side_effect=fail):worker.run_once()
        self.assertEqual(self.job(j)['state'],'failed')
        with self.store.connection() as db:self.assertEqual(db.execute('SELECT count(*) FROM competitor_collection_artifacts').fetchone()[0],0);self.assertEqual(db.execute('SELECT count(*) FROM source_observations').fetchone()[0],0)
    def test_cross_workspace_input_validation_and_unbound_store_target(self):
        p=self.activation();r=self.client.post('/v1/workspaces/'+self.other+'/competitor-collections',json=dict(configuration_version=self.ref,source_policy_version=p['policy_version']),headers={'Idempotency-Key':str(uuid4())});self.assertEqual(r.status_code,404)
        self.assertEqual(self.client.post(self.base+'/competitor-collections',json=dict(configuration_version=self.ref,source_policy_version=p['policy_version'],extra=True),headers={'Idempotency-Key':str(uuid4())}).status_code,422)
        self.ref=self.configure(dict(self.config,target_url=None,external_store=dict(platform='http',account_id='fictional',resource_type='shop',external_id='0001234567890123456789'),expected_version=self.ref));p2=self.activation(expected=p['policy_version']);j=self.submit(p2['policy_version']);self.work();self.assertEqual(self.job(j)['state'],'succeeded')
    def test_parser_no_description_multiple_offers_unicode_unknown_and_bounds(self):
        raw=html({'@context':'https://schema.org','@type':'Product','name':'A','offers':[{'price':'0','priceCurrency':'JPY','sku':'0001'},{'price':'9007199254740993.12300','priceCurrency':'USD'}]})
        v=extract_metrics(raw,['price','reviews']);self.assertEqual(v['metrics'][0]['value'][1]['price'],'9007199254740993.12300');self.assertEqual(v['metrics'][1]['state'],'unknown')
        for product in [dict(PRODUCT,offers=[{'price':'1','priceCurrency':'USD'}]*101),dict(PRODUCT,review=[{'reviewBody':'x'}]*101)]:
            with self.assertRaises(Failure) as error:extract_metrics(html(product),['price','reviews'])
            self.assertEqual(error.exception.status,413)
    def test_cancellation_and_restart_durable_rows(self):
        p=self.activation();j=self.submit(p['policy_version']);r=self.client.post(self.base+'/jobs/'+j['id']+':cancel',json=dict(expected_revision=j['revision']),headers={'Idempotency-Key':'cancel'});self.assertEqual(r.status_code,200,r.text)
        self.assertFalse(self.work());self.assertEqual(self.job(j)['state'],'cancelled');self.assertEqual(len(self.calls),0)
        from aiec.api import create_app
        from aiec.store import Store
        with self.store.connection() as db:before={r[0]:[tuple(v) for v in db.execute('SELECT * FROM '+r[0])] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        create_app(self.root/'data',product_page_profile=self.profile)
        with Store(self.root/'data').connection() as db:
            for name,rows in before.items():self.assertEqual(Counter(tuple(v) for v in db.execute('SELECT * FROM '+name)),Counter(rows),name)
    def test_weekly_dst_fold_gap_and_multiworker_tick_do_not_duplicate_slots(self):
        self.ticktime=datetime(2026,10,31,12,tzinfo=timezone.utc)
        self.config=dict(self.config,schedule=dict(frequency='weekly',time_zone='America/New_York',local_time='01:30',weekdays=[7]),expected_version=self.ref);self.ref=self.configure(self.config)
        p=self.activation();self.assertEqual(p['next_due_at'],'2026-11-01T05:30:00+00:00');self.ticktime=datetime(2026,11,1,6,30,tzinfo=timezone.utc)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(2) as pool:self.assertEqual(sum(pool.map(lambda _:self.lib.tick(),range(2))),1)
        self.work();self.assertEqual(len(self.calls),1)
        with self.store.connection() as db:self.assertEqual(self.lib.plan(db,self.workspace,self.identifier)['next_due_at'],'2026-11-08T06:30:00+00:00')
        self.assertEqual(self.lib.tick(),0)
    def test_old_retry_cache_blocked_after_source_control_changed(self):
        p=self.activation();j=self.submit(p['policy_version']);self.status=429;self.work();old=self.job(j)
        path=self.base+'/jobs/'+j['id']+':retry';body=dict(expected_revision=old['revision']);headers={'Idempotency-Key':'same-retry'}
        r=self.client.post(path,json=body,headers=headers);self.assertEqual(r.status_code,200,r.text)
        self.activation(False,p['policy_version']);self.assertEqual(self.client.post(path,json=body,headers=headers).status_code,409)
    def test_unknown_metrics_are_not_synthetic_zero_and_raw_revocation_blocks_related_error_artifact(self):
        self.content=html({'@context':'https://schema.org','@type':'Product','name':'no known metrics'})
        p=self.activation();j=self.submit(p['policy_version']);self.work();snap=self.lib_read(self.result(j)['data']['snapshot'])
        self.assertTrue(all(m['state']=='unknown' and m['value'] is None for m in snap['observation']['metrics']))
        with self.store.transaction() as db:db.execute('UPDATE origins SET origin=? WHERE id=?',('revoked',snap['raw_artifact']['version']['id']))
        self.assertEqual(self.client.get(self.base+'/artifacts/'+snap['errors_artifact']['version']['id']+'/content').status_code,403)
