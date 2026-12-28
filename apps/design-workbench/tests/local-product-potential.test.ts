import assert from 'node:assert/strict';
import {test} from 'node:test';
import {potentialCsvDefinition,potentialSample,potentialPolicyPayload,restorePotentialPending,potentialReason} from '../src/local-product-potential.ts';
const w='11111111-1111-4111-8111-111111111111',key='22222222-2222-4222-8222-222222222222';
const form={category:'虚构品类',segment:'0001',window:{start:'2026-10-24T00:00:00+08:00',end:'2026-10-31T00:00:00+08:00',market:'LOCAL-TEST',time_zone:'Asia/Shanghai'}};
test('三类CSV保留原文列与显式角色；前期只有趋势且等长连续',()=>{
 for(const role of ['trend','competition','supply']as const){const text=potentialSample(role,form);const p=potentialCsvDefinition(text);assert.equal(p.dataset_kind,'source_document');assert.equal(p.fields.length,15);assert.equal(p.fields.find(v=>v.target.id==='value')!.target.type,'text');assert.ok(text.includes('"0001"'));}
 assert.ok(potentialSample('trend',form).includes('2026-10-16T16:00:00.000Z'));
});
test('评分CSV拒绝误表头、重复原始行及超500条；不静默裁剪',()=>{
 const text=potentialSample('supply',form);assert.throws(()=>potentialCsvDefinition(text.replace('record_id',' record_id')));const row=text.trimEnd().split('\n')[1];assert.throws(()=>potentialCsvDefinition(text+row+'\n'));assert.throws(()=>potentialCsvDefinition(text+Array.from({length:500},(_,i)=>row.replace('supply-0001','row-'+i)).join('\n')));
});
test('四维权重和数值边界明确，至多30位商品数不转为浮点',()=>{
 const p={name:'明确虚构规则',weights:{trend:25,competition:25,supply:25,cost:25},listing_cap:'900719925474099300000000000001',lead_days_cap:'28',margin_target_percent:'25',maximum_age_seconds:86400,active:true};
 assert.equal(potentialPolicyPayload(p,null,true).listing_cap,p.listing_cap);assert.throws(()=>potentialPolicyPayload({...p,weights:{...p.weights,cost:26}},null,true));assert.throws(()=>potentialPolicyPayload(p,null,false));assert.throws(()=>potentialPolicyPayload({...p,lead_days_cap:'731'},null,true));
});
test('未知提交只恢复当前空间的原操作，不接受跨空间/任意URL或无效JSON',()=>{
 const p={kind:'score',path:'/v1/workspaces/'+w+'/product-potential:score',body:'{}',key};assert.deepEqual(restorePotentialPending(JSON.stringify(p),w),p);
 for(const change of [{path:'https://untrusted.example/post'},{body:'null'},{key:'broken'},{path:p.path.replace(w,key)}])assert.equal(restorePotentialPending(JSON.stringify({...p,...change}),w),null);
 assert.equal(restorePotentialPending(JSON.stringify({...p,kind:'policy',path:'/local/workspaces/'+w+'/product-potential/policies/'+key}),w)?.kind,'policy');
});
test('原始缺口在页面显示具体中文原因，不把缺失写作0',()=>{assert.equal(potentialReason('trend:zero_previous_baseline'),'趋势搜索量：前期为0，无法计算增长率');assert.ok(potentialReason('competition:duplicate_whole_window_observations').includes('未相加'));});
