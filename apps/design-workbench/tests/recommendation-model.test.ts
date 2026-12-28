import test from 'node:test';
import assert from 'node:assert/strict';
import { initialConversations, products } from '../src/fixtures.ts';
import { initialSupportWorkspace } from '../src/handoff-model.ts';
import { appendMessage } from '../src/model.ts';
import { initialRecommendationState, defaultRecommendationPreferences, defaultRecommendationPolicy, recommendationCatalog, validateRecommendationPreferences, rankRecommendationCatalog, runRecommendations, recommendationRunCurrent, prepareRecommendation, applyPreparedRecommendation, saveRecommendationFeedback, latestRecommendationFeedback, saveRecommendationPolicy, seedRecommendationSet, addFeedbackEvaluationCase, compareRecommendationPolicies } from '../src/recommendation-model.ts';
const at = '2026-10-30T01:00:00Z', catalog = recommendationCatalog(products);
const preferences = (patch = {}) => ({ ...defaultRecommendationPreferences, ...patch });
function computed() {
  const state = initialSupportWorkspace(initialConversations, products), conversation = state.conversations[0];
  state.recommendations.preferences[conversation.id] = preferences({ terms: 'Trail Pack', specification: 'green' });
  const next = runRecommendations(state.recommendations, conversation, catalog, {}, 'run-1', at); assert.deepEqual(next.errors, {});
  state.recommendations = next.state;
  return { state, conversation, run: next.run! };
}
test('偏好按完整字面词匹配，中英文、空格、正则字符不扩展成查询', () => {
  const facts = structuredClone(catalog); facts[1].description += ' 你好🌏 [A+B]';
  const ranked = rankRecommendationCatalog(facts, preferences({ terms: 'Trail Pack; 你好🌏; [A+B]' }), defaultRecommendationPolicy);
  assert.equal(ranked.candidates.length, 1); assert.deepEqual(ranked.candidates[0].matched, ['Trail Pack', '你好🌏', '[A+B]']);
  assert.equal(rankRecommendationCatalog(catalog, preferences({ terms: '.*' }), defaultRecommendationPolicy).candidates.length, 0);
});
test('未知库存与零库存分别保留，硬筛选不能把未知视为有库存', () => {
  const all = rankRecommendationCatalog(catalog, preferences(), defaultRecommendationPolicy);
  assert.equal(all.candidates.find(item => item.product.id === 'camp-lamp')!.eligibility, 'stock_unknown');
  assert.equal(all.candidates.find(item => item.product.id === 'storage-bag')!.eligibility, 'out_of_stock');
  const filtered = rankRecommendationCatalog(catalog, preferences({ availableOnly: true }), defaultRecommendationPolicy);
  assert.equal(filtered.candidates.length, 2); assert.match(filtered.excluded.find(item => item.productId === 'camp-lamp')!.reasons[0], /未知/);
});
test('预算、类目、排除词先于加分，无可比币种时不换汇', () => {
  const ranked = rankRecommendationCatalog(catalog, preferences({ category: '户外露营', maxPrice: '40', excluded: 'Trail Pack' }), defaultRecommendationPolicy);
  assert.deepEqual(ranked.candidates.map(item => item.product.id), ['camp-lamp']); assert.equal(ranked.excluded.length, 3);
  assert.equal(rankRecommendationCatalog(catalog, preferences({ maxPrice: '40', currency: 'unknown' }), defaultRecommendationPolicy).candidates.length, 0);
  for (const maxPrice of ['-1', '0', '1.001', '1e2', 'NaN', '1000001']) assert.ok(validateRecommendationPreferences(preferences({ maxPrice })).maxPrice);
  assert.ok(validateRecommendationPreferences(preferences({ maxPrice: '40', currency: 'unknown' })).currency);
});
test('相同匹配点用SKU及ID稳定排序，未命中词与证据可回看', () => {
  const p = preferences({ terms: 'camp; missing' });
  const a = rankRecommendationCatalog(catalog, p, defaultRecommendationPolicy), b = rankRecommendationCatalog([...catalog].reverse(), p, defaultRecommendationPolicy);
  assert.deepEqual(a.candidates, b.candidates); assert.deepEqual(a.candidates[0].unmatched, ['missing']); assert.match(a.candidates[0].contributions[0], /文字命中/);
});
test('计算固定原话、商品、偏好和规则；不制造模型版本', () => {
  const value = computed(), saved = structuredClone(value.run);
  value.state.recommendations.preferences[value.conversation.id].terms = 'changed';
  const changed = structuredClone(catalog); changed[1].stock = 0;
  assert.deepEqual(value.run, saved); assert.equal(value.run.modelVersion, null); assert.equal(value.run.catalog[1].stock, 42);
  assert.equal(recommendationRunCurrent(value.state.recommendations, value.run, value.conversation, catalog, {}), false);
});
test('新消息、人工归属、商品、策略、核对版本或新计算使旧预览失效', () => {
  const { state, conversation, run } = computed();
  for (const c of [appendMessage(conversation, { id: 'new', from: 'customer', text: 'changed', time: '样例', occurredAt: null }), { ...conversation, ownership: 'pending' as const }]) assert.equal(recommendationRunCurrent(state.recommendations, run, c, catalog, {}), false);
  const facts = structuredClone(catalog); facts[1].stock = 0; assert.equal(recommendationRunCurrent(state.recommendations, run, conversation, facts, {}), false);
  assert.equal(recommendationRunCurrent(state.recommendations, run, conversation, catalog, { 'msg-1048-2': 'review-new' }), false);
  const rerun = runRecommendations(state.recommendations, conversation, catalog, {}, 'run-2', at); assert.equal(recommendationRunCurrent(rerun.state, run, conversation, catalog, {}), false);
  const policy = saveRecommendationPolicy(state.recommendations, '库存优先', '检查偏离', { content: 0, category: 0, stock: 10, budget: 0 }, 'policy-2', at);
  assert.equal(recommendationRunCurrent(policy.state, run, conversation, catalog, {}), false);
});
test('导入的历史原话核对不能随新消息重新变成当前偏好依据', () => {
  const { state, conversation } = computed();
  state.recommendations.preferences[conversation.id].review = { id: 'review-1', number: 1, messageId: 'msg-1048-1', conditions: '条件', questions: '规格' };
  const next = runRecommendations(state.recommendations, conversation, catalog, { 'msg-1048-1': 'review-1' }, 'run-2', at);
  assert.ok(next.errors.review); assert.equal(next.run, null);
});
test('答复预览保留未知规格，确认后只改变草稿和使用记录，防重复及内容篡改', () => {
  const { state, conversation, run } = computed(), before = structuredClone(state);
  const prepared = prepareRecommendation(state.recommendations, run, 'trail-pack', conversation, catalog, {}, 'prepare-1').prepared!;
  assert.match(prepared.text, /verify the requested option \(green\)/);
  assert.ok(applyPreparedRecommendation(state, prepared, catalog, {}, false, at).error);
  const forged = structuredClone(prepared); forged.text = 'Guaranteed green stock'; assert.ok(applyPreparedRecommendation(state, forged, catalog, {}, true, at).error);
  const forgedRun = structuredClone(run); forgedRun.candidates[0].product.stock = 999; assert.ok(prepareRecommendation(state.recommendations, forgedRun, 'trail-pack', conversation, catalog, {}, 'bad').error);
  const next = applyPreparedRecommendation(state, prepared, catalog, {}, true, at); assert.equal(next.error, null);
  assert.equal(next.state.conversations[0].draft, prepared.text); assert.deepEqual(next.state.conversations[0].messages, before.conversations[0].messages); assert.equal(next.state.recommendations.uses.length, 1);
  assert.ok(applyPreparedRecommendation(next.state, prepared, catalog, {}, true, at).error); assert.deepEqual(state, before);
});
test('原草稿变化、人工归属及库存缺口阻止预览应用，原草稿归档', () => {
  const { state, conversation, run } = computed(); conversation.draft = 'Prior draft';
  const prepared = prepareRecommendation(state.recommendations, run, 'trail-pack', conversation, catalog, {}, 'prepare-1').prepared!;
  const next = applyPreparedRecommendation(state, prepared, catalog, {}, true, at); assert.equal(next.state.conversations[0].archivedDraft, 'Prior draft');
  conversation.draft = 'Edited meanwhile'; assert.ok(applyPreparedRecommendation(state, prepared, catalog, {}, true, at).error);
  const all = runRecommendations({ ...state.recommendations, preferences: {} }, conversation, catalog, {}, 'all', at); assert.equal(all.errors.run, undefined);
  for (const id of ['camp-lamp', 'storage-bag']) assert.ok(prepareRecommendation(all.state, all.run!, id, conversation, catalog, {}, id).error);
});
test('反馈修订保留历史但最新一份才作为核对结论，负面必须有理由', () => {
  const { state, run } = computed();
  assert.ok(saveRecommendationFeedback(state.recommendations, run, 'trail-pack', 'irrelevant', ' ', 'f0', at).error);
  const a = saveRecommendationFeedback(state.recommendations, run, 'trail-pack', 'irrelevant', '颜色没有核实', 'f1', at); assert.equal(a.error, null); assert.ok(a.feedback!.improvement);
  const b = saveRecommendationFeedback(a.state, run, 'trail-pack', 'relevant', '内容相关，规格仍需核对', 'f2', at); assert.equal(b.feedback!.number, 2); assert.equal(b.state.feedback.length, 2);
  assert.equal(latestRecommendationFeedback(b.state, run.id, 'trail-pack')!.id, 'f2'); assert.ok(addFeedbackEvaluationCase(b.state, a.feedback!, 'old', at).error);
  const set = addFeedbackEvaluationCase(b.state, b.feedback!, 'set-1', at); assert.equal(set.error, null); assert.equal(set.state.sets[0].cases[0].source, 'operator_review'); assert.ok(addFeedbackEvaluationCase(set.state, b.feedback!, 'dup', at).error);
  const combined = seedRecommendationSet(set.state, catalog, 'set-2', at); assert.equal(combined.state.sets[1].cases.length, 4); assert.equal(combined.state.sets[1].cases.filter(item => item.source === 'operator_review').length, 1); assert.equal(combined.state.sets[0].cases.length, 1);
  const altered = structuredClone(run); altered.candidates[0].points = 999; assert.ok(saveRecommendationFeedback(b.state, altered, 'trail-pack', 'relevant', 'changed', 'forged', at).error);
});
test('固定相同样本及商品快照比较策略，内容命中与可答复分开计算', () => {
  const seeded = seedRecommendationSet(structuredClone(initialRecommendationState), catalog, 'set-1', at); assert.equal(seeded.error, null);
  const newPolicy = saveRecommendationPolicy(seeded.state, '库存优先', '检查对内容相关性的影响', { content: 0, category: 0, stock: 10, budget: 0 }, 'policy-2', at); assert.equal(newPolicy.error, null);
  const result = compareRecommendationPolicies(newPolicy.state, 'comparison', at); assert.equal(result.error, null);
  const snapshot = result.state.comparisons[0]; assert.equal(snapshot.rows.filter(item => item.before?.product.id === item.case.expectedProductId).length, 3);
  assert.equal(snapshot.rows.filter(item => item.after?.product.id === item.case.expectedProductId).length, 2);
  assert.equal(snapshot.rows.filter(item => item.before?.eligibility === 'prepare').length, 1);
  assert.equal(snapshot.rows[1].before!.product.id, 'camp-lamp'); assert.equal(snapshot.rows[1].after!.product.id, 'camp-table');
  seeded.state.sets[0].cases[0].catalog[0].stock = 0; assert.equal(snapshot.rows[0].case.catalog[0].stock, 120);
  assert.ok(seedRecommendationSet(result.state, catalog, 'dup', at).error);
});
test('无候选和期望商品被硬筛除分别保留依据，评估不能自动重标期望', () => {
  const seeded = seedRecommendationSet(structuredClone(initialRecommendationState), catalog, 'set-1', at);
  seeded.state.sets[0].cases[1].preferences.availableOnly = true;
  seeded.state.sets[0].cases[2].preferences.terms = 'unmatched';
  const policy = saveRecommendationPolicy(seeded.state, '另一权重', '固定样例比对', { content: 3, category: 2, stock: 1, budget: 1 }, 'p2', at);
  const result = compareRecommendationPolicies(policy.state, 'comparison', at).state.comparisons[0];
  assert.match(result.rows[1].beforeExcluded[0], /未知/); assert.equal(result.rows[2].before, null); assert.equal(result.rows[2].case.expectedProductId, 'storage-bag');
});
