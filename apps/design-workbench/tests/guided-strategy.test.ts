import {test} from 'node:test';
import assert from 'node:assert/strict';
import {flows,blank,sample,specs,ready,settingsProblem,dataProblem,toCSV,importSheet,printable,type Result} from '../src/guided-strategy.ts';
import {readCsv} from '../src/growth-model.ts';

for(const flow of flows){
  test(specs[flow].name+'支持从空白表单或独立示例开始，样例可导出并重读',()=>{
    const d=sample(flow,'2025-03-01');
    assert.equal(settingsProblem(d),'');
    assert.equal(dataProblem(d),'');
    if(flow==='winback')assert.equal(settingsProblem(blank(flow)),'');
    else assert.ok(settingsProblem(blank(flow)));
    assert.ok(dataProblem(blank(flow)));
    specs[flow].sheets.forEach(({columns,name},i)=>{
      const csv=toCSV({name,columns,rows:d.tables[i]});
      assert.deepEqual(importSheet(readCsv(csv),columns),d.tables[i]);
    });
  });
}

test('流失召回拦截无效日期和重叠阈值',()=>{
  const d=sample('winback');
  d.params.priority=d.params.idle;
  assert.match(settingsProblem(d),/重点召回/);
  d.tables[0][0][1]='2025-02-29';
  assert.match(dataProblem(d),/第 1 行/);
});
test('订单名称要与目标商品相同，缺列和超限拒绝导入',()=>{
  const d=sample('repurchase');
  d.product='其他商品';
  assert.match(dataProblem(d),/商品名称/);
  assert.throws(()=>importSheet(readCsv('用户ID\n001\n'),['用户ID','订单编号']),/订单编号/);
  assert.throws(()=>importSheet(readCsv('用户ID\n'+'001\n'.repeat(501)),['用户ID']),/500/);
});
test('广告预算与毛利率明确单位并保留金额精度',()=>{
  const d=sample('harvest');
  d.params.budget='0.005';
  assert.match(settingsProblem(d),/预算/);
  d.params.budget='125.77';
  d.params.margin='101';
  assert.match(settingsProblem(d),/毛利率/);
  d.params.margin='0.01';
  assert.equal(settingsProblem(d),'');
});
test('打印页面安全展示手动录入内容，CSV 显式保护会员编号',()=>{
  const d=sample('launch');
  d.product='<style>危险</style>';
  const rows=[['000123','=A1+1']];
  const s={columns:['用户ID','创意'],rows,name:'数据'};
  const html=printable({input:d,created_at:'today',report:{metrics:[],notes:[],actions:[],title:'<script>',tables:[s]}} as unknown as Result);
  assert.ok(html.includes('&lt;style&gt;'));
  assert.ok(!html.includes('<script>'));
  const csv=toCSV(s);
  assert.ok(csv.includes("'000123,'=A1+1"));
  assert.deepEqual(importSheet(readCsv(csv),s.columns),rows);
});

test('新创意无历史投放时可以直接测算，不要求预算、天数或市场历史',()=>{
  const d=sample('launch');
  d.params.previous='';d.params.recent='';
  d.tables=[[['TikTok','信息流','收纳演示','','','']]];
  assert.equal(settingsProblem(d),'');
  assert.equal(dataProblem(ready(d)),'');
  assert.equal('budget' in d.params,false);
  assert.equal('days' in d.params,false);
  d.tables[0][0][3]='900';
  assert.ok(dataProblem(ready(d)));
  d.params.previous='100';
  assert.ok(settingsProblem(d));
});
