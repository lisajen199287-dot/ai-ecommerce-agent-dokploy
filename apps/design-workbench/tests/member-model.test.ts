import test from 'node:test';
import assert from 'node:assert/strict';
import {autoLabel,customers,currencyWarning,describe,estimate,memberRoute,oneRule,sourceName,suggestions,validateRule,type CustomerData} from '../src/member-model.ts';
import {supportsObservedProfile} from '../src/local-audiences.ts';
import type {Snapshot} from '../src/local-api.ts';

const fields=[['id','用户ID','identifier'],['city','城市','text'],['level','会员等级','text'],['spent','累计消费','decimal'],['unit','币种','text']].map(([id,label,type])=>({id,label,type}));
function fixture():CustomerData{
  const values=[['U001','杭州','黄金会员','358.00','CNY'],['U002','上海','普通会员','120.00','CNY'],
    ['U003',null,'白银会员','255.00','CNY'],['U004','苏州','普通会员','88.00','CNY'],['U005','北京','白银会员','199.00','CNY']];
  return {snapshot:{fields} as Snapshot,keys:['id'],rows:values.map((row,i)=>({record_id:String(i),
    cells:fields.map((f,j)=>({field_id:f.id,cell:{state:row[j]==null?'unknown':'known',type:f.type,value:row[j]}}))}))};
}
test('the five-member import gives four explainable tags with overlapping memberships',()=>{
  const data=fixture(),people=customers(data),rules=suggestions(data);
  assert.deepEqual(rules.map(r=>[r.label,estimate(r,people,fields).length]),[['黄金会员',1],['普通会员',2],['白银会员',2],['累计消费满 200 元',2]]);
  assert.deepEqual(estimate(rules[3],people,fields).map(p=>p.id),['U001','U003']);
  assert.equal(describe(rules[3],fields),'累计消费 至少 200');
  for(const r of rules)assert.equal(autoLabel(r,fields,people),r.label);
  rules[3].conditions.groups[0].conditions[0].value='300';
  assert.equal(autoLabel(rules[3],fields,people),'累计消费满 300 元');
  assert.deepEqual(estimate(rules[3],people,fields).map(p=>p.id),['U001']);
});
test('a missing city cannot count as outside Hangzhou, and combined conditions follow the saved logic',()=>{
  const people=customers(fixture()),r=oneRule('test','其他城市','city','杭州');
  const group=r.conditions.groups[0];group.conditions[0].negated=true;
  assert.deepEqual(estimate(r,people,fields).map(p=>p.id),['U002','U004','U005']);
  group.conditions.push({field:'spent',value:'200',operator:'gte',negated:false});
  assert.equal(estimate(r,people,fields).length,0);
  group.combine='or';
  assert.equal(estimate(r,people,fields).length,5);
});
test('mixed currencies need a specific unit before comparing spend',()=>{
  const data=fixture();data.rows[0].cells[4].cell.value='USD';
  const people=customers(data),r=oneRule('test','消费门槛','spent','200','gte');
  assert.equal(suggestions(data).length,3);
  assert.match(currencyWarning(r,fields,people),/币种/);
  r.conditions.groups[0].conditions.push({field:'unit',value:'CNY',operator:'eq',negated:false});
  assert.equal(currencyWarning(r,fields,people),'');
  assert.deepEqual(estimate(r,people,fields).map(p=>p.id),['U003']);
});
test('preview does not round long numbers or strip identifier zeros and rejects invalid rules',()=>{
  const people=customers(fixture());
  people[0].values.id='001';people[0].values.spent='9007199254740993.01';
  assert.equal(estimate(oneRule('r','t','id','1'),people,fields).length,0);
  assert.equal(estimate(oneRule('r','t','id','001'),people,fields).length,1);
  assert.equal(estimate(oneRule('r','t','spent','9007199254740993.02','gte'),people,fields).length,0);
  assert.match(validateRule(oneRule('r','t','spent','2e3'),fields,[]),/数字/);
  assert.match(validateRule(oneRule('r','t','spent','1'),fields,[oneRule('s','t','city','北京')]),/已使用/);
});
test('the profile deep link carries source and space, old and new profile algorithms remain supported',()=>{
  assert.equal(memberRoute('a','b','result','c'),'#/ads/profiles?run=local&workspace=a&source=b&view=result&result=c');
  assert.equal(sourceName('订单.csv / 标准化 / 消费者标签 / 消费者画像'),'订单.csv');
  assert.ok(supportsObservedProfile('member-profile-v1'));
  assert.ok(supportsObservedProfile('typed-observed-profile-v2'));
  assert.ok(!supportsObservedProfile('other'));
});
