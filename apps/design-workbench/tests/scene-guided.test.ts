import {test} from 'node:test';
import assert from 'node:assert/strict';
import {readCsv} from '../src/growth-model.ts';
import {
  newDraft,definition,fromRule,suggestion,exampleEvents,makeTemplate,parseTime,readEvents,problem,
  explanation,contextName,momentText,type Row,type Rule
} from '../src/scene-model.ts';

const now=Date.parse('2026-12-10T16:04:00Z');
const draft={...newDraft(now),product:'轻量折叠露营桌',sku:'DESK-01'};
const ad={...draft,...suggestion(draft)};
const people=['0001','0002','0003','0004','0005'].map(v=>[v]);
const read=(csv:string)=>readEvents(readCsv(csv),['consumer_id'],['用户ID'],draft.zone,now);

test('加购示例覆盖即时、等待、已付款、地区不合和超时',()=>{
  const actions=exampleEvents(draft,people,now);
  assert.deepEqual(actions.map(r=>r.consumer_identity[0]),['0001','0002','0002','0003','0004','0005']);
  assert.equal(new Set(actions.map(r=>r.event_id)).size,6);
  assert.equal(actions[2].context,'paid');
  assert.equal(actions[3].country,'US');
  assert.deepEqual(actions.map(r=>(now-Date.parse(r.occurred_at!))/60000),[20,20,1,20,130,0]);
  assert.equal(definition(ad).scene.delay_seconds,900);
  assert.equal(definition(ad).maximum_event_age_seconds,7200);
  assert.equal(definition(ad).cooldown_seconds,86400);
});
test('导出的行为模板支持多列会员标识、前导零、逗号和长数字',()=>{
  const multi=[['0001','a,b'],['123456789012345678','y']];
  const d={...ad,sku:'00015',place:'杭州,商场'};
  const csv=makeTemplate(['用户ID','店铺'],d,multi);
  const result=readEvents(readCsv(csv),['id','store'],['用户ID','店铺'],d.zone,now);
  assert.deepEqual(result[0].consumer_identity,multi[0]);
  assert.deepEqual(result[1].consumer_identity,multi[1]);
  assert.equal(result[0].product_id,'00015');
  assert.equal(result[0].place,'杭州,商场');
  assert.equal(result[2].context,'paid');
});
test('中文和英文行为列都支持，错误带具体行号且拒绝未来日期',()=>{
  const header='事件编号,会员ID,发生时间,国家,地点,行为,商品编号\n';
  const line='a,U1,20分钟前,中国,杭州,加购未付款,DESK-01\n';
  const valid=read(header+line);
  assert.equal(valid[0].country,'CN');
  assert.equal(valid[0].context,'cart_abandoned');
  assert.deepEqual(valid,read('event_id,consumer_id,occurred_at,country,place,context,product_id\n'+line));
  assert.throws(()=>read(header+line+line.replace('20分钟前','2027-01-01 08:00')),/第 3 行.*晚于/);
  assert.throws(()=>read(header+line.replace('中国','123')),/第 2 行.*两位/);
  assert.throws(()=>read(header.replace('行为','x')+line),/情境/);
  assert.throws(()=>read(header+line.repeat(501)),/500/);
});
test('跨午夜与结束日按所选时区还原，夏令时不猜测重复或不存在的时刻',()=>{
  const d={...ad,zone:'America/New_York',hours:true,from:'22:00',to:'02:00',days:[5]};
  const def=definition(d);
  assert.equal(def.daily_end,'02:00');
  assert.equal(def.start,'2026-12-10T05:00:00.000Z');
  assert.equal(def.end,'2027-01-09T05:00:00.000Z');
  assert.deepEqual(definition(fromRule({name:'周五晚间',definition:def} as Rule)),def);
  assert.throws(()=>parseTime('2026-03-08 02:10',d.zone),/不存在/);
  assert.throws(()=>parseTime('2026-11-01 01:30',d.zone),/歧义/);
  assert.equal(parseTime('2026-11-01T01:30:00-04:00',d.zone),'2026-11-01T05:30:00.000Z');
  assert.throws(()=>parseTime('2026-02-29 10:30','UTC'),/无效/);
  assert.equal(momentText('bad',d.zone),'时间未知');
});
test('自定义情境须有预判需求，不能把停止提醒的行为当作触发条件',()=>{
  const custom={...ad,kind:'custom' as const,custom:'准备周末露营',need:'寻找便携装备'};
  const rule=definition(custom);
  assert.equal(rule.scene.need,custom.need);
  assert.deepEqual(rule.contexts,[custom.custom]);
  for(const value of ['paid','已付款','退订','移出购物车'])assert.match(problem({...custom,custom:value}),/停止提醒/);
  assert.match(problem({...custom,need:''}),/预判/);
  assert.match(problem({...ad,life:ad.delay}),/短于/);
  assert.equal(contextName('constructor'),'constructor');
});
test('有效期仅 1 分钟时下载的首行仍可触发，等待时间不能超过有效期',()=>{
  const d={...ad,kind:'rain' as const,life:'1',delay:'0',place:'杭州'};
  const row=read(makeTemplate(['用户ID'],d,people))[0];
  assert.equal(row.occurred_at,new Date(now).toISOString());
  assert.equal(row.context,'rain_commute');
  assert.equal(row.place,d.place);
  assert.match(suggestion(d).headline,/雨天/);
});
test('不推送原因区分付款、退订、等待和会员不符',()=>{
  const row={disposition:'excluded',event:{context:'cart_abandoned',product_id:'DESK-01'},gates:{
    time:{value:true},space:{value:true},profile:{value:true},interest:{value:false,reason:'paid'}
  }} as unknown as Row;
  const def=definition(ad);
  assert.equal(explanation(row,def),'后续状态为已付款');
  assert.equal(explanation({...row,event:{...row.event,context:'opt_out'}},def),'退订，停止提醒');
  assert.match(explanation({...row,disposition:'queued'},def),/等待/);
  assert.match(explanation({...row,gates:{...row.gates,profile:{value:false,reason:'profile_not_observed'}}},def),/找不到会员画像/);
});
