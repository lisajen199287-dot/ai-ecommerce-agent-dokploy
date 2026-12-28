import { lifecycleCanRespond } from './conversation-lifecycle.ts';
import type { Conversation } from './model';
import type { ReplyProduct } from './reply-model';

export type TemplateCondition = 'any' | 'product' | 'stock' | 'order_words' | 'handoff';
export type TemplateTarget = 'draft' | 'handoff' | 'collaboration';
export type QuickTemplate = { id: string; version: number; title: string; body: string; condition: TemplateCondition; target: TemplateTarget; enabled: boolean };
export const conditionNames: Record<TemplateCondition, string> = { any: '当前会话', product: '已关联商品', stock: '商品级库存已知', order_words: '原话出现订单或退款用词', handoff: '存在接续记录' };
export const targetNames: Record<TemplateTarget, string> = { draft: '替换会话草稿', handoff: '打开转接决策', collaboration: '打开人工协同' };
export type TemplateContext = { conversation: Conversation; product: ReplyProduct; caseId: string | null };
export type PreparedTemplate = { id: string; template: QuickTemplate; contextKey: string; conversationId: string; caseId: string | null; customer: string; latestMessage: string; previousDraft: string; text: string; preparedAt: string };
export type TemplateUse = { prepared: PreparedTemplate; appliedAt: string };
export type HistoryAccess = 'all_demo' | 'current_only' | 'denied';
export type HistoryQuery = { keyword: string; start: string; end: string; timezone: 'UTC+08:00' | 'UTC'; scope: 'all' | 'current'; pageSize: string; sort: 'newest' | 'oldest'; includeUnknown: boolean };
export type HistoryRecord = { key: string; instance: 'demo-support'; conversationId: string; messageId: string; name: string; subject: string; from: 'customer' | 'agent'; text: string; occurredAt: string | null; legacyTime: string };
export type HistorySnapshot = { query: HistoryQuery; permissionKey: string; sourceKey: string; records: HistoryRecord[]; unknownCount: number; conflictCount: number; capturedAt: string; currentId: string };
export type InteractionState = { tab: 'templates' | 'history'; templates: QuickTemplate[]; templateHistory: QuickTemplate[]; templateSearch: string; selectedTemplateId: string; uses: TemplateUse[]; query: HistoryQuery; access: HistoryAccess; snapshot: HistorySnapshot | null; page: number; selectedRecord: HistoryRecord | null };
const templates: QuickTemplate[] = [
  { id: 'spec', version: 1, title: '核对颜色或规格', condition: 'product', target: 'draft', enabled: true, body: 'Hi {{customer_name}}, which color or size of the {{product_name}} would you like me to check? I will confirm the exact option before making a promise.' },
  { id: 'stock', version: 1, title: '核对商品级库存', condition: 'stock', target: 'draft', enabled: true, body: 'Hi {{customer_name}}, our demo catalog currently lists {{stock_quantity}} units for {{product_name}} ({{product_sku}}). This is a product-level snapshot. Please tell me your exact option so I can verify availability.' },
  { id: 'order', version: 1, title: '订单问题交人工核对', condition: 'order_words', target: 'handoff', enabled: true, body: '核对{{conversation_id}}中的订单用词和人工诉求；身份、订单及退款资格仍待核验。打开决策页后再记录原因，不自动发起转接。' },
  { id: 'follow', version: 1, title: '继续当前接续', condition: 'handoff', target: 'collaboration', enabled: true, body: '打开{{conversation_id}}的当前接续记录，核对接续包、投递结果及人工归属。' },
];
export const emptyHistoryQuery: HistoryQuery = { keyword: '', start: '', end: '', timezone: 'UTC+08:00', scope: 'all', pageSize: '5', sort: 'newest', includeUnknown: true };
export const initialInteractionState: InteractionState = { tab: 'templates', templates, templateHistory: [], templateSearch: '', selectedTemplateId: 'spec', uses: [], query: emptyHistoryQuery, access: 'all_demo', snapshot: null, page: 1, selectedRecord: null };
export const templateContextKey = (context: TemplateContext) => JSON.stringify(context);
const placeholders = ['customer_name', 'product_name', 'product_sku', 'stock_quantity', 'conversation_id'];
export function validateTemplate(input: QuickTemplate) {
  const errors: Record<string, string> = {};
  if (!input.title.trim() || input.title.length > 80) errors.title = '模板名称需为1至80字符。';
  if (!input.body.trim() || input.body.length > 4000) errors.body = '模板正文需为1至4000字符。';
  const unknown = [...input.body.matchAll(/\{\{([^{}]*)\}\}/g)].map(match => match[1].trim()).filter(key => !placeholders.includes(key));
  if (unknown.length || /[{}]/.test(input.body.replace(/\{\{[^{}]*\}\}/g, ''))) errors.body = `变量格式或名称不支持${unknown.length ? '：' + [...new Set(unknown)].join('、') : ''}。`;
  if (!(Object.hasOwn(conditionNames, input.condition))) errors.condition = '选择有效适用条件。';
  if (!(Object.hasOwn(targetNames, input.target))) errors.target = '选择已登记的处理流程。';
  return errors;
}
export function templateAvailability(template: QuickTemplate, context: TemplateContext) {
  const { conversation: conversation, product, caseId } = context;
  if (template.target === 'draft' && !lifecycleCanRespond(conversation)) return '会话已结束或状态依据已变化，请先核对会话轨迹。';
  if (!template.enabled) return '模板已停用。';
  if (Object.keys(validateTemplate(template)).length) return '模板内容无效，请先修订。';
  if (product.id !== conversation.productId) return '关联商品已变化，请重新选择会话。';
  if (template.target === 'draft' && conversation.ownership === 'pending') return '等待人工接管期间暂停插入草稿，请先查看接续记录。';
  if ((template.condition === 'product' || template.condition === 'stock') && !product.english.trim()) return '缺少商品名称。';
  if (template.condition === 'stock' && (product.stock === null || !Number.isFinite(product.stock) || product.stock < 0)) return '库存未知，不能替换为0。';
  if (template.condition === 'order_words' && !conversation.messages.some(message => message.from === 'customer' && /\b(?:order|refund)\b|订单|退款/i.test(message.text))) return '原始顾客消息中未找到订单或退款用词。';
  if ((template.condition === 'handoff' || template.target === 'collaboration') && !caseId) return '当前会话没有接续记录。';
  return null;
}
export function prepareTemplate(template: QuickTemplate, context: TemplateContext, id: string, at: string): { prepared: PreparedTemplate | null; error: string | null } {
  const unavailable = templateAvailability(template, context); if (unavailable) return { prepared: null, error: unavailable };
  const values: Record<string, string | null> = { customer_name: context.conversation.name || null, product_name: context.product.english || null, product_sku: context.product.sku || null, stock_quantity: context.product.stock === null || !Number.isFinite(context.product.stock) || context.product.stock < 0 ? null : String(context.product.stock), conversation_id: context.conversation.id };
  const missing: string[] = [];
  const text = template.body.replace(/\{\{([^{}]*)\}\}/g, (_, raw: string) => { const key = raw.trim(); if (values[key] == null) { missing.push(key); return ''; } return values[key]!; });
  if (missing.length) return { prepared: null, error: '变量缺少可用值：' + [...new Set(missing)].join('、') };
  if (text.length > 4000) return { prepared: null, error: '变量替换后超过4000字符，请缩短模板正文后重新预览。' };
  return { error: null, prepared: structuredClone({ id, template, contextKey: templateContextKey(context), conversationId: context.conversation.id, caseId: context.caseId, customer: context.conversation.name, latestMessage: context.conversation.messages.at(-1)?.text || '暂无消息', previousDraft: context.conversation.draft, text, preparedAt: at }) };
}
export function applyPreparedTemplate<T extends { conversations: Conversation[]; interaction: InteractionState }>(state: T, prepared: PreparedTemplate, context: TemplateContext, acknowledged: boolean, at: string): { state: T; error: string | null; target?: TemplateTarget; caseId?: string | null } {
  const existing = state.interaction.uses.find(item => item.prepared.id === prepared.id);
  if (existing) return { state, error: null }; // replay must not navigate or insert again
  if (!acknowledged) return { state, error: '请先确认已核对适用条件和替换内容。' };
  const current = state.interaction.templates.find(item => item.id === prepared.template.id);
  const actual = state.conversations.find(item => item.id === prepared.conversationId);
  if (!current || JSON.stringify(current) !== JSON.stringify(prepared.template) || !actual || actual.id !== context.conversation.id || JSON.stringify(actual) !== JSON.stringify(context.conversation) || templateContextKey(context) !== prepared.contextKey) return { state, error: '模板、消息、商品或草稿已变化，请关闭预览并重新核对。' };
  const error = templateAvailability(current, context); if (error) return { state, error };
  if (state.interaction.uses.length >= 50) return { state, error: '本轮预览已保留50条使用记录，请刷新后重新验证。' };
  return { error: null, target: current.target, caseId: prepared.caseId, state: { ...state, conversations: current.target === 'draft' ? state.conversations.map(item => item.id === prepared.conversationId ? { ...item, archivedDraft: item.draft && item.draft !== prepared.text ? item.draft : item.archivedDraft, draft: prepared.text, note: `快捷回复「${current.title}」v${current.version}，已人工核对，尚未发送。` } : item) : state.conversations, interaction: { ...state.interaction, uses: [...state.interaction.uses, structuredClone({ prepared, appliedAt: at })] } } };
}
export function saveQuickTemplate(state: InteractionState, input: QuickTemplate) {
  const errors = validateTemplate(input); if (Object.keys(errors).length) return { state, errors };
  const old = state.templates.find(item => item.id === input.id);
  if (!old && state.templates.length >= 20) return { state, errors: { title: '本轮预览最多20个模板。' } };
  const next = structuredClone({ ...input, title: input.title.trim(), version: old ? old.version + 1 : 1 });
  return { errors: {}, state: { ...state, templates: old ? state.templates.map(item => item.id === input.id ? next : item) : [...state.templates, next], templateHistory: old ? [...state.templateHistory, structuredClone(old)].slice(-50) : state.templateHistory, selectedTemplateId: next.id } };
}

