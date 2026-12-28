import type { Conversation, Message } from './model';
import type { ReplyProduct, ReplySettings } from './reply-model';
import { literalRanges, timestamp, validDate } from './interaction-model.ts';

export const understandingRuleVersion = 'demo-support-lexicon-v1';
export const intentNames = { unknown: '待判断', query: '查询', consultation: '咨询', purchase: '购买', complaint: '投诉', suggestion: '建议' };
export const emotionNames = { unknown: '待判断', happy: '高兴', satisfied: '满意', neutral: '中性', dissatisfied: '不满', angry: '愤怒', mixed: '混合表述' };
export const entityNames = { product: '商品', brand: '品牌', specification: '规格', price: '价格', quantity: '数量', time: '时间', location: '地点' };
export type Intent = keyof typeof intentNames;
export type Emotion = keyof typeof emotionNames;
export type EntityKind = keyof typeof entityNames;
export type TextSpan = { messageId: string; start: number; end: number; text: string };
export type UnderstandingEntity = TextSpan & { id: string; kind: EntityKind; normalized: string | null; detail: string; productId?: string; origin: 'rule' | 'operator' };
export type MeaningCandidate = { key: string; productId: string; productName: string; evidence: TextSpan };
export type MessageUnderstanding = { message: Message; intents: Intent[]; intentEvidence: (TextSpan & { label: Intent })[]; emotion: Emotion; emotionEvidence: (TextSpan & { label: Emotion; negated: boolean })[]; entities: UnderstandingEntity[]; reference: TextSpan | null; candidates: MeaningCandidate[]; conditions: string; questions: string };
export type UnderstandingRun = { id: string; number: number; conversationId: string; contextKey: string; ruleVersion: string; modelVersion: null; at: string; window: 'last5' | 'all'; catalog: ReplyProduct[]; results: MessageUnderstanding[] };
export type UnderstandingDraft = { intents: Intent[]; emotion: Emotion; entities: UnderstandingEntity[]; referentKey: string; conditions: string; questions: string; reason: string; acknowledged: boolean };
export type UnderstandingReview = { id: string; number: number; runId: string; runNumber: number; conversationId: string; messageId: string; original: MessageUnderstanding; draft: UnderstandingDraft; source: 'operator_review'; ruleVersion: string; modelVersion: null; savedAt: string };
export type UnderstandingState = { runs: UnderstandingRun[]; reviews: UnderstandingReview[]; drafts: Record<string, UnderstandingDraft>; selectedRunIds: Record<string, string>; selectedMessageIds: Record<string, string>; selectedReviewIds: Record<string, string>; followupReviewIds: Record<string, string>; uses: { id: string; reviewId: string; target: 'reply' | 'handoff'; at: string; previousSettings?: ReplySettings; nextSettings?: ReplySettings }[]; window: 'last5' | 'all' };
export const initialUnderstandingState: UnderstandingState = { runs: [], reviews: [], drafts: {}, selectedRunIds: {}, selectedMessageIds: {}, selectedReviewIds: {}, followupReviewIds: {}, uses: [], window: 'last5' };
export const understandingContextKey = (conversation: Conversation, product: ReplyProduct) => JSON.stringify({ id: conversation.id, name: conversation.name, product: { id: product.id, english: product.english, sku: product.sku, stock: product.stock }, messages: conversation.messages });
export const understandingDraftKey = (runId: string, messageId: string) => JSON.stringify([runId, messageId]);
const span = (message: Message, start: number, end: number): TextSpan => ({ messageId: message.id, start, end, text: message.text.slice(start, end) });
const validSpan = (evidence: TextSpan, message: Message) => evidence.messageId === message.id && Number.isInteger(evidence.start) && Number.isInteger(evidence.end) && evidence.start >= 0 && evidence.end > evidence.start && evidence.end <= message.text.length && message.text.slice(evidence.start, evidence.end) === evidence.text;
const negated = (text: string, index: number) => /(?:\bnot\b|\bnever\b|\bdon't\b|\bno longer\b|不|没|并非)[^.!?。！？]{0,16}$/iu.test(text.slice(Math.max(0, index - 40), index).split(/\b(?:but|however|yet)\b|但是|但|不过|可是/iu).at(-1)!);
export function strategyForEmotion(emotion: Emotion) {
  return emotion === 'angry' ? '先核对原话和人工接续时机；不自动转接。' : emotion === 'dissatisfied' ? '先回应顾虑，缩短答复，核对待核实问题。' : emotion === 'unknown' || emotion === 'mixed' ? '先澄清诉求，不按未知标签承诺结果。' : '按明确问题继续核对商品和服务资料。';
}
export function settingsForUnderstanding(settings: ReplySettings, review: UnderstandingReview): ReplySettings { return ['angry', 'dissatisfied'].includes(review.draft.emotion) ? { ...settings, emotion: 'concerned', detail: 'brief', emoji: false } : { ...settings, emotion: 'unknown' }; }
function normalizeEntity(kind: EntityKind, text: string) {
  if (kind === 'price') { const explicit = /^(?:USD|EUR|GBP|CNY|JPY)\s*\d+(?:\.\d{1,2})?$|^\d+(?:\.\d{1,2})?\s*(?:USD|EUR|GBP|CNY|JPY)$/i.test(text); return { normalized: explicit ? text.toUpperCase() : null, detail: explicit ? '原文明示币种；金额不等于已确认报价。' : '币种或金额格式待核验；不截断原文，不按符号推断币种。' }; }
  if (kind === 'quantity') { const words: Record<string, number> = { one: 1, two: 2, three: 3, four: 4, five: 5 }; const n = words[text.toLowerCase()] ?? Number(text); return { normalized: Number.isInteger(n) && n > 0 && n <= 10000 ? String(n) : null, detail: '原文数量；计量单位及订单尚未核验。' }; }
  if (kind === 'time') return { normalized: validDate(text) ? text : null, detail: validDate(text) ? '原文日期；业务时区和交付承诺尚未核验。' : '相对时间待核验，不推断具体日期。' };
  return { normalized: text, detail: kind === 'brand' ? '原文明示的品牌文字，未核对商品主数据。' : kind === 'location' ? '原文地点词语，不代表收货地址已核验。' : kind === 'product' ? '演示目录名称命中，不代表已核验具体规格。' : '原文规格文字，库存与交付尚未核验。' };
}
function extractEntities(message: Message, catalog: ReplyProduct[]) {
  const entities: UnderstandingEntity[] = [];
  const add = (kind: EntityKind, start: number, end: number, productId?: string) => { if (entities.some(item => item.kind === kind && item.start === start && item.end === end)) return; const evidence = span(message, start, end); entities.push({ ...evidence, id: `${message.id}:${kind}:${start}:${end}`, kind, ...normalizeEntity(kind, evidence.text), ...(productId ? { productId } : {}), origin: 'rule' }); };
  for (const product of catalog) for (const [start, end] of literalRanges(message.text, product.english)) if (!/[\p{L}\p{N}_]/u.test(message.text[start - 1] || '') && !/[\p{L}\p{N}_]/u.test(message.text[end] || '')) add('product', start, end, product.id);
  const patterns: [EntityKind, RegExp, number?][] = [
    ['brand', /(?:\bbrand\s*[:：]\s*|品牌\s*[:：]\s*)([\p{L}\p{N}_-]{1,40})/giu, 1],
    ['specification', /\b(?:green|blue|black|red|size\s+[A-Z0-9-]{1,12})\b|绿色|蓝色|黑色|红色/giu],
    ['price', /\b(?:USD|EUR|GBP|CNY|JPY)\s*[+-]?\d+(?:[.,]\d+)*\b|(?<![\p{L}\p{N}_.])[+-]?\d+(?:[.,]\d+)*\s*(?:USD|EUR|GBP|CNY|JPY)\b|[$€£¥]\s*[+-]?\d+(?:[.,]\d+)*\b/giu],
    ['quantity', /(?<![\p{L}\p{N}_.])([+-]?\d+(?:\.\d+)?|one|two|three|four|five)\s+(?:units?|pieces?|items?)\b/giu, 1],
    ['quantity', /(?<![\d.])([+-]?\d+(?:\.\d+)?)\s*(?:件|个)/gu, 1],
    ['time', /\b\d{4}-\d{2}-\d{2}\b|\b(?:next week|tomorrow|today)\b|下周|明天|今天/giu],
    ['location', /\b(?:Berlin|London|New York)\b|北京|上海/giu],
  ];
  for (const [kind, regex, capture] of patterns) for (const match of message.text.matchAll(regex)) { const part = capture ? match[capture] : match[0], start = match.index! + match[0].indexOf(part); add(kind, start, start + part.length); }
  return entities.sort((a, b) => a.start - b.start || a.end - b.end);
}
export function analyzeUnderstandingMessage(message: Message, previous: MessageUnderstanding[], catalog: ReplyProduct[]): MessageUnderstanding {
  const intentEvidence: MessageUnderstanding['intentEvidence'] = [], emotionEvidence: MessageUnderstanding['emotionEvidence'] = [];
  const intentRules: [Intent, RegExp][] = [ ['query', /\b(?:where is|order status|track|check|when)\b|查询|查一下|什么时候/giu], ['consultation', /\b(?:available|options|size|color|in stock)\b|咨询|规格|库存|颜色/giu], ['purchase', /\b(?:ready to buy|place an order|buy today|ready to purchase)\b|准备下单|马上购买/giu], ['complaint', /\b(?:complaint|unacceptable|damaged|broken|refund dispute)\b|投诉|破损|退款争议/giu], ['suggestion', /\b(?:suggest|suggestion|recommend that)\b|建议|希望增加/giu] ];
  for (const [label, regex] of intentRules) for (const match of message.text.matchAll(regex)) if (!negated(message.text, match.index!)) intentEvidence.push({ ...span(message, match.index!, match.index! + match[0].length), label });
  const emotionRules: [Emotion, RegExp][] = [ ['happy', /\b(?:happy|glad|delighted)\b|高兴|开心/giu], ['satisfied', /\b(?:satisfied|works perfectly)\b|满意|很合适/giu], ['neutral', /\b(?:neutral)\b|情绪中性/giu], ['dissatisfied', /\b(?:disappointed|frustrated|unhappy|dissatisfied)\b|失望|不满/giu], ['angry', /\b(?:angry|furious|outraged)\b|愤怒|生气/giu] ];
  for (const [label, regex] of emotionRules) for (const match of message.text.matchAll(regex)) emotionEvidence.push({ ...span(message, match.index!, match.index! + match[0].length), label, negated: negated(message.text, match.index!) });
  const intents = [...new Set(intentEvidence.map(item => item.label))];
  const emotions = [...new Set(emotionEvidence.filter(item => !item.negated).map(item => item.label))];
  const referenceMatch = /\b(?:it|that one|the same one)\b|它|那个|同款/iu.exec(message.text);
  const reference = referenceMatch ? span(message, referenceMatch.index, referenceMatch.index + referenceMatch[0].length) : null;
  const candidates: MeaningCandidate[] = [];
  if (reference) for (const prior of previous) for (const entity of prior.entities.filter(item => item.kind === 'product' && item.productId)) if (!candidates.some(item => item.productId === entity.productId)) candidates.push({ key: `${entity.messageId}:${entity.start}:${entity.productId}`, productId: entity.productId!, productName: entity.text, evidence: { messageId: entity.messageId, start: entity.start, end: entity.end, text: entity.text } });
  const entities = extractEntities(message, catalog);
  const questions = [reference ? candidates.length ? '请核对指代表达对应哪条先前商品原话。' : '缺少可用的先前商品原话，请澄清所指对象。' : '', entities.some(item => item.kind === 'time' && !item.normalized) ? '请核实相对时间及业务时区，不能承诺交付日期。' : '', entities.some(item => item.kind === 'price' && !item.normalized) ? '请核实价格币种。' : ''].filter(Boolean).join('\n');
  return structuredClone({ message, intents: intents.length ? intents : ['unknown'], intentEvidence, emotion: emotions.length > 1 ? 'mixed' : emotions[0] || 'unknown', emotionEvidence, entities, reference, candidates, conditions: reference ? '原话包含指代表达，须核对先前商品及当前具体诉求。' : '按当前原话核对商品、规格及实际服务条件，不推断身份或承诺。', questions });
}
export function runUnderstanding(state: UnderstandingState, conversation: Conversation, product: ReplyProduct, catalog: ReplyProduct[], window: UnderstandingRun['window'], id: string, at: string) {
  const fail = (error: string) => ({ state, run: null, error });
  if (state.runs.some(item => item.id === id)) return { state, run: state.runs.find(item => item.id === id)!, error: null };
  if (state.runs.length >= 20) return fail('本轮最多保留20次解析，旧版本仍在；刷新会重置。');
  if (product.id !== conversation.productId || !['last5', 'all'].includes(window)) return fail('商品或消息窗口无效，请重新核对。');
  const all = conversation.messages.filter(item => item.from === 'customer'), messages = window === 'last5' ? all.slice(-5) : all;
  if (!messages.length) return fail('当前窗口没有顾客原始消息，无法解析。');
  if (messages.length > 20 || messages.some(item => item.text.length > 8000) || catalog.length > 100) return fail('演示解析最多20条顾客消息、每条8000字符及100个商品；请缩小窗口。');
  if (new Set(messages.map(item => item.id)).size !== messages.length) return fail('当前窗口存在重复消息标识，先核对原始记录。');
  const results: MessageUnderstanding[] = [];
  for (const message of messages) results.push(analyzeUnderstandingMessage(message, results, catalog));
  const run: UnderstandingRun = structuredClone({ id, number: state.runs.filter(item => item.conversationId === conversation.id).length + 1, conversationId: conversation.id, contextKey: understandingContextKey(conversation, product), ruleVersion: understandingRuleVersion, modelVersion: null, at, window, catalog, results });
  return { error: null, run, state: { ...state, runs: [...state.runs, run], selectedRunIds: { ...state.selectedRunIds, [conversation.id]: id }, selectedMessageIds: { ...state.selectedMessageIds, [conversation.id]: results.at(-1)!.message.id }, window } };
}
export const emptyUnderstandingDraft = (result: MessageUnderstanding): UnderstandingDraft => structuredClone({ intents: result.intents, emotion: result.emotion, entities: result.entities, referentKey: '', conditions: result.conditions, questions: result.questions, reason: '', acknowledged: false });
export function addManualEntity(draft: UnderstandingDraft, message: Message, input: { kind: EntityKind; text: string; occurrence: string; id: string }) {
  if (!Object.hasOwn(entityNames, input.kind) || !input.text || input.text.length > 200 || !/^\d+$/.test(input.occurrence) || +input.occurrence < 1) return { draft, error: '选择实体类型、1至200字符的原文片段和有效出现序号。' };
  const ranges = literalRanges(message.text, input.text), range = ranges[+input.occurrence - 1];
  if (!range) return { draft, error: '原话中没有这个片段或出现序号，请按原文填写。' };
  if (draft.entities.length >= 50) return { draft, error: '单条消息最多保留50个实体。' };
  const [start, end] = range;
  if (draft.entities.some(item => item.kind === input.kind && item.start === start && item.end === end)) return { draft, error: '同类型原文实体已存在。' };
  const evidence = span(message, start, end);
  return { error: null, draft: { ...draft, acknowledged: false, entities: [...draft.entities, { ...evidence, id: input.id, kind: input.kind, ...normalizeEntity(input.kind, evidence.text), origin: 'operator' as const }] } };
}
export function runUnderstandingCurrent(state: UnderstandingState, run: UnderstandingRun, conversation: Conversation, product: ReplyProduct) { return run.id === state.runs.filter(item => item.conversationId === conversation.id).at(-1)?.id && run.window === state.window && run.contextKey === understandingContextKey(conversation, product); }
export function validateUnderstandingDraft(draft: UnderstandingDraft, result: MessageUnderstanding) {
  const errors: Record<string, string> = {};
  if (!draft.intents.length || draft.intents.length > 6 || new Set(draft.intents).size !== draft.intents.length || draft.intents.some(item => !Object.hasOwn(intentNames, item)) || draft.intents.includes('unknown') && draft.intents.length > 1) errors.intents = '至少选择一种意图；待判断不能与其他意图并选。';
  if (!Object.hasOwn(emotionNames, draft.emotion)) errors.emotion = '选择有效情绪标签。';
  if (!draft.conditions.trim() || draft.conditions.length > 1000) errors.conditions = '语义条件需为1至1000字符。';
  if (draft.questions.length > 1000) errors.questions = '待核实问题最多1000字符。';
  if (!draft.reason.trim() || draft.reason.length > 500) errors.reason = '填写1至500字符的核对或纠正原因。';
  if (!draft.acknowledged) errors.review = '确认已核对原话、线索及人工修改。';
  if (draft.referentKey && !result.candidates.some(item => item.key === draft.referentKey)) errors.referent = '指代对象必须来自本次保留的先前商品原话。';
  if (result.reference && !draft.referentKey && !draft.questions.trim()) errors.questions = '指代仍未解决，请保留待核实问题。';
  if (draft.entities.length > 50 || new Set(draft.entities.map(item => item.id)).size !== draft.entities.length || draft.entities.some(item => !Object.hasOwn(entityNames, item.kind) || !validSpan(item, result.message))) errors.entities = '实体必须保持有效原文位置、类型和唯一标识。';
  return errors;
}
export function saveUnderstandingReview(state: UnderstandingState, run: UnderstandingRun, messageId: string, draft: UnderstandingDraft, conversation: Conversation, product: ReplyProduct, id: string, at: string) {
  if (state.reviews.some(item => item.id === id)) return { state, review: state.reviews.find(item => item.id === id)!, errors: {} };
  const result = run.results.find(item => item.message.id === messageId);
  if (!result || !runUnderstandingCurrent(state, run, conversation, product)) return { state, review: null, errors: { review: '消息、商品或解析版本已变化，请重新解析后核对；旧版本保留。' } };
  const errors = validateUnderstandingDraft(draft, result); if (Object.keys(errors).length) return { state, review: null, errors };
  if (state.reviews.length >= 50) return { state, review: null, errors: { review: '本轮最多保留50份人工核对版本。' } };
  const review: UnderstandingReview = structuredClone({ id, number: state.reviews.filter(item => item.conversationId === conversation.id && item.messageId === messageId).length + 1, runId: run.id, runNumber: run.number, conversationId: conversation.id, messageId, original: result, draft, source: 'operator_review', ruleVersion: run.ruleVersion, modelVersion: null, savedAt: at });
  return { errors: {}, review, state: { ...state, reviews: [...state.reviews, review], drafts: { ...state.drafts, [understandingDraftKey(run.id, messageId)]: { ...draft, reason: draft.reason.trim(), acknowledged: false } }, selectedReviewIds: { ...state.selectedReviewIds, [understandingDraftKey(run.id, messageId)]: id } } };
}
export function understandingReviewCurrent(state: UnderstandingState, review: UnderstandingReview, conversation: Conversation, product: ReplyProduct) {
  const run = state.runs.find(item => item.id === review.runId);
  return !!run && runUnderstandingCurrent(state, run, conversation, product) && state.reviews.filter(item => item.runId === run.id && item.messageId === review.messageId).at(-1)?.id === review.id;
}
export function understandingReplyVersions(state: UnderstandingState, conversation: Conversation, product: ReplyProduct): Record<string, string> {
  const run = state.runs.filter(item => item.conversationId === conversation.id).at(-1);
  if (!run || !runUnderstandingCurrent(state, run, conversation, product)) return {};
  return Object.fromEntries(run.results.flatMap(result => { const review = state.reviews.filter(item => item.runId === run.id && item.messageId === result.message.id).at(-1); return review ? [[result.message.id, review.id]] : []; }));
}
export function emotionTimeline(run: UnderstandingRun, reviews: UnderstandingReview[]) {
  const reviewFor = (result: MessageUnderstanding | undefined) => result ? reviews.filter(item => item.conversationId === run.conversationId && item.runNumber <= run.number && item.messageId === result.message.id && JSON.stringify(item.original.message) === JSON.stringify(result.message)).at(-1) : undefined;
  return run.results.map((result, index) => {
    const review = reviewFor(result), previousResult = run.results[index - 1], previousReview = reviewFor(previousResult);
    const emotion = review?.draft.emotion || result.emotion, previousEmotion = previousReview?.draft.emotion || previousResult?.emotion;
    const source = review ? review.runId === run.id ? 'operator_review' : 'historical_review' : 'demo_rule';
    const comparable = previousEmotion && !['unknown', 'mixed'].includes(previousEmotion) && !['unknown', 'mixed'].includes(emotion);
    const transition = !index ? '窗口内第一条顾客消息' : comparable ? `${previousReview && review ? '人工核对标签（可能含历史记录）' : '线索标签，需核对'}：${emotionNames[previousEmotion]} → ${emotionNames[emotion]}` : '存在未知或混合表述，暂不比较变化';
    return { result, review, emotion, source, transition, strategy: strategyForEmotion(emotion), ruleVersion: review?.ruleVersion || run.ruleVersion, modelVersion: null, occurredAt: timestamp(result.message.occurredAt) === null ? null : result.message.occurredAt! };
  });
}
