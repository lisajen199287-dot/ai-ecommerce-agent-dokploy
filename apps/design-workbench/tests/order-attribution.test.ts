import test from 'node:test';
import assert from 'node:assert/strict';
import { analyzeOrders, exampleCsv, models, type OrderReport } from '../src/order-attribution.ts';

const csv = (lines: string) => '订单号,成交金额,点击顺序,渠道,广告名称\n' + lines;
function verifyTotals(report: OrderReport) {
  for (const {id} of models) {
    for (const entries of [report.channels, report.ads]) {
      assert.equal(entries.reduce((sum, row) => sum + row.amounts[id], 0), report.total);
    }
    for (const row of report.channels) {
      const amount = report.ads.filter(ad => ad.channel === row.channel)
        .reduce((sum, ad) => sum + ad.amounts[id], 0);
      assert.equal(amount, row.amounts[id]);
    }
  }
}

test('下载的表格和页面示例共用五笔订单，三种模型分别分配全部金额', () => {
  const r = analyzeOrders(exampleCsv);
  assert.equal(r.count, 5);
  assert.equal(r.total, 100000);
  assert.equal(r.ads.length, 5);
  assert.deepEqual(r.channels.find(v => v.channel === 'TikTok')?.amounts, {first:60000, last:35000, linear:42500});
  assert.deepEqual(r.ads.find(v => v.ad === '露营桌开箱')?.amounts, {first:50000, last:0, linear:20000});
  verifyTotals(r);
});

test('按点击顺序而非行号计算，渠道内重复点击保留，同名广告跨渠道区分', () => {
  const lines = ['001,100.01,3,TikTok,直播','001,100.01,1,TikTok,春季','001,100.01,2,Meta,春季'];
  const r = analyzeOrders(csv(lines.join('\n')));
  assert.deepEqual(r, analyzeOrders(csv(lines.reverse().join('\n'))));
  assert.equal(r.ads.length, 3);
  assert.deepEqual(r.channels[0].amounts, {first:10001,last:10001,linear:6667});
  assert.deepEqual(r.ads.find(v => v.ad === '直播')?.amounts, {first:0,last:10001,linear:3333});
  verifyTotals(r);
});

test('单次点击、缺失广告名、没有点击的订单分别保留，订单号按原文区分', () => {
  const r = analyzeOrders(csv('001,12.50,1,Google,\n1,20,,,\n2,0,1,Other,其他'));
  assert.equal(r.count, 3);
  assert.equal(r.unmatched, 1);
  assert.equal(r.total, 3250);
  assert.deepEqual(r.ads.find(v => v.channel === 'Google')?.amounts,{first:1250,last:1250,linear:1250});
  assert.deepEqual(r.channels.find(v => !v.channel)?.amounts,{first:2000,last:2000,linear:2000});
  verifyTotals(r);
});

test('列顺序无关，识别带引号的广告名，币种不混算', () => {
  const reordered = '渠道,点击顺序,广告名称,成交金额,订单号,币种\nTikTok,1,"A,B",1.99,A,usd';
  const r = analyzeOrders(reordered);
  assert.equal(r.ads[0].ad, 'A,B');
  assert.equal(r.currency, 'USD');
  assert.equal(r.total, 199);
  assert.throws(() => analyzeOrders(reordered + '\nX,1,C,20,B,CNY'), /币种/);
  verifyTotals(r);
});

test('拒绝重复、跳号、金额冲突、字段缺失和不完整路径，不输出部分计算', () => {
  for (const [lines, reason] of [
    ['A,10,1,T,a\nA,10,1,T,a', /第 3 行.*重复/],
    ['A,10,1,T,a\nA,10,3,X,c', /不连续/],
    ['A,10,1,T,a\nA,11,2,X,c', /金额不一致/],
    ['A,10,,,\nA,10,1,T,x', /空白点击/],
    ['A,10,1,T,x\nA,10,,,', /空白点击/],
    ['A,10,1,,a', /缺少渠道/],
    ['A,10,0,T,c', /点击顺序/],
    [',10,1,T,c', /订单号/],
    ['A,-1,1,T,c', /成交金额/],
    ['A,10.002,1,T,c', /成交金额/],
    ['A,9007199254740992,1,T,c', /过大/],
    ['', /表头/],
  ] as const) assert.throws(() => analyzeOrders(csv(lines)), reason);
  assert.throws(() => analyzeOrders('订单号,金额\nA,10'), /缺少「成交金额」列/);
});
