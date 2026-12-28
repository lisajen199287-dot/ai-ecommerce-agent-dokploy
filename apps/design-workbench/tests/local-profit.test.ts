import test from 'node:test';
import assert from 'node:assert/strict';
import { emptyProfitDraft, minorAmount, profitRequests, restoreProfitDraft, percentFromRatio, totalCostText, type ProfitRules, type ProfitBasis, type ProfitResult } from '../src/local-profit.ts';

const version = { id: 'test', revision: 1, sha256: 'a'.repeat(64) };
const rules = { rounding_rule_version: version, formula_version: version, other_cost_policy_version: version, currencies: { USD: 2, JPY: 0, BHD: 3 }, rounding_mode: 'ROUND_HALF_UP', evaluation_only: true } as ProfitRules;
const valid = () => ({ ...emptyProfitDraft('space'), price: '100', purchase: '40', logistics: '10', advertising: '15', tax: '5', feePercent: '10' });

test('未填写的成本保持未知；明确的0和0售价可以参与试算', () => {
  assert.equal(profitRequests(emptyProfitDraft('space'), rules).key, '');
  const draft = { ...valid(), price: '0', purchase: '0', tax: '0' };
  const result = profitRequests(draft, rules);
  assert.ok(result.key); assert.equal(result.scenarios[0].input.price.amount, '0');
  draft.advertising = ''; assert.equal(profitRequests(draft, rules).key, '');
});

test('金额分位采用十进制字符串，长金额不转浮点且不猜测精度', () => {
  assert.equal(minorAmount('90071992547409931.01', 2), 9007199254740993101n);
  assert.equal(minorAmount('1.000', 0), 1n);
  assert.equal(minorAmount('1.01', 0), null);
  assert.equal(minorAmount('1.005', 3), 1005n);
  assert.equal(minorAmount('1.005', 2), null);
  for (const value of ['1e2', 'NaN', '01', '-1', '1,000']) assert.equal(minorAmount(value, 2), null);
});

test('百分数明确换算成比例；三个定价情景保持相同成本', () => {
  const draft = { ...valid(), feePercent: '2.9999', alternativeA: '120', alternativeB: '0' };
  const result = profitRequests(draft, rules);
  assert.equal(result.scenarios.length, 3);
  assert.equal(result.scenarios[0].input.platform_fee_ratio, .029999);
  assert.deepEqual(result.scenarios.map(v => v.input.purchase), Array(3).fill({ amount: '40', currency: 'USD' }));
  draft.feePercent = '100.0001'; assert.equal(profitRequests(draft, rules).key, '');
});

test('额外成本带本地人工假设版本，同名项分别计入而缺失金额阻止计算', () => {
  const draft = { ...valid(), other: [{ name: '包装', amount: '1.25' }] };
  const result = profitRequests(draft, rules);
  assert.equal(result.scenarios[0].input.other_costs[0].policy_version, version);
  draft.other.push({ name: '包装', amount: '0' }); assert.equal(profitRequests(draft, rules).scenarios[0].input.other_costs.length, 2);
  draft.other = [{ name: '包装', amount: '' }]; assert.equal(profitRequests(draft, rules).key, '');
});

test('空间、商品依据或售价变化使旧计算标识失效，方案名称不改变计算', () => {
  const draft = valid(); const initial = profitRequests(draft, rules).key;
  assert.notEqual(profitRequests({ ...draft, workspace: 'other' }, rules).key, initial);
  assert.notEqual(profitRequests({ ...draft, price: '120' }, rules).key, initial);
  assert.equal(profitRequests({ ...draft, name: 'New title' }, rules).key, initial);
  const basis = { dataset_version: version, record_id: '1' } as ProfitBasis;
  assert.notEqual(profitRequests({ ...draft, basis }, rules).key, initial);
});

test('恢复草稿按空间隔离，缓存内容不恢复确认或伪造来源版本', () => {
  const draft = { ...valid(), confirmed: true };
  assert.equal(restoreProfitDraft(draft, 'space').confirmed, false);
  assert.equal(restoreProfitDraft(draft, 'other').price, '');
  assert.equal(restoreProfitDraft({ ...draft, basis: { name: 'Forged', record_id: '1', dataset_version: { id: 'x' }, observed_price: { currency: 'USD' } } }, 'space').basis, null);
});

test('历史费率复制保留十进制表达，不静默四舍五入为界面允许的范围', () => {
  assert.equal(percentFromRatio(.029999), '2.9999');
  assert.equal(percentFromRatio(.1), '10');
  assert.equal(percentFromRatio(1e-7), '0.00001');
  assert.equal(percentFromRatio(1), '100');
});

test('成本合计只由服务端利润与售价精确推导，正确处理亏损', () => {
  const input = profitRequests(valid(), rules).scenarios[0].input;
  const result = { data: { profit: { amount: '20.00', currency: 'USD' } } } as ProfitResult;
  assert.equal(totalCostText(input, result, 2), 'USD 80.00');
  result.data.profit.amount = '-5.01'; assert.equal(totalCostText(input, result, 2), 'USD 105.01');
});
