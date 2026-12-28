import { lifecycleCanRespond, lifecycleServiceContext } from './conversation-lifecycle.ts';
import type { Product } from './fixtures';
import type { Conversation } from './model';
import type { UnderstandingReview } from './understanding-model';

export const recommendationRuleVersion = 'demo-content-match-v1';
export type CatalogFact = Pick<Product, 'id' | 'name' | 'english' | 'sku' | 'category' | 'description' | 'price' | 'stock'> & { currency: 'USD' };
export type RecommendationPreferences = { terms: string; excluded: string; category: string; maxPrice: string; currency: 'USD' | 'unknown'; availableOnly: boolean; requireTerm: boolean; specification: string; review: { id: string; number: number; messageId: string; conditions: string; questions: string } | null };
export const defaultRecommendationPreferences: RecommendationPreferences = { terms: '', excluded: '', category: 'all', maxPrice: '', currency: 'USD', availableOnly: false, requireTerm: true, specification: '', review: null };
export type RecommendationPolicy = { id: string; number: number; name: string; reason: string; at: string | null; weights: { content: number; category: number; stock: number; budget: number } };
export const defaultRecommendationPolicy: RecommendationPolicy = { id: 'policy-1', number: 1, name: '文字相关优先', reason: '演示规则初始版本，未经业务评审', at: null, weights: { content: 4, category: 2, stock: 1, budget: 1 } };
export type RecommendationCandidate = { product: CatalogFact; matched: string[]; unmatched: string[]; points: number; contributions: string[]; eligibility: 'prepare' | 'stock_unknown' | 'out_of_stock'; gaps: string[] };
export type RecommendationRun = { id: string; number: number; conversationId: string; at: string; contextKey: string; preferences: RecommendationPreferences; policy: RecommendationPolicy; catalog: CatalogFact[]; messages: Conversation['messages']; ruleVersion: string; modelVersion: null; candidates: RecommendationCandidate[]; excluded: { productId: string; name: string; reasons: string[] }[] };
export type RecommendationFeedback = { id: string; number: number; runId: string; productId: string; source: 'operator_review'; relevance: 'relevant' | 'irrelevant' | 'unrated'; reason: string; improvement: string | null; at: string; run: RecommendationRun };
export type RecommendationCase = { id: string; source: 'fictional' | 'operator_review'; label: string; feedbackId: string | null; preferences: RecommendationPreferences; catalog: CatalogFact[]; expectedProductId: string };
export type RecommendationSet = { id: string; number: number; at: string; cases: RecommendationCase[] };
export type RecommendationComparison = { id: string; set: RecommendationSet; before: RecommendationPolicy; after: RecommendationPolicy; at: string; rows: { case: RecommendationCase; before: RecommendationCandidate | null; after: RecommendationCandidate | null; beforeExcluded: string[]; afterExcluded: string[] }[] };
export type PreparedRecommendation = { id: string; run: RecommendationRun; candidate: RecommendationCandidate; previousDraft: string; text: string };
export type RecommendationState = { preferences: Record<string, RecommendationPreferences>; policyId: string; policies: RecommendationPolicy[]; runs: RecommendationRun[]; selectedRunIds: Record<string, string>; selectedProductIds: Record<string, string>; feedback: RecommendationFeedback[]; feedbackDrafts: Record<string, { relevance: RecommendationFeedback['relevance']; reason: string }>; events: { id: string; runId: string; productId: string; source: 'operator'; kind: 'view' | 'select' | 'draft'; at: string }[]; uses: { id: string; prepared: PreparedRecommendation; at: string }[]; sets: RecommendationSet[]; selectedSetId: string; beforePolicyId: string; afterPolicyId: string; comparisons: RecommendationComparison[]; selectedComparisonId: string; view: 'candidates' | 'evaluation' };
export const initialRecommendationState: RecommendationState = { preferences: {}, policyId: 'policy-1', policies: [defaultRecommendationPolicy], runs: [], selectedRunIds: {}, selectedProductIds: {}, feedback: [], feedbackDrafts: {}, events: [], uses: [], sets: [], selectedSetId: '', beforePolicyId: 'policy-1', afterPolicyId: 'policy-1', comparisons: [], selectedComparisonId: '', view: 'candidates' };
export const recommendationCatalog = (products: Product[]): CatalogFact[] => products.map(({ id, name, english, sku, category, description, price, stock }) => ({ id, name, english, sku, category, description, price, stock, currency: 'USD' }));
export const preferenceTerms = (text: string) => [...new Set(text.split(/[\n;；]/).map(item => item.trim()).filter(Boolean))];
export function validateRecommendationPreferences(value: RecommendationPreferences) {
  const errors: Record<string, string> = {};
  for (const key of ['terms', 'excluded'] as const) if (preferenceTerms(value[key]).length > 10 || preferenceTerms(value[key]).some(item => item.length > 50) || value[key].length > 1000) errors[key] = '最多10项，每项50字符，使用换行或分号分隔。';
  if (value.maxPrice && (!/^\d+(\.\d{1,2})?$/.test(value.maxPrice) || !Number.isFinite(Number(value.maxPrice)) || Number(value.maxPrice) <= 0 || Number(value.maxPrice) > 1000000)) errors.maxPrice = '输入大于0、不超过1,000,000的金额，最多2位小数。';
  if (value.maxPrice && value.currency !== 'USD') errors.currency = '币种未知，无法与USD商品比较。请先核实币种。';
  if (value.specification.length > 300) errors.specification = '待核实规格最多300字符。';
  return errors;
}
export function rankRecommendationCatalog(catalog: CatalogFact[], preferences: RecommendationPreferences, policy: RecommendationPolicy) {
  const candidates: RecommendationCandidate[] = [], excluded: RecommendationRun['excluded'] = [];
  const terms = preferenceTerms(preferences.terms), negative = preferenceTerms(preferences.excluded);
  for (const product of catalog) {
    const text = [product.name, product.english, product.category, product.description, product.sku].join('\n').toLocaleLowerCase();
    const matched = terms.filter(term => text.includes(term.toLocaleLowerCase())), unmatched = terms.filter(term => !matched.includes(term));
    const reasons = negative.filter(term => text.includes(term.toLocaleLowerCase())).map(term => `文字包含排除词「${term}」`);
    if (preferences.category !== 'all' && product.category !== preferences.category) reasons.push('类目不符');
    if (terms.length && preferences.requireTerm && !matched.length) reasons.push('没有匹配偏好词');
    if (preferences.maxPrice && (preferences.currency !== product.currency || product.price > Number(preferences.maxPrice))) reasons.push(preferences.currency !== product.currency ? '价格币种不可比较' : '超出预算上限');
    if (preferences.availableOnly && (product.stock === null || product.stock <= 0)) reasons.push(product.stock === null ? '库存未知，不能确认为有库存' : '商品层库存为0');
    if (reasons.length) { excluded.push({ productId: product.id, name: product.name, reasons }); continue; }
    const weights = policy.weights, contributions = [`文字命中${matched.length}项 × ${weights.content}点`];
    let points = matched.length * weights.content;
    if (preferences.category !== 'all') { points += weights.category; contributions.push(`类目符合 +${weights.category}点`); }
    if (product.stock !== null && product.stock > 0) { points += weights.stock; contributions.push(`商品层有库存记录 +${weights.stock}点`); }
    if (preferences.maxPrice && preferences.currency === product.currency && product.price <= Number(preferences.maxPrice)) { points += weights.budget; contributions.push(`预算内 +${weights.budget}点`); }
    const eligibility = product.stock === null ? 'stock_unknown' : product.stock <= 0 ? 'out_of_stock' : 'prepare';
    const gaps = ['快照不证明实时库存、市场可售或送达时间', ...(preferences.specification.trim() ? [`需另核实具体规格：${preferences.specification.trim()}`] : ['具体规格尚未核实'])];
    candidates.push({ product: structuredClone(product), matched, unmatched, points, contributions, eligibility, gaps });
  }
  candidates.sort((a, b) => b.points - a.points || a.product.sku.localeCompare(b.product.sku, 'en') || a.product.id.localeCompare(b.product.id, 'en'));
  return { candidates, excluded };
}
export const recommendationContextKey = (conversation: Conversation, catalog: CatalogFact[], preferences: RecommendationPreferences, policy: RecommendationPolicy, reviewVersions: Record<string, string>) => JSON.stringify({ conversation: { lifecycle: lifecycleServiceContext(conversation), id: conversation.id, productId: conversation.productId, ownership: conversation.ownership, messages: conversation.messages }, catalog, preferences, policy, reviewVersions });
export function runRecommendations(state: RecommendationState, conversation: Conversation, catalog: CatalogFact[], reviewVersions: Record<string, string>, id: string, at: string) {
  const preferences = state.preferences[conversation.id] || defaultRecommendationPreferences, policy = state.policies.find(item => item.id === state.policyId);
  const errors = validateRecommendationPreferences(preferences);
  if (!catalog.length || new Set(catalog.map(item => item.id)).size !== catalog.length) errors.catalog = '需要非空且商品ID不重复的商品快照。';
  if (!policy) errors.policy = '策略不存在，请选择已保存版本。';
  if (preferences.review && (reviewVersions[preferences.review.messageId] !== preferences.review.id || conversation.messages.filter(item => item.from === 'customer').at(-1)?.id !== preferences.review.messageId)) errors.review = '导入的原话核对版本已失效，请重新导入或解除关联。';
  if (state.runs.some(item => item.id === id)) errors.run = '该计算已记录，不能重复创建。';
  if (Object.keys(errors).length) return { state, errors, run: null };
  const run: RecommendationRun = structuredClone({ id, number: Math.max(0, ...state.runs.map(item => item.number)) + 1, conversationId: conversation.id, at, contextKey: recommendationContextKey(conversation, catalog, preferences, policy!, reviewVersions), preferences, policy: policy!, catalog, messages: conversation.messages, ruleVersion: recommendationRuleVersion, modelVersion: null, ...rankRecommendationCatalog(catalog, preferences, policy!) });
  return { state: { ...state, runs: [...state.runs, run].slice(-30), selectedRunIds: { ...state.selectedRunIds, [conversation.id]: id }, selectedProductIds: { ...state.selectedProductIds, [id]: run.candidates[0]?.product.id || '' } }, run, errors };
}
export function recommendationRunCurrent(state: RecommendationState, run: RecommendationRun, conversation: Conversation, catalog: CatalogFact[], reviewVersions: Record<string, string>) {
  const policy = state.policies.find(item => item.id === state.policyId);
  return !!policy && state.runs.filter(item => item.conversationId === conversation.id).at(-1)?.id === run.id && JSON.stringify(state.runs.find(item => item.id === run.id)) === JSON.stringify(run) && (!run.preferences.review || (reviewVersions[run.preferences.review.messageId] === run.preferences.review.id && conversation.messages.filter(item => item.from === 'customer').at(-1)?.id === run.preferences.review.messageId)) && run.contextKey === recommendationContextKey(conversation, catalog, state.preferences[conversation.id] || defaultRecommendationPreferences, policy, reviewVersions);
}
export function preferencesFromReview(current: RecommendationPreferences, review: UnderstandingReview): RecommendationPreferences {
  return { ...current, terms: [...new Set(review.draft.entities.filter(item => item.kind === 'product').map(item => item.text))].join('; '), specification: [...new Set(review.draft.entities.filter(item => item.kind === 'specification').map(item => item.text))].join('; '), review: { id: review.id, number: review.number, messageId: review.messageId, conditions: review.draft.conditions, questions: review.draft.questions } };
}
export function prepareRecommendation(state: RecommendationState, run: RecommendationRun, productId: string, conversation: Conversation, catalog: CatalogFact[], reviewVersions: Record<string, string>, id: string) {
  if (!recommendationRunCurrent(state, run, conversation, catalog, reviewVersions)) return { prepared: null, error: '消息、商品、偏好、策略或原话核对已变更，请重新计算候选。' };
  const candidate = run.candidates.find(item => item.product.id === productId);
  if (!lifecycleCanRespond(conversation)) return { prepared: null, error: '会话已结束或状态依据已变化，请先核对会话轨迹。' };
  if (conversation.ownership !== 'assistant') return { prepared: null, error: '会话已进入人工流程，自动答复草稿准备保持停止。' };
  if (!candidate || candidate.eligibility !== 'prepare') return { prepared: null, error: '商品库存为0或未知，先核实商品事实再准备答复。' };
  const text = `Based on the catalog text, ${candidate.product.english} may be worth checking. The listed price is USD ${candidate.product.price.toFixed(2)}. ${run.preferences.specification.trim() ? `I still need to verify the requested option (${run.preferences.specification.trim()}), ` : 'I still need to verify the exact option, '}current stock in your market and delivery timing before confirming availability.`;
  return { prepared: structuredClone({ id, run, candidate, previousDraft: conversation.draft, text }), error: null };
}
export function applyPreparedRecommendation<T extends { conversations: Conversation[]; recommendations: RecommendationState }>(state: T, prepared: PreparedRecommendation, catalog: CatalogFact[], reviewVersions: Record<string, string>, acknowledged: boolean, at: string): { state: T; error: string | null } {
  if (state.recommendations.uses.some(item => item.id === prepared.id)) return { state, error: '此预览已写入草稿，请勿重复提交。' };
  const conversation = state.conversations.find(item => item.id === prepared.run.conversationId);
  if (!acknowledged) return { state, error: '请先确认商品事实、未核实条件及草稿变更。' };
  if (!conversation || conversation.draft !== prepared.previousDraft) return { state, error: '原草稿已改变，请关闭预览重新核对。' };
  const fresh = prepareRecommendation(state.recommendations, prepared.run, prepared.candidate.product.id, conversation, catalog, reviewVersions, prepared.id);
  if (fresh.error || JSON.stringify(fresh.prepared) !== JSON.stringify(prepared)) return { state, error: fresh.error || '预览内容与当前依据不一致，请重新准备。' };
  return { state: { ...state, conversations: state.conversations.map(item => item.id === conversation.id ? { ...item, draft: prepared.text, archivedDraft: item.draft || item.archivedDraft } : item), recommendations: { ...state.recommendations, uses: [...state.recommendations.uses, { id: prepared.id, prepared: structuredClone(prepared), at }].slice(-30), events: [...state.recommendations.events, { id: prepared.id, runId: prepared.run.id, productId: prepared.candidate.product.id, source: 'operator' as const, kind: 'draft' as const, at }].slice(-100) } }, error: null };
}
export const latestRecommendationFeedback = (state: RecommendationState, runId: string, productId: string) => state.feedback.filter(item => item.runId === runId && item.productId === productId).at(-1);
export function saveRecommendationFeedback(state: RecommendationState, run: RecommendationRun, productId: string, relevance: RecommendationFeedback['relevance'], reason: string, id: string, at: string) {
  if (JSON.stringify(state.runs.find(item => item.id === run.id)) !== JSON.stringify(run)) return { state, error: '候选快照不存在或已改变，不能保存反馈。', feedback: null };
  if (!run.candidates.some(item => item.product.id === productId)) return { state, error: '反馈必须对应该次计算中的候选商品。', feedback: null };
  if (!reason.trim() || reason.length > 500) return { state, error: '填写1–500字符核对理由；修改结论时保留原因。', feedback: null };
  if (state.feedback.some(item => item.id === id)) return { state, error: '该反馈已保存。', feedback: null };
  const feedback: RecommendationFeedback = structuredClone({ id, number: (latestRecommendationFeedback(state, run.id, productId)?.number || 0) + 1, runId: run.id, productId, relevance, reason: reason.trim(), improvement: relevance === 'irrelevant' ? `核对匹配条件或商品文字：${reason.trim()}` : null, source: 'operator_review', at, run });
  return { state: { ...state, feedback: [...state.feedback, feedback].slice(-50) }, error: null, feedback };
}
export function saveRecommendationPolicy(state: RecommendationState, name: string, reason: string, weights: RecommendationPolicy['weights'], id: string, at: string) {
  if (!name.trim() || name.length > 60 || !reason.trim() || reason.length > 300 || Object.values(weights).some(item => !Number.isInteger(item) || item < 0 || item > 10) || !Object.values(weights).some(item => item > 0)) return { state, error: '填写策略名称及调整原因，权重为0–10整数，至少一项大于0。' };
  if (state.policies.some(item => item.id === id) || state.policies.length >= 20) return { state, error: '策略ID已使用或已达20个演示版本上限。' };
  const policy: RecommendationPolicy = structuredClone({ id, number: Math.max(...state.policies.map(item => item.number)) + 1, name: name.trim(), reason: reason.trim(), weights, at });
  return { state: { ...state, policies: [...state.policies, policy], policyId: id, afterPolicyId: id }, error: null };
}
export function seedRecommendationSet(state: RecommendationState, catalog: CatalogFact[], id: string, at: string) {
  if (state.sets.some(item => item.cases.some(row => row.source === 'fictional'))) return { state, error: '已载入虚构样例，选择已有样本版本即可。' };
  const rows = [{ terms: 'fold; camp', expected: 'camp-table', label: '折叠露营桌' }, { terms: 'camp; lantern', expected: 'camp-lamp', label: '营地照明（库存未知）' }, { terms: 'travel; organizer', expected: 'storage-bag', label: '旅行收纳（库存为0）' }];
  if (rows.some(item => !catalog.some(product => product.id === item.expected))) return { state, error: '当前商品快照缺少演示目标商品，不能生成期望结果。' };
  const previousCases = state.sets.find(item => item.id === state.selectedSetId)?.cases || [];
  if (previousCases.length + rows.length > 30 || state.sets.length >= 30) return { state, error: '已达30个演示样本或30个样本版本上限。' };
  const set: RecommendationSet = structuredClone({ id, number: state.sets.length + 1, at, cases: [...previousCases, ...rows.map((item, index) => ({ id: `${id}-${index}`, source: 'fictional' as const, label: item.label, feedbackId: null, preferences: { ...defaultRecommendationPreferences, terms: item.terms }, catalog, expectedProductId: item.expected }))] });
  return { state: { ...state, sets: [...state.sets, set], selectedSetId: id }, error: null };
}
export function addFeedbackEvaluationCase(state: RecommendationState, feedback: RecommendationFeedback, id: string, at: string) {
  if (latestRecommendationFeedback(state, feedback.runId, feedback.productId)?.id !== feedback.id || feedback.relevance !== 'relevant') return { state, error: '只有该候选最新的相关结论可作为运营核对期望；负面反馈只进入改进事项。' };
  const previous = state.sets.find(item => item.id === state.selectedSetId);
  if (previous?.cases.some(item => item.feedbackId === feedback.id)) return { state, error: '此反馈已加入当前样本版本。' };
  const row: RecommendationCase = structuredClone({ id: `${feedback.runId}/${feedback.productId}`, source: 'operator_review', label: feedback.reason, feedbackId: feedback.id, preferences: feedback.run.preferences, catalog: feedback.run.catalog, expectedProductId: feedback.productId });
  const cases = [...(previous?.cases || []).filter(item => item.id !== row.id), row];
  if (cases.length > 30 || state.sets.length >= 30) return { state, error: '已达30个演示样本或30个样本版本上限。' };
  const set: RecommendationSet = { id, number: state.sets.length + 1, at, cases };
  return { state: { ...state, sets: [...state.sets, set], selectedSetId: id }, error: null };
}
export function compareRecommendationPolicies(state: RecommendationState, id: string, at: string) {
  const set = state.sets.find(item => item.id === state.selectedSetId), before = state.policies.find(item => item.id === state.beforePolicyId), after = state.policies.find(item => item.id === state.afterPolicyId);
  if (!set?.cases.length || !before || !after || before.id === after.id) return { state, error: '选择有样本的固定版本及两个不同策略，再运行比较。' };
  const rows = set.cases.map(row => { const a = rankRecommendationCatalog(row.catalog, row.preferences, before), b = rankRecommendationCatalog(row.catalog, row.preferences, after); return { case: row, before: a.candidates[0] || null, after: b.candidates[0] || null, beforeExcluded: a.excluded.find(item => item.productId === row.expectedProductId)?.reasons || [], afterExcluded: b.excluded.find(item => item.productId === row.expectedProductId)?.reasons || [] }; });
  const comparison: RecommendationComparison = structuredClone({ id, set, before, after, rows, at });
  return { state: { ...state, comparisons: [...state.comparisons, comparison].slice(-20), selectedComparisonId: id }, error: null };
}
