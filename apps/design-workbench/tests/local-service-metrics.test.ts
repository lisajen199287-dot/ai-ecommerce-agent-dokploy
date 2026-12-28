import test from 'node:test';
import assert from 'node:assert/strict';
import {restoreMetricDraft,metricDefinitionMatches,metricQuery,type MetricDefinition} from '../src/local-service-metrics.ts';
const ref=(id:string)=>({id,revision:1,sha256:'a'.repeat(64)});
const definition:MetricDefinition={version:ref('D'),name:'fixed',mode:'native',connection_ids:['A','B'],observation_snapshot:null,context_versions:[ref('C')]};
test('metric draft restoration filters fields and keeps confirmations unset',()=>{const d=restoreMetricDraft(JSON.stringify({connections:['A','A',null],report:'R',sourceConfirm:true,queryConfirm:true}));assert.deepEqual(d.connections,['A']);assert.equal(d.report,'R');assert.equal('sourceConfirm' in d,false);assert.equal('queryConfirm' in d,false);assert.equal(restoreMetricDraft('bad').definition,'');});
test('metric query uses the fixed definition and explicit selected instances',()=>{const d={...restoreMetricDraft(null),connections:['B']};const p=metricQuery(d,definition);assert.deepEqual(p.connection_ids,['B']);assert.equal(p.definition_version.id,'D');assert.equal(p.window.start,d.start);assert.equal(p.calculation_mode,'evaluation');assert.equal(p.purpose,'analytics');});
test('changed source mode or out-of-definition connection cannot silently query',()=>{const d={...restoreMetricDraft(null),connections:['OTHER']};assert.equal(metricDefinitionMatches(d,definition),false);assert.throws(()=>metricQuery(d,definition));assert.equal(metricDefinitionMatches({...d,connections:['A'],mode:'declared_fixture'},definition),false);});
