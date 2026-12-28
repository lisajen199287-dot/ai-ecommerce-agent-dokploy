import type { SupportWorkspaceState } from './handoff-model';
import type { ServiceAnalyticsState, ServiceMetric, ServiceQuery } from './service-analytics-state';
import { timestamp } from './interaction-model.ts';

export const serviceDefinitionVersion = 'draft-service-cohort-v1';
export type ServiceMessage = { id: string; actor: 'consumer' | 'assistant' | 'human' | 'unknown_agent'; visibility: 'public' | 'internal' | 'unknown'; delivery: 'confirmed' | 'draft' | 'failed' | 'unknown'; at: string | null; text: string };
export type ServiceStatusEvent = { id: string; version: number; at: string | null; status: 'resolved' | 'open' | 'unknown'; note: string };
export type ServiceRating = { id: string; version: number; at: string | null; respondent: 'consumer' | 'operator'; value: 'positive' | 'negative' | 'withdrawn' | 'unrated'; note: string };
export type ServiceRecord = { id: string; channel: string; subject: string; conversationId: string | null; source: 'workspace_demo' | 'fictional_fixture'; initialStatus: 'open' | 'unknown'; messages: ServiceMessage[]; statuses: ServiceStatusEvent[]; ratings: ServiceRating[] };
export type ServiceLedgerRow = { key: string; record: ServiceRecord; conflictingRecords: ServiceRecord[]; cohort: boolean; admission: string; firstConsumer: ServiceMessage | null; firstResponse: ServiceMessage | null; responseSeconds: number | null; responseReason: string; status: 'resolved' | 'open' | 'unknown'; statusReason: string; rating: 'positive' | 'negative' | 'withdrawn' | 'unrated' | 'missing' | 'unknown'; ratingReason: string; duplicateCount: number };
export type ServiceSnapshot = { id: string; number: number; at: string; definitionVersion: string; sourceKey: string; query: ServiceQuery; rows: ServiceLedgerRow[]; metrics: { volume: number; resolved: number; unknownStatus: number; resolutionRate: number | null; responseTotalSeconds: number; responseSamples: number; responseMeanSeconds: number | null; responseMedianSeconds: number | null; responseGroups: Record<'assistant' | 'human' | 'unknown_agent', { samples: number; totalSeconds: number; meanSeconds: number | null }>; positive: number; rated: number; ratingUnknown: number; csat: number | null }; channelExcluded: number };
export const serviceRecordKey = (record: Pick<ServiceRecord, 'channel' | 'id'>) => JSON.stringify([record.channel, record.id]);
export const serviceSourceKey = (records: ServiceRecord[]) => JSON.stringify(records);

