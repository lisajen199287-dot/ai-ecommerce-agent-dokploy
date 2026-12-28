"""Private process entry. Uses the three already-verified adapters, no network model API."""
import json
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'experiments/forecast-runtime'))
import numpy as np
import pandas as pd
from models import fit_predict
from run import metrics


def scores(actual,prediction,train,season):
    difference=np.asarray(actual,dtype=float)-np.asarray(prediction,dtype=float)
    absolute=np.abs(difference);denominator=float(np.abs(actual).sum())
    values=np.asarray(train,dtype=float);scale=float(np.abs(values[season:]-values[:-season]).mean())
    return dict(MAE=float(absolute.mean()),RMSE=float(np.sqrt(np.square(difference).mean())),
                WAPE=float(absolute.sum()/denominator) if denominator>0 else None,
                MASE=float(absolute.mean()/scale) if scale>0 else None)


def sales(value,target):
    frame=pd.DataFrame(value['rows']);frame['date']=pd.to_datetime(frame['date'])
    series=frame.set_index('date').units.astype(float);train=series.loc[:value['cutoff']].copy()
    holdout=series.loc[series.index>train.index[-1]].copy();freq=value['protocol']['frequency']
    if len(holdout)!=value['horizon']:raise ValueError('Incomplete independent holdout')
    dates=pd.date_range(series.index[-1],periods=value['future_steps']+1,freq=freq)[1:]
    wanted=set(value['future_dates']);season=value['seasonal_period']
    baseline=np.tile(train.to_numpy()[-season:],int(np.ceil(len(holdout)/season)))[:len(holdout)]
    rows=[]
    for engine in ['arima','prophet','lstm']:
        parts={}
        for name,history,future,protocol in [('backtest',train,holdout.index,value['protocol']),('future',series,dates,value['future_protocol'])]:
            folder=target.parent/(engine+'-'+name)
            prediction,metadata=fit_predict(engine,history,future,protocol,folder)
            state=json.loads((folder/'fit-state.json').read_text());metadata.pop('state_artifact')
            metadata['protocol']=protocol
            metadata['runtime_source_sha256']={key:hashlib.sha256(path.read_bytes()).hexdigest() for key,path in [('forecast_runner.py',Path(__file__)),('models.py',Path(__file__).resolve().parents[3]/'experiments/forecast-runtime/models.py')]}
            if name=='backtest':
                parts[name]=dict(state=state,metadata=metadata,points=[dict(date=str(day.date()),estimate=float(prediction[n]),actual=float(holdout.iloc[n]),baseline=float(baseline[n])) for n,day in enumerate(future)])
                parts['metrics']=scores(holdout.to_numpy(),prediction,train,season)
                parts['baseline_metrics']=scores(holdout.to_numpy(),baseline,train,season)
            else:
                parts[name]=dict(state=state,metadata=metadata,points=[dict(date=str(day.date()),estimate=float(prediction[n])) for n,day in enumerate(future) if str(day.date()) in wanted])
        rows.append(dict(engine=engine,**parts))
    return rows


def main():
    request, target = map(Path, sys.argv[1:])
    value = json.loads(request.read_text())
    if value.get('profile')=='sales-period-future-v1':
        target.write_text(json.dumps(sales(value,target),sort_keys=True,separators=(',',':'),allow_nan=False))
        return
    frame = pd.DataFrame(value['rows'])
    frame['date'] = pd.to_datetime(frame['date'])
    series = frame.set_index('date').units.astype(float)
    # Future actual values are never passed to fit_predict.
    train = series.loc[:value['cutoff']].copy()
    future = pd.date_range(train.index[-1] + pd.Timedelta(days=1), periods=value['horizon'], freq='D')
    actual = series.reindex(future)
    if actual.isna().any():
        raise ValueError('This public profile requires complete holdout labels')
    baseline = np.tile(train.to_numpy()[-7:], int(np.ceil(len(future)/7)))[:len(future)]
    rows = []
    for engine in ['arima','prophet','lstm']:
        prediction, metadata = fit_predict(engine, train, future, value['protocol'], target.parent/engine)
        state = json.loads((target.parent/engine/'fit-state.json').read_text())
        metadata.pop('state_artifact')  # Ephemeral absolute paths are not durable references.
        metadata['runtime_source_sha256'] = {name:hashlib.sha256(path.read_bytes()).hexdigest() for name,path in [
            ('forecast_runner.py',Path(__file__)), ('models.py',Path(__file__).resolve().parents[3]/'experiments/forecast-runtime/models.py'),
            ('run.py',Path(__file__).resolve().parents[3]/'experiments/forecast-runtime/run.py')]}
        choose = lambda result:{k:v for k,v in result.items() if k in ['MAE','RMSE','WAPE','weekly_MASE']}
        rows.append(dict(engine=engine, metadata=metadata, state=state, metrics=choose(metrics(actual,prediction,train)),
            baseline_metrics=choose(metrics(actual,baseline,train)),
            points=[dict(date=str(day.date()), estimate=float(prediction[n]), actual=float(actual.iloc[n]), baseline=float(baseline[n])) for n,day in enumerate(future)]))
    target.write_text(json.dumps(rows, sort_keys=True, separators=(',',':'), allow_nan=False))


if __name__ == '__main__':
    main()
