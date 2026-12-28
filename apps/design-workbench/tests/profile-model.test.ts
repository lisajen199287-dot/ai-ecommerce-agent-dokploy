import test from 'node:test';
import assert from 'node:assert/strict';
import { initialProfileState, profileRunCurrent, activeProfileContext } from '../src/profile-state.ts';
import { profileInputFixture } from '../src/profile-fixtures.ts';
import { addProfileInput, confirmProfileInput, runProfiles, calculateProfileRun, saveProfilePolicy, validateProfileRules, saveProfilePlan, checkProfilePlan, retryProfileJob, prepareProfileAudience, applyProfileAudience, type ProfileRule } from '../src/profile-model.ts';
import { initialAudienceState, calculateAudience, buildAudiencePackage, evaluateRule, audienceSnapshotCurrent, type AudienceSource } from '../src/audience-model.ts';
const at = '2026-10-30T02:00:00+08:00';
function confirmed(version: 1 | 2 = 1) { const loaded = addProfileInput(structuredClone(initialProfileState), profileInputFixture(version)); assert.equal(loaded.error, null); const result = confirmProfileInput(loaded.state, true, at); assert.equal(result.error, null); return result.state; }
function computed() { const result = runProfiles(confirmed(), 'run-1', at); assert.deepEqual(result.errors, {}); return { state: result.state, run: result.run! }; }
function planned() { const state = confirmed(); const result = saveProfilePlan(state, { name: '每日预演', anchor: '2026-10-30T01:00:00+08:00', intervalHours: '24', lookbackDays: '29', policyId: state.policyId }, 'plan-1', at); assert.equal(result.error, null); return result.state; }
const audienceRoot = () => ({ profiles: computed().state, audience: structuredClone(initialAudienceState) });
test('输入先核对，旧标签不作为新标签输入，未知事实不补零', () => {
  const raw = profileInputFixture(1); assert.ok(raw.people.every(person => !Object.hasOwn(person, 'tags') && !Object.hasOwn(person, 'recency')));
  assert.ok(runProfiles(addProfileInput(structuredClone(initialProfileState), raw).state, 'x', at).errors.input);
  const { run } = computed(); const unknown = run.rows.find(row => row.id === 'DEMO-U06')!; assert.equal(unknown.facts.orders, null); assert.equal(unknown.facts.recencyDays, null); assert.ok(unknown.results.every(result => result.value === null));
  assert.equal(run.rows.find(row => row.id === 'DEMO-U04')!.facts.recencyDays, null);
});
test('已知事件、历史事实及用途许可分开保留，完全重复事件不多计', () => {
  const { run } = computed(), first = run.rows.find(row => row.id === 'DEMO-U01')!;
  assert.deepEqual(first.tags, ['户外类目浏览', '历史多次购买']); assert.equal(first.results[0].knownValue, 2); assert.equal(first.facts.recencyDays, 12); assert.equal(run.duplicatesIgnored, 1);
  assert.equal(run.rows.find(row => row.id === 'DEMO-U03')!.facts.advertisingConsent, false); assert.equal(run.modelVersion, null);
});
test('覆盖完整才能由缺失确认未命中，部分覆盖保留未知但足够下界能确认至少', () => {
  const { run } = computed(); assert.equal(run.rows.find(row => row.id === 'DEMO-U02')!.results[0].value, false); assert.equal(run.rows.find(row => row.id === 'DEMO-U03')!.results[0].value, null);
  const input = profileInputFixture(1); input.people.find(row => row.id === 'DEMO-U07')!.coverage.state = 'partial';
  const rules: ProfileRule[] = ['gte', 'eq', 'lte'].map((op, index) => ({ ...initialProfileState.policies[0].rules[0], id: op, label: op, op: op as ProfileRule['op'], threshold: index ? '1' : '2' }));
  const result = calculateProfileRun(input, { ...initialProfileState.policies[0], rules }, initialProfileState.query, 'bounds', 1, at).run!; assert.deepEqual(result.rows.find(row => row.id === 'DEMO-U07')!.results.map(item => item.value), [true, false, false]);
  const row = result.rows.find(row => row.id === 'DEMO-U03')!; assert.deepEqual(row.results.map(item => item.value), [null, null, null]);
});
test('未知事件时间、类目与冲突不填0，完全重复与冲突分别计数并保留来源', () => {
  const input = profileInputFixture(1); input.events.push({ ...input.events[2], category: '家居收纳' });
  const run = calculateProfileRun(input, initialProfileState.policies[0], initialProfileState.query, 'conflict', 1, at).run!;
  assert.equal(run.rows.find(row => row.id === 'DEMO-U05')!.results[0].value, null); const uncertain = run.rows.find(row => row.id === 'DEMO-U02')!.results[0].uncertain[0]; assert.equal(uncertain.variants.length, 2); assert.equal(run.duplicatesIgnored, 1);
  input.people.push({ ...input.people[0], orders: 999 }); const conflict = calculateProfileRun(input, initialProfileState.policies[0], initialProfileState.query, 'id-conflict', 1, at).run!;
  const row = conflict.rows.find(item => item.id === 'DEMO-U01')!; assert.equal(row.status, 'invalid'); assert.equal(row.facts.advertisingConsent, null); assert.equal(row.variants.length, 2); assert.equal(conflict.duplicatesIgnored, 1);
});
test('窗口包含开始不含结束，未来来源和无时区窗口被拒绝，孤立事件不归给其他人', () => {
  const input = profileInputFixture(1); input.events = [{ ...input.events[0], at: initialProfileState.query.start }, { ...input.events[1], at: initialProfileState.query.end }, { ...input.events[2], id: 'orphan', personId: 'NOT-IN-SOURCE' }];
  const run = calculateProfileRun(input, initialProfileState.policies[0], initialProfileState.query, 'boundary', 1, at).run!; assert.equal(run.rows.find(row => row.id === 'DEMO-U01')!.results[0].knownValue, 1); assert.ok(run.eventIssues.some(issue => issue.includes('NOT-IN-SOURCE')));
  assert.ok(calculateProfileRun(input, initialProfileState.policies[0], { ...initialProfileState.query, end: '2026-10-30T00:00:00' }, 'bad', 1, at).errors.end);
  assert.ok(calculateProfileRun({ ...input, asOf: '2026-11-01T00:00:00Z' }, initialProfileState.policies[0], initialProfileState.query, 'future', 1, at).errors.input);
});
test('无效或矛盾购买事实保持未知，画像间隔以数据截至而非运行时刻计算', () => {
  const input = profileInputFixture(1); input.people[0].orders = -1; input.people[1].lastOrderAt = '2026-11-01T00:00:00Z'; input.people[3].lastOrderAt = '2026-10-29T00:00:00Z';
  const run = calculateProfileRun(input, initialProfileState.policies[0], initialProfileState.query, 'facts', 1, at).run!; assert.equal(run.rows[0].facts.orders, null); assert.equal(run.rows[1].facts.orders, null); assert.equal(run.rows[3].facts.orders, null);
  const original = computed().run; assert.equal(original.rows[0].facts.recencyDays, 12); assert.notEqual(original.at, original.input.asOf);
});
test('规则草稿不覆盖旧规则，保存后形成新版本，未保存修改阻止继续计算或沿用旧来源', () => {
  const { state, run } = computed(); state.ruleDrafts[state.policyId][0].threshold = '3'; assert.equal(profileRunCurrent(state, run), false); assert.ok(runProfiles(state, 'dirty', at).errors.rules);
  const result = saveProfilePolicy(state, '提高浏览门槛', '观察新门槛对命中的影响', state.ruleDrafts[state.policyId], 'policy-2', at); assert.deepEqual(result.errors, {}); assert.equal(result.state.policies[0].rules[0].threshold, '2'); assert.equal(result.state.policies[1].rules[0].threshold, '3'); assert.equal(result.state.policies[1].version, 2);
  for (const threshold of ['1.1', '-1', '1e2', '10001', '0']) assert.ok(Object.keys(validateProfileRules([{ ...state.policies[0].rules[0], threshold }])).length);
});
test('运行快照不被源输入或规则后续修改，最新运行取代旧运行', () => {
  const { state, run } = computed(); const frozen = structuredClone(run); state.inputs[0].events[0].category = '家居收纳'; assert.deepEqual(run, frozen); assert.equal(profileRunCurrent(state, run), false);
  const clean = computed(); const next = runProfiles(clean.state, 'run-2', at); assert.equal(profileRunCurrent(next.state, clean.run), false); assert.equal(profileRunCurrent(next.state, next.run!), true);
});
test('新输入撤销旧核对，不能通过选择历史输入恢复旧用途许可', () => {
  const { state, run } = computed(); const loaded = addProfileInput(state, profileInputFixture(2)); assert.equal(loaded.state.confirmedKey, ''); assert.equal(profileRunCurrent(loaded.state, run), false);
  const historical = { ...loaded.state, selectedInputId: state.inputs[0].id }; assert.ok(confirmProfileInput(historical, true, at).error); assert.equal(activeProfileContext(historical), null);
  const checked = confirmProfileInput(loaded.state, true, at).state; const next = runProfiles(checked, 'v2', at); assert.equal(next.run!.rows.find(row => row.id === 'DEMO-U02')!.facts.advertisingConsent, false); assert.ok(next.run!.rows.find(row => row.id === 'DEMO-U02')!.tags.includes('户外类目浏览'));
});
test('画像带入受众保留规则与历史结果，需核对且防重复或篡改', () => {
  const root = audienceRoot(), original = structuredClone(root), run = root.profiles.runs[0], prepared = prepareProfileAudience(root, run, 'import-1').prepared!;
  assert.ok(applyProfileAudience(root, prepared, false, at).error); const altered = structuredClone(prepared); altered.source.profiles[0].advertisingConsent = false; assert.ok(applyProfileAudience(root, altered, true, at).error);
  const result = applyProfileAudience(root, prepared, true, at); assert.equal(result.error, null); assert.deepEqual(result.state.audience.draft, original.audience.draft); assert.equal(result.state.profiles.uses.length, 1); assert.ok(applyProfileAudience(result.state, prepared, true, at).error); assert.deepEqual(root, original);
});
test('部分标签逐项进入三值圈选，未计算旧标签不当作假，否定未知仍未知', () => {
  const root = audienceRoot(), prepared = prepareProfileAudience(root, root.profiles.runs[0], 'import').prepared!, source = prepared.source;
  const person = source.profiles.find(item => item.id === 'DEMO-U03')!; assert.equal(evaluateRule({ id: 'r', field: 'tag', op: 'eq', value: '户外类目浏览', negate: false }, person), null);
  assert.equal(evaluateRule({ id: 'r', field: 'tag', op: 'eq', value: '历史多次购买', negate: false }, person), true); assert.equal(evaluateRule({ id: 'r', field: 'tag', op: 'eq', value: '户外兴趣', negate: true }, person), null);
});
test('受众按输入版本失效，许可撤回即使仍命中也不得进入新演示包', () => {
  const root = audienceRoot(), prepared = prepareProfileAudience(root, root.profiles.runs[0], 'import').prepared!; const imported = applyProfileAudience(root, prepared, true, at).state;
  imported.audience.draft.groups[0].rules[0].value = '户外类目浏览'; const source = imported.audience.source!, snapshot = calculateAudience(imported.audience.draft, source.profiles, source)!; assert.deepEqual(snapshot.eligible.map(item => item.id), ['DEMO-U01']);
  const version = { id: 'aud-1', version: 1, snapshot }; assert.ok(buildAudiencePackage(version, source, true)); assert.equal(buildAudiencePackage(version, source, false), null);
  const loaded = addProfileInput(imported.profiles, profileInputFixture(2)); const checked = confirmProfileInput(loaded.state, true, at).state; const next = runProfiles(checked, 'new-run', at); const newer = prepareProfileAudience({ ...imported, profiles: next.state }, next.run!, 'new-import').prepared!.source;
  assert.equal(audienceSnapshotCurrent(imported.audience.draft, snapshot, newer), false); assert.equal(buildAudiencePackage(version, newer), null);
  const result = calculateAudience(imported.audience.draft, newer.profiles, newer)!; assert.ok(result.matched.some(person => person.id === 'DEMO-U02')); assert.ok(result.excludedForConsent.some(person => person.id === 'DEMO-U02')); assert.ok(!result.eligible.some(person => person.id === 'DEMO-U02'));
});
test('旧运行及导入期间受众规则变化阻止提交，来源和现有结果不会被覆盖', () => {
  const root = audienceRoot(), prepared = prepareProfileAudience(root, root.profiles.runs[0], 'import').prepared!; root.audience.draft.name = 'Changed meanwhile'; assert.ok(applyProfileAudience(root, prepared, true, at).error);
  const rerun = runProfiles(root.profiles, 'run-2', at); assert.ok(prepareProfileAudience({ ...root, profiles: rerun.state }, prepared.run, 'old').error);
});
test('计划未到期或暂停不运行，同一已完成时点不重复生成', () => {
  const state = planned(); const early = checkProfilePlan(state, 'early', '2026-10-30T00:30:00+08:00', 'success'); assert.ok(early.error); assert.equal(early.state.jobs.length, 0);
  const paused = { ...state, plans: state.plans.map(plan => ({ ...plan, enabled: false })) }; assert.ok(checkProfilePlan(paused, 'paused', at, 'success').error);
  const result = checkProfilePlan(state, 'job-1', at, 'success'); assert.equal(result.error, null); assert.equal(result.state.runs.length, 1); assert.equal(result.state.jobs[0].status, 'partial'); assert.ok(checkProfilePlan(result.state, 'duplicate', at, 'success').error); assert.equal(result.state.plans[0].nextAt, '2026-10-30T17:00:00.000Z');
});
test('失败计划不发新画像、不推进时点，同一冻结输入重试保留失败记录', () => {
  const state = planned(), failed = checkProfilePlan(state, 'job-1', at, 'failed'); assert.equal(failed.error, null); assert.equal(failed.state.runs.length, 0); assert.equal(failed.state.plans[0].nextAt, state.plans[0].nextAt);
  assert.ok(checkProfilePlan(failed.state, 'again', at, 'success').error); const retry = retryProfileJob(failed.state, 'job-1', 'retry-1', at, 'success'); assert.equal(retry.error, null); assert.equal(retry.state.jobs[0].attempts.length, 2); assert.equal(retry.state.jobs[0].attempts[0].outcome, 'failed'); assert.equal(retry.state.runs.length, 1); assert.ok(retryProfileJob(retry.state, 'job-1', 'retry-1', at, 'success').error);
});
test('新输入不能悄悄替换失败任务冻结上下文', () => {
  const failed = checkProfilePlan(planned(), 'job-1', at, 'failed').state, loaded = addProfileInput(failed, profileInputFixture(2)), checked = confirmProfileInput(loaded.state, true, at).state;
  const retry = retryProfileJob(checked, 'job-1', 'new-data-retry', at, 'success'); assert.ok(retry.error); assert.equal(retry.state.runs.length, 0); assert.equal(retry.state.jobs[0].input.version, 1);
});
test('漏过的时点合并为最近到期检查，保留实际处理与源数据截至而不倒填历史画像', () => {
  const state = planned(); state.plans[0].anchor = '2026-10-28T01:00:00+08:00'; state.plans[0].nextAt = state.plans[0].anchor;
  const result = checkProfilePlan(state, 'coalesced', at, 'success'); assert.equal(result.error, null); assert.equal(result.state.jobs[0].skippedSlots, 2); assert.equal(result.state.jobs[0].scheduledFor, '2026-10-29T17:00:00.000Z'); assert.equal(result.state.runs[0].at, at); assert.equal(result.state.runs[0].input.asOf, '2026-10-30T00:00:00+08:00');
});
test('新时点已完成后不重试旧失败，不让调度游标倒退或发布旧时点结果', () => {
  const failed = checkProfilePlan(planned(), 'old-failed', at, 'failed').state;
  const newer = checkProfilePlan(failed, 'new-completed', '2026-10-31T02:00:00+08:00', 'success'); assert.equal(newer.error, null);
  const result = retryProfileJob(newer.state, 'old-failed', 'outdated', '2026-10-31T03:00:00+08:00', 'success'); assert.ok(result.error); assert.deepEqual(result.state, newer.state);
});
