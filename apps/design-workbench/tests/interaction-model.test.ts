import test from 'node:test';
import assert from 'node:assert/strict';
import { initialConversations, products } from '../src/fixtures.ts';
import { initialSupportWorkspace } from '../src/handoff-model.ts';
import { appendMessage } from '../src/model.ts';
import { prepareTemplate, applyPreparedTemplate, validateTemplate, saveQuickTemplate, templateAvailability, timestamp, literalRanges, validDate, searchHistory, historyPage, historySourceKey, historyPermissionKey, changeHistoryAccess, emptyHistoryQuery, type HistoryQuery } from '../src/interaction-model.ts';
const at = '2026-10-29T16:00:00Z';
const init = () => initialSupportWorkspace(initialConversations, products);
const context = (state: ReturnType<typeof init>, index = 0) => ({ conversation: state.conversations[index], product: products.find(item => item.id === state.conversations[index].productId)!, caseId: state.handoff.cases.find(item => item.conversationId === state.conversations[index].id)?.id || null });
const query = (change: Partial<HistoryQuery> = {}) => ({ ...emptyHistoryQuery, ...change });
test('模板变量白名单、缺值和人工等待均阻止使用，库存0仍为有效事实', () => {
  const state = init(), base = state.interaction.templates[0];
  assert.ok(validateTemplate({ ...base, body: '{{order_id}}' }).body);
  assert.ok(validateTemplate({ ...base, body: '{{product_name}' }).body);
  assert.ok(prepareTemplate({ ...base, body: '{{stock_quantity}}' }, { ...context(state), product: { ...context(state).product, stock: null } }, 'p', at).error);
  assert.ok(prepareTemplate(base, context(state, 1), 'p', at).error);
  const result = prepareTemplate(state.interaction.templates[1], context(state, 2), 'p', at); assert.equal(result.error, null); assert.ok(result.prepared!.text.includes('0 units'));
  assert.equal(templateAvailability(base, { ...context(state), conversation: { ...context(state).conversation, ownership: 'human' } }), null);
});
test('预览固定模板、原话和旧草稿；明确确认才可替换且不新增消息', () => {
  const state = init(); state.conversations[0].draft = 'Existing unsent draft';
  const prepared = prepareTemplate(state.interaction.templates[0], context(state), 'p', at).prepared!;
  assert.equal(prepared.previousDraft, 'Existing unsent draft');
  assert.ok(applyPreparedTemplate(state, prepared, context(state), false, at).error);
  const result = applyPreparedTemplate(state, prepared, context(state), true, at);
  assert.equal(result.error, null); assert.equal(result.state.conversations[0].archivedDraft, 'Existing unsent draft'); assert.equal(result.state.conversations[0].messages.length, 2); assert.equal(result.state.conversations[0].draft, prepared.text); assert.equal(result.state.interaction.uses.length, 1);
  assert.equal(applyPreparedTemplate(result.state, prepared, context(result.state), true, at).state, result.state);
  assert.equal(applyPreparedTemplate(result.state, prepared, context(result.state), true, at).target, undefined);
});
test('消息、现有草稿、商品或模板版本变化后，旧预览不能应用', () => {
  const state = init(), prepared = prepareTemplate(state.interaction.templates[0], context(state), 'p', at).prepared!;
  for (const mutate of [s => { s.conversations[0] = appendMessage(s.conversations[0], { id: 'new', from: 'customer', text: 'Changed', time: 'now' }); }, s => { s.conversations[0].draft = 'New manual draft'; }, s => { s.interaction.templates[0].version++; }]) {
    const changed = structuredClone(state); mutate(changed); assert.ok(applyPreparedTemplate(changed, prepared, context(changed), true, at).error);
  }
  assert.ok(applyPreparedTemplate(state, prepared, { ...context(state), product: { ...context(state).product, stock: 999 } }, true, at).error);
  assert.equal(prepared.template.version, 1); assert.equal(prepared.previousDraft, '');
});
test('流程模板只返回登记去向并记录，不能创建转接或改变会话归属', () => {
  const state = init(), before = structuredClone(state.conversations);
  const prepared = prepareTemplate(state.interaction.templates[3], context(state, 1), 'flow', at).prepared!;
  const result = applyPreparedTemplate(state, prepared, context(state, 1), true, at);
  assert.equal(result.target, 'collaboration'); assert.equal(result.caseId, state.handoff.cases[0].id); assert.deepEqual(result.state.conversations, before); assert.deepEqual(result.state.handoff, state.handoff);
  assert.ok(templateAvailability(state.interaction.templates[2], context(state)));
});
test('模板修订保存旧版本且不改变已用快照；停用后无法预览', () => {
  const state = init(); const template = state.interaction.templates[0];
  const result = saveQuickTemplate(state.interaction, { ...template, body: 'Hi {{customer_name}}', enabled: false });
  assert.equal(result.state.templates[0].version, 2); assert.equal(result.state.templateHistory[0].body, template.body); assert.equal(state.interaction.templates[0].version, 1);
  assert.ok(prepareTemplate(result.state.templates[0], context(state), 'p', at).error);
});
test('字面关键词不会执行正则，中文、emoji及原文位置正确', () => {
  const text = 'A+B [A+B] 你好 🌏 a+b';
  assert.deepEqual(literalRanges(text, '[A+B]'), [[4, 9]]);
  assert.deepEqual(literalRanges(text, 'a+b'), [[0, 3], [5, 8], [16, 19]]);
  for (const keyword of ['你好', '🌏', '.', '*', '']) for (const [start, end] of literalRanges(text, keyword)) assert.equal(text.slice(start, end), keyword);
});
test('完整时间严格校验，不将HH:mm、无时区或无效日历时间猜成有效时间', () => {
  for (const value of ['10:24', '2026-10-29T10:24:00', '2026-02-30T10:24:00Z', '2026-10-29T24:00:00Z', '2026-10-29T10:24:00+14:30', 'invalid', null]) assert.equal(timestamp(value), null);
  assert.equal(validDate('2026-02-29'), false); assert.equal(validDate('2024-02-29'), true);
  assert.equal(timestamp('2026-10-29T00:00:00+08:00'), Date.parse('2026-10-28T16:00:00Z'));
});
test('日期边界包含当日但不含次日，UTC与UTC+08:00能得到不同结果', () => {
  const state = init(); state.conversations[0].messages = [
    { id: 'start', from: 'customer', text: 'Start', time: 'x', occurredAt: '2026-10-28T16:00:00Z' },
    { id: 'end', from: 'customer', text: 'End', time: 'x', occurredAt: '2026-10-29T15:59:59Z' },
    { id: 'next', from: 'customer', text: 'Next', time: 'x', occurredAt: '2026-10-29T16:00:00Z' },
    { id: 'unknown', from: 'customer', text: 'Unknown', time: '10:24' },
  ];
  const q = query({ start: '2026-10-29', end: '2026-10-29', scope: 'current', includeUnknown: false });
  const local = searchHistory(state.conversations, q, 'all_demo', 'CS-1048', at).snapshot!; assert.deepEqual(local.records.map(item => item.messageId), ['end', 'start']);
  const utc = searchHistory(state.conversations, { ...q, timezone: 'UTC' }, 'all_demo', 'CS-1048', at).snapshot!; assert.deepEqual(utc.records.map(item => item.messageId), ['next', 'end']);
  const unknown = searchHistory(state.conversations, { ...q, includeUnknown: true }, 'all_demo', 'CS-1048', at).snapshot!; assert.equal(unknown.records.at(-1)!.messageId, 'unknown'); assert.equal(unknown.unknownCount, 1);
});
test('无效范围和页大小返回字段错误，查询快照独立于后续输入', () => {
  const state = init(); assert.ok(searchHistory(state.conversations, query({ start: '2026-10-30', end: '2026-10-29', pageSize: '1.5' }), 'all_demo', 'CS-1048', at).errors.end);
  for (const pageSize of ['', '0', '-1', '51', '2.5', '1e1']) assert.ok(searchHistory(state.conversations, query({ pageSize }), 'all_demo', 'CS-1048', at).errors.pageSize);
  const q = query(); const snapshot = searchHistory(state.conversations, q, 'all_demo', 'CS-1048', at).snapshot!; q.keyword = 'changed'; state.conversations[0].messages[0].text = 'changed'; assert.equal(snapshot.query.keyword, ''); assert.ok(snapshot.records.some(item => item.text.includes('green')));
});
test('权限先于计数和质量信息；拒绝时无结果对象，范围变更清除旧结果和审阅', () => {
  const state = init(); state.conversations[2].messages[0].occurredAt = null;
  const snapshot = searchHistory(state.conversations, query(), 'current_only', 'CS-1048', at).snapshot!;
  assert.equal(snapshot.records.length, 2); assert.equal(snapshot.unknownCount, 0); assert.ok(snapshot.records.every(item => item.conversationId === 'CS-1048'));
  assert.equal(searchHistory(state.conversations, query(), 'denied', 'CS-1048', at).snapshot, null);
  assert.notEqual(historyPermissionKey('current_only', 'CS-1048'), historyPermissionKey('current_only', 'CS-1042'));
  const reset = changeHistoryAccess({ ...state.interaction, snapshot, selectedRecord: snapshot.records[0] }, 'denied'); assert.equal(reset.snapshot, null); assert.equal(reset.selectedRecord, null); assert.equal(changeHistoryAccess(reset, 'all_demo').snapshot, null);
});
test('消息身份包含会话；冲突整组隔离，精确重复去重，分页稳定并限制范围', () => {
  const state = init(); const first = state.conversations[0].messages[0];
  state.conversations[1].messages.push({ ...first }); state.conversations[0].messages.push({ ...first });
  let snapshot = searchHistory(state.conversations, query({ pageSize: '2' }), 'all_demo', 'CS-1048', at).snapshot!; assert.equal(snapshot.records.length, 5); assert.equal(historyPage(snapshot, 1).count, 3); assert.equal(historyPage(snapshot, 100).page, 3); assert.equal(historyPage(snapshot, -1).page, 1);
  state.conversations[0].messages.push({ ...first, text: 'Conflicting same identity' }); snapshot = searchHistory(state.conversations, query(), 'all_demo', 'CS-1048', at).snapshot!;
  assert.equal(snapshot.conflictCount, 1); assert.equal(snapshot.records.length, 4); assert.ok(!snapshot.records.some(item => item.conversationId === 'CS-1048' && item.messageId === first.id));
});
test('草稿替换不改变历史来源，原始新消息才改变；未知时间始终排后', () => {
  const state = init(), key = historySourceKey(state.conversations, 'all_demo', 'CS-1048'); state.conversations[0].draft = 'Not a sent message'; state.conversations[0].archivedDraft = 'Old unsent';
  assert.equal(historySourceKey(state.conversations, 'all_demo', 'CS-1048'), key);
  state.conversations[0] = appendMessage(state.conversations[0], { id: 'unknown', from: 'customer', text: 'Unknown date', time: '09:00' });
  assert.notEqual(historySourceKey(state.conversations, 'all_demo', 'CS-1048'), key);
  for (const sort of ['newest', 'oldest'] as const) { const snapshot = searchHistory(state.conversations, query({ sort }), 'all_demo', 'CS-1048', at).snapshot!; assert.equal(snapshot.records.at(-1)!.messageId, 'unknown'); assert.ok(!snapshot.records.some(item => item.text === 'Not a sent message')); }
});
test('变量展开后仍执行4000字符上限，不能用短模板形成超限草稿', () => {
  const state = init(), base = state.interaction.templates[0], source = context(state);
  const result = prepareTemplate({ ...base, body: '{{product_name}}' }, { ...source, product: { ...source.product, english: 'P'.repeat(4001) } }, 'long', at);
  assert.ok(result.error); assert.equal(result.prepared, null);
  assert.equal(prepareTemplate({ ...base, body: '{{product_name}}' }, { ...source, product: { ...source.product, english: 'P'.repeat(4000) } }, 'boundary', at).prepared!.text.length, 4000);
});
