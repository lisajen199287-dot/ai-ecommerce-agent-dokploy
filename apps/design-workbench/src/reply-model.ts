import { lifecycleCanRespond, lifecycleServiceContext } from './conversation-lifecycle.ts';
import type { Conversation } from './model';

export type ReplyProduct = { id: string; english: string; sku: string; stock: number | null };
export type ReplyObservation = { id: string; number: number; ruleVersion: string; modelVersion: null; messageId: string; intent: string; emotion: string; conditions: string; questions: string; sourceContextKey: string };
export type ReplyContext = { lifecycle?: ReturnType<typeof lifecycleServiceContext>; reviewVersions: Record<string, string>; conversationId: string; customerName: string; ownership: Conversation['ownership']; product: ReplyProduct; messages: { id: string; from: string; text: string; occurredAt: string | null }[] };
export const replyContext = (conversation: Conversation, product: ReplyProduct, reviewVersions: Record<string, string> = {}): ReplyContext => structuredClone({ lifecycle: lifecycleServiceContext(conversation), reviewVersions, conversationId: conversation.id, customerName: conversation.name, ownership: conversation.ownership, product: { id: product.id, english: product.english, sku: product.sku, stock: product.stock }, messages: conversation.messages.map(({ id, from, text, occurredAt }) => ({ id, from, text, occurredAt: occurredAt || null })) });
export const replyContextKey = (context: ReplyContext) => JSON.stringify(context);
export type ReplySettings = { tone: 'clear' | 'warm'; detail: 'brief' | 'steps'; emotion: 'unknown' | 'concerned'; emoji: boolean; format: 'text' | 'image' | 'audio'; capability: 'unverified' | 'text_only' | 'text_image'; fallbackFrom: 'image' | 'audio' | null };
export type ReplyKnowledge = { id: string; title: string; revision: number; body: string; enabled: boolean };
export type ReplyDraft = { observation?: ReplyObservation; text: string; settings: ReplySettings; knowledgeId: string; sourceKey: string | null; acknowledged: boolean; lastSavedKey: string | null };
export type ReplyVersion = { observation?: ReplyObservation; id: string; number: number; context: ReplyContext; knowledge: ReplyKnowledge; settings: ReplySettings; text: string; sourceKey: string; savedAt: string };
export type Rating = 'positive' | 'negative' | 'unrated';
export type ReplyFeedback = { id: string; versionId: string; revision: number; quality: Rating; relevance: Rating; comment: string; source: 'operator_review'; savedAt: string };
export type ReplyImprovement = { id: string; versionId: string; feedbackId: string; reason: string; createdAt: string };
export type ReplyWorkspaceState = { view: 'compose' | 'evaluation'; drafts: Record<string, ReplyDraft>; knowledge: ReplyKnowledge[]; versions: ReplyVersion[]; feedback: ReplyFeedback[]; feedbackDrafts: Record<string, Pick<ReplyFeedback, 'quality' | 'relevance' | 'comment'>>; improvements: ReplyImprovement[]; selectedVersionId: string | null };
export const defaultReplySettings: ReplySettings = { tone: 'clear', detail: 'brief', emotion: 'unknown', emoji: false, format: 'text', capability: 'unverified', fallbackFrom: null };
export const emptyReplyDraft = (): ReplyDraft => ({ text: '', settings: { ...defaultReplySettings }, knowledgeId: 'DEMO-K01', sourceKey: null, acknowledged: false, lastSavedKey: null });
export const initialReplyWorkspaceState: ReplyWorkspaceState = { view: 'compose', drafts: {}, versions: [], feedback: [], feedbackDrafts: {}, improvements: [], selectedVersionId: null, knowledge: [
  { id: 'DEMO-K01', title: '规格与库存核对', revision: 1, enabled: true, body: 'Please confirm the exact color and size before we check availability. A product-level stock count does not confirm every option or a delivery date.' },
  { id: 'DEMO-K02', title: '补货时间答复', revision: 1, enabled: false, body: 'A restock date has not been verified. Please ask a team member to check the current supply information.' },
] };
export const replyInputKey = (context: ReplyContext, draft: Pick<ReplyDraft, 'settings' | 'observation'>, knowledge: ReplyKnowledge | undefined) => JSON.stringify({ context, settings: draft.settings, observation: draft.observation || null, knowledge: knowledge || null, generator: 'demo-reply-rules-v1' });
export const replyContentKey = (draft: ReplyDraft) => JSON.stringify({ observation: draft.observation || null, text: draft.text, settings: draft.settings, knowledgeId: draft.knowledgeId, sourceKey: draft.sourceKey });
export const replyDirty = (draft: ReplyDraft) => !!draft.text.trim() && replyContentKey(draft) !== draft.lastSavedKey;
export function mediaReadiness(settings: ReplySettings) {
  if (settings.format === 'text') return { ready: true, message: '文字可在本地预览，渠道发送与送达未验证。' };
  if (settings.format === 'audio') return { ready: false, message: '当前预览未接语音生成。保留文字，明确改为文字回复后再核对。' };
  if (settings.capability === 'unverified') return { ready: false, message: '图片能力尚未核验，不能把未知当作可发送。可明确改为文字回复。' };
  if (settings.capability === 'text_only') return { ready: false, message: '当前本地场景仅支持文字，示意图不会被静默丢弃。请明确改为文字回复。' };
  return { ready: true, message: '仅预览内置规格核对示意图，未生成商品实拍图或发送附件。' };
}
export function generateDemoReply(context: ReplyContext, draft: ReplyDraft, knowledge: ReplyKnowledge | undefined): { draft: ReplyDraft; error: string | null } {
  if (context.lifecycle && (!context.lifecycle.current || context.lifecycle.phase === 'ended')) return { draft, error: '会话已结束或状态依据已变化，请先核对会话轨迹。' };
  if (context.ownership !== 'assistant') return { draft, error: '会话已进入人工流程，自动起草保持停止。' };
  if (draft.observation && draft.observation.sourceContextKey !== replyContextKey(context)) return { draft, error: '人工核对来源或当前消息已变化，请回到语义/情绪页重新核对并带入，或明确清除此依据。' };
  if (!knowledge?.enabled || !knowledge.body.trim()) return { draft, error: '先选择已启用且有内容的演示知识依据。' };
  if (context.product.stock === null) return { draft, error: '商品库存仍未知，当前演示规则不生成库存结论；请核验依据或转交人工。' };
  const greeting = draft.settings.tone === 'warm' ? `Hi ${context.customerName}, thanks for reaching out.` : `Hi ${context.customerName},`;
  const empathy = draft.settings.emotion === 'concerned' ? 'I understand you would like a clear answer.' : '';
  const fact = context.product.stock > 0 ? `The demo catalog lists stock for ${context.product.english} at product level.` : `The demo catalog currently lists ${context.product.english} as out of stock. No restock date is verified.`;
  const text = draft.settings.detail === 'steps' ? [greeting, empathy, `1. ${fact}`, `2. ${knowledge.body}`, '3. A team member can check the exact option before any delivery promise.'].filter(Boolean).join('\n\n') : [greeting, empathy, fact, knowledge.body].filter(Boolean).join(' ');
  return { draft: { ...draft, text: text + (draft.settings.emoji && draft.settings.emotion !== 'concerned' ? ' 🙂' : ''), sourceKey: replyInputKey(context, draft, knowledge), acknowledged: false }, error: null };
}
export function fallbackReplyToText(context: ReplyContext, draft: ReplyDraft, knowledge: ReplyKnowledge | undefined): ReplyDraft {
  if (draft.settings.format === 'text') return draft;
  const settings: ReplySettings = { ...draft.settings, format: 'text', fallbackFrom: draft.settings.format };
  return { ...draft, settings, acknowledged: false, sourceKey: draft.sourceKey === replyInputKey(context, draft, knowledge) ? replyInputKey(context, { settings }, knowledge) : draft.sourceKey };
}
export function checkReply(context: ReplyContext, draft: ReplyDraft, knowledge: ReplyKnowledge | undefined) {
  const issues: { field: 'text' | 'knowledge' | 'format' | 'review'; message: string }[] = [];
  if (context.lifecycle && (!context.lifecycle.current || context.lifecycle.phase === 'ended')) issues.push({ field: 'review', message: '会话已结束或状态依据已变化，请先核对会话轨迹。' });
  if (draft.observation && draft.observation.sourceContextKey !== replyContextKey(context)) issues.push({ field: 'review', message: '人工核对来源已变化，需重新带入当前版本或明确清除该依据。' });
  if (context.ownership !== 'assistant') issues.push({ field: 'review', message: '当前会话已进入人工流程，不能保存为自动答复版本。' });
  if (!draft.text.trim() || draft.text.length > 4000) issues.push({ field: 'text', message: '回复文字需为1至4000字符。' });
  if (!knowledge?.enabled || !knowledge.body.trim()) issues.push({ field: 'knowledge', message: '选择已启用且有内容的演示知识。' });
  if (!draft.sourceKey || draft.sourceKey !== replyInputKey(context, draft, knowledge)) issues.push({ field: 'review', message: '消息、商品、设置或知识已变化，请重新起草后核对，原文字仍保留。' });
  const media = mediaReadiness(draft.settings);
  if (!media.ready) issues.push({ field: 'format', message: media.message });
  return issues;
}
export function saveReplyVersion(state: ReplyWorkspaceState, context: ReplyContext, draft: ReplyDraft, id: string, now: string) {
  const knowledge = state.knowledge.find(item => item.id === draft.knowledgeId);
  const issues = checkReply(context, draft, knowledge);
  if (!draft.acknowledged) issues.push({ field: 'review', message: '保存前请核对最新消息、引用内容及回复文字。' });
  if (state.versions.length >= 20) issues.push({ field: 'review', message: '当前预览最多保留20个回复版本，刷新会清空。' });
  if (issues.length) return { state, version: null, issues };
  if (draft.lastSavedKey === replyContentKey(draft)) return { state, version: null, issues: [{ field: 'review' as const, message: '当前内容已保存；修改后可另存新版本。' }] };
  const version: ReplyVersion = structuredClone({ id, number: state.versions.length + 1, context, observation: draft.observation, knowledge: knowledge!, settings: draft.settings, text: draft.text, sourceKey: draft.sourceKey!, savedAt: now });
  return { state: { ...state, drafts: { ...state.drafts, [context.conversationId]: { ...draft, lastSavedKey: replyContentKey(draft) } }, versions: [...state.versions, version], selectedVersionId: id }, version, issues: [] };
}
export function loadReplyVersion(version: ReplyVersion): ReplyDraft {
  const draft: ReplyDraft = { observation: structuredClone(version.observation), text: version.text, settings: structuredClone(version.settings), knowledgeId: version.knowledge.id, sourceKey: version.sourceKey, acknowledged: false, lastSavedKey: null };
  return { ...draft, lastSavedKey: replyContentKey(draft) };
}
export function applyReplyToConversation(conversation: Conversation, product: ReplyProduct, version: ReplyVersion, knowledge: ReplyKnowledge[], reviewVersions: Record<string, string> = {}) {
  const current = knowledge.find(item => item.id === version.knowledge.id), context = replyContext(conversation, product, reviewVersions);
  if (!lifecycleCanRespond(conversation) || conversation.ownership !== 'assistant' || version.context.conversationId !== conversation.id || version.sourceKey !== replyInputKey(context, version, current)) return { conversation, error: '会话、商品或知识依据已变化，旧版本保留供参考，请重新核对。' };
  if (version.settings.format !== 'text') return { conversation, error: '当前会话预览只接收文字。请在编辑区明确改为文字并另存版本。' };
  return { conversation: { ...conversation, archivedDraft: conversation.draft && conversation.draft !== version.text ? conversation.draft : conversation.archivedDraft, draft: version.text, note: `来自已核对的演示回复版本${version.number}；仅会话草稿，尚未发送。` }, error: null };
}
export function validateReplyFeedback(input: Pick<ReplyFeedback, 'quality' | 'relevance' | 'comment'>) {
  const errors: { field: 'quality' | 'relevance' | 'comment'; message: string }[] = [];
  for (const key of ['quality', 'relevance'] as const) if (!['positive', 'negative', 'unrated'].includes(input[key])) errors.push({ field: key, message: '选择有效评审结果。' });
  if (input.quality === 'unrated' && input.relevance === 'unrated') errors.push({ field: 'quality', message: '至少评审质量或相关性中的一项。' });
  if ((input.quality === 'negative' || input.relevance === 'negative') && !input.comment.trim()) errors.push({ field: 'comment', message: '需要改进时填写原因，便于回到原版本核对。' });
  if (input.comment.length > 1000) errors.push({ field: 'comment', message: '评审说明最多1000字符。' });
  return errors;
}
export function latestReplyFeedback(feedback: ReplyFeedback[]) {
  return new Map(feedback.map(item => [item.versionId, item]));
}
export function replyFeedbackSummary(versions: ReplyVersion[], feedback: ReplyFeedback[]) {
  const ids = new Set(versions.map(item => item.id)), latest = [...latestReplyFeedback(feedback).values()].filter(item => ids.has(item.versionId));
  const metric = (key: 'quality' | 'relevance') => { const rated = latest.filter(item => item[key] !== 'unrated'), positive = rated.filter(item => item[key] === 'positive').length; return { rated: rated.length, positive, rate: rated.length ? positive / rated.length : null }; };
  return { savedVersions: versions.length, reviewedVersions: latest.length, quality: metric('quality'), relevance: metric('relevance'), customerSatisfaction: { rated: 0, rate: null } };
}
