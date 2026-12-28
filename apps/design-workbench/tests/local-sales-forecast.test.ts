import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseSalesLedger,salesDraft,type SalesLedger} from '../src/local-sales-forecast.ts';

function ledger(){return {profile:'sales-period-future-v1',input:{horizon_steps:1},setup:{future_dates:['2026-10-31'],backtest_periods:1},engines:['arima','prophet','lstm'].map(engine=>({engine,metrics:{MAE:1,RMSE:1,WAPE:null,MASE:null},baseline_metrics:{MAE:2,RMSE:2,WAPE:null,MASE:null},backtest:{model_version:{id:engine+'-evaluation'},metadata:{training_end:'2026-10-01'},points:[{date:'2026-10-02',estimate:1,actual:0,baseline:2}]},future:{model_version:{id:engine+'-future'},metadata:{training_end:'2026-10-29'},points:[{date:'2026-10-31',estimate:0}]}}))} as SalesLedger;}
test('future estimates retain legitimate zero and absent actual without pretending future evidence exists',()=>{
  const value=parseSalesLedger(ledger());assert.equal(value.engines[0].future.points[0].estimate,0);assert.equal(value.engines[0].future.points[0].actual,undefined);assert.equal(value.engines[0].metrics.WAPE,null);
});
test('future and independent evaluation must have distinct versions and training cutoffs',()=>{
  for(const corrupt of [(v:SalesLedger)=>v.engines[0].future.model_version.id=v.engines[0].backtest.model_version.id,(v:SalesLedger)=>v.engines[0].future.metadata.training_end='2026-10-01',(v:SalesLedger)=>v.engines[2].engine='arima']){const value=ledger();corrupt(value);assert.throws(()=>parseSalesLedger(value));}
});
test('future dates, finite estimates, observed holdout and error completeness are checked together',()=>{
  for(const corrupt of [(v:SalesLedger)=>v.engines[0].future.points[0].actual=0,(v:SalesLedger)=>v.engines[0].future.points[0].estimate=Infinity,(v:SalesLedger)=>v.engines[0].future.points[0].date='2026-10-30',(v:SalesLedger)=>delete v.engines[0].backtest.points[0].actual,(v:SalesLedger)=>delete v.engines[0].metrics.MAE]){const value=ledger();corrupt(value);assert.throws(()=>parseSalesLedger(value));}
});
test('draft restoration validates ranges and never restores training or execution confirmation',()=>{
  const value=salesDraft(JSON.stringify({name:'未提交销量',grain:'month',horizon:366,confirmed:true,trainingConsent:true,headers:['date','units'],time_zone:'Asia/Shanghai'}));assert.equal(value.name,'未提交销量');assert.equal(value.grain,'month');assert.equal(value.horizon,7);assert.equal('confirmed' in value,false);assert.equal('trainingConsent' in value,false);assert.deepEqual(salesDraft('broken'),salesDraft(null));
});
