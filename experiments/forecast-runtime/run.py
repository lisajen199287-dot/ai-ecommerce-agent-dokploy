"""Run the fixed public-data benchmark; no production acceptance or model replacement."""
from __future__ import annotations
import argparse
import datetime
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import time
import numpy as np
import pandas as pd
from models import fit_predict,training_digest,validate

HERE=Path(__file__).resolve().parent


def metrics(actual,prediction,train):
    actual=np.asarray(actual,dtype=float);prediction=np.asarray(prediction,dtype=float);train=np.asarray(train,dtype=float)
    if len(actual)!=len(prediction) or len(actual)==0 or not np.isfinite(actual).all() or not np.isfinite(prediction).all() or (actual<0).any():raise ValueError('Invalid evaluation values')
    absolute=np.abs(actual-prediction);denominator=float(np.abs(actual).sum());weekly=float(np.abs(train[7:]-train[:-7]).mean()) if len(train)>7 else 0
    return {'MAE':float(absolute.mean()),'RMSE':float(np.sqrt(np.square(actual-prediction).mean())),'WAPE':float(absolute.sum()/denominator) if denominator>0 else None,'WAPE_reason':None if denominator>0 else 'zero_actual_denominator','weekly_MASE':float(absolute.mean()/weekly) if weekly>0 else None,'MASE_reason':None if weekly>0 else 'zero_or_insufficient_training_scale'}


def guard_checks():
    checks=[]
    result=metrics([2,4],[1,5],np.arange(1,22));assert result['MAE']==1 and result['RMSE']==1 and np.isclose(result['WAPE'],1/3) and np.isclose(result['weekly_MASE'],1/7);checks.append('independent literal metric oracle')
    result=metrics([0,0],[1,0],np.ones(21));assert result['WAPE'] is None and result['weekly_MASE'] is None and result['MAE']==.5;checks.append('zero denominators remain unknown with reasons')
    dated=pd.Series(np.arange(56,dtype=float),index=pd.date_range('2000-01-01',periods=56))
    for name,train,future in [('overlap',dated,pd.date_range(dated.index[-1],periods=7)),('short_history',dated.iloc[:55],pd.date_range(dated.index[55],periods=7)),('future_gap',dated,pd.date_range(dated.index[-1]+pd.Timedelta(days=2),periods=7)),('duplicate_date',pd.Series(dated.to_numpy(),index=[*dated.index[:-1],dated.index[-2]]),pd.date_range(dated.index[-1]+pd.Timedelta(days=1),periods=7))]:
        try:validate(train,future)
        except ValueError:checks.append(name+' rejected')
        else:raise AssertionError(name+' was accepted')
    try:metrics([1],[float('nan')],np.arange(21))
    except ValueError:checks.append('non-finite forecast rejected')
    else:raise AssertionError('Non-finite metric accepted')
    return checks


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--data-dir',type=Path,default=HERE/'data');a=p.parse_args()
    if a.out_dir.exists():raise ValueError('Choose a new output directory')
    a.out_dir.mkdir(parents=True);protocol=json.loads((HERE/'protocol.json').read_text());manifest=json.loads((a.data_dir/'data-manifest.json').read_text());data_path=a.data_dir/'daily-units.csv'
    assert hashlib.sha256(data_path.read_bytes()).hexdigest()==manifest['csv_sha256'] and hashlib.sha256((HERE/'protocol.json').read_bytes()).hexdigest()==manifest['protocol_sha256']
    assert protocol['engines']==['arima','prophet','lstm'] and protocol['business_quality_threshold'] is None
    daily=pd.read_csv(data_path,parse_dates=['date']).set_index('date');series=daily.units.astype(float);assert len(series)==334
    result=dict(status='running',started_at=datetime.datetime.now().astimezone().isoformat(),protocol_sha256=hashlib.sha256((HERE/'protocol.json').read_bytes()).hexdigest(),data_sha256=manifest['csv_sha256'],guards=guard_checks(),rows=[],formal_cases_executed=0,production_verified=0,business_quality_threshold=None,real_category_or_promotion_data_verified=False)
    records=[];failures=[]
    for cutoff in [*protocol['backtest_cutoffs'],protocol['final_forecast_cutoff']]:
        train=series.loc[:cutoff].copy();future=pd.date_range(pd.Timestamp(cutoff)+pd.Timedelta(days=1),periods=protocol['horizon_days'],freq='D');is_backtest=cutoff in protocol['backtest_cutoffs']
        assert str(train.index[-1].date())==cutoff and train.index[-1]<future[0]
        actual=series.reindex(future) if is_backtest else None
        if is_backtest:assert actual.notna().all()
        baseline=np.tile(train.to_numpy()[-7:],int(np.ceil(len(future)/7)))[:len(future)]
        for engine in protocol['engines']:
            start=time.monotonic();row={'cutoff':cutoff,'engine':engine,'mode':'chronological_backtest' if is_backtest else 'retrospective_future_simulation','status':'failed'}
            try:
                prediction,metadata=fit_predict(engine,train,future,protocol,a.out_dir/(cutoff+'-'+engine));row.update(status='forecast_returned',metadata=metadata)
                if is_backtest:
                    row['metrics']={str(n):metrics(actual.iloc[:n],prediction[:n],train) for n in protocol['reported_horizons']};row['seasonal_naive_comparison']={str(n):metrics(actual.iloc[:n],baseline[:n],train) for n in protocol['reported_horizons']}
                else:row['metrics']=None
                assert metadata['training_sha256']==training_digest(train) and metadata['training_end']==cutoff
                for n,day in enumerate(future):records.append({'cutoff':cutoff,'engine':engine,'date':str(day.date()),'predicted_units':float(prediction[n]),'actual_public_units':float(actual.iloc[n]) if is_backtest else None,'weekly_naive_units':float(baseline[n]) if is_backtest else None,'model_version':metadata['model_version']})
            except Exception as error:
                row['error']={'type':type(error).__name__,'message':str(error)};failures.append(row['error'])
            row['elapsed_seconds']=time.monotonic()-start;result['rows'].append(row);(a.out_dir/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n');print(json.dumps({'cutoff':cutoff,'engine':engine,'status':row['status'],'seconds':round(row['elapsed_seconds'],3)}),flush=True)
    result.update(status='all_three_models_returned_forecasts' if not failures else 'model_failures_require_resolution',completed_at=datetime.datetime.now().astimezone().isoformat(),failures=failures,source_sha256={name:hashlib.sha256((HERE/name).read_bytes()).hexdigest() for name in ['models.py','run.py','prepare.py','protocol.json']},libraries={name:importlib.metadata.version(name) for name in ['numpy','pandas','scipy','statsmodels','prophet','cmdstanpy','torch']},python=platform.python_version(),publication_time_note='UCI publication2015; chronological offline experiment, not point-in-time evidence that this snapshot existed in2011')
    (a.out_dir/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n');(a.out_dir/'predictions.json').write_text(json.dumps(records,ensure_ascii=False,separators=(',',':'),allow_nan=False)+'\n')
    print(json.dumps({'status':result['status'],'model_fits':len(result['rows']),'failures':len(failures),'forecast_points':len(records),'guards':len(result['guards'])}),flush=True)
    if failures:raise SystemExit(2)


if __name__=='__main__':main()
