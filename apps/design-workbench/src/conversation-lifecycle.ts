import type { Conversation, Message } from './model.ts';

export const lifecycleRuleVersion = 'local-lifecycle-review-v1';
export const lifecycleNames = { start: '开始', active: '进行中', ending: '待结束', ended: '已结束' };
export const lifecycleIntentNames = { unknown: '待核对', query: '查询', consultation: '咨询', purchase: '购买', complaint: '投诉', suggestion: '建议' };
export type LifecyclePhase = keyof typeof lifecycleNames;
export type LifecycleIntent = keyof typeof lifecycleIntentNames;
export type LifecycleCommand = 'start' | 'update_topic' | 'resolve' | 'close' | 'reopen';
export const lifecycleCommands: Record<LifecycleCommand, string> = { start: '开始处理', update_topic: '记录意图变化', resolve: '标记待结束', close: '确认结束', reopen: '重新打开' };
export const lifecycleAllowed: Record<LifecycleCommand, LifecyclePhase[]> = { start: ['start'], update_topic: ['active', 'ending'], resolve: ['active'], close: ['ending'], reopen: ['ended'] };
type Projection = { phase: LifecyclePhase; topic: string; intent: LifecycleIntent };
export type LifecycleEvent = { id: string; version: number; command: LifecycleCommand | 'import' | 'message'; source: 'operator_review' | 'local_observation'; previous: Projection | null; next: Projection; contextKey: string; evidence: Message[]; reason: string; recordedAt: string | null; ruleVersion: string; inputKey: string };
export type ConversationLifecycle = Projection & { version: number; contextKey: string; events: LifecycleEvent[] };
export type LifecycleInput = { id: string; command: LifecycleCommand; expectedVersion: number; expectedContextKey: string; topic: string; intent: LifecycleIntent; messageIds: string[]; reason: string; acknowledged: boolean; at: string };
export const lifecycleMessageKey = (conversation: Pick<Conversation, 'id' | 'messages'>) => JSON.stringify({ id: conversation.id, messages: conversation.messages });
const projection = (value: Projection): Projection => ({ phase: value.phase, topic: value.topic, intent: value.intent });
export const lifecycleCurrent = (conversation: Conversation) => !conversation.lifecycle || conversation.lifecycle.contextKey === lifecycleMessageKey(conversation);
export function lifecycleServiceContext(conversation: Conversation) {
  if (!conversation.lifecycle) return null;
  const intentEvent = conversation.lifecycle.events.slice().reverse().find(event => event.source === 'operator_review');
  return { version: conversation.lifecycle.version, ...projection(conversation.lifecycle), current: lifecycleCurrent(conversation), intentEventId: intentEvent?.id || null, intentCurrent: !!intentEvent && intentEvent.contextKey === lifecycleMessageKey(conversation), ruleVersion: lifecycleRuleVersion };
}
export const lifecycleCanRespond = (conversation: Conversation) => lifecycleCurrent(conversation) && conversation.lifecycle?.phase !== 'ended';
export function initializeLifecycle(conversation: Conversation): Conversation {
  if (conversation.lifecycle) return conversation;
  const next: Projection = { phase: 'start', topic: conversation.subject, intent: 'unknown' }, contextKey = lifecycleMessageKey(conversation);
  return { ...conversation, lifecycle: { ...next, version: 1, contextKey, events: [{ id: `import:${conversation.id}`, version: 1, command: 'import', source: 'local_observation', previous: null, next, contextKey, evidence: structuredClone(conversation.messages), reason: '导入虚构消息；历史状态与记录时间未知，等待运营人员核对。', recordedAt: null, ruleVersion: lifecycleRuleVersion, inputKey: '' }] } };
}
// Arrival order is retained; source occurrence times never become observation timestamps.
export function observeLifecycleMessage(conversation: Conversation, message: Message): Conversation {
  const lifecycle = conversation.lifecycle;
  if (!lifecycle || lifecycle.phase === 'ended' || lifecycle.events.length >= 100) return conversation;
  if (lifecycle.contextKey !== lifecycleMessageKey({ ...conversation, messages: conversation.messages.filter(item => item.id !== message.id) })) return conversation;
  const next: Projection = { ...projection(lifecycle), phase: message.from === 'customer' ? 'active' : lifecycle.phase };
  const event: LifecycleEvent = { id: `message:${message.id}`, version: lifecycle.version + 1, command: 'message', source: 'local_observation', previous: projection(lifecycle), next, contextKey: lifecycleMessageKey(conversation), evidence: structuredClone([message]), reason: message.from === 'customer' ? '新顾客消息已到达；主要意图仍待人工复核。' : '保留坐席消息及当前阶段。', recordedAt: null, ruleVersion: lifecycleRuleVersion, inputKey: '' };
  return { ...conversation, lifecycle: { ...next, version: event.version, contextKey: event.contextKey, events: [...lifecycle.events, event] } };
}
export function transitionLifecycle(conversation: Conversation, input: LifecycleInput): { conversation: Conversation; error: string | null } {
  const fail = (error: string) => ({ conversation, error });
  const lifecycle = conversation.lifecycle;
  if (!lifecycle) return fail('先导入会话的本地状态。');
  const inputKey = JSON.stringify(input), duplicate = lifecycle.events.find(event => event.id === input.id);
  if (duplicate) return duplicate.inputKey === inputKey ? { conversation, error: null } : fail('操作标识已使用，不能覆盖原记录。');
  if (!input.id.trim() || /^(import|message):/.test(input.id) || lifecycle.events.length >= 100) return fail('操作标识无效或本轮已达到100条记录，历史仍保留。');
  if (input.expectedVersion !== lifecycle.version || input.expectedContextKey !== lifecycleMessageKey(conversation)) return fail('会话版本或原话已变化，保留输入，请重新核对当前版本。');
  if (!Object.hasOwn(lifecycleCommands, input.command)) return fail('选择有效状态操作。');
  if (!input.acknowledged || !input.reason.trim() || input.reason.trim().length > 500) return fail('填写1至500字符的原因，并确认已核对当前原话。');
  if (!input.at || !Number.isFinite(Date.parse(input.at))) return fail('记录时间无效。');
  if (!input.messageIds.length || input.messageIds.length > 100 || new Set(input.messageIds).size !== input.messageIds.length || input.messageIds.some(id => !conversation.messages.some(message => message.id === id && message.from === 'customer'))) return fail('选择当前会话中1至100条不同的顾客原话。');
  if (!input.messageIds.includes(conversation.messages.filter(message => message.from === 'customer').at(-1)?.id || '')) return fail('状态记录需包含最新到达的顾客原话，请重新核对。');
  const phase = lifecycle.phase;
  if (!lifecycleAllowed[input.command].includes(phase)) return fail('该操作不适用于当前阶段，请先核对状态顺序。');
  if (!['reopen', 'start', 'update_topic'].includes(input.command) && !lifecycleCurrent(conversation)) return fail('当前消息与状态依据不一致，请先核对意图；已结束会话需重新打开。');
  if (!Object.hasOwn(lifecycleIntentNames, input.intent) || !input.topic.trim() || input.topic.trim().length > 120) return fail('填写1至120字符的主题，并选择有效主要意图。');
  if (input.command === 'update_topic' && (input.intent === 'unknown' || lifecycleCurrent(conversation) && input.topic.trim() === lifecycle.topic && input.intent === lifecycle.intent)) return fail('意图变化需填写已核对意图或新的主题，不能重复记录相同判断。');
  const next: Projection = { phase: ({ start: 'active', update_topic: 'active', resolve: 'ending', close: 'ended', reopen: 'active' } as const)[input.command], topic: input.topic.trim(), intent: input.intent };
  if (['resolve', 'close'].includes(input.command) && (next.topic !== lifecycle.topic || next.intent !== lifecycle.intent)) return fail('结束流程不能同时改写意图，请先记录意图变化。');
  const event: LifecycleEvent = { id: input.id, version: lifecycle.version + 1, command: input.command, source: 'operator_review', previous: projection(lifecycle), next, contextKey: input.expectedContextKey, evidence: structuredClone(conversation.messages.filter(message => input.messageIds.includes(message.id))), reason: input.reason.trim(), recordedAt: input.at, ruleVersion: lifecycleRuleVersion, inputKey };
  return { conversation: { ...conversation, lifecycle: { ...next, version: event.version, contextKey: event.contextKey, events: [...lifecycle.events, event] }, archivedDraft: conversation.draft || conversation.archivedDraft, draft: '', note: '本地会话状态已记录，旧草稿保留；处理权保持原值。' }, error: null };
}
