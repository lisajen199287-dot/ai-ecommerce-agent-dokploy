export type BenchmarkEngine='arima'|'prophet'|'lstm';
export type BenchmarkPoint={date:string;actual:number;predicted:number;baseline:number};
export type BenchmarkMetrics={MAE:number;RMSE:number;WAPE:number|null;WAPE_reason:string|null;weekly_MASE:number|null;MASE_reason:string|null};
export type BenchmarkRun={engine:BenchmarkEngine;cutoff:string;training_start:string;training_rows:number;library:string;library_version:string;model_version:string;state_sha256:string;training_sha256:string;metrics:Record<'7'|'28',BenchmarkMetrics>;baseline_metrics:Record<'7'|'28',BenchmarkMetrics>;negative_clipped_in_full_28:number;points:BenchmarkPoint[]};
export type BenchmarkSnapshot={schema_version:1;kind:'public_historical_benchmark';interval_status:'not_calibrated';source:{name:string;url:string;doi:string;license:string;attribution:string;published_year:number;first_day:string;last_day:string;days:number;included_rows:number;zero_record_days:number;metric:string;category:string;events:string;date_meaning:string};protocol_sha256:string;seed:number;source_lock_sha256:Record<string,string>;runs:BenchmarkRun[]};
export type BenchmarkSelection={cutoff:string;engine:BenchmarkEngine;horizon:7|28;point:number};
export const initialBenchmarkSelection:BenchmarkSelection={cutoff:'2011-10-31',engine:'arima',horizon:28,point:0};
export const benchmarkNames:Record<BenchmarkEngine,string>={arima:'ARIMA',prophet:'Prophet',lstm:'LSTM'};
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const finite=(v:unknown):v is number=>typeof v==='number'&&Number.isFinite(v)&&v>=0;
const integer=(v:unknown):v is number=>finite(v)&&Number.isSafeInteger(v);
const text=(v:unknown):v is string=>typeof v==='string'&&v.length>0&&v.length<=1000;
const digest=(v:unknown)=>typeof v==='string'&&/^[a-f0-9]{64}$/.test(v);
const near=(a:number,b:number)=>Math.abs(a-b)<=1e-8*Math.max(1,Math.abs(a),Math.abs(b));
function frozen<T>(value:T):T {if(value&&typeof value==='object'){for(const child of Object.values(value))frozen(child);Object.freeze(value);}return value;}
export function benchmarkDay(value:unknown):number|null {if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value))return null;const n=Date.parse(value+'T00:00:00Z');return Number.isFinite(n)&&new Date(n).toISOString().slice(0,10)===value?n/86400000:null;}
function pointMetrics(points:BenchmarkPoint[],field:'predicted'|'baseline') {const errors=points.map(p=>Math.abs(p.actual-p[field])),total=points.reduce((n,p)=>n+p.actual,0);return {MAE:errors.reduce((a,b)=>a+b,0)/points.length,RMSE:Math.sqrt(points.reduce((n,p)=>n+(p.actual-p[field])**2,0)/points.length),WAPE:total?errors.reduce((a,b)=>a+b,0)/total:null};}
function validMetrics(value:unknown,points:BenchmarkPoint[],field:'predicted'|'baseline'):value is BenchmarkMetrics {if(!object(value)||!finite(value.MAE)||!finite(value.RMSE)||value.WAPE!==null&&!finite(value.WAPE)||value.weekly_MASE!==null&&!finite(value.weekly_MASE))return false;const m=pointMetrics(points,field);return near(m.MAE,value.MAE)&&near(m.RMSE,value.RMSE)&&(m.WAPE===null?value.WAPE===null&&value.WAPE_reason==='zero_actual_denominator':value.WAPE!==null&&near(m.WAPE,value.WAPE as number)&&value.WAPE_reason===null)&&(value.weekly_MASE===null?typeof value.MASE_reason==='string':value.MASE_reason===null);}
export function parseBenchmarkSnapshot(input:unknown):{snapshot:BenchmarkSnapshot|null;error:string|null}{
 const fail=()=>({snapshot:null,error:'公开回测快照结构或指标不一致，数值未显示；原方案保留。'});
 if(!object(input)||input.schema_version!==1||input.kind!=='public_historical_benchmark'||input.interval_status!=='not_calibrated'||!object(input.source)||!digest(input.protocol_sha256)||!integer(input.seed)||!object(input.source_lock_sha256)||Object.keys(input.source_lock_sha256).length!==4||!Object.values(input.source_lock_sha256).every(digest)||!Array.isArray(input.runs)||input.runs.length!==6)return fail();
 const s=input.source,first=benchmarkDay(s.first_day),last=benchmarkDay(s.last_day);
 if(s.name!=='UCI Online Retail'||s.url!=='https://archive.ics.uci.edu/dataset/352/online+retail'||s.license!=='CC BY 4.0'||s.doi!=='10.24432/C5BW33'||s.published_year!==2015||!['attribution','metric','category','events','date_meaning'].every(k=>text(s[k]))||first===null||last===null||last-first+1!==s.days||!integer(s.included_rows)||!integer(s.zero_record_days)||s.zero_record_days>(s.days as number))return fail();
 const keys=new Set<string>(),references=new Map<string,BenchmarkPoint[]>();
 for(const value of input.runs){
  if(!object(value)||!['arima','prophet','lstm'].includes(value.engine as string)||typeof value.cutoff!=='string'||!text(value.library_version)||!digest(value.model_version)||!digest(value.state_sha256)||!digest(value.training_sha256)||!integer(value.training_rows)||!integer(value.negative_clipped_in_full_28)||value.negative_clipped_in_full_28>28||!Array.isArray(value.points)||value.points.length!==28||!object(value.metrics)||!object(value.baseline_metrics))return fail();
  const engine=value.engine as BenchmarkEngine,cutoff=benchmarkDay(value.cutoff);if(value.library!=={arima:'statsmodels',prophet:'prophet',lstm:'torch'}[engine]||value.training_start!==s.first_day||cutoff===null||cutoff-first+1!==value.training_rows||value.training_rows<56||cutoff+28>last)return fail();
  const key=value.cutoff+':'+engine;if(keys.has(key))return fail();keys.add(key);
  for(const [i,p] of value.points.entries())if(!object(p)||benchmarkDay(p.date)!==cutoff+i+1||!finite(p.actual)||!finite(p.predicted)||!finite(p.baseline))return fail();
  const points=value.points as BenchmarkPoint[],reference=references.get(value.cutoff);if(reference&&points.some((p,i)=>p.date!==reference[i].date||p.actual!==reference[i].actual||p.baseline!==reference[i].baseline))return fail();references.set(value.cutoff,points);
  for(const n of [7,28] as const)if(!validMetrics(value.metrics[n],points.slice(0,n),'predicted')||!validMetrics(value.baseline_metrics[n],points.slice(0,n),'baseline'))return fail();
 }
 if(references.size!==2||[...references.keys()].some(cutoff=>['arima','prophet','lstm'].some(engine=>!keys.has(cutoff+':'+engine))))return fail();
 return {snapshot:frozen(structuredClone(input)) as BenchmarkSnapshot,error:null};
}
export function benchmarkView(snapshot:BenchmarkSnapshot,selection:BenchmarkSelection,access:'allowed'|'denied'|'unavailable') {
 if(access!=='allowed'||![7,28].includes(selection.horizon)||!Number.isInteger(selection.point)||selection.point<0||selection.point>=selection.horizon)return null;
 const run=snapshot.runs.find(r=>r.cutoff===selection.cutoff&&r.engine===selection.engine);if(!run)return null;
 const points=run.points.slice(0,selection.horizon),metrics=run.metrics[selection.horizon],baseline=run.baseline_metrics[selection.horizon];
 return {run,points,focused:points[selection.point],metrics,baseline,peers:snapshot.runs.filter(r=>r.cutoff===selection.cutoff),cutoffs:[...new Set(snapshot.runs.map(r=>r.cutoff))].sort(),comparison:metrics.WAPE===null||baseline.WAPE===null?'unknown' as const:near(metrics.WAPE,baseline.WAPE)?'equal' as const:metrics.WAPE>baseline.WAPE?'higher' as const:'lower' as const};
}
export function changeBenchmarkSelection(snapshot:BenchmarkSnapshot,current:BenchmarkSelection,patch:Partial<BenchmarkSelection>):BenchmarkSelection {
 const next={...current,...patch};if(patch.cutoff!==undefined&&patch.cutoff!==current.cutoff)next.point=0;else if(patch.point===undefined)next.point=Math.min(current.point,next.horizon-1);
 return benchmarkView(snapshot,next,'allowed')?next:current;
}
