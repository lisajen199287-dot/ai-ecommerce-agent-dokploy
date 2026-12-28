import { initializeLifecycle, lifecycleCanRespond, lifecycleServiceContext } from './conversation-lifecycle.ts';
import { confirmHandoff, requestHandoff, type Conversation } from './model.ts';
import type { ReplyProduct } from './reply-model';
import { initialUnderstandingState, type UnderstandingState } from './understanding-model.ts';
import { initialInteractionState, type InteractionState } from './interaction-model.ts';
import { initialRecommendationState, type RecommendationState } from './recommendation-model.ts';
import { initialServiceAnalyticsState, type ServiceAnalyticsState } from './service-analytics-state.ts';

export const handoffRuleVersion = 'demo-handoff-rules-v1';
export type HandoffSignal = { category: 'human' | 'urgency' | 'exception' | 'negative' | 'purchase' | 'negation'; messageId: string; start: number; end: number; text: string; rule: string };
export type HandoffAssessment = { contextKey: string; ruleVersion: string; signals: HandoffSignal[]; suggestion: 'request' | 'review' | 'followup' | 'continue'; explanation: string; checkedAt: string };
export type DecisionInput = { choice: 'request' | 'followup' | 'continue'; reason: string; priority: 'normal' | 'urgent'; acknowledged: boolean };
export const emptyHandoffDecision: DecisionInput = { choice: 'request', reason: '', priority: 'normal', acknowledged: false };
export type HandoffPhase = 'package_ready' | 'delivery_failed' | 'receipt_unknown' | 'awaiting_acceptance' | 'accepted' | 'closed';
export type DeliveryScenario = 'delivered' | 'failed' | 'unknown';
export type HandoffPackage = { version: number; contextKey: string; capturedAt: string | null; conversationId: string; customerName: string; subject: string; product: ReplyProduct; orderIdentity: 'unverified'; messages: Conversation['messages']; historicalDrafts: string[]; reason: string };
export type HandoffAttempt = { id: string; number: number; packageVersion: number; operationKey: string; initialResult: DeliveryScenario; result: DeliveryScenario; at: string; receipt: string | null; reconciledAt: string | null };
export type HandoffEvent = { id: string; at: string | null; label: string; detail: string };
export type HandoffClosure = { outcome: 'resolved' | 'unresolved'; timing: 'appropriate' | 'too_early' | 'too_late' | 'unrated'; explanation: string; recordedAt: string; contextKey: string };
export type HandoffClosureDraft = { outcome: '' | HandoffClosure['outcome']; timing: HandoffClosure['timing']; explanation: string; acknowledged: boolean };
export type HandoffCase = { id: string; mode: 'local_simulation'; conversationId: string; target: 'current_demo_operator'; priority: 'normal' | 'urgent'; phase: HandoffPhase; requestedAt: string | null; acceptedAt: string | null; packages: HandoffPackage[]; attempts: HandoffAttempt[]; events: HandoffEvent[]; closure: HandoffClosure | null };
export type SupportWorkspaceState = { conversations: Conversation[]; interaction: InteractionState; understanding: UnderstandingState; recommendations: RecommendationState; analytics: ServiceAnalyticsState; handoff: { cases: HandoffCase[]; assessments: Record<string, HandoffAssessment>; inputs: Record<string, DecisionInput>; reviews: { id: string; conversationId: string; assessment: HandoffAssessment; input: DecisionInput; caseId: string | null; at: string }[]; selectedCaseId: string | null; filter: 'all' | 'pending' | 'accepted' | 'closed'; view: 'queue' | 'metrics'; scenarios: Record<string, DeliveryScenario>; receiptChecks: Record<string, 'delivered' | 'not_delivered'>; closureDrafts: Record<string, HandoffClosureDraft> } };
type Transition = { state: SupportWorkspaceState; error: string | null; caseId?: string };
const productSnapshot = (product: ReplyProduct): ReplyProduct => ({ id: product.id, english: product.english, sku: product.sku, stock: product.stock });
export const handoffContextKey = (conversation: Conversation, product: ReplyProduct) => JSON.stringify({ lifecycle: lifecycleServiceContext(conversation), id: conversation.id, name: conversation.name, subject: conversation.subject, product: productSnapshot(product), messages: conversation.messages, latestDraft: conversation.draft || conversation.archivedDraft });
function capturePackage(conversation: Conversation, product: ReplyProduct, reason: string, version: number, at: string | null, previous: string[] = []): HandoffPackage {
  return structuredClone({ version, capturedAt: at, contextKey: handoffContextKey(conversation, product), conversationId: conversation.id, customerName: conversation.name, subject: conversation.subject, product: productSnapshot(product), orderIdentity: 'unverified', messages: conversation.messages, historicalDrafts: [...new Set([...previous, conversation.draft, conversation.archivedDraft].filter(Boolean))], reason });
}
export const latestHandoffPackage = (item: HandoffCase) => item.packages.at(-1)!;
export function assessHandoff(conversation: Conversation, product: ReplyProduct, now: string): HandoffAssessment {
  const signals: HandoffSignal[] = [];
  const patterns: [HandoffSignal['category'], string, RegExp][] = [
    ['human', 'explicit-human', /\b(?:speak with a person|speak to a human|talk to a human|human agent|need a human|need an agent)\b|(?:转人工|需要人工|找人工|人工客服)/gi],
    ['urgency', 'urgent-word', /\b(?:urgent|immediately|deadline)\b|(?:紧急|马上处理)/gi],
    ['exception', 'exception-word', /\b(?:chargeback|payment failed|damaged|broken|refund dispute)\b|(?:支付失败|破损|退款争议)/gi],
    ['negative', 'negative-expression', /\b(?:angry|frustrated|unacceptable|upset)\b|(?:生气|失望|投诉)/gi],
    ['purchase', 'purchase-expression', /\b(?:ready to buy|ready to purchase|buy today|place an order|bulk order)\b|(?:准备下单|马上购买|批量采购)/gi],
  ];
  const latestIntent: Partial<Record<HandoffSignal['category'], 'positive' | 'negative'>> = {};
  const negation = /\b(?:do not need a human|don't need a human|no need for a human|not ready to buy|not ready to purchase|not urgent|not angry|not frustrated)\b|(?:不需要人工|不用转人工|不要转人工|不准备下单|并不生气)/gi;
  for (const message of conversation.messages.filter(item => item.from === 'customer').slice(-20)) {
    const negativeMatches = [...message.text.matchAll(negation)];
    for (const match of negativeMatches) signals.push({ category: 'negation', rule: 'negation-review', messageId: message.id, start: match.index!, end: match.index! + match[0].length, text: match[0] });
    const negatedHuman = negativeMatches.some(match => /human|人工/i.test(match[0]));
    for (const [category, rule, regex] of patterns) {
      const matches = [...message.text.matchAll(regex)];
      const denied = category === 'human' ? negatedHuman : category === 'purchase' ? negativeMatches.some(match => /buy|purchase|下单/i.test(match[0])) : category === 'urgency' ? negativeMatches.some(match => /urgent/i.test(match[0])) : category === 'negative' ? negativeMatches.some(match => /angry|frustrated|生气/i.test(match[0])) : false;
      if (denied) { latestIntent[category] = 'negative'; continue; }
      if (matches.length) latestIntent[category] = 'positive';
      for (const match of matches) signals.push({ category, rule, messageId: message.id, start: match.index!, end: match.index! + match[0].length, text: match[0] });
    }
  }
  const effective = signals.filter(item => latestIntent[item.category] !== 'negative');
  const has = (category: HandoffSignal['category']) => effective.some(item => item.category === category);
  const suggestion = has('human') || has('urgency') ? 'request' : has('exception') || has('negative') ? 'review' : has('purchase') ? 'followup' : 'continue';
  const explanation = { request: '存在明确人工或紧急表述，优先人工核对转接时机。', review: '存在售后异常或负面用词，先核对原话和业务资料。', followup: '存在购买表述线索，建议优先跟进；不直接代表应转人工。', continue: '当前样例规则没有正向触发，继续核对资料；不代表问题简单或无需人工。' }[suggestion];
  return { contextKey: handoffContextKey(conversation, product), ruleVersion: handoffRuleVersion, signals: effective, suggestion, explanation, checkedAt: now };
}
export function initialSupportWorkspace(conversations: Conversation[], products: ReplyProduct[]): SupportWorkspaceState {
  const state: SupportWorkspaceState = { conversations: structuredClone(conversations).map(initializeLifecycle), interaction: structuredClone(initialInteractionState), understanding: structuredClone(initialUnderstandingState), recommendations: structuredClone(initialRecommendationState), analytics: structuredClone(initialServiceAnalyticsState), handoff: { cases: [], assessments: {}, inputs: {}, reviews: [], selectedCaseId: null, filter: 'all', view: 'queue', scenarios: {}, receiptChecks: {}, closureDrafts: {} } };
  for (const conversation of state.conversations.filter(item => item.ownership === 'pending')) {
    const product = products.find(item => item.id === conversation.productId); if (!product) continue;
    const id = `DEMO-HANDOFF-${conversation.id}`;
    state.handoff.cases.push({ id, conversationId: conversation.id, target: 'current_demo_operator', mode: 'local_simulation', priority: 'normal', phase: 'package_ready', requestedAt: null, acceptedAt: null, packages: [capturePackage(conversation, product, conversation.reason || '初始待接续样例', 1, null)], attempts: [], events: [{ id: `initial-${id}`, at: null, label: '初始本地样例', detail: '请求时间未知；未运行投递演示，当前尚未人工接管。' }], closure: null });
    state.handoff.selectedCaseId ||= id;
  }
  return state;
}
const failure = (state: SupportWorkspaceState, error: string): Transition => ({ state, error });
const replaceCase = (state: SupportWorkspaceState, next: HandoffCase, conversations = state.conversations): Transition => ({ state: { ...state, conversations, handoff: { ...state.handoff, cases: state.handoff.cases.map(item => item.id === next.id ? next : item) } }, error: null, caseId: next.id });
export function handoffPackageCurrent(state: SupportWorkspaceState, item: HandoffCase, product: ReplyProduct) { const conversation = state.conversations.find(row => row.id === item.conversationId); return !!conversation && product.id === conversation.productId && latestHandoffPackage(item).contextKey === handoffContextKey(conversation, product); }
export function beginHandoff(state: SupportWorkspaceState, conversationId: string, product: ReplyProduct, input: { reason: string; priority: 'normal' | 'urgent'; expectedContextKey: string; id: string; at: string }): Transition {
  const existing = state.handoff.cases.find(item => item.conversationId === conversationId && item.phase !== 'closed');
  if (existing) return { state, error: null, caseId: existing.id };
  const conversation = state.conversations.find(item => item.id === conversationId);
  if (!conversation || !lifecycleCanRespond(conversation) || product.id !== conversation.productId || conversation.ownership !== 'assistant') return failure(state, '会话或归属已变化，请回到当前会话核对。');
  if (handoffContextKey(conversation, product) !== input.expectedContextKey) return failure(state, '消息、商品或草稿已变化，请重新核对接续内容。');
  if (!input.reason.trim() || input.reason.length > 500 || !['normal', 'urgent'].includes(input.priority)) return failure(state, '填写1至500字符的转接原因及有效优先级。');
  if (state.handoff.cases.length >= 20 || state.handoff.cases.some(item => item.id === input.id)) return failure(state, '当前预览最多20个接续记录，或记录标识已存在。');
  const item: HandoffCase = { id: input.id, conversationId, target: 'current_demo_operator', mode: 'local_simulation', priority: input.priority, phase: 'package_ready', requestedAt: input.at, acceptedAt: null, packages: [capturePackage(conversation, product, input.reason.trim(), 1, input.at)], attempts: [], events: [{ id: input.id, at: input.at, label: '本地请求已保存', detail: '已冻结自动起草，消息与历史草稿已固定；尚未投递或接管。' }], closure: null };
  return { state: { ...state, conversations: state.conversations.map(row => row.id === conversationId ? requestHandoff(row, input.reason.trim()) : row), handoff: { ...state.handoff, cases: [...state.handoff.cases, item], selectedCaseId: item.id } }, error: null, caseId: item.id };
}
export function saveHandoffDecision(state: SupportWorkspaceState, conversationId: string, product: ReplyProduct, input: DecisionInput, id: string, at: string): Transition {
  const replay = state.handoff.reviews.find(item => item.id === id);
  if (replay) return { state, error: null, caseId: replay.caseId || undefined };
  const conversation = state.conversations.find(item => item.id === conversationId), assessment = state.handoff.assessments[conversationId];
  if (!conversation || !assessment || assessment.contextKey !== handoffContextKey(conversation, product)) return failure(state, '先检查当前消息，旧线索不能作为本次决定的依据。');
  if (!input.acknowledged || !input.reason.trim() || input.reason.length > 500 || !['request', 'followup', 'continue'].includes(input.choice)) return failure(state, '填写核对原因并确认已核对当前消息与资料。');
  if (state.handoff.reviews.length >= 30) return failure(state, '当前预览最多保留30条核对结论。');
  const result = input.choice === 'request' ? beginHandoff(state, conversationId, product, { reason: input.reason, priority: input.priority, expectedContextKey: assessment.contextKey, id, at }) : { state, error: null, caseId: undefined };
  if (result.error) return result;
  return { ...result, state: { ...result.state, handoff: { ...result.state.handoff, reviews: [...result.state.handoff.reviews, structuredClone({ id, conversationId, assessment, input, caseId: result.caseId || null, at })] } } };
}
export function runLocalHandoffDelivery(state: SupportWorkspaceState, caseId: string, product: ReplyProduct, packageVersion: number, scenario: DeliveryScenario, commandId: string, at: string): Transition {
  const item = state.handoff.cases.find(row => row.id === caseId); if (!item) return failure(state, '接续记录不存在。');
  if (item.events.some(event => event.id === commandId)) return { state, error: null, caseId };
  if (!['package_ready', 'delivery_failed'].includes(item.phase)) return failure(state, item.phase === 'receipt_unknown' ? '回执未知，先核对本地回执，不能直接重试。' : '当前阶段不能重新投递。');
  if (!handoffPackageCurrent(state, item, product) || latestHandoffPackage(item).version !== packageVersion) return failure(state, '接续包已过期，先核对当前消息并另存包版本。');
  if (!['delivered', 'failed', 'unknown'].includes(scenario)) return failure(state, '选择有效本地验证场景。');
  const attempt: HandoffAttempt = { id: commandId, number: item.attempts.length + 1, packageVersion, operationKey: `${item.id}:package-${packageVersion}:current-demo-operator`, initialResult: scenario, result: scenario, at, receipt: scenario === 'delivered' ? `LOCAL-${commandId}` : null, reconciledAt: null };
  return replaceCase(state, { ...item, phase: scenario === 'delivered' ? 'awaiting_acceptance' : scenario === 'failed' ? 'delivery_failed' : 'receipt_unknown', attempts: [...item.attempts, attempt], events: [...item.events, { id: commandId, at, label: { delivered: '本地投递演示已完成', failed: '本地投递失败', unknown: '本地回执未知' }[scenario], detail: scenario === 'delivered' ? '仍需当前演示坐席确认；不是Zendesk投递回执。' : scenario === 'failed' ? '自动起草保持停止，原接续包与历史草稿保留，可从原包重试。' : '可能已投递，先核对结果后再决定是否重试。' }] });
}
export function reconcileLocalHandoff(state: SupportWorkspaceState, caseId: string, attemptId: string, result: 'delivered' | 'not_delivered', commandId: string, at: string): Transition {
  const item = state.handoff.cases.find(row => row.id === caseId); if (!item) return failure(state, '接续记录不存在。');
  if (item.events.some(event => event.id === commandId)) return { state, error: null, caseId };
  if (item.phase !== 'receipt_unknown' || item.attempts.at(-1)?.id !== attemptId) return failure(state, '只核对当前未知回执，旧尝试不能改变当前状态。');
  if (!['delivered', 'not_delivered'].includes(result)) return failure(state, '选择有效本地回执结果。');
  return replaceCase(state, { ...item, phase: result === 'delivered' ? 'awaiting_acceptance' : 'delivery_failed', attempts: item.attempts.map(attempt => attempt.id === attemptId ? { ...attempt, result: result === 'delivered' ? 'delivered' : 'failed', reconciledAt: at, receipt: result === 'delivered' ? `LOCAL-CHECK-${commandId}` : null } : attempt), events: [...item.events, { id: commandId, at, label: '已核对本地未知回执', detail: result === 'delivered' ? '本地场景确认已投递，保持等待人工确认，不重复新增尝试。' : '本地场景确认未投递，允许从原包重试，机器人保持停止。' }] });
}
export function refreshHandoffPackage(state: SupportWorkspaceState, caseId: string, product: ReplyProduct, expectedContextKey: string, commandId: string, at: string): Transition {
  const item = state.handoff.cases.find(row => row.id === caseId), conversation = state.conversations.find(row => row.id === item?.conversationId);
  if (!item || !conversation) return failure(state, '接续记录或会话不存在。');
  if (item.events.some(event => event.id === commandId)) return { state, error: null, caseId };
  if (['receipt_unknown', 'accepted', 'closed'].includes(item.phase)) return failure(state, '先核对未知回执；已接管或结案的包保留为历史依据。');
  if (expectedContextKey !== handoffContextKey(conversation, product) || product.id !== conversation.productId) return failure(state, '当前资料又有变化，请重新核对。');
  if (handoffPackageCurrent(state, item, product)) return failure(state, '接续包与当前资料一致，无需新增版本。');
  const previous = latestHandoffPackage(item), next = capturePackage(conversation, product, previous.reason, previous.version + 1, at, previous.historicalDrafts);
  return replaceCase(state, { ...item, phase: 'package_ready', packages: [...item.packages, next], events: [...item.events, { id: commandId, at, label: `接续包另存为版本${next.version}`, detail: '原包、尝试与回执保留；新版本需重新运行本地投递演示。' }] });
}
export function acceptLocalHandoff(state: SupportWorkspaceState, caseId: string, product: ReplyProduct, packageVersion: number, commandId: string, at: string): Transition {
  const item = state.handoff.cases.find(row => row.id === caseId), conversation = state.conversations.find(row => row.id === item?.conversationId);
  if (!item || !conversation) return failure(state, '接续记录或会话不存在。');
  if (item.events.some(event => event.id === commandId)) return { state, error: null, caseId };
  if (!lifecycleCanRespond(conversation) || item.phase !== 'awaiting_acceptance' || conversation.ownership !== 'pending') return failure(state, '只有本地投递已核对、仍待人工的记录可确认接管。');
  if (!handoffPackageCurrent(state, item, product) || latestHandoffPackage(item).version !== packageVersion) return failure(state, '有新消息或资料变化，请先更新接续包，不能确认旧版本。');
  return replaceCase(state, { ...item, phase: 'accepted', acceptedAt: at, events: [...item.events, { id: commandId, at, label: '当前演示坐席已确认接管', detail: '本地会话归属转为人工，自动起草保持停止；没有调用平台分派。' }] }, state.conversations.map(row => row.id === conversation.id ? confirmHandoff(row) : row));
}
export function closeLocalHandoff(state: SupportWorkspaceState, caseId: string, input: Omit<HandoffClosure, 'recordedAt' | 'contextKey'> & { acknowledged: boolean; expectedContextKey: string }, product: ReplyProduct, commandId: string, at: string): Transition {
  const item = state.handoff.cases.find(row => row.id === caseId), conversation = state.conversations.find(row => row.id === item?.conversationId);
  if (!item || !conversation) return failure(state, '接续记录或会话不存在。');
  if (item.events.some(event => event.id === commandId)) return { state, error: null, caseId };
  if (item.phase !== 'accepted' || conversation.ownership !== 'human' || product.id !== conversation.productId) return failure(state, '当前演示坐席确认接管并核对商品后才能记录处理结果。');
  if (input.expectedContextKey !== handoffContextKey(conversation, product)) return failure(state, '当前会话又有新资料，先重新核对处理结果。');
  if (!input.acknowledged || !input.explanation.trim() || input.explanation.length > 1000 || !['resolved', 'unresolved'].includes(input.outcome) || !['appropriate', 'too_early', 'too_late', 'unrated'].includes(input.timing)) return failure(state, '填写1至1000字符的处理说明，选择有效结果并确认已核对。');
  const closure: HandoffClosure = { outcome: input.outcome, timing: input.timing, explanation: input.explanation.trim(), recordedAt: at, contextKey: handoffContextKey(conversation, product) };
  return replaceCase(state, { ...item, phase: 'closed', closure, events: [...item.events, { id: commandId, at, label: '本地处理结果已记录', detail: input.outcome === 'resolved' ? '运营人员记录已解决；未关闭Zendesk工单，机器人未恢复。' : '运营人员记录未解决；不将结案记录计为问题已解决。' }] });
}
export function collaborationSummary(cases: HandoffCase[]) {
  const closed = cases.filter(item => item.closure), timing = closed.filter(item => item.closure!.timing !== 'unrated'), accepted = cases.filter(item => item.acceptedAt);
  const elapsed = accepted.flatMap(item => { const start = item.requestedAt ? Date.parse(item.requestedAt) : NaN, end = Date.parse(item.acceptedAt!); return Number.isFinite(start) && Number.isFinite(end) && end >= start ? [end - start] : []; });
  return { requests: cases.length, accepted: accepted.length, closed: closed.length, resolved: closed.filter(item => item.closure!.outcome === 'resolved').length, timingRated: timing.length, timingAppropriate: timing.filter(item => item.closure!.timing === 'appropriate').length, elapsedSamples: elapsed.length, averageLocalElapsedMs: elapsed.length ? elapsed.reduce((sum, value) => sum + value, 0) / elapsed.length : null, transferAccuracy: null, consumerSatisfaction: null };
}
