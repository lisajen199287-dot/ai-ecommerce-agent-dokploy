import test from 'node:test';
import assert from 'node:assert/strict';
import { initialConversations, products } from '../src/fixtures.ts';
import { appendMessage, requestHandoff } from '../src/model.ts';
import { initialReplyWorkspaceState, emptyReplyDraft, replyContext, generateDemoReply, checkReply, saveReplyVersion, fallbackReplyToText, mediaReadiness, applyReplyToConversation, validateReplyFeedback, replyFeedbackSummary, loadReplyVersion, type ReplyFeedback } from '../src/reply-model.ts';

const conversation = initialConversations[0], product = products.find(item => item.id === conversation.productId)!, context = replyContext(conversation, product);
const knowledge = initialReplyWorkspaceState.knowledge[0];
const generated = () => generateDemoReply(context, emptyReplyDraft(), knowledge).draft;
function saved() { const result = saveReplyVersion(structuredClone(initialReplyWorkspaceState), context, { ...generated(), acknowledged: true }, 'reply-1', '2026-10-29T14:00:00Z'); assert.ok(result.version); return result; }
test('样例起草引用当前知识，情绪和偏好是明确输入，不推断颜色和送达日期', () => {
  const draft = generateDemoReply(context, { ...emptyReplyDraft(), settings: { ...emptyReplyDraft().settings, tone: 'warm', detail: 'steps', emotion: 'concerned', emoji: true } }, knowledge).draft;
  assert.ok(draft.text.includes(knowledge.body)); assert.ok(draft.text.includes(context.customerName)); assert.ok(draft.text.includes('1.')); assert.ok(!draft.text.includes('🙂')); assert.deepEqual(checkReply(context, draft, knowledge), []);
});
test('未知库存和人工接续均不能获得自动起草结果', () => {
  assert.ok(generateDemoReply({ ...context, product: { ...context.product, stock: null } }, emptyReplyDraft(), knowledge).error);
  assert.ok(generateDemoReply({ ...context, ownership: 'pending' }, emptyReplyDraft(), knowledge).error);
  assert.ok(generateDemoReply(context, emptyReplyDraft(), { ...knowledge, enabled: false }).error);
});
test('新消息、商品和知识版本变化使旧结果失效，但保留文字', () => {
  const draft = generated();
  for (const changed of [{ ...context, messages: [...context.messages, { id: 'new', from: 'customer', text: 'new' }] }, { ...context, product: { ...context.product, stock: 0 } }]) assert.ok(checkReply(changed, draft, knowledge).some(item => item.field === 'review'));
  assert.ok(checkReply(context, draft, { ...knowledge, revision: 2 }).length); assert.ok(draft.text);
});
test('未知或仅文字场景不静默丢弃图片，语音未接入时不可保存', () => {
  for (const capability of ['unverified', 'text_only'] as const) assert.equal(mediaReadiness({ ...emptyReplyDraft().settings, format: 'image', capability }).ready, false);
  assert.equal(mediaReadiness({ ...emptyReplyDraft().settings, format: 'image', capability: 'text_image' }).ready, true);
  assert.equal(mediaReadiness({ ...emptyReplyDraft().settings, format: 'audio', capability: 'text_image' }).ready, false);
});
test('明确文字回退保留手改文字和来路，不能把过期依据重新变成当前', () => {
  const input = { ...emptyReplyDraft(), settings: { ...emptyReplyDraft().settings, format: 'image' as const } }, draft = generateDemoReply(context, input, knowledge).draft;
  draft.text += ' Manual correction.';
  const fallback = fallbackReplyToText(context, draft, knowledge); assert.equal(fallback.text, draft.text); assert.equal(fallback.settings.fallbackFrom, 'image'); assert.deepEqual(checkReply(context, fallback, knowledge), []);
  const stale = fallbackReplyToText(context, draft, { ...knowledge, revision: 2 }); assert.ok(checkReply(context, stale, { ...knowledge, revision: 2 }).length);
});
test('保存要求逐项核对，回复快照不受后续编辑知识或文字改变', () => {
  assert.equal(saveReplyVersion(initialReplyWorkspaceState, context, generated(), 'x', 'now').version, null);
  const { state, version } = saved(); const text = version.text; state.knowledge[0].body = 'changed'; state.drafts[conversation.id].text = 'changed'; assert.equal(version.text, text); assert.equal(version.knowledge.body, knowledge.body);
  assert.equal(loadReplyVersion(version).acknowledged, false);
});
test('送回会话只改草稿，不增加消息；新消息、人工接管和失效知识拒绝旧回复', () => {
  const { version } = saved(), applied = applyReplyToConversation(conversation, product, version, [knowledge]); assert.equal(applied.error, null); assert.equal(applied.conversation.messages.length, conversation.messages.length); assert.equal(applied.conversation.draft, version.text);
  const next = appendMessage(conversation, { id: 'm-new', from: 'customer', text: 'new', time: 'now' });
  assert.ok(applyReplyToConversation(next, product, version, [knowledge]).error);
  assert.ok(applyReplyToConversation(requestHandoff(conversation, 'human'), product, version, [knowledge]).error);
  assert.ok(applyReplyToConversation(conversation, product, version, [{ ...knowledge, enabled: false }]).error);
  const imageDraft = generateDemoReply(context, { ...emptyReplyDraft(), settings: { ...emptyReplyDraft().settings, format: 'image', capability: 'text_image' } }, knowledge).draft;
  const imageVersion = saveReplyVersion(initialReplyWorkspaceState, context, { ...imageDraft, acknowledged: true }, 'image', 'now').version;
  assert.ok(imageVersion); assert.match(applyReplyToConversation(conversation, product, imageVersion, [knowledge]).error || '', /只接收文字/);
});
test('反馈需要已评审维度，负面原因与说明长度有实际校验', () => {
  assert.ok(validateReplyFeedback({ quality: 'unrated', relevance: 'unrated', comment: '' }).length);
  assert.ok(validateReplyFeedback({ quality: 'negative', relevance: 'positive', comment: ' ' }).some(item => item.field === 'comment'));
  assert.deepEqual(validateReplyFeedback({ quality: 'positive', relevance: 'unrated', comment: '' }), []);
});
test('反馈按版本最新记录计分母，未评审和消费者满意度不填成0分', () => {
  const { version } = saved(), second = { ...version, id: 'reply-2', number: 2 };
  const row: ReplyFeedback = { id: 'f1', versionId: version.id, revision: 1, quality: 'negative', relevance: 'unrated', comment: 'needs work', source: 'operator_review', savedAt: 'now' };
  const metrics = replyFeedbackSummary([version, second], [row, { ...row, id: 'f2', revision: 2, quality: 'positive' }]);
  assert.equal(metrics.reviewedVersions, 1); assert.deepEqual(metrics.quality, { rated: 1, positive: 1, rate: 1 }); assert.equal(metrics.relevance.rate, null); assert.equal(metrics.customerSatisfaction.rate, null); assert.equal(metrics.customerSatisfaction.rated, 0);
});
