import test from 'node:test';
import assert from 'node:assert/strict';
import { initialConversations, products } from '../src/fixtures.ts';
import { appendMessage } from '../src/model.ts';
import { initialSupportWorkspace } from '../src/handoff-model.ts';
import { analyzeUnderstandingMessage, initialUnderstandingState, runUnderstanding, emptyUnderstandingDraft, addManualEntity, saveUnderstandingReview, runUnderstandingCurrent, understandingReviewCurrent, understandingReplyVersions, emotionTimeline, settingsForUnderstanding } from '../src/understanding-model.ts';
import { replyContext, replyContextKey, initialReplyWorkspaceState, emptyReplyDraft, generateDemoReply, saveReplyVersion, loadReplyVersion, applyReplyToConversation } from '../src/reply-model.ts';
const at = '2026-10-30T00:30:00Z', product = products.find(item => item.id === initialConversations[0].productId)!;
const message = (text: string, id = 'm') => ({ id, text, from: 'customer' as const, time: '样例', occurredAt: at });
const analyze = (text: string) => analyzeUnderstandingMessage(message(text), [], products);
function run(text = 'I am disappointed with the Trail Pack. Is it available in green?') {
  const conversation = structuredClone(initialConversations[0]); conversation.messages = [message(text)];
  const next = runUnderstanding(structuredClone(initialUnderstandingState), conversation, product, products, 'all', 'run-1', at); assert.equal(next.error, null);
  return { conversation, run: next.run!, state: next.state };
}
function reviewed() {
  const value = run(); const draft = { ...emptyUnderstandingDraft(value.run.results[0]), reason: 'Checked the exact text; no delivery promise.', acknowledged: true };
  const saved = saveUnderstandingReview(value.state, value.run, 'm', draft, value.conversation, product, 'review-1', at); assert.deepEqual(saved.errors, {});
  return { ...value, state: saved.state, review: saved.review! };
}
test('演示意图保留多种原文候选，否定购买不制造正向意图', () => {
  assert.deepEqual(analyze('Where is my order status?').intents, ['query']);
  for (const [text, intent] of [['Is it available in green?', 'consultation'], ['I am ready to buy.', 'purchase'], ['This is a complaint about a damaged item.', 'complaint'], ['I suggest a smaller version.', 'suggestion']]) assert.ok(analyze(text).intents.includes(intent));
  assert.ok(!analyze('I am not ready to buy.').intents.includes('purchase'));
  assert.equal(analyze('Thanks.').emotion, 'unknown'); assert.equal(analyze('My item is broken.').emotion, 'unknown'); assert.equal(analyze('neutral').emotion, 'neutral');
});
test('否定只作用于当前分句，转折后的明确正向情绪仍保留', () => {
  const result = analyze('I am not angry but happy.'); assert.equal(result.emotion, 'happy');
  assert.equal(result.emotionEvidence.find(item => item.label === 'angry')!.negated, true); assert.equal(result.emotionEvidence.find(item => item.label === 'happy')!.negated, false);
  assert.equal(analyze('我并不生气，但是开心。').emotion, 'happy');
});
test('七类实体来自精确原文，未知币种与相对日期不补值', () => {
  const result = analyze('I am ready to buy 2 units of Trail Pack, size M, green, USD 100. Deliver to Berlin next week. Brand: Acme.');
  assert.deepEqual(new Set(result.entities.map(item => item.kind)), new Set(['product', 'brand', 'specification', 'price', 'quantity', 'time', 'location']));
  assert.equal(result.entities.find(item => item.kind === 'quantity')!.normalized, '2'); assert.equal(result.entities.find(item => item.kind === 'brand')!.text, 'Acme');
  assert.equal(result.entities.find(item => item.kind === 'time')!.normalized, null); assert.equal(analyze('Budget $100 tomorrow.').entities.find(item => item.kind === 'price')!.normalized, null);
  for (const entity of result.entities) assert.equal(result.message.text.slice(entity.start, entity.end), entity.text);
});
test('负数与小数数量保持原文且不变成正整数，超精度价格不截断', () => {
  const result = analyze('Need -2 units, 2.5 pieces; budget USD 100.999.');
  assert.deepEqual(result.entities.filter(item => item.kind === 'quantity').map(item => [item.text, item.normalized]), [['-2', null], ['2.5', null]]);
  assert.equal(result.entities.find(item => item.kind === 'price')!.text, 'USD 100.999'); assert.equal(result.entities.find(item => item.kind === 'price')!.normalized, null);
});
test('中文和emoji前缀保持UTF16原文位置，实体片段须选择有效出现序号', () => {
  const result = analyze('🌏 你好 green green'), draft = emptyUnderstandingDraft(result);
  const next = addManualEntity({ ...draft, entities: [] }, result.message, { kind: 'specification', text: 'green', occurrence: '2', id: 'manual' }); assert.equal(next.error, null);
  const item = next.draft.entities[0]; assert.equal(item.start, result.message.text.lastIndexOf('green')); assert.equal(result.message.text.slice(item.start, item.end), 'green');
  assert.ok(addManualEntity(draft, result.message, { kind: 'brand', text: 'not present', occurrence: '1', id: 'missing' }).error);
  assert.ok(addManualEntity(draft, result.message, { kind: 'brand', text: 'green', occurrence: '3', id: 'missing' }).error);
});
test('指代候选只来自窗口内先前顾客商品原话，不自动代入当前商品或坐席话', () => {
  const first = analyzeUnderstandingMessage(message('Trail Pack and Folding Camp Table are options.', 'first'), [], products);
  const next = analyzeUnderstandingMessage(message('Is that one available?', 'second'), [first], products);
  assert.equal(next.candidates.length, 2); assert.ok(next.questions.includes('指代')); assert.equal(emptyUnderstandingDraft(next).referentKey, '');
  assert.equal(analyze('Is that one available?').candidates.length, 0);
  const value = run('Is that one available?'); value.conversation.messages.unshift({ ...message('Trail Pack', 'agent'), from: 'agent' });
  const rerun = runUnderstanding(value.state, value.conversation, product, products, 'all', 'r2', at).run!; assert.equal(rerun.results.length, 1); assert.equal(rerun.results[0].candidates.length, 0);
});
test('窗口边界明确，不截断过长输入或把重复消息解析为两份', () => {
  const value = run(); value.conversation.messages = Array.from({ length: 21 }, (_, index) => message('Hello', 'm' + index));
  assert.ok(runUnderstanding(value.state, value.conversation, product, products, 'all', 'r2', at).error);
  assert.equal(runUnderstanding(value.state, value.conversation, product, products, 'last5', 'r2', at).run!.results.length, 5);
  value.conversation.messages = [message('x'.repeat(8001))]; assert.ok(runUnderstanding(value.state, value.conversation, product, products, 'all', 'r2', at).error);
  value.conversation.messages = [message('A'), message('B')]; assert.ok(runUnderstanding(value.state, value.conversation, product, products, 'all', 'r2', at).error);
  value.conversation.messages = []; assert.ok(runUnderstanding(value.state, value.conversation, product, products, 'all', 'r2', at).error);
});
test('解析快照不随消息改变；新消息、商品或窗口使结果过期，草稿编辑不影响解析', () => {
  const value = run(); assert.equal(runUnderstandingCurrent(value.state, value.run, value.conversation, product), true);
  value.conversation.draft = 'Unsent'; assert.equal(runUnderstandingCurrent(value.state, value.run, value.conversation, product), true);
  assert.equal(runUnderstandingCurrent({ ...value.state, window: 'last5' }, value.run, value.conversation, product), false);
  assert.equal(runUnderstandingCurrent(value.state, value.run, value.conversation, { ...product, stock: null }), false);
  const changed = appendMessage(value.conversation, message('New', 'new')); assert.equal(runUnderstandingCurrent(value.state, value.run, changed, product), false); assert.equal(value.run.results.length, 1);
  value.conversation.messages[0].text = 'changed'; assert.notEqual(value.run.results[0].message.text, 'changed');
});
test('人工核对校验原因、确认、实体位置和未解决指代，错误不留下半份记录', () => {
  const value = run('That one is available?'), draft = emptyUnderstandingDraft(value.run.results[0]); draft.questions = '';
  const invalid = saveUnderstandingReview(value.state, value.run, 'm', draft, value.conversation, product, 'bad', at);
  assert.ok(invalid.errors.reason); assert.ok(invalid.errors.review); assert.ok(invalid.errors.questions); assert.equal(invalid.state, value.state);
  const entity = analyze('green').entities[0]; draft.entities = [{ ...entity, messageId: 'm', text: 'forged' }];
  assert.ok(saveUnderstandingReview(value.state, value.run, 'm', { ...draft, reason: 'Reason', acknowledged: true }, value.conversation, product, 'bad', at).errors.entities);
});
test('核对版本保留原始标签和人工修改，命令重放不新增，旧修订不充当当前', () => {
  const value = reviewed(); const draft = { ...structuredClone(value.review.draft), emotion: 'angry', reason: 'Corrected after reading the original.', acknowledged: true };
  const next = saveUnderstandingReview(value.state, value.run, 'm', draft, value.conversation, product, 'review-2', at); assert.equal(next.review!.number, 2);
  assert.equal(value.review.draft.emotion, 'dissatisfied'); assert.equal(next.review!.original.emotion, 'dissatisfied');
  assert.equal(understandingReviewCurrent(next.state, value.review, value.conversation, product), false); assert.equal(understandingReviewCurrent(next.state, next.review!, value.conversation, product), true);
  assert.equal(saveUnderstandingReview(next.state, value.run, 'm', draft, value.conversation, product, 'review-2', at).state, next.state);
  draft.conditions = 'changed after save'; assert.notEqual(next.review!.draft.conditions, draft.conditions);
});
test('解析与核对容量达到上限时保留旧记录，重复解析命令不新增版本', () => {
  const value = reviewed();
  assert.equal(runUnderstanding(value.state, value.conversation, product, products, 'all', 'run-1', at).state, value.state);
  assert.ok(runUnderstanding({ ...value.state, runs: Array.from({ length: 20 }, (_, index) => ({ ...value.run, id: 'r' + index })) }, value.conversation, product, products, 'all', 'full', at).error);
  const state = { ...value.state, reviews: Array.from({ length: 50 }, (_, index) => ({ ...value.review, id: 'v' + index })) };
  assert.ok(saveUnderstandingReview(state, value.run, 'm', value.review.draft, value.conversation, product, 'full', at).errors.review);
});
test('回复依据版本映射随人工纠正或重新解析变化，不沿用旧结论', () => {
  const value = reviewed(); assert.deepEqual(understandingReplyVersions(value.state, value.conversation, product), { m: 'review-1' });
  const updated = saveUnderstandingReview(value.state, value.run, 'm', { ...value.review.draft, reason: 'New review', acknowledged: true }, value.conversation, product, 'review-2', at).state;
  assert.deepEqual(understandingReplyVersions(updated, value.conversation, product), { m: 'review-2' });
  const rerun = runUnderstanding(value.state, value.conversation, product, products, 'all', 'run-2', at); assert.deepEqual(understandingReplyVersions(rerun.state, value.conversation, product), {});
});
test('已核对来源随回复版本保存/载入；后续纠正、时间或消息变化拒绝旧起草和应用', () => {
  const value = reviewed(), versions = understandingReplyVersions(value.state, value.conversation, product), context = replyContext(value.conversation, product, versions), state = structuredClone(initialReplyWorkspaceState);
  let draft = emptyReplyDraft(); draft.observation = { id: value.review.id, number: 1, messageId: 'm', ruleVersion: value.run.ruleVersion, modelVersion: null, intent: '咨询', emotion: '不满', conditions: value.review.draft.conditions, questions: value.review.draft.questions, sourceContextKey: replyContextKey(context) };
  draft = generateDemoReply(context, draft, state.knowledge[0]).draft; draft.acknowledged = true;
  const saved = saveReplyVersion(state, context, draft, 'reply', at); assert.deepEqual(saved.issues, []); assert.equal(saved.version!.observation!.id, 'review-1'); assert.equal(loadReplyVersion(saved.version!).observation!.id, 'review-1');
  assert.equal(applyReplyToConversation(value.conversation, product, saved.version!, state.knowledge, versions).error, null);
  const changed = replyContext(value.conversation, product, { m: 'review-2' }); assert.ok(generateDemoReply(changed, draft, state.knowledge[0]).error); assert.ok(applyReplyToConversation(value.conversation, product, saved.version!, state.knowledge, { m: 'review-2' }).error);
  const timeChanged = structuredClone(value.conversation); timeChanged.messages[0].occurredAt = null; assert.ok(generateDemoReply(replyContext(timeChanged, product, versions), draft, state.knowledge[0]).error);
  assert.equal(value.conversation.messages.length, 1);
});
test('情绪轨迹按原消息顺序，未知断开比较；每点保留规则版本和人工来源', () => {
  const value = run(); value.conversation.messages = [message('I am satisfied.', 'a'), { ...message('Thanks.', 'b'), occurredAt: null }, message('I am angry.', 'c')];
  const next = runUnderstanding(value.state, value.conversation, product, products, 'all', 'run-2', at).run!, points = emotionTimeline(next, []);
  assert.deepEqual(points.map(item => item.emotion), ['satisfied', 'unknown', 'angry']); assert.equal(points[1].occurredAt, null); assert.ok(points[2].transition.includes('未知')); assert.ok(points.every(item => item.source === 'demo_rule'));
  const draft = { ...emptyUnderstandingDraft(next.results[2]), reason: 'Read the original', acknowledged: true };
  const saved = saveUnderstandingReview({ ...value.state, runs: [...value.state.runs, next] }, next, 'c', draft, value.conversation, product, 'review-c', at);
  assert.equal(emotionTimeline(next, saved.state.reviews)[2].source, 'operator_review'); assert.equal(next.ruleVersion, 'demo-support-lexicon-v1'); assert.equal(next.modelVersion, null);
});
test('不满或愤怒的已核对策略只调整回复参数；未知不伪装成中性', () => {
  const value = reviewed(), settings = { ...emptyReplyDraft().settings, detail: 'steps', emoji: true };
  const next = settingsForUnderstanding(settings, value.review); assert.equal(next.emotion, 'concerned'); assert.equal(next.detail, 'brief'); assert.equal(next.emoji, false); assert.equal(settings.emoji, true);
  const unknown = settingsForUnderstanding(next, { ...value.review, draft: { ...value.review.draft, emotion: 'unknown' } }); assert.equal(unknown.emotion, 'unknown');
});
test('核对记录按会话与消息分开，解析不修改原会话、草稿或人工归属', () => {
  const state = initialSupportWorkspace(initialConversations, products), before = structuredClone(state.conversations);
  const next = runUnderstanding(state.understanding, state.conversations[1], products.find(item => item.id === state.conversations[1].productId)!, products, 'all', 'alex', at);
  assert.equal(next.error, null); assert.deepEqual(state.conversations, before); assert.equal(state.conversations[1].ownership, 'pending'); assert.notEqual(understandingReplyVersions(next.state, state.conversations[0], product).m, 'review-1');
});
test('重新解析保留未改原话的历史情绪标注，历史记录不能冒充当前服务依据', () => {
  const value = reviewed(), changed = appendMessage(value.conversation, message('New question.', 'new'));
  const next = runUnderstanding(value.state, changed, product, products, 'all', 'run-2', at);
  const point = emotionTimeline(next.run!, value.state.reviews)[0]; assert.equal(point.review?.id, value.review.id); assert.equal(point.source, 'historical_review'); assert.equal(point.emotion, 'dissatisfied');
  assert.equal(understandingReviewCurrent(next.state, value.review, changed, product), false);
  const future = saveUnderstandingReview(next.state, next.run!, 'm', { ...value.review.draft, emotion: 'angry', reason: 'Later correction', acknowledged: true }, changed, product, 'future', at);
  assert.equal(emotionTimeline(value.run, future.state.reviews)[0].review?.id, value.review.id);
  changed.messages[0].text = 'Same id, changed original.';
  const edited = runUnderstanding(next.state, changed, product, products, 'all', 'run-3', at).run!; assert.equal(emotionTimeline(edited, value.state.reviews)[0].review, undefined);
});
