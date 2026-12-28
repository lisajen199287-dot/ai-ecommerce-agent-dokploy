import test from 'node:test';
import assert from 'node:assert/strict';
import { initialConversations, products } from '../src/fixtures.ts';
import { appendMessage, createReplyDraft } from '../src/model.ts';
import { initialSupportWorkspace, handoffContextKey, assessHandoff, beginHandoff, latestHandoffPackage, runLocalHandoffDelivery, reconcileLocalHandoff, refreshHandoffPackage, acceptLocalHandoff, closeLocalHandoff, collaborationSummary, saveHandoffDecision, type SupportWorkspaceState } from '../src/handoff-model.ts';

const product = products.find(item => item.id === initialConversations[0].productId)!;
const at = '2026-10-29T14:00:00Z', acceptedAt = '2026-10-29T14:00:20Z';
const current = (state: SupportWorkspaceState) => state.conversations.find(item => item.id === 'CS-1048')!;
const record = (state: SupportWorkspaceState) => state.handoff.cases.find(item => item.id === 'handoff-M')!;
function requested() {
  const state = initialSupportWorkspace(initialConversations, products), conversation = current(state);
  conversation.draft = 'Unsent draft'; conversation.archivedDraft = 'Older draft';
  const result = beginHandoff(state, conversation.id, product, { reason: 'Needs a human to verify the option.', priority: 'urgent', expectedContextKey: handoffContextKey(conversation, product), id: 'handoff-M', at });
  assert.equal(result.error, null); return result.state;
}
function delivered() { const state = runLocalHandoffDelivery(requested(), 'handoff-M', product, 1, 'delivered', 'send-1', at).state; return state; }
function accepted() { const result = acceptLocalHandoff(delivered(), 'handoff-M', product, 1, 'accept-1', acceptedAt); assert.equal(result.error, null); return result.state; }
test('规则证据包含原消息位置，高意向只建议跟进而不强制转接', () => {
  const conversation = structuredClone(initialConversations[0]); conversation.messages = [{ id: 'buy', from: 'customer', text: 'I am ready to buy and place an order.', time: 'now' }];
  const assessment = assessHandoff(conversation, product, at); assert.equal(assessment.suggestion, 'followup');
  assert.ok(assessment.signals.every(item => conversation.messages[0].text.slice(item.start, item.end) === item.text));
  conversation.messages.push({ id: 'agent', from: 'agent', text: 'urgent human agent', time: 'now' }); assert.equal(assessHandoff(conversation, product, at).suggestion, 'followup');
});
test('最新明确否定覆盖旧人工请求；否定购买和紧急表述不制造正向线索', () => {
  const conversation = structuredClone(initialConversations[0]); conversation.messages = [{ id: 'human', from: 'customer', text: 'Please speak to a human. I am ready to buy and this is urgent.', time: 'now' }, { id: 'deny', from: 'customer', text: "I don't need a human. I am not ready to buy and it is not urgent.", time: 'later' }];
  const assessment = assessHandoff(conversation, product, at); assert.equal(assessment.suggestion, 'continue'); assert.ok(assessment.signals.length); assert.ok(assessment.signals.every(item => item.category === 'negation'));
  conversation.messages.push({ id: 'yes', from: 'customer', text: 'I need a human now.', time: 'later' }); assert.equal(assessHandoff(conversation, product, at).suggestion, 'request');
});
test('本地请求原子冻结起草并固定全部消息及两个历史草稿，重复请求不重复建单', () => {
  const state = requested(), item = record(state), packet = latestHandoffPackage(item);
  assert.equal(current(state).ownership, 'pending'); assert.equal(current(state).draft, ''); assert.deepEqual(packet.historicalDrafts, ['Unsent draft', 'Older draft']);
  assert.deepEqual(packet.messages, initialConversations[0].messages); assert.equal(packet.orderIdentity, 'unverified');
  assert.equal(packet.contextKey, handoffContextKey(current(state), product));
  assert.ok(createReplyDraft(current(state), product.english, product.stock).error);
  const duplicate = beginHandoff(state, current(state).id, product, { reason: 'again', priority: 'normal', expectedContextKey: packet.contextKey, id: 'another', at }); assert.equal(duplicate.state, state); assert.equal(duplicate.caseId, item.id);
});
test('源消息或商品错配拒绝请求，不留下部分状态', () => {
  const state = initialSupportWorkspace(initialConversations, products), key = handoffContextKey(current(state), product);
  const next = { ...state, conversations: state.conversations.map(item => item.id === current(state).id ? appendMessage(item, { id: 'new', from: 'customer', text: 'changed', time: 'now' }) : item) };
  const denied = beginHandoff(next, current(state).id, product, { reason: 'new', priority: 'normal', expectedContextKey: key, id: 'new', at }); assert.ok(denied.error); assert.equal(denied.state, next); assert.equal(current(next).ownership, 'assistant');
  assert.ok(beginHandoff(state, current(state).id, products[0], { reason: 'new', priority: 'normal', expectedContextKey: key, id: 'new', at }).error);
});
test('失败保留接续包与待人工归属，重试沿用操作键；重复命令不新增尝试', () => {
  const first = runLocalHandoffDelivery(requested(), 'handoff-M', product, 1, 'failed', 'send-1', at); assert.equal(first.error, null); assert.equal(record(first.state).phase, 'delivery_failed'); assert.equal(current(first.state).ownership, 'pending');
  const duplicate = runLocalHandoffDelivery(first.state, 'handoff-M', product, 1, 'delivered', 'send-1', at); assert.equal(duplicate.state, first.state);
  const retry = runLocalHandoffDelivery(first.state, 'handoff-M', product, 1, 'delivered', 'send-2', at); assert.equal(record(retry.state).attempts.length, 2); assert.equal(record(retry.state).attempts[0].operationKey, record(retry.state).attempts[1].operationKey); assert.equal(current(retry.state).ownership, 'pending');
});
test('未知回执必须先核对，未投递后才能重试；已投递核对不新增尝试', () => {
  const unknown = runLocalHandoffDelivery(requested(), 'handoff-M', product, 1, 'unknown', 'send-unknown', at).state;
  assert.ok(runLocalHandoffDelivery(unknown, 'handoff-M', product, 1, 'delivered', 'retry', at).error);
  assert.ok(reconcileLocalHandoff(unknown, 'handoff-M', 'wrong-attempt', 'delivered', 'check', at).error);
  const known = reconcileLocalHandoff(unknown, 'handoff-M', 'send-unknown', 'not_delivered', 'check', at).state; assert.equal(record(known).phase, 'delivery_failed'); assert.equal(record(known).attempts[0].initialResult, 'unknown');
  const found = reconcileLocalHandoff(unknown, 'handoff-M', 'send-unknown', 'delivered', 'check', at).state; assert.equal(record(found).phase, 'awaiting_acceptance'); assert.equal(record(found).attempts.length, 1); assert.equal(current(found).ownership, 'pending');
});
test('新消息使旧包不可接管；另存包保留原消息回执且必须重新投递', () => {
  const state = delivered(), next = { ...state, conversations: state.conversations.map(item => item.id === current(state).id ? appendMessage(item, { id: 'new', from: 'customer', text: 'New details', time: 'now' }) : item) };
  assert.ok(acceptLocalHandoff(next, 'handoff-M', product, 1, 'accept', at).error);
  const refreshed = refreshHandoffPackage(next, 'handoff-M', product, handoffContextKey(current(next), product), 'refresh', at).state;
  assert.equal(record(refreshed).packages.length, 2); assert.equal(record(refreshed).packages[0].messages.length, 2); assert.equal(record(refreshed).packages[1].messages.length, 3); assert.equal(record(refreshed).attempts.length, 1); assert.equal(record(refreshed).phase, 'package_ready');
  assert.ok(runLocalHandoffDelivery(refreshed, 'handoff-M', product, 1, 'delivered', 'stale-version', at).error);
  const sent = runLocalHandoffDelivery(refreshed, 'handoff-M', product, 2, 'delivered', 'send-new', at).state; assert.equal(acceptLocalHandoff(sent, 'handoff-M', product, 2, 'accept-new', acceptedAt).error, null);
});
test('只有投递已核对的当前包可确认人工接管；接管不发消息且机器人继续停止', () => {
  assert.ok(acceptLocalHandoff(requested(), 'handoff-M', product, 1, 'early', at).error);
  const state = accepted(); assert.equal(current(state).ownership, 'human'); assert.equal(record(state).phase, 'accepted'); assert.equal(current(state).messages.length, 2); assert.ok(createReplyDraft(current(state), product.english, product.stock).error);
  assert.equal(acceptLocalHandoff(state, 'handoff-M', product, 1, 'accept-1', acceptedAt).state, state);
});
test('结案记录不冒充已解决，不能提前结案或自动恢复机器人', () => {
  const input = { outcome: 'unresolved' as const, timing: 'too_early' as const, explanation: 'Need more verified order data.', acknowledged: true, expectedContextKey: handoffContextKey(current(accepted()), product) };
  assert.ok(closeLocalHandoff(delivered(), 'handoff-M', input, product, 'close', acceptedAt).error);
  assert.ok(closeLocalHandoff(accepted(), 'handoff-M', { ...input, acknowledged: false }, product, 'close', acceptedAt).error);
  const changed = accepted(); changed.conversations = changed.conversations.map(item => item.id === current(changed).id ? appendMessage(item, { id: 'after-accept', from: 'customer', text: 'New facts before closing', time: 'now' }) : item);
  assert.ok(closeLocalHandoff(changed, 'handoff-M', input, product, 'close-stale', acceptedAt).error);
  const result = closeLocalHandoff(accepted(), 'handoff-M', input, product, 'close', acceptedAt); assert.equal(result.error, null); assert.equal(record(result.state).phase, 'closed'); assert.equal(current(result.state).ownership, 'human'); const metrics = collaborationSummary([record(result.state)]); assert.equal(metrics.closed, 1); assert.equal(metrics.resolved, 0); assert.equal(metrics.timingRated, 1); assert.equal(metrics.timingAppropriate, 0);
});
test('效率分母排除未知或逆向时钟，准确率及满意度缺乏依据时保留未知', () => {
  const item = record(accepted()), unknown = { ...item, id: 'unknown', requestedAt: null }, reversed = { ...item, id: 'reversed', requestedAt: '2026-10-30T00:00:00Z' };
  const metrics = collaborationSummary([item, unknown, reversed]); assert.equal(metrics.elapsedSamples, 1); assert.equal(metrics.averageLocalElapsedMs, 20000); assert.equal(metrics.transferAccuracy, null); assert.equal(metrics.consumerSatisfaction, null);
});
test('继续核对结论需当前依据及人工确认，命令重放不重复保存结论', () => {
  const state = initialSupportWorkspace(initialConversations, products); state.handoff.assessments[current(state).id] = assessHandoff(current(state), product, at);
  const input = { choice: 'continue' as const, reason: 'Need exact color before a transfer decision.', priority: 'normal' as const, acknowledged: true };
  const saved = saveHandoffDecision(state, current(state).id, product, input, 'review', at); assert.equal(saved.error, null); assert.equal(current(saved.state).ownership, 'assistant'); assert.equal(saved.state.handoff.reviews.length, 1); assert.equal(saveHandoffDecision(saved.state, current(state).id, product, input, 'review', at).state, saved.state);
  assert.ok(saveHandoffDecision(state, current(state).id, product, { ...input, acknowledged: false }, 'bad', at).error);
});
