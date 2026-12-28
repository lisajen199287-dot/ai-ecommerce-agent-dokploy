"""Bounded public-data model run: immutable inputs, isolated CPU process, atomic report."""
import csv
import io
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time

from .service import Service
from .event_calendar import Calendar
from .store import Failure, digest, encode, now

ROOT = Path(__file__).resolve().parents[3]
EXPERIMENT = ROOT / 'experiments/forecast-runtime'
RUNNER = Path(__file__).with_name('forecast_runner.py')
PROFILE = 'uci-daily-backtest-v1'
ENGINES = ['arima', 'prophet', 'lstm']
GAPS = ['公开研究样本，不是商家成交或指定品类；真实营销事件尚未接入。',
        '日期为离线日序列，以UTC零点编码索引，不表示原始交易发生时区。',
        '误差阈值尚未确认；未校准区间，不据此推荐模型或承诺经营效果。']


def stamp(day):
    return day + 'T00:00:00+00:00'


class Forecast:
    def __init__(self, store, contracts):
        self.store, self.contracts = store, contracts
        self.service = Service(store, contracts)

    def initialize(self):
        content = (EXPERIMENT / 'data/daily-units.csv').read_bytes()
        manifest = json.loads((EXPERIMENT / 'data/data-manifest.json').read_text())
        protocol = json.loads((EXPERIMENT / 'protocol.json').read_text())
        if digest(content) != manifest['csv_sha256'] or digest((EXPERIMENT / 'protocol.json').read_bytes()) != manifest['protocol_sha256']:
            raise RuntimeError('Forecast public fixture digest mismatch')
        definitions = dict(
            sales=dict(profile=PROFILE, attribution=manifest, rows=list(csv.DictReader(io.StringIO(content.decode())))),
            calendar=dict(profile=PROFILE, features=['weekday', 'month_start', 'month_end'], real_events=False),
            evaluation=dict(profile=PROFILE, protocol=protocol, business_confirmed=False, evaluation_only=True,
                            permission=dict(source='user-approved-public-local-application-20261030',
                                            purposes=['analytics', 'model_training'], license='CC BY 4.0')))
        with self.store.transaction() as db:
            for workspace in self.store.context(db)['workspaces']:
                key = 'forecast_profile:' + workspace['id']
                row = db.execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
                if row:
                    refs = json.loads(row['value'])
                    # Changed checked-in fixtures create a new fixed profile, never mutate old objects.
                    if all(self.store.object(db, workspace['id'], refs[k]['id'], 'forecast_' + k, refs[k])[0].get('definition') == v for k,v in definitions.items()):
                        continue
                refs = {k:self.store.put(db, workspace['id'], 'forecast_' + k,
                        dict(definition=v, created_at=now(), evaluation_only=True))['version'] for k,v in definitions.items()}
                db.execute('INSERT OR REPLACE INTO settings VALUES(?,?)', (key, encode(refs)))

    def setup(self, db, workspace):
        refs = json.loads(db.execute('SELECT value FROM settings WHERE key=?', ('forecast_profile:' + workspace,)).fetchone()[0])
        calendar=Calendar(self.store,self.contracts).current(db,workspace)
        return dict(profile=PROFILE, evaluation_only=True, gaps=GAPS, source=dict(
            name='UCI Online Retail / 334天公开聚合', attribution='Chen, D. (2015), CC BY 4.0',
            url='https://archive.ics.uci.edu/dataset/352/online+retail', first_day='2011-01-01', last_day='2011-11-30'),
            cutoffs=['2011-09-30', '2011-10-31'], horizons=[7,28],calendar=dict(version=calendar['version'],sequence=calendar.get('sequence',1),event_count=len(calendar['entries']),enabled_count=sum(e['enabled'] for e in calendar['entries'])),
            input=dict(sales_snapshot=refs['sales'], event_calendar_version=calendar['version'], target_metric='positive_priced_units',
                       grain='day', horizon_steps=28, engines=ENGINES, training_end=stamp('2011-10-31'),
                       holdout_start=stamp('2011-11-01'), evaluation_policy_version=refs['evaluation']))

    def prepare(self, db, workspace, payload, active=True):
        source,_=self.store.object(db,workspace,payload['sales_snapshot']['id'],version=payload['sales_snapshot'])
        if source.get('profile')=='sales-period-future-v1':
            from .sales_forecast import SalesForecast
            return SalesForecast(self.store,self.contracts).prepare(db,workspace,payload,active)
        setup = self.setup(db, workspace)
        if 'as_of' in payload:
            raise Failure(422,'公开固定回测不接受未来预测可用截点。')
        refs = []
        for field, kind in [('sales_snapshot','sales'), ('evaluation_policy_version','evaluation')]:
            value, _ = self.store.object(db, workspace, payload[field]['id'], 'forecast_' + kind, payload[field])
            if payload[field] != setup['input'][field] or value['definition']['profile'] != PROFILE:
                raise Failure(409, '公开回测依据已变更，请刷新依据后重新提交。', 'source_stale')
            refs.append(payload[field])
        calendar_ref=payload['event_calendar_version']
        self.store.object(db,workspace,calendar_ref['id'],version=calendar_ref)
        if calendar_ref!=setup['input']['event_calendar_version']:
            raise Failure(409,'事件日历已有新版本，请刷新依据；原任务和报告保留。','source_stale')
        Calendar(self.store,self.contracts).model_calendar(db,workspace,calendar_ref)
        refs.insert(1,calendar_ref)
        authority, _ = self.store.object(db, workspace, refs[2]['id'], 'forecast_evaluation', refs[2])
        if 'model_training' not in authority['definition']['permission']['purposes']:
            raise Failure(403, '该固定资料没有模型训练用途许可。', 'forbidden')
        if (payload['target_metric'] != 'positive_priced_units' or payload['grain'] != 'day'
                or set(payload['engines']) != set(ENGINES) or payload['horizon_steps'] not in [7,28]
                or payload['training_end'] not in [stamp(d) for d in setup['cutoffs']]):
            raise Failure(422, '当前仅支持此公开资料、预定截点、日粒度及7/28天三模型回测。')
        from datetime import date, timedelta
        expected = str(date.fromisoformat(payload['training_end'][:10]) + timedelta(days=1))
        if payload['holdout_start'] != stamp(expected):
            raise Failure(422, '留出段必须紧接训练截点；不允许重叠或跳日。')
        if active:
            running = [json.loads(r['body']) for r in db.execute('SELECT body FROM jobs WHERE workspace=?', (workspace,))]
            if any(j['operation_id']=='forecastTrends' and j['state'] in ['queued','running'] for j in running):
                raise Failure(409, '该经营空间已有回测任务，请先查看或停止它。', 'version_conflict')
        return refs

    def execution(self, db, workspace, payload):
        if 'as_of' in payload:
            from .sales_forecast import SalesForecast
            return SalesForecast(self.store,self.contracts).execution(db,workspace,payload)
        self.prepare(db, workspace, payload, active=False)
        sales, _ = self.store.object(db, workspace, payload['sales_snapshot']['id'], 'forecast_sales', payload['sales_snapshot'])
        policy, _ = self.store.object(db, workspace, payload['evaluation_policy_version']['id'], 'forecast_evaluation', payload['evaluation_policy_version'])
        from datetime import date,timedelta
        rows=sales['definition']['rows'];first=date.fromisoformat(payload['holdout_start'][:10])
        training_dates=[r['date'] for r in rows if r['date']<=payload['training_end'][:10]]
        future_dates=[str(first+timedelta(days=n)) for n in range(payload['horizon_steps'])]
        calendar=Calendar(self.store,self.contracts).model_input(db,workspace,payload['event_calendar_version'],training_dates,future_dates,payload['holdout_start'],'offline_public_date_index')
        protocol=dict(policy['definition']['protocol'],event_calendar=calendar)
        return dict(rows=rows, protocol=protocol,
                    cutoff=payload['training_end'][:10], horizon=payload['horizon_steps'])

    def publish(self, db, workspace, payload, prepared):
        if 'as_of' in payload:
            from .sales_forecast import SalesForecast
            return SalesForecast(self.store,self.contracts).publish(db,workspace,payload,prepared)
        self.prepare(db, workspace, payload, active=False)
        refs = [payload[k] for k in ['sales_snapshot','event_calendar_version','evaluation_policy_version']]
        provenance = self.service.provenance(db, workspace, refs, payload['evaluation_policy_version'])
        provenance['gaps'] = GAPS
        sources = provenance['inputs']
        # Each named engine must return one complete result. No partial or substitute publication.
        if len(prepared) != 3 or {r['engine'] for r in prepared} != set(ENGINES):
            raise Failure(502, '三模型结果不完整，未发布报告。', 'internal_error')
        forecasts, audit = [], []
        expected_calendar=self.execution(db,workspace,payload)['protocol']['event_calendar']
        from datetime import date, timedelta
        start = date.fromisoformat(payload['holdout_start'][:10])
        window = dict(start=payload['holdout_start'], end=stamp(str(start + timedelta(days=payload['horizon_steps']))),
                      time_zone='UTC', market='offline_public_date_index')
        for row in prepared:
            if len(row['points']) != payload['horizon_steps'] or [v['date'] for v in row['points']] != [str(start+timedelta(days=n)) for n in range(payload['horizon_steps'])]:
                raise Failure(502, '模型日期或点数不完整，未发布报告。', 'internal_error')
            for point in row['points']:
                if any(isinstance(point[k],bool) or not isinstance(point[k],(int,float)) or not math.isfinite(point[k]) or point[k]<0 for k in ['estimate','actual','baseline']):
                    raise Failure(502, '模型数值无效，未发布报告。', 'internal_error')
            for values in [row['metrics'], row['baseline_metrics']]:
                if set(values) != {'MAE','RMSE','WAPE','weekly_MASE'} or any(v is not None and (isinstance(v,bool) or not isinstance(v,(int,float)) or not math.isfinite(v) or v<0) for v in values.values()):
                    raise Failure(502, '模型误差无效，未发布报告。', 'internal_error')
            if row['metadata']['training_end'] != payload['training_end'][:10] or row['metadata']['state_sha256'] != digest(row['state']):
                raise Failure(502, '模型训练截点或状态摘要不匹配，未发布报告。', 'internal_error')
            if row['metadata'].get('event_calendar')!=expected_calendar:
                raise Failure(502,'模型未返回此固定日历输入，未发布报告。','internal_error')
            model = self.store.put(db, workspace, 'forecast_model', dict(engine=row['engine'], metadata=row['metadata'],
                        evaluation_only=True, input_versions=refs), encode(row['state']).encode())
            points = [dict(time=stamp(p['date']), estimate=dict(state='known', value=p['estimate']),
                           lower=dict(state='unknown', value=None, reason='prediction_interval_not_calibrated'),
                           upper=dict(state='unknown', value=None, reason='prediction_interval_not_calibrated')) for p in row['points']]
            metrics = [dict(key=k, definition_version=payload['evaluation_policy_version'],
                           value=dict(state='known',value=v) if v is not None else dict(state='not_applicable',value=None,reason='zero_denominator'),
                           unit='ratio' if k in ['WAPE','weekly_MASE'] else 'count', currency=None, numerator=None, denominator=None,
                           window=window, sources=sources) for k,v in row['metrics'].items()]
            forecasts.append(dict(engine=row['engine'], model_version=model['version'], points=points, backtest_metrics=metrics,
                                  training_end=payload['training_end'], holdout_start=payload['holdout_start']))
            audit.append(dict(engine=row['engine'], metadata=row['metadata'], points=row['points'],
                              metrics=row['metrics'], baseline_metrics=row['baseline_metrics'], model_version=model['version']))
        ledger = self.service.artifact(db, workspace, encode(dict(profile=PROFILE, input=payload, engines=audit, event_calendar=expected_calendar, gaps=GAPS)).encode(), 'application/json', refs)
        report_body = dict(window=window, sections=[dict(title='三模型公开样本历史回测',
            text='已重新拟合ARIMA、Prophet和LSTM。逐日预测、实测、周季节基准、模型库、训练摘要和固定日历采用/排除说明见附件。仅为历史切分技术评估，误差不代表当前业务达标。',
            charts=[ledger], evidence=sources, gaps=GAPS)], source_versions=refs)
        report = self.store.put(db, workspace, 'forecast_report', report_body)
        result = dict(requirement_id='REQ-023', operation_id='forecastTrends', data=dict(forecasts=forecasts, report=report, provenance=provenance))
        self.contracts.definition('intelligence.schemas.json', 'forecastTrendsResult', result)
        return result, report['version']