export function workspaceServiceRecords(state: Pick<SupportWorkspaceState, 'conversations' | 'handoff'>): ServiceRecord[] {
  return state.conversations.map(conversation => {
    const statuses = state.handoff.cases.filter(item => item.conversationId === conversation.id && item.closure).map((item, index) => {
      let sameMessages = false;
      try { sameMessages = JSON.stringify(JSON.parse(item.closure!.contextKey).messages) === JSON.stringify(conversation.messages); } catch { /* Unknown source context stays unknown. */ }
      return { id: item.id, version: index + 1, at: item.closure!.recordedAt, status: sameMessages ? item.closure!.outcome === 'resolved' ? 'resolved' as const : 'open' as const : 'unknown' as const, note: sameMessages ? `本地接续结果：${item.closure!.explanation}` : '处理结果依据与当前消息不同，未确认当前解决状态' };
    });
    return { id: conversation.id, channel: 'demo-support', subject: conversation.subject, conversationId: conversation.id, source: 'workspace_demo', initialStatus: 'unknown', messages: conversation.messages.map(message => ({ id: message.id, actor: message.from === 'customer' ? 'consumer' : 'unknown_agent', visibility: message.from === 'customer' ? 'public' : 'unknown', delivery: message.from === 'customer' ? 'confirmed' : 'unknown', at: message.occurredAt || null, text: message.text })), statuses, ratings: [] };
  });
}
export function validateServiceQuery(query: ServiceQuery, at: string, channels: string[]) {
  const errors: Record<string, string> = {}, start = timestamp(query.start), end = timestamp(query.end), now = timestamp(at);
  if (start === null) errors.start = '开始时刻需为有效日期并带时区，例如2026-10-27T00:00:00+08:00。';
  if (end === null) errors.end = '结束时刻需为有效日期并带时区。结束边界不计入队列。';
  if (start !== null && end !== null && (end <= start || end - start > 366 * 86400000)) errors.end = '结束需晚于开始，演示窗口不超过366天。';
  if (now === null) errors.at = '统计快照时刻无效。';
  if (start !== null && now !== null && start > now) errors.start = '开始时刻尚未到达，不能把未来数据缺失算作0。';
  if (query.channel !== 'all' && !channels.includes(query.channel)) errors.channel = '该来源没有此渠道，请重新选择。';
  if (!['Asia/Shanghai', 'UTC', 'America/New_York'].includes(query.timezone)) errors.timezone = '选择有效展示时区。';
  return errors;
}
function deduplicate<T extends { id: string }>(values: T[]) {
  const groups = new Map<string, T[]>(); for (const value of values) groups.set(value.id, [...(groups.get(value.id) || []), value]);
  return { items: [...groups.values()].map(rows => rows[0]), conflict: [...groups.values()].some(rows => rows.some(row => JSON.stringify(row) !== JSON.stringify(rows[0]))) };
}
function latestVersion<T extends { id: string; version: number; at: string | null }>(items: T[], asOf: number) {
  const dedup = deduplicate(items);
  if (dedup.conflict || dedup.items.some(item => !Number.isInteger(item.version) || item.version < 1) || new Set(dedup.items.map(item => item.version)).size !== dedup.items.length) return { value: null, unknown: true };
  const available = dedup.items.filter(item => timestamp(item.at) === null || timestamp(item.at)! <= asOf).sort((a, b) => b.version - a.version);
  const value = available[0] || null;
  return { value, unknown: !!value && timestamp(value.at) === null };
}
function deriveLedger(record: ServiceRecord, query: ServiceQuery, at: string, duplicateCount: number, conflict: boolean): ServiceLedgerRow {
  const messages = deduplicate(record.messages), firstIndex = messages.items.findIndex(item => item.actor === 'consumer'), firstConsumer = messages.items[firstIndex] || null;
  const start = timestamp(query.start)!, end = timestamp(query.end)!, now = timestamp(at)!, firstAt = timestamp(firstConsumer?.at);
  let admission = '已纳入首条顾客消息队列';
  if (conflict) admission = '同渠道会话ID有冲突版本，隔离待核实';
  else if (messages.conflict) admission = '同会话消息ID内容冲突，隔离待核实';
  else if (!firstConsumer) admission = '没有顾客消息，无法确定入队起点';
  else if (firstAt === null) admission = '首条顾客消息时间未知，不能分配到窗口';
  else if (firstAt < start || firstAt >= end) admission = '首条顾客消息位于窗口外';
  else if (firstAt > now) admission = '首条顾客消息晚于快照时刻';
  const cohort = admission === '已纳入首条顾客消息队列';
  // Source order identifies the first reply. A later timestamp must not replace an unknown first reply.
  const reply = messages.items.slice(firstIndex + 1).find(item => item.actor !== 'consumer' && item.visibility === 'public' && item.delivery === 'confirmed') || null;
  let responseSeconds: number | null = null, responseReason = '没有已确认送达的公开回复；草稿、备注和不明回执不计';
  if (!cohort) responseReason = '未纳入队列，不计首响应';
  else if (reply) {
    const replyAt = timestamp(reply.at);
    if (replyAt === null) responseReason = '首条合格公开回复时间未知，不用后续回复补值';
    else if (replyAt > now) responseReason = '首条合格公开回复时间晚于快照时刻，暂不计时';
    else if (replyAt < firstAt!) responseReason = '首响应时间早于首条顾客消息，时间矛盾待核实';
    else { responseSeconds = (replyAt - firstAt!) / 1000; responseReason = '首条顾客消息至首条有回执公开回复的自然经过秒数'; }
  }
  const outcome = latestVersion(record.statuses, now);
  const status = conflict || messages.conflict || outcome.unknown ? 'unknown' : outcome.value?.status || record.initialStatus;
  const statusReason = conflict || messages.conflict ? '来源冲突，不采用任一版本的处理结果' : outcome.unknown ? '状态版本冲突或时间未知' : outcome.value?.note || (status === 'unknown' ? '没有可核实当前处理结果' : '来源明确记录为未解决/处理中');
  const latestRating = latestVersion(record.ratings.filter(item => item.respondent === 'consumer'), now);
  const rating = conflict || messages.conflict || latestRating.unknown ? 'unknown' : latestRating.value?.value || 'missing';
  const ratingReason = conflict || messages.conflict ? '来源冲突，不采用任一版本的评价' : latestRating.unknown ? '最新消费者反馈版本或时间待核实，不回退旧评价' : latestRating.value?.note || (record.ratings.some(item => item.respondent === 'operator') ? '只有运营评价，不计消费者满意度' : '没有消费者反馈');
  return { key: serviceRecordKey(record), record: structuredClone(record), conflictingRecords: [], cohort, admission, firstConsumer, firstResponse: reply, responseSeconds, responseReason, status, statusReason, rating, ratingReason, duplicateCount };
}
export function aggregateServiceRecords(records: ServiceRecord[], query: ServiceQuery, id: string, at: string, number = 1): { snapshot: ServiceSnapshot | null; errors: Record<string, string> } {
  const errors = validateServiceQuery(query, at, [...new Set(records.map(row => row.channel))]);
  if (records.some(row => row.source !== (query.dataset === 'workspace' ? 'workspace_demo' : 'fictional_fixture'))) errors.source = '数据与所选来源不一致，请重新选择后计算。';
  if (records.length > 10000) errors.source = '超过10000条本地演示上限，需由服务端批处理。';
  if (Object.keys(errors).length) return { snapshot: null, errors };
  const scoped = records.filter(row => query.channel === 'all' || row.channel === query.channel), groups = new Map<string, ServiceRecord[]>();
  for (const record of scoped) groups.set(serviceRecordKey(record), [...(groups.get(serviceRecordKey(record)) || []), record]);
  const rows = [...groups.values()].map(items => {
    const variants = [...new Map(items.map(item => [JSON.stringify(item), item])).values()];
    return { ...deriveLedger(items[0], query, at, items.length - variants.length, variants.length > 1), conflictingRecords: variants.length > 1 ? variants : [] };
  });
  const cohort = rows.filter(row => row.cohort), durations = cohort.filter(row => row.responseSeconds !== null), sorted = durations.map(row => row.responseSeconds!).sort((a, b) => a - b), n = sorted.length;
  const responseGroups: ServiceSnapshot['metrics']['responseGroups'] = { assistant: { samples: 0, totalSeconds: 0, meanSeconds: null }, human: { samples: 0, totalSeconds: 0, meanSeconds: null }, unknown_agent: { samples: 0, totalSeconds: 0, meanSeconds: null } };
  for (const row of durations) { const actor = row.firstResponse!.actor as keyof typeof responseGroups; responseGroups[actor].samples++; responseGroups[actor].totalSeconds += row.responseSeconds!; }
  for (const group of Object.values(responseGroups)) group.meanSeconds = group.samples ? group.totalSeconds / group.samples : null;
  const resolved = cohort.filter(row => row.status === 'resolved').length, unknownStatus = cohort.filter(row => row.status === 'unknown').length, positive = cohort.filter(row => row.rating === 'positive').length, rated = cohort.filter(row => ['positive', 'negative'].includes(row.rating)).length, ratingUnknown = cohort.filter(row => row.rating === 'unknown').length, totalSeconds = sorted.reduce((sum, value) => sum + value, 0);
  return { snapshot: structuredClone({ id, number, at, definitionVersion: serviceDefinitionVersion, sourceKey: serviceSourceKey(records), query, rows, metrics: { volume: cohort.length, resolved, unknownStatus, resolutionRate: cohort.length && !unknownStatus ? resolved / cohort.length : null, responseTotalSeconds: totalSeconds, responseSamples: n, responseMeanSeconds: n ? totalSeconds / n : null, responseMedianSeconds: n ? n % 2 ? sorted[(n - 1) / 2] : (sorted[n / 2 - 1] + sorted[n / 2]) / 2 : null, responseGroups, positive, rated, ratingUnknown, csat: rated && !ratingUnknown ? positive / rated : null }, channelExcluded: records.length - scoped.length }), errors };
}
export function captureServiceAnalytics(state: ServiceAnalyticsState, records: ServiceRecord[], id: string, at: string) {
  if (state.access !== 'allowed') return { state, errors: { access: '当前演示权限拒绝，不能查询旧快照或创建新快照。' } };
  if (state.snapshots.some(item => item.id === id)) return { state, errors: { snapshot: '此统计快照已保存。' } };
  const result = aggregateServiceRecords(records, state.query, id, at, Math.max(0, ...state.snapshots.map(item => item.number)) + 1);
  return { state: result.snapshot ? { ...state, snapshots: [...state.snapshots, result.snapshot].slice(-20), selectedSnapshotId: id, page: 1, selectedRecordKey: null } : state, errors: result.errors };
}
export const serviceSnapshotCurrent = (state: ServiceAnalyticsState, snapshot: ServiceSnapshot, records: ServiceRecord[]) => state.access === 'allowed' && snapshot.definitionVersion === serviceDefinitionVersion && JSON.stringify(snapshot.query) === JSON.stringify(state.query) && snapshot.sourceKey === serviceSourceKey(records);
export function serviceRowMembership(row: ServiceLedgerRow, metric: ServiceMetric) {
  if (!row.cohort) return { numerator: false, denominator: false, excluded: true };
  if (metric === 'volume') return { numerator: true, denominator: true, excluded: false };
  if (metric === 'resolution') return { numerator: row.status === 'resolved', denominator: true, excluded: row.status === 'unknown' };
  if (metric === 'response') return { numerator: row.responseSeconds !== null, denominator: row.responseSeconds !== null, excluded: row.responseSeconds === null };
  return { numerator: row.rating === 'positive', denominator: ['positive', 'negative'].includes(row.rating), excluded: !['positive', 'negative'].includes(row.rating) };
}
export function serviceLedgerRows(snapshot: ServiceSnapshot, metric: ServiceMetric, membership: ServiceAnalyticsState['membership'], keyword: string) {
  const text = keyword.trim().toLocaleLowerCase();
  return snapshot.rows.filter(row => (membership === 'all' || serviceRowMembership(row, metric)[membership]) && (!text || [row.record.id, row.record.channel, row.record.subject].join('\n').toLocaleLowerCase().includes(text)));
}
const csvCell = (value: unknown) => { let text = String(value ?? ''); if (/^[\s\u0000-\u001f]*[=+@-]/.test(text)) text = "'" + text; return '"' + text.replaceAll('"', '""') + '"'; };
export function serviceSnapshotCsv(snapshot: ServiceSnapshot, historical: boolean) {
  const head = ['snapshot_id', 'definition', 'snapshot_at', 'historical', 'dataset', 'window_start_inclusive', 'window_end_exclusive', 'display_timezone', 'channel', 'conversation_id', 'subject', 'included', 'admission', 'first_consumer_at', 'first_reply_id', 'first_reply_actor', 'first_response_seconds', 'response_reason', 'status', 'status_reason', 'consumer_rating', 'rating_reason', 'duplicate_rows_ignored', 'conflicting_source_versions', 'conflicting_subjects'];
  const rows = snapshot.rows.map(row => [snapshot.id, snapshot.definitionVersion, snapshot.at, historical, snapshot.query.dataset, snapshot.query.start, snapshot.query.end, snapshot.query.timezone, row.record.channel, row.record.id, row.record.subject, row.cohort, row.admission, row.firstConsumer?.at, row.firstResponse?.id, row.firstResponse?.actor, row.responseSeconds, row.responseReason, row.status, row.statusReason, row.rating, row.ratingReason, row.duplicateCount, row.conflictingRecords.length, row.conflictingRecords.map(item => item.subject).join('\n')]);
  return '\ufeff' + [head, ...rows].map(row => row.map(csvCell).join(',')).join('\r\n') + '\r\n';
}
export function prepareServiceExport(state: ServiceAnalyticsState, snapshot: ServiceSnapshot, records: ServiceRecord[], acknowledgeHistorical: boolean) {
  if (state.access !== 'allowed' || !state.snapshots.some(item => JSON.stringify(item) === JSON.stringify(snapshot))) return { error: '当前不可访问该快照，不能预览或导出。', csv: null };
  const historical = !serviceSnapshotCurrent(state, snapshot, records);
  if (historical && !acknowledgeHistorical) return { error: '筛选或来源已变化。请确认导出所展示的历史快照及其原范围。', csv: null };
  return { error: null, csv: serviceSnapshotCsv(snapshot, historical) };
}
