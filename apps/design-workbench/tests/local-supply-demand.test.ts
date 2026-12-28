import {test} from 'node:test';import assert from 'node:assert/strict';
import {supplyCsvDefinition,supplySample,supplyMapping,supplyAlgorithmPayload,restoreSupplyPending} from '../src/local-supply-demand.ts';
const w='28dd8635-d76b-43bc-b0a9-fad86f971c03',id='faf1c3cf-39e3-4f71-900f-80378e081c34';
const window={start:'2026-10-01T00:00:00Z',end:'2026-10-08T00:00:00Z',market:'LOCAL-TEST',time_zone:'UTC'};
test('explicit CSV mapping preserves source counts, IDs and timestamps, never guesses other headers',()=>{
 const csv=supplySample('demand',window,'fictional');const p=supplyCsvDefinition(csv);assert.equal(p.dataset_kind,'source_document');assert.deepEqual(p.identity_fields,['record_id']);assert.equal(p.fields.find(f=>f.source_field==='count')?.target.type,'text');assert.equal(p.fields.find(f=>f.source_field==='observed_at')?.target.type,'text');
 assert.throws(()=>supplyCsvDefinition('id,count\n1,20\n'),/表头/);
 const duplicate=csv.split('\n');duplicate[2]=duplicate[2].replace('"demand-1"','"demand-0"');assert.throws(()=>supplyCsvDefinition(duplicate.join('\n')),/不重复/);
});
test('canonical mapping uses exact field or label, unknown fields remain unresolved',()=>{
 const map=supplyMapping({version:{id,revision:1,sha256:'a'.repeat(64)},name:'输入',fields:[{id:'field_1',label:'segment',type:'identifier'},{id:'count',label:'任意标题',type:'integer'}],state:'ready',records:2,origin:'unverified_upload'});
 assert.equal(map.segment,'field_1');assert.equal(map.count,'count');assert.equal(map.coverage,'');
});
test('thresholds retain arbitrary integer precision and require current assumptions',()=>{
 const fields=supplyCsvDefinition(supplySample('supply',window,'fictional')).fields.map(f=>({id:f.target.id,label:f.target.label,type:f.target.type}));const mapping=supplyMapping({version:{id,revision:1,sha256:'a'.repeat(64)},name:'x',fields,state:'ready',records:3,origin:'fictional'});
 const d={name:'规则',category:'fictional',demand_fields:mapping,supply_fields:mapping,minimum_searches:'900719925474099300000',maximum_listings:'100',maximum_age_seconds:86400,active:true};assert.equal(supplyAlgorithmPayload(d,null,true).minimum_searches,d.minimum_searches);assert.throws(()=>supplyAlgorithmPayload(d,null,false),/核对/);assert.throws(()=>supplyAlgorithmPayload({...d,maximum_listings:'0'},null,true),/阈值/);
});
test('pending recovery binds exact action path and workspace; saved source recipe stays original',()=>{
 const p={kind:'import',path:'/v1/workspaces/'+w+'/datasets',body:JSON.stringify({name:'中文😀.csv',text:supplySample('demand',window,'fictional')}),key:id};assert.deepEqual(restoreSupplyPending(JSON.stringify(p),w),p);assert.equal(restoreSupplyPending(JSON.stringify(p),'other'),null);assert.equal(restoreSupplyPending(JSON.stringify({...p,kind:'analysis'}),w),null);assert.equal(restoreSupplyPending(JSON.stringify({...p,path:p.path+'/extra'}),w),null);
});
test('typed import rejects malformed count, normalized headers and invalid dates while retaining nanoseconds',()=>{
 const sample=supplySample('demand',window,'fictional');
 assert.throws(()=>supplyCsvDefinition(sample.replace('record_id,',' record_id,')),/表头/);
 assert.throws(()=>supplyCsvDefinition(sample.replace('"2000"','"2,000"')),/计数/);
 assert.throws(()=>supplyCsvDefinition(sample.replaceAll(window.start,'2026-02-30T00:00:00Z')),/绝对时刻/);
 assert.doesNotThrow(()=>supplyCsvDefinition(sample.replaceAll(window.start,'2026-10-01T00:00:00.000000001Z')));
 assert.throws(()=>supplyCsvDefinition(sample.replaceAll(window.start,'2026-10-01T00:00:00-00:00')),/绝对时刻/);
});
