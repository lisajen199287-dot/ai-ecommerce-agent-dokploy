import test from 'node:test';
import assert from 'node:assert/strict';
import { groups, marketTab, pricing, readMarketCsv } from '../src/market.ts';

test('市场洞察的六组 19 项都有独立入口', () => {
  assert.deepEqual(
    Object.values(groups).map((g) => Object.keys(g.tabs).length),
    [2, 3, 4, 3, 2, 5],
  );
  const keys = new Set<string>();
  for (const [path, g] of Object.entries(groups)) {
    for (const tab of Object.keys(g.tabs)) {
      keys.add(tab);
      assert.equal(marketTab(path, new URLSearchParams({ tab })), tab);
    }
  }
  assert.equal(keys.size, 19);
  assert.equal(marketTab('/insights/opportunities', new URLSearchParams('run=local')), 'supply');
});
test('中文模板可读取 UTF-8 BOM、逗号、引号、换行并按列名匹配', () => {
  const raw = '\uFEFF评论,竞品\r\n"轻便,好用\n但""漏水""",杯子\r\n';
  assert.deepEqual(readMarketCsv(raw, ['竞品', '评论']), [['杯子', '轻便,好用\n但"漏水"']]);
  assert.throws(() => readMarketCsv(raw, ['销量']), /销量/);
  assert.throws(() => readMarketCsv('日期,销量\r\n', ['日期', '销量']));
});
test('单件利润、保本价及五档定价，保留亏损，校验费率', () => {
  const data = pricing(['109', '43', '8', '4', '5', '10'])!;
  assert.equal(data.breakEven, 64.71);
  assert.equal(data.options[2].profit, 37.65);
  assert.equal(data.options[2].margin.toFixed(1), '34.5');
  assert.equal(data.options.length, 5);
  assert.ok(data.options[0].margin < data.options[4].margin);
  assert.ok(pricing(['10', '11', '0', '0', '0', '0'])!.options[2].margin < 0);
  for (const v of ['-1', '100', '99.01', 'x', '']) assert.equal(pricing(['10', '10', '1', '0', '1', v]), null);
});
