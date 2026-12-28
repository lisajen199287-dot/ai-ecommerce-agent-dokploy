import type { Version } from './local-api';
import type { ForecastInput, ForecastLedger } from './local-forecast';

export type SalesSource={version:Version;name:string;category:string;category_label?:string;first_day:string;last_day:string;day_count:number;time_zone:string;market:string;artifact_version:Version;origin:string};
export type SalesSetup={profile:string;mode:'future';source:SalesSource;input:ForecastInput & {as_of:string};future_dates:string[];future_training_end:string;excluded_periods:{start:string;end:string;reason:string;recorded_days:number}[];skipped_started_periods:string[];backtest_periods:number;training_periods:number;calendar_sequence:number;gaps:string[];runtime_enabled:boolean};
export type SalesPoint={date:string;estimate:number;actual?:number;baseline?:number};
type Fit={model_version:Version;points:SalesPoint[];metadata:{training_end:string;training_rows:number;training_sha256:string;state_sha256:string;library:{library:string;version:string};warnings:{message:string}[]}};
export type SalesLedger={profile:string;input:SalesSetup['input'];setup:SalesSetup;engines:{engine:string;backtest:Fit;future:Fit;metrics:Record<string,number|null>;baseline_metrics:Record<string,number|null>}[];gaps:string[];event_calendar?:ForecastLedger['event_calendar'];backtest_event_calendar?:ForecastLedger['event_calendar']};
export const grainNames:Record<string,string>={day:'日',week:'周',month:'月'};
export const salesLimits:Record<string,number>={day:365,week:365,month:365};
export const salesPeriodLabel=(day:string,grain:string)=>grain==='month'?day.slice(0,7)+'（整月）':grain==='week'?day+'起的一周':day+'（整日）';
export function parseSalesLedger(value:SalesLedger):SalesLedger {
  if(value.profile!=='sales-period-future-v1'||value.engines.length!==3||new Set(value.engines.map(v=>v.engine)).size!==3||!['arima','prophet','lstm'].every(k=>value.engines.some(e=>e.engine===k)))throw new Error('销量预测报告不完整，请重新读取任务。');
  for(const row of value.engines){
    if(row.future.model_version.id===row.backtest.model_version.id||row.future.metadata.training_end<=row.backtest.metadata.training_end)throw new Error('未来重训与独立回测版本不符。');
    if(row.future.points.length!==value.input.horizon_steps||row.future.points.some((p,i)=>p.date!==value.setup.future_dates[i]||!Number.isFinite(p.estimate)||p.estimate<0||p.actual!==undefined))throw new Error('未来预测日期或点估计不完整。');
    if(row.backtest.points.length!==value.setup.backtest_periods||row.backtest.points.some(p=>[p.estimate,p.actual,p.baseline].some(v=>typeof v!=='number'||!Number.isFinite(v)||v<0)))throw new Error('历史留出段缺少完整实测和基准。');
    for(const metrics of [row.metrics,row.baseline_metrics])if(['MAE','RMSE','WAPE','MASE'].some(key=>metrics[key]!==null&&(!Number.isFinite(metrics[key])||metrics[key]<0)))throw new Error('历史回测误差不完整。');
  }
  return value;
}

export type SalesDraft={artifact:Version|null;headers:string[];name:string;date_field:string;units_field:string;category_field:string;category:string;categories:string[];time_zone:string;market:string;source:string;grain:string;horizon:number};
export function salesDraft(raw:string|null):SalesDraft {
  const empty:SalesDraft={artifact:null,headers:[],name:'',date_field:'date',units_field:'units',category_field:'category',category:'',categories:[],time_zone:'Asia/Shanghai',market:'LOCAL-TEST',source:'',grain:'day',horizon:7};
  try{const value=JSON.parse(raw||'null');if(!value||typeof value!=='object')return empty;const result={...empty};for(const key of ['name','date_field','units_field','category_field','category','time_zone','market','source'] as const)if(typeof value[key]==='string')result[key]=value[key];if(['day','week','month'].includes(value.grain))result.grain=value.grain;if(Number.isInteger(value.horizon)&&value.horizon>=1&&value.horizon<=salesLimits[result.grain])result.horizon=value.horizon;for(const key of ['headers','categories'] as const)if(Array.isArray(value[key])&&value[key].every((v:unknown)=>typeof v==='string'))result[key]=value[key];if(value.artifact&&typeof value.artifact.id==='string'&&typeof value.artifact.sha256==='string'&&value.artifact.revision===1)result.artifact=value.artifact;return result;}catch{return empty;}
}