export function validDate(value: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value) || Number(value.slice(0, 4)) < 1000) return false;
  const ms = Date.parse(value + 'T00:00:00Z'); return Number.isFinite(ms) && new Date(ms).toISOString().slice(0, 10) === value;
}
export function timestamp(value?: string | null): number | null {
  if (!value) return null;
  const match = /^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$/.exec(value);
  if (!match || !validDate(match[1]) || +match[2] > 23 || +match[3] > 59 || +match[4] > 59) return null;
  if (match[5] !== 'Z' && (+match[5].slice(1, 3) > 14 || +match[5].slice(4) > 59 || (+match[5].slice(1, 3) === 14 && +match[5].slice(4) !== 0))) return null;
  const ms = Date.parse(value); return Number.isFinite(ms) ? ms : null;
}
export function literalRanges(text: string, keyword: string): [number, number][] {
  if (!keyword || keyword.length > 200) return [];
  const escaped = keyword.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return [...text.matchAll(new RegExp(escaped, 'giu'))].map(match => [match.index!, match.index! + match[0].length]);
}
export function historyPermissionKey(access: HistoryAccess, currentId: string) { return JSON.stringify([access, access === 'current_only' ? currentId : '*']); }
export function historySourceKey(conversations: Conversation[], access: HistoryAccess, currentId: string) {
  if (access === 'denied') return 'denied';
  return JSON.stringify(conversations.filter(item => access !== 'current_only' || item.id === currentId).map(item => ({ id: item.id, name: item.name, subject: item.subject, messages: item.messages })));
}
export function changeHistoryAccess(state: InteractionState, access: HistoryAccess): InteractionState { return { ...state, access, snapshot: null, selectedRecord: null, page: 1 }; }
export function validateHistoryQuery(query: HistoryQuery) {
  const errors: Record<string, string> = {};
  if (query.keyword.length > 200) errors.keyword = '关键词最多200字符，按原文片段匹配。';
  if (query.start && !validDate(query.start)) errors.start = '起始日期需为有效的YYYY-MM-DD。';
  if (query.end && !validDate(query.end)) errors.end = '结束日期需为有效的YYYY-MM-DD。';
  if (!errors.start && !errors.end && query.start && query.end && query.start > query.end) errors.end = '结束日期不能早于起始日期。';
  if (!/^\d+$/.test(query.pageSize) || +query.pageSize < 1 || +query.pageSize > 50) errors.pageSize = '每页条数需为1至50的整数。';
  if (!['UTC+08:00', 'UTC'].includes(query.timezone)) errors.timezone = '选择支持的检索时区。';
  if (!['all', 'current'].includes(query.scope)) errors.scope = '选择有效会话范围。';
  if (!['newest', 'oldest'].includes(query.sort)) errors.sort = '选择有效排序。';
  return errors;
}
export function searchHistory(conversations: Conversation[], query: HistoryQuery, access: HistoryAccess, currentId: string, at: string): { snapshot: HistorySnapshot | null; errors: Record<string, string>; denied: boolean } {
  if (access === 'denied') return { snapshot: null, errors: {}, denied: true };
  const errors = validateHistoryQuery(query); if (Object.keys(errors).length) return { snapshot: null, errors, denied: false };
  const allowed = conversations.filter(item => (access !== 'current_only' && query.scope !== 'current') || item.id === currentId);
  const records = new Map<string, HistoryRecord>(), conflicts = new Set<string>();
  for (const conversation of allowed) for (const message of conversation.messages) {
    const key = JSON.stringify(['demo-support', conversation.id, message.id]);
    const record: HistoryRecord = { key, instance: 'demo-support', conversationId: conversation.id, messageId: message.id, name: conversation.name, subject: conversation.subject, from: message.from, text: message.text, occurredAt: timestamp(message.occurredAt) === null ? null : message.occurredAt!, legacyTime: message.time };
    if (records.has(key) && JSON.stringify(records.get(key)) !== JSON.stringify(record)) conflicts.add(key);
    else records.set(key, record);
  }
  const offset = query.timezone === 'UTC+08:00' ? 8 * 3600000 : 0;
  const start = query.start ? Date.parse(query.start + 'T00:00:00Z') - offset : -Infinity;
  const end = query.end ? Date.parse(query.end + 'T00:00:00Z') - offset + 86400000 : Infinity;
  const available = [...records.values()].filter(item => !conflicts.has(item.key));
  const filtered = available.filter(item => { const ms = timestamp(item.occurredAt); return (!query.keyword || literalRanges(item.text, query.keyword).length > 0) && (ms === null ? query.includeUnknown : ms >= start && ms < end); });
  filtered.sort((a, b) => { const am = timestamp(a.occurredAt), bm = timestamp(b.occurredAt); return am === null && bm !== null ? 1 : am !== null && bm === null ? -1 : am !== null && bm !== null && am !== bm ? (am - bm) * (query.sort === 'newest' ? -1 : 1) : a.key.localeCompare(b.key, 'en'); });
  return { errors: {}, denied: false, snapshot: structuredClone({ query, permissionKey: historyPermissionKey(access, currentId), sourceKey: historySourceKey(conversations, access, currentId), records: filtered, unknownCount: available.filter(item => item.occurredAt === null).length, conflictCount: conflicts.size, capturedAt: at, currentId }) };
}
export function historyPage(snapshot: HistorySnapshot, requested: number) {
  const size = +snapshot.query.pageSize, count = Math.ceil(snapshot.records.length / size);
  const page = Math.min(Math.max(1, Math.floor(requested) || 1), count || 1);
  return { page, count, records: snapshot.records.slice((page - 1) * size, page * size) };
}
export function formatHistoryTime(record: HistoryRecord, timezone: HistoryQuery['timezone']) {
  const ms = timestamp(record.occurredAt); if (ms === null) return '时间未知';
  return new Date(ms + (timezone === 'UTC+08:00' ? 8 * 3600000 : 0)).toISOString().replace('T', ' ').slice(0, 19) + ' ' + timezone;
}
