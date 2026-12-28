import json
import math
import sys
import tempfile
import unittest
from unittest.mock import patch
from datetime import date, timedelta

from fastapi.testclient import TestClient
from aiec.api import create_app
from aiec.worker import Worker
from aiec.store import digest


class SalesFixtureRunner:
    """Explicit HTTP protocol fixture. Model-library evidence is executed separately."""
    def __init__(self,hook=None,invalid=False):self.hook,self.invalid=hook,invalid

    def run(self,value,check):
        check()
        if self.hook:self.hook()
        check();rows=[]
        for engine in ['arima','prophet','lstm']:
            parts={}
            for name,training,dates,protocol in [('backtest',value['cutoff'],[r['date'] for r in value['rows'] if r['date']>value['cutoff']],value['protocol']),('future',value['setup']['future_training_end'],value['future_dates'],value['future_protocol'])]:
                state={'explicit_test_fixture':engine,'mode':name}
                history=[r for r in value['rows'] if r['date']<=training];actuals={r['date']:r['units'] for r in value['rows']};train=[r['units'] for r in value['rows'] if r['date']<=value['cutoff']];season=value['seasonal_period']
                parts[name]=dict(state=state,metadata=dict(training_end=training,training_rows=len(history),training_sha256=digest([[r['date'],float(r['units'])] for r in history]),state_sha256=digest(state),event_calendar=protocol['event_calendar'],protocol=protocol),points=[dict(date=d,estimate=1,**(dict(actual=actuals[d],baseline=train[-season+n%season]) if name=='backtest' else {})) for n,d in enumerate(dates)])
            def scores(column):
                errors=[abs(p['actual']-p[column]) for p in parts['backtest']['points']];mae=sum(errors)/len(errors);den=sum(p['actual'] for p in parts['backtest']['points']);scale=sum(abs(train[n]-train[n-season]) for n in range(season,len(train)))/(len(train)-season)
                return dict(MAE=mae,RMSE=math.sqrt(sum(e*e for e in errors)/len(errors)),WAPE=sum(errors)/den if den else None,MASE=mae/scale if scale else None)
            rows.append(dict(engine=engine,**parts,metrics=scores('estimate'),baseline_metrics=scores('baseline')))
        if self.invalid:rows[-1]['future']['metadata']['training_end']=value['cutoff']
        return rows


