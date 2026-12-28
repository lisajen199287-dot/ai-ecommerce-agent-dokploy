import test from 'node:test';
import assert from 'node:assert/strict';
import { serviceAnalyticsFixtures } from '../src/service-analytics-fixtures.ts';
import { initialServiceAnalyticsState, defaultServiceQuery } from '../src/service-analytics-state.ts';
import { aggregateServiceRecords, workspaceServiceRecords, validateServiceQuery, serviceLedgerRows, serviceRowMembership, captureServiceAnalytics, serviceSnapshotCurrent, prepareServiceExport, serviceSnapshotCsv } from '../src/service-analytics-model.ts';
import { initialSupportWorkspace } from '../src/handoff-model.ts';
import { initialConversations, products } from '../src/fixtures.ts';
const at = '2026-10-30T00:00:00+08:00', query = { ...defaultServiceQuery, dataset: 'sample' as const };
const aggregate = (records = serviceAnalyticsFixtures(), patch = {}) => { const result = aggregateServiceRecords(records, { ...query, ...patch }, 'snapshot-1', at); assert.deepEqual(result.errors, {}); return result.snapshot!; };
const one = () => serviceAnalyticsFixtures().filter(row => row.channel === 'demo-email');
test('同渠道会话去重，不同渠道同ID分别计入，冲突版本隔离', () => {
  const snapshot = aggregate(); assert.equal(snapshot.rows.length, 8); assert.equal(snapshot.metrics.volume, 5);
  assert.equal(snapshot.rows.find(row => row.record.channel === 'demo-chat' && row.record.id === 'SAMPLE-01')!.duplicateCount, 1);
  assert.match(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.admission, /冲突/); assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.cohort, false);
  assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.duplicateCount, 0); assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.conflictingRecords.length, 2);
  assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.status, 'unknown'); assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-07')!.rating, 'unknown');
});
test('首响应忽略草稿和内部备注，机器人/人工分组，均值和中位数有真实分母', () => {
  const snapshot = aggregate(); assert.equal(snapshot.metrics.responseSamples, 2); assert.equal(snapshot.metrics.responseTotalSeconds, 420); assert.equal(snapshot.metrics.responseMeanSeconds, 210); assert.equal(snapshot.metrics.responseMedianSeconds, 210);
  assert.deepEqual(snapshot.metrics.responseGroups.assistant, { samples: 1, totalSeconds: 120, meanSeconds: 120 }); assert.equal(snapshot.metrics.responseGroups.human.meanSeconds, 300); assert.equal(snapshot.metrics.responseGroups.unknown_agent.meanSeconds, null);
  assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-06')!.responseSeconds, null);
  const unknownActor = one(); unknownActor[0].messages[1].actor = 'unknown_agent'; assert.equal(aggregate(unknownActor).metrics.responseGroups.unknown_agent.meanSeconds, 300);
});
test('首回复时间未知或矛盾不借后续回复补值，未来回复也不绕过', () => {
  const records = serviceAnalyticsFixtures(), snapshot = aggregate(records);
  assert.match(snapshot.rows.find(row => row.record.id === 'SAMPLE-03')!.responseReason, /未知/); assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-05')!.responseSeconds, null);
  const row = one()[0]; row.messages[1].at = '2026-11-01T00:00:00Z'; row.messages.push({ ...row.messages[1], id: 'backdated', at: '2026-10-29T10:20:00+08:00' });
  const future = aggregate([row]); assert.equal(future.metrics.responseSamples, 0); assert.match(future.rows[0].responseReason, /晚于快照/);
});
test('时间窗口为半开区间，偏移表示同一时刻，未知起点不能猜日期', () => {
  const row = one()[0], beginning = aggregate([row], { start: '2026-10-29T02:10:00Z', end: '2026-10-29T02:20:00Z' }); assert.equal(beginning.metrics.volume, 1);
  assert.equal(aggregate([row], { start: '2026-10-29T02:00:00Z', end: '2026-10-29T02:10:00Z' }).metrics.volume, 0);
  const snapshot = aggregate(); assert.match(snapshot.rows.find(row => row.record.id === 'SAMPLE-04')!.admission, /时间未知/); assert.match(snapshot.rows.find(row => row.record.id === 'SAMPLE-08')!.admission, /窗口外/);
});
test('重开按最新来源版本处理，未知状态保留队列分母而不输出完整解决率', () => {
  const snapshot = aggregate(); assert.equal(snapshot.metrics.resolved, 1); assert.equal(snapshot.metrics.unknownStatus, 1); assert.equal(snapshot.metrics.resolutionRate, null);
  const unknown = snapshot.rows.find(row => row.record.id === 'SAMPLE-05')!; assert.deepEqual(serviceRowMembership(unknown, 'resolution'), { numerator: false, denominator: true, excluded: true });
  assert.equal(aggregate(one()).metrics.resolutionRate, 0); assert.equal(aggregate(one()).rows[0].status, 'open');
});
test('满意度仅取最新消费者反馈，撤回不留旧正面，运营评价不冒充消费者', () => {
  const snapshot = aggregate(); assert.equal(snapshot.metrics.positive, 1); assert.equal(snapshot.metrics.rated, 2); assert.equal(snapshot.metrics.csat, .5);
  assert.equal(snapshot.rows.find(row => row.record.channel === 'demo-email')!.rating, 'withdrawn'); assert.equal(snapshot.rows.find(row => row.record.id === 'SAMPLE-05')!.rating, 'missing');
  assert.equal(aggregate(one()).metrics.csat, null);
  const row = one()[0]; row.ratings = [row.ratings[0]]; row.ratings[0].value = 'negative'; assert.equal(aggregate([row]).metrics.csat, 0);
});
test('消费者反馈最新时间未知或版本冲突时不回退旧值，未来修改不进入当前快照', () => {
  const row = one()[0]; row.ratings[1].at = null; assert.equal(aggregate([row]).metrics.csat, null); assert.equal(aggregate([row]).metrics.ratingUnknown, 1);
  row.ratings[1].at = '2026-11-01T00:00:00Z'; assert.equal(aggregate([row]).metrics.csat, 1);
  row.ratings[1].at = '2026-10-29T11:15:00+08:00'; row.ratings[1].version = 1; assert.equal(aggregate([row]).metrics.ratingUnknown, 1);
});
test('消息重复不新增回复，冲突消息隔离；状态重复或冲突版本明确处理', () => {
  const row = one()[0]; row.messages.push(structuredClone(row.messages[1])); assert.equal(aggregate([row]).metrics.responseSamples, 1);
  row.messages.at(-1)!.text = 'different'; assert.equal(aggregate([row]).metrics.volume, 0);
  const clean = one()[0]; clean.statuses.push(structuredClone(clean.statuses[1])); assert.equal(aggregate([clean]).rows[0].status, 'open'); clean.statuses.at(-1)!.status = 'resolved'; assert.equal(aggregate([clean]).rows[0].status, 'unknown');
});
test('空队列及无已评价样本输出null，不是0秒或0满意度', () => {
  const snapshot = aggregate([]); assert.equal(snapshot.metrics.volume, 0); for (const key of ['resolutionRate', 'responseMeanSeconds', 'responseMedianSeconds', 'csat'] as const) assert.equal(snapshot.metrics[key], null);
  assert.equal(aggregate(one(), { channel: 'demo-email' }).metrics.volume, 1);
});
test('查询拒绝不带时区/无效日历、反向或超长窗口、未来起点与错误来源', () => {
  for (const start of ['10:00', '2026-02-30T00:00:00Z', '2026-10-29T00:00:00', '2027-01-01T00:00:00Z']) assert.ok(validateServiceQuery({ ...query, start }, at, ['demo-chat']).start);
  assert.ok(validateServiceQuery({ ...query, end: query.start }, at, []).end); assert.ok(validateServiceQuery({ ...query, start: '2020-01-01T00:00:00Z' }, at, []).end);
  assert.ok(aggregateServiceRecords(one(), { ...query, dataset: 'workspace' }, 'x', at).errors.source);
});
test('快照固定原话、反馈、口径和筛选，来源或条件变化后旧快照明确过期', () => {
  const records = one(), state = { ...structuredClone(initialServiceAnalyticsState), query }, next = captureServiceAnalytics(state, records, 'snapshot-1', at); assert.deepEqual(next.errors, {}); const snapshot = next.state.snapshots[0];
  assert.ok(serviceSnapshotCurrent(next.state, snapshot, records)); records[0].ratings[0].note = 'changed'; assert.equal(serviceSnapshotCurrent(next.state, snapshot, records), false); assert.notEqual(snapshot.rows[0].record.ratings[0].note, 'changed');
  assert.equal(serviceSnapshotCurrent({ ...next.state, query: { ...query, timezone: 'UTC' } }, snapshot, one()), false); assert.ok(captureServiceAnalytics(next.state, one(), 'snapshot-1', at).errors.snapshot);
});
test('指标分子分母下钻可对账，字面检索不能影响快照汇总', () => {
  const snapshot = aggregate(); assert.equal(serviceLedgerRows(snapshot, 'resolution', 'denominator', '').length, 5); assert.equal(serviceLedgerRows(snapshot, 'resolution', 'numerator', '').length, 1); assert.equal(serviceLedgerRows(snapshot, 'response', 'denominator', '').length, 2); assert.equal(serviceLedgerRows(snapshot, 'satisfaction', 'denominator', '').length, 2);
  assert.equal(serviceLedgerRows(snapshot, 'volume', 'all', '.*').length, 0); assert.equal(snapshot.metrics.volume, 5);
});
test('导出固定快照与原范围，旧快照需明确确认，拒绝场景不得暴露旧数据', () => {
  const records = one(), state = { ...structuredClone(initialServiceAnalyticsState), query }, next = captureServiceAnalytics(state, records, 'snapshot-1', at).state, snapshot = next.snapshots[0];
  const changed = { ...next, query: { ...query, timezone: 'UTC' as const } }; assert.ok(prepareServiceExport(changed, snapshot, records, false).error); const csv = prepareServiceExport(changed, snapshot, records, true).csv!; assert.ok(csv.includes('"Asia/Shanghai"')); assert.ok(csv.includes('"true"'));
  assert.ok(prepareServiceExport({ ...next, access: 'denied' }, snapshot, records, true).error); assert.ok(captureServiceAnalytics({ ...next, access: 'denied' }, records, 'x', at).errors.access);
  const forged = structuredClone(snapshot); forged.metrics.positive = 999; assert.ok(prepareServiceExport(next, forged, records, true).error);
});
test('CSV保护公式前缀、引号和多行文本，零与未知保持不同', () => {
  const row = one()[0]; row.subject = ' \t=HYPERLINK("test")\n你好🌏'; const snapshot = aggregate([row]), csv = serviceSnapshotCsv(snapshot, false);
  assert.ok(csv.startsWith('\ufeff')); assert.ok(csv.includes('"\' \t=HYPERLINK(""test"")\n你好🌏"')); assert.ok(csv.includes('"300"')); assert.ok(csv.includes('"withdrawn"'));
});
test('当前工作区投影不把草稿、归属或运营评审当发送/满意度，消息变化使旧处理结果未知', () => {
  const state = initialSupportWorkspace(initialConversations, products), before = workspaceServiceRecords(state);
  state.conversations[0].draft = 'unsent'; assert.deepEqual(workspaceServiceRecords(state), before);
  const item = state.handoff.cases[0], conversation = state.conversations.find(row => row.id === item.conversationId)!; item.closure = { outcome: 'resolved', timing: 'appropriate', explanation: '虚构核对', recordedAt: at, contextKey: JSON.stringify({ messages: conversation.messages }) };
  assert.equal(workspaceServiceRecords(state).find(row => row.id === conversation.id)!.statuses[0].status, 'resolved'); conversation.messages.push({ id: 'new', from: 'customer', text: 'More details', time: '样例', occurredAt: at });
  assert.equal(workspaceServiceRecords(state).find(row => row.id === conversation.id)!.statuses[0].status, 'unknown'); assert.ok(workspaceServiceRecords(state).every(row => row.ratings.length === 0));
});