class ForecastRunner:
    def __init__(self, python=None, timeout=90):
        self.python, self.timeout = python, timeout

    def run(self, value, check):
        if not self.python or not Path(self.python).is_file():
            raise Failure(503, '本地三模型环境未配置，原任务可在配置后重试。', 'capability_unverified')
        # Explicit environment prevents channel credentials being inherited by model libraries.
        environment = dict(PATH=os.environ.get('PATH',''), LANG='C.UTF-8', OMP_NUM_THREADS='1',
                           OPENBLAS_NUM_THREADS='1', MKL_NUM_THREADS='1', STAN_NUM_THREADS='1')
        with tempfile.TemporaryDirectory(prefix='aiec-forecast-') as directory:
            folder = Path(directory); request = folder/'input.json'; request.write_text(encode(value))
            process = subprocess.Popen([str(self.python), str(RUNNER), str(request), str(folder/'result.json')],
                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    env=environment, start_new_session=True)
            started = time.monotonic()
            try:
                while process.poll() is None:
                    check()
                    if time.monotonic()-started > self.timeout:
                        raise Failure(504, '本次模型运行超过90秒，未发布报告。', 'upstream_timeout')
                    time.sleep(.1)
                check()
                target = folder/'result.json'
                if process.returncode or not target.is_file() or target.stat().st_size > 2*1024*1024:
                    raise Failure(502, '模型运行失败或产物超限，原输入已保留；未用其他算法替代。', 'internal_error')
                return json.loads(target.read_text())
            finally:
                # CmdStan can have its own child. Cancel the whole isolated process group.
                import signal
                try: os.killpg(process.pid, signal.SIGTERM)
                except ProcessLookupError: pass
                try: process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                    process.wait()
