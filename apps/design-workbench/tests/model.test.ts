import test from 'node:test';
import assert from 'node:assert/strict';
import { calculateProfit, requestHandoff, confirmHandoff, appendMessage, createReplyDraft } from '../src/model.ts';
import type { Conversation, ProfitInputs } from '../src/model.ts';

const costs: ProfitInputs = { price: '100', purchase: '30', shipping: '10', feePercent: '15', advertising: '20', tax: '5' };

test('利润包含全部已给定成本，百分比按售价计算', () => {
  const result = calculateProfit(costs).result!;
  assert.equal(result.platformFee, 15);
  assert.equal(result.totalCost, 80);
  assert.equal(result.profit, 20);
  assert.equal(result.margin, 20);
  assert.equal(result.breakEvenAdCost, 40);
});

test('空值和超出边界的参数不能变成有效零成本', () => {
  assert.equal(calculateProfit({ ...costs, shipping: '' }).result, null);
  assert.equal(calculateProfit({ ...costs, price: '0' }).result, null);
  assert.equal(calculateProfit({ ...costs, advertising: '-1' }).result, null);
  assert.equal(calculateProfit({ ...costs, feePercent: '101' }).result, null);
});

const conversation = (): Conversation => ({
  id: 'demo-1', name: 'Morgan', initials: 'MO', subject: '库存咨询', productId: 'demo-p',
  priority: '普通', category: '商品咨询', ownership: 'assistant',
  messages: [{ id: 'msg-1', from: 'customer', text: 'In stock?', time: '10:00' }],
  draft: 'A prior draft', archivedDraft: '', reason: '', note: '',
});

test('请求人工立即冻结自动起草，人工接管后保持冻结', () => {
  const pending = requestHandoff(conversation(), '顾客要求人工');
  assert.equal(pending.ownership, 'pending');
  assert.equal(pending.draft, '');
  assert.equal(pending.archivedDraft, 'A prior draft');
  assert.ok(createReplyDraft(pending, 'Demo', 7).error);
  const human = confirmHandoff(pending);
  assert.equal(human.ownership, 'human');
  assert.ok(createReplyDraft(human, 'Demo', 7).error);
});

test('人工接管后的新消息保留历史草稿，相同事件不会新增消息', () => {
  const human = confirmHandoff(requestHandoff(conversation(), '需要核验'));
  const message = { id: 'msg-2', from: 'customer' as const, text: 'Another question', time: '10:01' };
  const updated = appendMessage(human, message);
  assert.equal(updated.messages.length, 2);
  assert.equal(updated.archivedDraft, 'A prior draft');
  assert.equal(updated.ownership, 'human');
  assert.equal(appendMessage(updated, message).messages.length, 2);
});

test('未知库存不能被当作缺货或生成有效答复', () => {
  assert.ok(createReplyDraft(conversation(), 'Demo', null).error);
});


test('费用先按分位舍入，利润与可承受投放额保持一致', () => {
  const calculation = calculateProfit({ price: '39.90', purchase: '14', shipping: '4.5', feePercent: '15', advertising: '8', tax: '0' });
  assert.equal(calculation.result?.platformFee, 5.99);
  assert.equal(calculation.result?.totalCost, 32.49);
  assert.equal(calculation.result?.profit, 7.41);
  assert.equal(calculation.result?.breakEvenAdCost, 15.41);
});
