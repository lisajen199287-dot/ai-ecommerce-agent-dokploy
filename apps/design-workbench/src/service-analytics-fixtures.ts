import type { ServiceMessage, ServiceRecord } from './service-analytics-model';
const message = (id: string, actor: ServiceMessage['actor'], at: string | null, text: string, patch: Partial<ServiceMessage> = {}): ServiceMessage => ({ id, actor, at, text, visibility: 'public', delivery: 'confirmed', ...patch });
const record = (id: string, channel: string, subject: string, at: string | null): ServiceRecord => ({ id, channel, subject, conversationId: null, source: 'fictional_fixture', initialStatus: 'open', messages: [message(id + '-question', 'consumer', at, 'Self-owned fictional question for metric reconciliation.')], statuses: [], ratings: [] });
export function serviceAnalyticsFixtures(): ServiceRecord[] {
  const a = record('SAMPLE-01', 'demo-chat', '先机器人公开回复，消费者修改评价', '2026-10-29T10:00:00+08:00');
  a.messages.push(message('a-note', 'human', '2026-10-29T10:01:00+08:00', 'Internal note', { visibility: 'internal' }), message('a-bot', 'assistant', '2026-10-29T10:02:00+08:00', 'Fictional public assistant reply.'), message('a-human', 'human', '2026-10-29T10:05:00+08:00', 'Later human reply does not replace the first reply.'));
  a.statuses = [{ id: 'a-solved', version: 1, at: '2026-10-29T11:00:00+08:00', status: 'resolved', note: '虚构来源明确记录已解决' }];
  a.ratings = [{ id: 'a-good', version: 1, at: '2026-10-29T12:00:00+08:00', respondent: 'consumer', value: 'positive', note: '虚构消费者最初正面评价' }, { id: 'a-bad', version: 2, at: '2026-10-29T13:00:00+08:00', respondent: 'consumer', value: 'negative', note: '虚构消费者随后改为负面，旧评价保留但不重复计数' }];
  const b = record('SAMPLE-01', 'demo-email', '不同渠道同ID，解决后重开与反馈撤回', '2026-10-29T10:10:00+08:00');
  b.messages.push(message('b-human', 'human', '2026-10-29T10:15:00+08:00', 'Fictional public human reply.'));
  b.statuses = [{ id: 'b-solved', version: 1, at: '2026-10-29T10:30:00+08:00', status: 'resolved', note: '曾解决' }, { id: 'b-reopened', version: 2, at: '2026-10-29T11:00:00+08:00', status: 'open', note: '来源明确记录重开，当前不计已解决' }];
  b.ratings = [{ id: 'b-good', version: 1, at: '2026-10-29T11:10:00+08:00', respondent: 'consumer', value: 'positive', note: '虚构消费者原评价' }, { id: 'b-withdrawn', version: 2, at: '2026-10-29T11:15:00+08:00', respondent: 'consumer', value: 'withdrawn', note: '虚构消费者撤回评价，排除满意度分母' }];
  const c = record('SAMPLE-03', 'demo-chat', '首回复时间未知，不用后续回复补值', '2026-10-28T18:00:00Z');
  c.messages.push(message('c-unknown', 'human', null, 'First reply with unknown source time.'), message('c-later', 'human', '2026-10-28T18:10:00Z', 'Later reply must not repair the first reply time.'));
  c.ratings = [{ id: 'c-good', version: 1, at: '2026-10-28T19:00:00Z', respondent: 'consumer', value: 'positive', note: '虚构消费者正面评价' }];
  const d = record('SAMPLE-04', 'demo-chat', '首条顾客时间未知，无法入队', null);
  const e = record('SAMPLE-05', 'demo-chat', '负响应时长与仅运营评价', '2026-10-29T14:00:00+08:00');
  e.initialStatus = 'unknown'; e.messages.push(message('e-invalid', 'human', '2026-10-29T13:59:00+08:00', 'Timestamp contradiction.'));
  e.ratings = [{ id: 'e-operator', version: 1, at: '2026-10-29T14:10:00+08:00', respondent: 'operator', value: 'positive', note: '运营质量评价，不能算消费者满意度' }];
  const f = record('SAMPLE-06', 'demo-chat', '只有草稿与内部备注，没有公开回复', '2026-10-29T15:00:00+08:00');
  f.messages.push(message('f-draft', 'assistant', '2026-10-29T15:01:00+08:00', 'Unsent draft.', { delivery: 'draft' }), message('f-note', 'human', '2026-10-29T15:02:00+08:00', 'Internal note.', { visibility: 'internal' }));
  const conflict = record('SAMPLE-07', 'demo-chat', '同ID冲突，隔离核对', '2026-10-29T16:00:00+08:00');
  const boundary = record('SAMPLE-08', 'demo-chat', '恰好结束边界，不计入队列', '2026-10-31T00:00:00+08:00');
  return structuredClone([a, b, c, d, e, f, conflict, { ...conflict, subject: '冲突版本，不能任择一条' }, boundary, a]);
}
