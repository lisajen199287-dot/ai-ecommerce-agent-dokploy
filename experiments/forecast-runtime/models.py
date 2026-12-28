"""One benchmark interface, three actual model libraries; no model substitution."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import warnings
import numpy as np
import pandas as pd


def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)


def training_digest(series):
    return hashlib.sha256(canonical([[str(day.date()),float(value)] for day,value in series.items()]).encode()).hexdigest()


def calendar(dates,protocol=None):
    frame=pd.DataFrame({'month_start':dates.is_month_start.astype(float),'month_end':dates.is_month_end.astype(float)},index=dates)
    feature=(protocol or {}).get('event_calendar',{}).get('feature',{})
    if feature.get('enabled'):
        active=set(feature['active_dates']);frame['known_event_active']=[float(str(day.date()) in active) for day in dates]
    return frame


def validate(train,future,protocol=None):
    if not isinstance(train,pd.Series) or not isinstance(train.index,pd.DatetimeIndex) or not isinstance(future,pd.DatetimeIndex):raise ValueError('Dated series required')
    cfg=protocol or {};freq=cfg.get('frequency','D')
    if freq not in ['D','W-MON','MS']:raise ValueError('Unsupported period frequency')
    if len(train)<cfg.get('minimum_history',56) or len(future)<1 or train.index.tz is not None or future.tz is not None:raise ValueError('Unsupported history/window')
    if not train.index.equals(pd.date_range(train.index[0],periods=len(train),freq=freq)):raise ValueError('Training periods must be complete unique ordered periods')
    if not future.equals(pd.date_range(train.index[-1],periods=len(future)+1,freq=freq)[1:]):raise ValueError('Forecast must start strictly after training and remain contiguous')
    if not np.isfinite(train.to_numpy(dtype=float)).all() or (train<0).any():raise ValueError('Invalid target values')


def arima(train,future,protocol):
    import statsmodels
    from statsmodels.tsa.arima.model import ARIMA
    cfg=protocol['arima'];log=np.log1p(train.astype(float))
    model=ARIMA(log,order=tuple(cfg['order']),seasonal_order=tuple(cfg['seasonal_order']),trend=cfg['trend'],exog=calendar(train.index,protocol))
    fitted=model.fit(method_kwargs={'maxiter':cfg['maxiter']})
    values=np.asarray(fitted.forecast(steps=len(future),exog=calendar(future,protocol)),dtype=float)
    params={'names':fitted.param_names,'values':np.asarray(fitted.params).tolist(),'converged':bool(fitted.mle_retvals.get('converged',False))}
    return values,params,{'library':'statsmodels','version':statsmodels.__version__,'converged':params['converged']}


def prophet_model(train,future,protocol):
    import prophet
    from prophet import Prophet
    cfg=protocol['prophet'];model=Prophet(**cfg)
    for name in calendar(train.index,protocol).columns:model.add_regressor(name,standardize=False)
    frame=calendar(train.index,protocol).reset_index(names='ds');frame['y']=np.log1p(train.to_numpy(dtype=float))
    model.fit(frame,seed=protocol['seed'])
    prediction=model.predict(calendar(future,protocol).reset_index(names='ds'))
    params={'parameters':{k:np.asarray(v).tolist() for k,v in model.params.items()},'changepoints':[str(v) for v in model.changepoints],'regressor_names':list(model.extra_regressors)}
    return prediction.yhat.to_numpy(dtype=float),params,{'library':'prophet','version':prophet.__version__,'solver':'bundled CmdStan MAP optimizer'}


def lstm(train,future,protocol):
    import torch
    if torch.version.cuda is not None:raise ValueError('This benchmark requires a CPU-only torch build')
    torch.set_num_threads(protocol['cpu_threads']);torch.manual_seed(protocol['seed']);torch.use_deterministic_algorithms(True)
    cfg=protocol['lstm'];log=np.log1p(train.to_numpy(dtype=float));mean=float(log.mean());scale=float(log.std())
    if scale<=0:
        if protocol.get('allow_constant_history'):scale=1.
        else:raise ValueError('Constant history requires a separately defined model policy')
    scaled=(log-mean)/scale
    def features(dates,values):
        weekdays=np.eye(7,dtype=np.float32)[dates.dayofweek]
        return np.column_stack([values,weekdays,calendar(dates,protocol).to_numpy()]).astype(np.float32)
    history=features(train.index,scaled);lookback=cfg['lookback']
    x=torch.from_numpy(np.stack([history[n-lookback:n] for n in range(lookback,len(history))]));y=torch.from_numpy(scaled[lookback:].astype(np.float32)).reshape(-1,1)
    class Network(torch.nn.Module):
        def __init__(self):
            super().__init__();self.recurrent=torch.nn.LSTM(history.shape[1],cfg['hidden_size'],cfg['layers'],batch_first=True);self.head=torch.nn.Linear(cfg['hidden_size'],1)
        def forward(self,value):
            sequence,_=self.recurrent(value);return self.head(sequence[:,-1,:])
    model=Network();optimizer=torch.optim.Adam(model.parameters(),lr=cfg['learning_rate']);loss_fn=torch.nn.MSELoss();model.train()
    for _ in range(cfg['epochs']):
        optimizer.zero_grad();loss=loss_fn(model(x),y)
        if not torch.isfinite(loss):raise ValueError('Non-finite LSTM loss')
        loss.backward();optimizer.step()
    model.eval();predictions=[]
    with torch.no_grad():
        for day in future:
            predicted=float(model(torch.from_numpy(history[-lookback:]).unsqueeze(0)).item());predictions.append(predicted*scale+mean)
            history=np.vstack([history,features(pd.DatetimeIndex([day]),np.array([predicted]))])
    params={'mean_log_training_only':mean,'std_log_training_only':scale,'training_windows':len(y),'last_target_date':str(train.index[-1].date()),'epochs':cfg['epochs'],'final_training_loss':float(loss.item()),'feature_columns':['scaled_log_units',*[f'weekday_{n}' for n in range(7)],*calendar(train.index,protocol).columns],'tensors':{k:v.detach().cpu().numpy().tolist() for k,v in model.state_dict().items()}}
    return np.asarray(predictions),params,{'library':'torch','version':torch.__version__,'device':'cpu','threads':torch.get_num_threads(),'architecture':'torch.nn.LSTM + Linear; recursive point forecast'}


def fit_predict(engine,train,future,protocol,artifact_dir):
    validate(train,future,protocol)
    implementations={'arima':arima,'prophet':prophet_model,'lstm':lstm}
    if engine not in implementations:raise ValueError('Unknown engine; no fallback substitution')
    np.random.seed(protocol['seed'])
    with warnings.catch_warnings(record=True) as observed:
        warnings.simplefilter('always');log_prediction,params,library=implementations[engine](train,future,protocol)
    if len(log_prediction)!=len(future) or not np.isfinite(log_prediction).all():raise ValueError('Invalid model forecast')
    with np.errstate(over='raise',invalid='raise'):prediction=np.expm1(log_prediction)
    if not np.isfinite(prediction).all():raise ValueError('Non-finite inverse forecast')
    clipped=int((prediction<0).sum());prediction=np.maximum(prediction,0)
    artifact_dir.mkdir(parents=True,exist_ok=False);state=canonical(params);(artifact_dir/'fit-state.json').write_text(state+'\n')
    metadata=dict(engine=engine,library=library,training_start=str(train.index[0].date()),training_end=str(train.index[-1].date()),training_rows=len(train),training_sha256=training_digest(train),forecast_start=str(future[0].date()),forecast_end=str(future[-1].date()),seed=protocol['seed'],state_sha256=hashlib.sha256(state.encode()).hexdigest(),state_artifact=str(artifact_dir/'fit-state.json'),negative_point_estimates_clipped=clipped,warnings=[{'category':w.category.__name__,'message':str(w.message)} for w in observed],prediction_intervals=None,interval_reason='not_calibrated_in_this_benchmark')
    metadata['model_version']=hashlib.sha256(canonical({'engine':engine,'library':library,'protocol':protocol,'training_sha256':metadata['training_sha256'],'state_sha256':metadata['state_sha256'],'implementation_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}).encode()).hexdigest()
    if 'event_calendar' in protocol:metadata['event_calendar']=protocol['event_calendar']
    return prediction,metadata
