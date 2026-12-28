import tempfile
import unittest
import sys
import json
import os
from pathlib import Path
from datetime import date, timedelta
from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec.store import Failure, digest, encode
from aiec.forecast import ForecastRunner


class FixtureRunner:
    """Explicit protocol test adapter; actual three-library integration is a separate run."""
    def __init__(self, hook=None, missing=False):
        self.hook, self.missing = hook, missing

    def run(self, value, check):
        check()
        if self.hook: self.hook()
        check()
        first = date.fromisoformat(value['cutoff']) + timedelta(days=1)
        return [dict(engine=engine, state={'test_fixture':engine},
            metadata=dict(training_end=value['cutoff'], state_sha256=digest({'test_fixture':engine}), library='explicit-test-fixture',event_calendar=value['protocol']['event_calendar']),
            metrics=dict(MAE=1,RMSE=1,WAPE=None,weekly_MASE=None), baseline_metrics=dict(MAE=2,RMSE=2,WAPE=None,weekly_MASE=None),
            points=[dict(date=str(first+timedelta(days=n)),estimate=2,actual=0,baseline=1) for n in range(value['horizon'])]) for engine in (['arima'] if self.missing else ['arima','prophet','lstm'])]


class ForecastTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.app = create_app(self.directory.name, forecast_python=sys.executable)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local': '1'})
        session = self.client.post('/local/session').json()
        self.client.headers['Authorization'] = 'Bearer ' + session['token']
        self.workspace, self.other = [w['id'] for w in session['workspaces']]
        self.local = '/local/workspaces/' + self.workspace + '/forecast'
        self.base = '/v1/workspaces/' + self.workspace

    def tearDown(self):
        self.client.close()
        self.directory.cleanup()

    def test_fixed_public_profile_is_available_without_claiming_business_data(self):
        response = self.client.get(self.local + '/setup')
        self.assertEqual(response.status_code, 200, response.text)
        self.assertTrue(response.json()['data']['evaluation_only'])

    def payload(self):
        return self.client.get(self.local+'/setup').json()['data']['input']

    def submit(self, payload=None, key='forecast-test-submission', status=202):
        result=self.client.post(self.base+'/forecasts',json=payload or self.payload(),headers={'Idempotency-Key':key})
        self.assertEqual(result.status_code,status,result.text)
        return result.json().get('data',result.json())

    def result(self, job, status=200):
        result=self.client.get(self.base+'/jobs/'+job['id']+'/result')
        self.assertEqual(result.status_code,status,result.text)
        return result.json().get('data',result.json())

    def run_job(self, runner=None):
        Worker(self.app.state.store,forecast_runner=runner or FixtureRunner()).run_once()

    def test_three_engine_report_versions_and_ledger_are_atomic_idempotent_and_durable(self):
        job=self.submit();self.assertEqual(self.submit(),job)
        self.result(job,409);self.run_job();result=self.result(job)
        self.assertEqual(result['operation_id'],'forecastTrends')
        forecasts=result['data']['forecasts'];self.assertEqual([r['engine'] for r in forecasts],['arima','prophet','lstm'])
        self.assertEqual(len(forecasts[0]['points']),28)
        self.assertEqual(forecasts[0]['points'][0]['lower']['state'],'unknown')
        self.assertEqual(forecasts[0]['backtest_metrics'][2]['value']['state'],'not_applicable')
        artifact=result['data']['report']['sections'][0]['charts'][0]
        url=self.base+'/artifacts/'+artifact['version']['id']+'/content'
        content=self.client.get(url);self.assertEqual(content.status_code,200)
        self.assertEqual(digest(content.content),artifact['version']['sha256'])
        restored=TestClient(create_app(self.directory.name,forecast_python=sys.executable),base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(restored.get(self.base+'/jobs/'+job['id']+'/result').json()['data'],result);restored.close()
        p=self.payload();p['horizon_steps']=7;self.submit(p,status=409)

    def test_cross_space_refs_purpose_model_selection_and_time_leakage_are_rejected(self):
        p=self.payload();p['sales_snapshot']=self.client.get(self.local.replace(self.workspace,self.other)+'/setup').json()['data']['input']['sales_snapshot'];self.submit(p,status=404)
        p=self.payload();p['sales_snapshot']['sha256']='0'*64;self.submit(p,status=409)
        for changes in [dict(engines=['arima']),dict(grain='week'),dict(target_metric='revenue'),dict(horizon_steps=365),dict(holdout_start='2011-10-31T00:00:00+00:00'),dict(training_end='2011-11-30T00:00:00+00:00'),dict(purpose='model_training')]:
            p=self.payload();p.update(changes);self.submit(p,status=422)

    def test_one_active_run_and_queued_cancel_retry_leave_original_unchanged(self):
        job=self.submit();self.submit(key='forecast-concurrent-submit',status=409)
        cancel=self.client.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=job['revision']),headers={'Idempotency-Key':'forecast-test-cancel'})
        self.assertEqual(cancel.status_code,200,cancel.text)
        old=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(old['state'],'cancelled')
        retry=self.client.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=old['revision']),headers={'Idempotency-Key':'forecast-test-retry'})
        self.assertEqual(retry.status_code,200,retry.text);new=retry.json()['data'];self.assertEqual(new['retry_of'],job['id'])
        self.run_job();self.result(new);self.result(job,409)

    def test_missing_engine_rolls_back_every_model_report_and_artifact(self):
        job=self.submit()
        with self.app.state.store.connection() as db:before=db.execute('SELECT COUNT(*) FROM objects').fetchone()[0]
        self.run_job(FixtureRunner(missing=True))
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        self.result(job,409)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute('SELECT COUNT(*) FROM objects').fetchone()[0],before)

    def test_membership_revocation_during_fit_prevents_publication(self):
        job=self.submit()
        def revoke():
            with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        self.run_job(FixtureRunner(revoke))
        with self.app.state.store.connection() as db:
            self.assertEqual(self.app.state.store.job(db,self.workspace,job['id'])[1]['state'],'failed')
            self.assertEqual(db.execute("SELECT COUNT(*) FROM objects WHERE kind='forecast_report'").fetchone()[0],0)

    def test_profile_change_after_fit_stops_old_report(self):
        job=self.submit()
        def change():
            with self.app.state.store.transaction() as db:
                key='forecast_profile:'+self.workspace;refs=json.loads(db.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()[0]);value,_=self.app.state.store.object(db,self.workspace,refs['evaluation']['id'])
                refs['evaluation']=self.app.state.store.put(db,self.workspace,'forecast_evaluation',{'definition':value['definition']})['version']
                db.execute('UPDATE settings SET value=? WHERE key=?',(encode(refs),key))
        self.run_job(FixtureRunner(change));self.result(job,409)
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')

    def test_running_cancel_prevents_model_or_report_publication(self):
        job=self.submit()
        def cancel():
            latest=self.client.get(self.base+'/jobs/'+job['id']).json()['data']
            r=self.client.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=latest['revision']),headers={'Idempotency-Key':'running-forecast-cancel'});self.assertEqual(r.status_code,200)
        self.run_job(FixtureRunner(cancel))
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'cancelled')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM objects WHERE kind='forecast_model'").fetchone()[0],0)

    def test_expired_worker_cannot_publish_over_new_owner(self):
        job=self.submit()
        def takeover():
            with self.app.state.store.transaction() as db:db.execute('UPDATE jobs SET lease=0 WHERE id=?',(job['id'],))
            self.run_job()
        self.run_job(FixtureRunner(takeover))
        self.result(job)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM objects WHERE kind='forecast_report'").fetchone()[0],1)

    def test_nonfinite_model_output_rolls_back_all_objects(self):
        job=self.submit()
        class Invalid(FixtureRunner):
            def run(self,value,check):
                rows=super().run(value,check);rows[1]['points'][0]['estimate']=float('inf');return rows
        self.run_job(Invalid());self.result(job,409)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM objects WHERE kind='forecast_model'").fetchone()[0],0)

    def test_history_is_scoped_and_disabled_environment_is_actionable(self):
        job=self.submit();self.run_job()
        self.assertEqual(self.client.get(self.local+'/jobs').json()['data']['items'][0]['id'],job['id'])
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)+'/jobs').json()['data']['items'],[])
        self.assertEqual(self.client.get((self.base+'/jobs/'+job['id']+'/result').replace(self.workspace,self.other)).status_code,404)
        disabled=TestClient(create_app(self.directory.name),base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(disabled.post(self.base+'/forecasts',json=self.payload(),headers={'Idempotency-Key':'disabled-forecast-runtime'}).status_code,503);disabled.close()

    def test_process_runner_does_not_inherit_channel_secrets(self):
        script=Path(self.directory.name)/'environment-adapter'
        script.write_text('#!'+sys.executable+'\nimport os,json,sys\nfrom pathlib import Path\nPath(sys.argv[3]).write_text(json.dumps({"secret_inherited":"AIEC_TEST_CHANNEL_SECRET" in os.environ}))\n')
        script.chmod(0o700)
        from unittest.mock import patch
        with patch.dict(os.environ,{'AIEC_TEST_CHANNEL_SECRET':'test-only-placeholder'}):
            self.assertEqual(ForecastRunner(script).run({},lambda:None),dict(secret_inherited=False))

    def test_process_cancel_and_timeout_reap_the_child(self):
        pidfile=Path(self.directory.name)/'child-pid';script=Path(self.directory.name)/'slow-test-adapter'
        script.write_text('#!'+sys.executable+'\nimport os,time\nfrom pathlib import Path\nPath('+repr(str(pidfile))+').write_text(str(os.getpid()))\ntime.sleep(20)\n');script.chmod(0o700)
        def cancel():
            if pidfile.exists():raise Failure(409,'test cancellation','version_conflict')
        with self.assertRaises(Failure):ForecastRunner(script).run({},cancel)
        self.assertFalse(Path('/proc/'+pidfile.read_text()).exists());pidfile.unlink()
        with self.assertRaises(Failure) as caught:ForecastRunner(script,timeout=.2).run({},lambda:None)
        self.assertEqual(caught.exception.code,'upstream_timeout');self.assertFalse(Path('/proc/'+pidfile.read_text()).exists())


if __name__ == '__main__':
    unittest.main()