class SalesForecastTests(unittest.TestCase):
    def setUp(self):
        # Source rows and expected business periods are a fixed dated scenario.
        # Freeze only the domain clock; production stale-source checks stay real.
        clock=patch('aiec.sales_forecast.now',return_value='2026-10-30T04:00:00+00:00')
        clock.start();self.addCleanup(clock.stop)
        calendar_clock=patch('aiec.event_calendar.now',return_value='2026-10-30T04:00:00+00:00')
        calendar_clock.start();self.addCleanup(calendar_clock.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.app = create_app(self.directory.name, forecast_python=sys.executable)
        self.client = TestClient(self.app, base_url='http://127.0.0.1:8787', headers={'X-AIEC-Local':'1'})
        session = self.client.post('/local/session').json()
        self.client.headers['Authorization'] = 'Bearer '+session['token']
        self.workspace,self.other = [w['id'] for w in session['workspaces']]
        self.base='/v1/workspaces/'+self.workspace
        self.local='/local/workspaces/'+self.workspace+'/forecast/sales'

    def tearDown(self):
        self.client.close()
        self.directory.cleanup()

    def source(self, content=None, changes=None, expected=200):
        end=date(2026,10,29)
        content=content or ('date,units,category\n'+''.join(f'{end-timedelta(days=n)},{20+n%7},TEST\n' for n in reversed(range(300))))
        upload=self.client.post(self.base+'/artifacts',files={'file':('sales.csv',content,'text/csv')},data={'purpose':'source_data'},headers={'Idempotency-Key':'sales-upload-'+str(hash(content))})
        self.assertEqual(upload.status_code,200,upload.text)
        value=dict(artifact_version=upload.json()['data']['version'],name='虚构测试销量',date_field='date',units_field='units',category_field='category',category='TEST',time_zone='Asia/Shanghai',market='LOCAL-TEST',confirmed_local_test=True)
        value.update(changes or {})
        response=self.client.post(self.local,json=value,headers={'Idempotency-Key':'sales-source-'+str(hash(json.dumps(value)))})
        self.assertEqual(response.status_code,expected,response.text)
        return response.json().get('data')

    def test_sales_source_and_future_setup_have_independent_training_cutoffs(self):
        source=self.source()
        setup=self.client.get(self.local+'/'+source['version']['id']+'/setup?grain=day&horizon=7')
        self.assertEqual(setup.status_code,200,setup.text)
        value=setup.json()['data']
        self.assertEqual(value['mode'],'future')
        self.assertEqual(value['future_dates'][0],'2026-10-31')
        self.assertEqual(value['input']['training_end'][:10],'2026-10-01')
        self.assertEqual(value['future_training_end'],'2026-10-29')
        self.assertEqual(source['origin'],'unverified_upload')
        self.assertEqual(source['category'],'TEST')

    def setup_for(self,source,grain='day',horizon=7):
        r=self.client.get(self.local+'/'+source['version']['id']+f'/setup?grain={grain}&horizon={horizon}')
        self.assertEqual(r.status_code,200,r.text)
        return r.json()['data']

    def test_fixed_source_becomes_stale_on_following_business_day(self):
        source=self.source();self.setup_for(source)
        with patch('aiec.sales_forecast.now',return_value='2026-10-31T04:00:00+00:00'):
            r=self.client.get(self.local+'/'+source['version']['id']+'/setup?grain=day&horizon=7')
        self.assertEqual(r.status_code,409,r.text);self.assertEqual(r.json()['code'],'source_stale')

    def submit(self,setup):
        r=self.client.post(self.base+'/forecasts',json=setup['input'],headers={'Idempotency-Key':'sales-model-task-'+str(hash(json.dumps(setup)))})
        self.assertEqual(r.status_code,202,r.text);return r.json()['data']

    def test_six_models_future_points_metrics_windows_and_two_histories_are_persisted(self):
        source=self.source();setup=self.setup_for(source);job=self.submit(setup)
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner()).run_once()
        result=self.client.get(self.base+'/jobs/'+job['id']+'/result')
        self.assertEqual(result.status_code,200,result.text)
        forecasts=result.json()['data']['data']['forecasts']
        for row in forecasts:
            self.assertEqual(row['mode'],'future')
            self.assertNotEqual(row['model_version'],row['backtest_model_version'])
            self.assertEqual(row['training_end'][:10],'2026-10-29')
            self.assertEqual(row['backtest_training_end'][:10],'2026-10-01')
            self.assertEqual(row['points'][0]['time'],'2026-10-31T00:00:00+08:00')
            self.assertEqual(row['backtest_metrics'][0]['window']['start'][:10],'2026-10-02')
            self.assertEqual(row['backtest_metrics'][0]['window']['end'][:10],'2026-10-30')
        self.assertEqual(self.client.get(self.local.replace('/sales','/jobs')+'?profile=sales').json()['data']['items'][0]['id'],job['id'])
        self.assertEqual(self.client.get(self.local.replace('/sales','/jobs')).json()['data']['items'],[])
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='forecast_model'").fetchone()[0],6)
        restored=TestClient(create_app(self.directory.name,forecast_python=sys.executable),base_url='http://127.0.0.1:8787',headers=dict(self.client.headers))
        self.assertEqual(restored.get(self.base+'/jobs/'+job['id']+'/result').json()['data'],result.json()['data'])
        restored.close()

    def test_bad_future_training_range_rolls_back_six_models_and_report(self):
        job=self.submit(self.setup_for(self.source()))
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner(invalid=True)).run_once()
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'failed')
        with self.app.state.store.connection() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind IN ('forecast_model','forecast_report')").fetchone()[0],0)

    def test_missing_duplicate_unknown_and_future_days_are_rejected_without_filling(self):
        end=date(2026,10,29);rows=[f'{end-timedelta(days=n)},0,TEST\n' for n in reversed(range(100))]
        for changed in [rows[:3]+rows[4:],rows+[rows[-1]],rows[:-1]+['2026-10-29,,TEST\n'],rows[:-1]+['2026-10-30,0,TEST\n'],rows[:-1]+['2026-10-29,-1,TEST\n']]:
            self.source('date,units,category\n'+''.join(changed),expected=422)
        self.source(changes={'confirmed_local_test':False},expected=422)

    def test_category_is_exact_different_category_can_repeat_dates(self):
        end=date(2026,10,29)
        rows='date,units,category\n'+''.join(f'{end-timedelta(days=n)},1,{c}\n' for n in reversed(range(100)) for c in ['TEST','Test'])
        self.assertEqual(self.source(rows)['day_count'],100)
        self.source(rows,changes={'category':'test'},expected=422)
        self.source(rows,changes={'category_field':'','category':''},expected=422)
        empty=rows.replace(',Test\n',',\n')
        self.assertEqual(self.source(empty,changes={'category':''})['category_label'],'（空品类值）')

    def test_week_month_complete_periods_and_started_future_periods(self):
        end=date(2026,10,29);start=date(2019,1,1)
        content='date,units,category\n'+''.join(f'{start+timedelta(days=n)},{20+n%9},TEST\n' for n in range((end-start).days+1))
        source=self.source(content)
        for grain,first,last,excluded in [('week','2026-11-02','2026-10-19','2026-10-26'),('month','2026-11-01','2026-09-01','2026-10-01')]:
            setup=self.setup_for(source,grain,3)
            self.assertEqual(setup['future_dates'][0],first)
            self.assertEqual(setup['future_training_end'],last)
            self.assertIn(excluded,[r['start'] for r in setup['excluded_periods']])
            self.assertEqual(setup['skipped_started_periods'],[excluded])
        stale=self.source(content[:-len('2026-10-29,')-len(str(20+(end-start).days%9))-len(',TEST\n')])
        self.assertEqual(self.client.get(self.local+'/'+stale['version']['id']+'/setup?grain=day&horizon=7').status_code,409)

    def test_cross_space_and_forged_version_and_calendar_changes_are_rejected(self):
        source=self.source();setup=self.setup_for(source)
        self.assertEqual(self.client.get(self.local.replace(self.workspace,self.other)+'/'+source['version']['id']+'/setup?grain=day&horizon=7').status_code,404)
        value=dict(setup['input']);value['sales_snapshot']=dict(value['sales_snapshot'],sha256='0'*64)
        self.assertEqual(self.client.post(self.base+'/forecasts',json=value,headers={'Idempotency-Key':'forged-sales-source'}).status_code,409)
        value=dict(setup['input']);value['as_of']='2026-10-30T00:00:00+08:00'
        self.assertEqual(self.client.post(self.base+'/forecasts',json=value,headers={'Idempotency-Key':'backdated-sales-knowledge'}).status_code,409)
        job=self.submit(setup)
        def revoke():
            with self.app.state.store.transaction() as db:db.execute('UPDATE members SET active=0 WHERE workspace=?',(self.workspace,))
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner(hook=revoke)).run_once()
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='forecast_model'").fetchone()[0],0)

    def test_calendar_change_during_fit_prevents_publication_and_old_retry(self):
        setup=self.setup_for(self.source());job=self.submit(setup)
        def change():
            calendar=self.client.get('/local/workspaces/'+self.workspace+'/calendar').json()['data'];entry=calendar['entries'][0]
            r=self.client.post('/local/workspaces/'+self.workspace+'/calendar/events/'+entry['event_id']+':set-enabled',json=dict(expected_version=entry['event']['version'],enabled=False),headers={'Idempotency-Key':'sales-calendar-conflict'})
            self.assertEqual(r.status_code,200,r.text)
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner(hook=change)).run_once()
        state=self.client.get(self.base+'/jobs/'+job['id']).json()['data'];self.assertEqual(state['state'],'failed')
        self.assertEqual(self.client.post(self.base+'/jobs/'+job['id']+':retry',json=dict(expected_revision=state['revision']),headers={'Idempotency-Key':'sales-calendar-old-retry'}).status_code,409)
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind='forecast_model'").fetchone()[0],0)

    def test_running_cancel_and_misreported_metrics_or_future_actual_leave_no_models(self):
        setup=self.setup_for(self.source());job=self.submit(setup)
        def cancel():
            current=self.client.get(self.base+'/jobs/'+job['id']).json()['data']
            r=self.client.post(self.base+'/jobs/'+job['id']+':cancel',json=dict(expected_revision=current['revision']),headers={'Idempotency-Key':'sales-running-cancel'})
            self.assertEqual(r.status_code,200,r.text)
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner(hook=cancel)).run_once()
        self.assertEqual(self.client.get(self.base+'/jobs/'+job['id']).json()['data']['state'],'cancelled')
        for corruption in ['metric','actual','training_hash']:
            r=self.client.post(self.base+'/forecasts',json=setup['input'],headers={'Idempotency-Key':'corrupt-sales-'+corruption});self.assertEqual(r.status_code,202,r.text);new=r.json()['data']
            class Bad(SalesFixtureRunner):
                def run(inner,value,check):
                    rows=super().run(value,check)
                    if corruption=='metric':rows[0]['metrics']['MAE']=0
                    elif corruption=='actual':rows[0]['future']['points'][0]['actual']=0
                    else:rows[0]['future']['metadata']['training_sha256']='0'*64
                    return rows
            Worker(self.app.state.store,forecast_runner=Bad()).run_once()
            self.assertEqual(self.client.get(self.base+'/jobs/'+new['id']).json()['data']['state'],'failed')
        with self.app.state.store.connection() as db:self.assertEqual(db.execute("SELECT count(*) FROM objects WHERE kind IN ('forecast_model','forecast_report')").fetchone()[0],0)

    def test_zero_sales_remain_known_and_undefined_ratios_are_not_zero(self):
        end=date(2026,10,29);content='date,units,category\n'+''.join(f'{end-timedelta(days=n)},0,TEST\n' for n in reversed(range(100)))
        job=self.submit(self.setup_for(self.source(content)))
        Worker(self.app.state.store,forecast_runner=SalesFixtureRunner()).run_once()
        result=self.client.get(self.base+'/jobs/'+job['id']+'/result');self.assertEqual(result.status_code,200,result.text)
        metrics=result.json()['data']['data']['forecasts'][0]['backtest_metrics']
        self.assertEqual(next(m for m in metrics if m['key']=='WAPE')['value']['state'],'not_applicable')
        self.assertEqual(next(m for m in metrics if m['key']=='MAE')['value']['value'],1)
