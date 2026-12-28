import { test } from 'node:test';
import assert from 'node:assert/strict';
import { forecastInput, forecastMetric, mergeForecastJobs, newerForecastSetup, parseForecastLedger, type ForecastSetup, type ForecastLedger } from '../src/local-forecast.ts';
import type { Job } from '../src/local-api.ts';

const setup = { input: { engines:['arima','prophet','lstm'] }, cutoffs:['2011-09-30','2011-10-31'], horizons:[7,28] } as ForecastSetup;
test('public forecast uses a strictly subsequent UTC date index without modifying its fixed inputs',()=>{
  const input=forecastInput(setup,'2011-10-31',28);
  assert.equal(input.holdout_start,'2011-11-01T00:00:00+00:00');assert.equal(input.training_end,'2011-10-31T00:00:00+00:00');assert.equal(input.horizon_steps,28);
  assert.equal(setup.input.training_end,undefined);assert.deepEqual(input.engines,['arima','prophet','lstm']);
});
test('unsupported windows and cutoff values do not become an arbitrary model run',()=>{
  assert.throws(()=>forecastInput(setup,'2026-10-30',7));assert.throws(()=>forecastInput(setup,'2011-10-31',365));
});
test('unknown zero denominator and a real zero error remain distinguishable',()=>{
  assert.equal(forecastMetric('WAPE',null),'不适用（分母为0）');assert.equal(forecastMetric('WAPE',0),'0.00%');assert.equal(forecastMetric('MAE',1.234),'1.23');
});
test('late task responses cannot reduce the known revision or remove older loaded jobs',()=>{
  const job=(id:string,revision:number,state:string,created_at:string)=>({id,revision,state,created_at}) as Job;
  const result=mergeForecastJobs([job('a',4,'succeeded','2'),job('b',1,'failed','1')],[job('a',2,'running','2')]);
  assert.deepEqual(result.map(j=>[j.id,j.state]),[['a','succeeded'],['b','failed']]);
});
test('a late setup response cannot restore the old event calendar for a new forecast',()=>{
  const newer={...setup,calendar:{sequence:3}} as ForecastSetup,older={...setup,calendar:{sequence:2}} as ForecastSetup;
  assert.equal(newerForecastSetup(newer,older),newer);assert.equal(newerForecastSetup(older,newer),newer);
});
const ledger=()=>({profile:'uci-daily-backtest-v1',input:{horizon_steps:1},engines:['arima','prophet','lstm'].map(engine=>({engine,points:[{date:'2011-11-01',estimate:2,actual:1,baseline:1}]}))}) as ForecastLedger;
test('the report must contain all three unique named engines and complete finite points',()=>{
  assert.equal(parseForecastLedger(ledger()).engines.length,3);
  const p=ledger();p.engines[1].engine='arima';assert.throws(()=>parseForecastLedger(p));
  const q=ledger();q.engines[0].points[0].estimate=Infinity;assert.throws(()=>parseForecastLedger(q));
  const r=ledger();r.engines[0].points=[];assert.throws(()=>parseForecastLedger(r));
});
