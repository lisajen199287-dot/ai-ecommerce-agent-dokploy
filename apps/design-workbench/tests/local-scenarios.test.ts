import test from 'node:test';
import assert from 'node:assert/strict';
import {freshScenarioDraft,restoreScenarioDraft,scenarioDefinition,scenarioEventsPayload,scenarioEvaluationSubmission} from '../src/local-scenarios.ts';

test('场景提交未知时保留原核对时刻和幂等键，换依据才新建提交',()=>{
 const basis={rule_version:{id:'r'},profile_version:{id:'p'},purpose:'analytics'};
 const old=scenarioEvaluationSubmission(null,basis,'2026-10-31T01:00:00Z','first');
 assert.deepEqual(scenarioEvaluationSubmission(old,{...basis},'2026-10-31T02:00:00Z','second'),old);
 const changed=scenarioEvaluationSubmission(old,{...basis,profile_version:{id:'p2'}},'2026-10-31T02:00:00Z','third');
 assert.equal(changed.key,'third');assert.equal(JSON.parse(changed.body).observed_at,'2026-10-31T02:00:00Z');
});
test('事件保留文字身份和原空白，缺少观察明确为null',()=>{
 const d=freshScenarioDraft('2026-10-31T01:00:00Z');d.namespace='fictional';
 d.events[0]={...d.events[0],identity:['0001',' 900719925474099312345 '],at:'',country:'',context:'',product:''};
 const p=scenarioEventsPayload(d,{id:'a',revision:1,sha256:'a'.repeat(64)});
 assert.deepEqual(p.events[0].consumer_identity,['0001',' 900719925474099312345 ']);
 assert.equal(p.events[0].occurred_at,null);assert.equal(p.events[0].country,null);assert.equal(p.events[0].context,null);
 assert.equal(p.declaration,'fictional_local_analysis');
});
test('草稿恢复只取有界字段，不恢复用途确认和注入对象',()=>{
 const d=freshScenarioDraft('2026-10-31T01:00:00Z');d.profileId='kept';
 const r=restoreScenarioDraft(JSON.stringify({...d,confirmation:true,authority:{id:'injected'}}));
 assert.equal(r.profileId,'kept');assert.equal('confirmation'in r,false);assert.equal('authority'in r,false);
 const bad=restoreScenarioDraft(JSON.stringify({...d,events:[{...d.events[0],identity:[7]}]}));
 assert.equal(bad.profileId,'');assert.deepEqual(bad.events[0].identity,['']);
});
test('画像条件不补值，启用后保留精确文字阈值和未知口径',()=>{
 const d=freshScenarioDraft('2026-10-31T01:00:00Z');assert.equal(scenarioDefinition(d,[]).profile_rules,null);
 d.filterProfiles=true;d.conditions.groups[0].conditions[0]={field:'amount',operator:'gte',valueText:'900719925474099312345.001',negated:false};
 const p=scenarioDefinition(d,[{id:'amount',label:'观察值',type:'decimal'}]);
 assert.equal(p.profile_rules?.groups[0].conditions[0].value,'900719925474099312345.001');assert.equal(p.profile_rules?.missing,'unknown');
 assert.equal(p.content_origin,'operator_declared_fictional');assert.equal(p.daily_start,null);
});
test('时效和频控拒绝非整数或超限，不悄悄取整',()=>{
 for(const value of ['-1','1.5','Infinity','2592001']){const d=freshScenarioDraft();d.cooldown=value;assert.throws(()=>scenarioDefinition(d,[]));}
 const d=freshScenarioDraft();d.cooldown='0';assert.equal(scenarioDefinition(d,[]).cooldown_seconds,0);
});
test('事件必填和规则编辑错误保留输入提示状态，不能冒充服务断线',()=>{
 const d=freshScenarioDraft();
 const inputError=(error:unknown)=>error instanceof Error&&(error as Error&{status?:number}).status===422&&!!error.message;
 assert.throws(()=>scenarioEventsPayload(d,{id:'a',revision:1,sha256:'a'.repeat(64)}),inputError);
 d.cooldown='1.5';assert.throws(()=>scenarioDefinition(d,[]),inputError);
 d.cooldown='600';d.filterProfiles=true;assert.throws(()=>scenarioDefinition(d,[]),inputError);
});

test('预测绑定明确商品和模型，字段或依据不完整时拒绝',()=>{
 const d=freshScenarioDraft();d.predictionMode='model';
 const fields=[{id:'preference',label:'历史偏好',type:'text' as const,sensitivity:'ordinary' as const}];
 assert.throws(()=>scenarioDefinition(d,fields));
 d.predictionProduct=JSON.stringify({id:'p',revision:1,sha256:'1'.repeat(64)});d.predictionNeed='户外饮水';d.products='source-product-0007';d.predictionFields='preference';d.predictionModelSha='2'.repeat(64);
 const p=scenarioDefinition(d,fields).demand_prediction!;
 assert.deepEqual(p.profile_fields,['preference']);assert.equal(p.product_version.id,'p');assert.equal(p.model_sha256,'2'.repeat(64));
 d.predictionFields='preference,preference';assert.throws(()=>scenarioDefinition(d,fields));
 d.predictionFields='unavailable';assert.throws(()=>scenarioDefinition(d,fields));
});

test('旧场景草稿保持观察模式，新预测版本跨刷新保留且不注入确认',()=>{
 const legacy:Record<string,unknown>={...freshScenarioDraft(),profileId:'kept'};
 for(const key of ['predictionMode','predictionProduct','predictionNeed','predictionFields','predictionModelSha'])delete legacy[key];
 const old=restoreScenarioDraft(JSON.stringify(legacy));assert.equal(old.profileId,'kept');assert.equal(old.predictionMode,'observed');
 const d={...freshScenarioDraft(),predictionMode:'model',predictionNeed:'户外饮水',predictionModelSha:'2'.repeat(64)};
 const saved=restoreScenarioDraft(JSON.stringify({...d,confirmation:true}));assert.equal(saved.predictionNeed,'户外饮水');assert.equal(saved.predictionModelSha,d.predictionModelSha);assert.equal('confirmation' in saved,false);
});
