import { timestamp } from './interaction-model.ts';
import { activeProfileContext, profileInputKey, profileRunCurrent, type ProfileState, type ProfileQuery, type ConsumerWorkspaceState } from './profile-state.ts';
import type { Truth, AudienceSource } from './audience-model.ts';

export const profileAlgorithmVersion = 'demo-observed-signals-v1';
export type ProfileEvent = { id: string; personId: string; type: 'product_view' | 'offer_question'; category: string | null; at: string | null };
export type ProfilePerson = { id: string; country: string | null; orders: number | null; lastOrderAt: string | null; advertisingConsent: Truth; coverage: { state: 'complete' | 'partial' | 'unavailable'; start: string; end: string } };
export type ProfileInput = { id: string; version: number; namespace: string; asOf: string; origin: 'fictional_fixture'; people: ProfilePerson[]; events: ProfileEvent[]; note: string };
export type ProfileRule = { id: string; label: string; kind: 'event_count' | 'orders_fact'; event: ProfileEvent['type']; category: string; op: 'gte' | 'lte' | 'eq'; threshold: string; enabled: boolean };
export type ProfilePolicy = { id: string; version: number; name: string; reason: string; at: string | null; rules: ProfileRule[] };
export type ProfileRuleResult = { rule: ProfileRule; value: Truth; knownValue: number | null; complete: boolean; reasons: string[]; evidence: { id: string; at: string | null; description: string }[]; uncertain: { id: string; reason: string; variants: ProfileEvent[] }[] };
export type ProfileRow = { id: string; status: 'ready' | 'partial' | 'invalid'; facts: { country: string | null; orders: number | null; recencyDays: number | null; advertisingConsent: Truth }; factIssues: string[]; results: ProfileRuleResult[]; tags: string[]; summary: string; variants: ProfilePerson[] };
export type ProfileRun = { id: string; version: number; at: string; input: ProfileInput; policy: ProfilePolicy; query: ProfileQuery; contextKey: string; algorithmVersion: string; modelVersion: null; rows: ProfileRow[]; eventIssues: string[]; duplicatesIgnored: number; status: 'ready' | 'partial'; origin: { kind: 'manual' } | { kind: 'plan'; planId: string; jobId: string; scheduledFor: string } };
export type ProfilePlan = { id: string; version: number; name: string; policyId: string; anchor: string; intervalHours: number; lookbackDays: number; enabled: boolean; at: string; nextAt: string };
export type ProfileJob = { id: string; plan: ProfilePlan; scheduledFor: string; skippedSlots: number; contextKey: string; input: ProfileInput; policy: ProfilePolicy; query: ProfileQuery; status: 'failed' | 'ready' | 'partial'; attempts: { id: string; at: string; outcome: 'failed' | 'ready' | 'partial'; error: string | null }[]; runId: string | null };
export type PreparedProfileAudience = { id: string; run: ProfileRun; audienceContext: string; source: AudienceSource };

export function validateProfileRules(rules: ProfileRule[]) {
  const errors: Record<string, string> = {};
  if (!rules.length || rules.length > 12 || !rules.some(rule => rule.enabled)) errors.rules = '保留1–12条规则，至少启用一条。';
  if (new Set(rules.map(rule => rule.id)).size !== rules.length) errors.rules = '规则ID重复，不能计算。';
  const labels = new Set<string>();
  for (const rule of rules) {
    const label = rule.label.trim();
    if (!label || label.length > 30 || labels.has(label.toLocaleLowerCase())) errors[rule.id] = '标签名称为1–30字符，名称不能重复。';
    labels.add(label.toLocaleLowerCase());
    if (!/^\d+$/.test(rule.threshold) || !Number.isSafeInteger(Number(rule.threshold)) || Number(rule.threshold) > 10000 || Number(rule.threshold) < (rule.kind === 'event_count' ? 1 : 0)) errors[rule.id] = rule.kind === 'event_count' ? '事件阈值为1–10000整数。' : '购买次数阈值为0–10000整数。';
    if (!['event_count', 'orders_fact'].includes(rule.kind) || !['gte', 'lte', 'eq'].includes(rule.op) || !['product_view', 'offer_question'].includes(rule.event) || !['any', '户外露营', '家居收纳'].includes(rule.category)) errors[rule.id] = '选择已登记的规则类型、事件、类目和比较方式。';
  }
  return errors;
}
export function validateProfileQuery(input: ProfileInput, query: ProfileQuery, at: string) {
  const errors: Record<string, string> = {}, start = timestamp(query.start), end = timestamp(query.end), asOf = timestamp(input.asOf), now = timestamp(at);
  if (start === null) errors.start = '开始时刻需为有效日期并带时区。';
  if (end === null || start !== null && (end <= start || end - start > 366 * 86400000)) errors.end = '结束需晚于开始、带时区，窗口不超过366天。';
  if (asOf === null || now === null || asOf > now) errors.input = '输入数据截至无效或晚于处理时刻，不能生成当前画像。';
  if (end !== null && asOf !== null && end > asOf) errors.end = '计算窗口结束不能晚于输入数据截至。';
  if (!input.namespace.trim() || input.origin !== 'fictional_fixture' || !input.people.length || input.people.length > 1000 || input.events.length > 10000) errors.input = '需载入有明确范围的虚构输入；本地上限1000人、10000事件。';
  return errors;
}
export function confirmProfileInput(state: ProfileState, acknowledged: boolean, at: string) {
  const input = state.inputs.find(item => item.id === state.selectedInputId);
  if (!acknowledged || !input) return { state, error: '先载入输入，并确认已核对其范围、数据截至和用途许可。' };
  if (input.id !== state.inputs.at(-1)?.id) return { state, error: '该输入已有更新版本，只供历史审阅；请核对最新版本。' };
  if (timestamp(input.asOf) === null || timestamp(at) === null || timestamp(input.asOf)! > timestamp(at)!) return { state, error: '输入数据截至无效或晚于当前核对时刻。' };
  return { state: { ...state, confirmedKey: profileInputKey(input) }, error: null };
}
export function addProfileInput(state: ProfileState, input: ProfileInput) {
  if (!Number.isSafeInteger(input.version) || input.version < 1 || !input.id.trim()) return { state, error: '输入版本号与标识无效。' };
  if (state.inputs.some(item => item.id === input.id || item.version === input.version)) return { state, error: '此输入版本已存在，不能覆盖或回退最新来源。' };
  if (state.inputs.length && input.version <= state.inputs.at(-1)!.version) return { state, error: '新输入版本必须递增，历史版本保留审阅。' };
  return { state: { ...state, inputs: [...state.inputs, structuredClone(input)].slice(-20), selectedInputId: input.id, confirmedKey: '', query: { ...state.query, end: input.asOf } }, error: null };
}
export function saveProfilePolicy(state: ProfileState, name: string, reason: string, rules: ProfileRule[], id: string, at: string) {
  const errors = validateProfileRules(rules);
  if (!name.trim() || name.length > 60) errors.name = '填写1–60字符规则版本名称。';
  if (!reason.trim() || reason.length > 300) errors.reason = '填写1–300字符修订原因。';
  if (state.policies.some(item => item.id === id) || state.policies.length >= 30) errors.policy = '规则版本ID已存在或已达30个本地版本上限。';
  if (Object.keys(errors).length) return { state, errors };
  const policy: ProfilePolicy = structuredClone({ id, version: Math.max(0, ...state.policies.map(item => item.version)) + 1, name: name.trim(), reason: reason.trim(), rules: rules.map(rule => ({ ...rule, label: rule.label.trim() })), at });
  return { state: { ...state, policies: [...state.policies, policy], policyId: id, ruleDrafts: { ...state.ruleDrafts, [id]: structuredClone(policy.rules) }, policyName: '', policyReason: '' }, errors };
}
const compare = (value: number, target: number, op: ProfileRule['op']) => op === 'gte' ? value >= target : op === 'lte' ? value <= target : value === target;
const partialCompare = (known: number, target: number, op: ProfileRule['op'], complete: boolean): Truth => complete ? compare(known, target, op) : op === 'gte' && known >= target ? true : op !== 'gte' && known > target ? false : null;
function eventGroups(input: ProfileInput) {
  const groups = new Map<string, ProfileEvent[]>(); for (const event of input.events) groups.set(event.id, [...(groups.get(event.id) || []), event]);
  return [...groups.values()].map(events => ({ events: [...new Map(events.map(event => [JSON.stringify(event), event])).values()], duplicates: events.length - new Set(events.map(event => JSON.stringify(event))).size }));
}
function calculateRule(rule: ProfileRule, person: ProfilePerson, facts: ProfileRow['facts'], input: ProfileInput, query: ProfileQuery, groups: ReturnType<typeof eventGroups>): ProfileRuleResult {
  const target = Number(rule.threshold), reasons: string[] = [], evidence: ProfileRuleResult['evidence'] = [], uncertain: ProfileRuleResult['uncertain'] = [];
  if (rule.kind === 'orders_fact') return { rule: structuredClone(rule), value: facts.orders === null ? null : compare(facts.orders, target, rule.op), knownValue: facts.orders, complete: facts.orders !== null, reasons: facts.orders === null ? ['历史购买次数缺失或矛盾，不填0'] : ['来自输入事实快照，不等于窗口内购买事件数'], evidence: facts.orders === null ? [] : [{ id: `${person.id}:orders`, at: input.asOf, description: `输入历史购买次数${facts.orders}` }], uncertain };
  const start = timestamp(query.start)!, end = timestamp(query.end)!, asOf = timestamp(input.asOf)!;
  let coverage = person.coverage.state === 'complete' && timestamp(person.coverage.start) !== null && timestamp(person.coverage.end) !== null && timestamp(person.coverage.start)! <= start && timestamp(person.coverage.end)! >= end && timestamp(person.coverage.end)! <= asOf;
  if (!coverage) reasons.push('来源覆盖不完整或不包含整个窗口，不能用缺失事件证明没有发生');
  for (const group of groups) {
    const candidates = group.events.filter(event => event.personId === person.id);
    if (!candidates.length) continue;
    const possible = candidates.some(event => !['product_view', 'offer_question'].includes(event.type) || event.type === rule.event && (rule.category === 'any' || event.category === rule.category || event.category === null));
    if (!possible) continue;
    if (group.events.length > 1) { uncertain.push({ id: candidates[0].id, reason: '事件ID有冲突版本，未任选一份计数', variants: structuredClone(group.events) }); continue; }
    const event = candidates[0], time = timestamp(event.at);
    if (time === null || time > asOf || !['product_view', 'offer_question'].includes(event.type) || rule.category !== 'any' && event.category === null) { uncertain.push({ id: event.id, reason: '事件时间、类型或类目待核实', variants: structuredClone(group.events) }); continue; }
    if (time >= start && time < end) evidence.push({ id: event.id, at: event.at, description: `${event.type === 'product_view' ? '商品浏览' : '优惠咨询'} / ${event.category || '未指定类目'}` });
  }
  coverage = coverage && !uncertain.length;
  if (uncertain.length) reasons.push(`${uncertain.length}条来源无法确定是否计入`);
  const knownValue = evidence.length;
  return { rule: structuredClone(rule), value: partialCompare(knownValue, target, rule.op, coverage), knownValue, complete: coverage, reasons: reasons.length ? reasons : ['来源覆盖完整，窗口内事件按ID去重'], evidence, uncertain };
}
export function calculateProfileRun(input: ProfileInput, policy: ProfilePolicy, query: ProfileQuery, id: string, version: number, at: string, origin: ProfileRun['origin'] = { kind: 'manual' }): { run: ProfileRun | null; errors: Record<string, string> } {
  const errors = { ...validateProfileQuery(input, query, at), ...validateProfileRules(policy.rules) };
  if (Object.keys(errors).length) return { run: null, errors };
  const groups = eventGroups(input), identities = new Map<string, ProfilePerson[]>();
  for (const person of input.people) identities.set(person.id, [...(identities.get(person.id) || []), person]);
  const identityDuplicates = [...identities.values()].reduce((count, people) => count + people.length - new Set(people.map(person => JSON.stringify(person))).size, 0);
  const eventIssues = groups.filter(group => group.events.length > 1).map(group => `事件${group.events[0].id}有${group.events.length}份冲突来源`);
  for (const group of groups) for (const event of group.events) if (!identities.has(event.personId)) eventIssues.push(`事件${event.id}未能对应输入消费者${event.personId}`);
  const rows: ProfileRow[] = [...identities.values()].map(versions => {
    const variants = [...new Map(versions.map(person => [JSON.stringify(person), person])).values()], person = versions[0], invalid = !person.id.trim() || variants.length > 1;
    const issues: string[] = [];
    const orders = person.orders !== null && Number.isSafeInteger(person.orders) && person.orders >= 0 ? person.orders : null, last = timestamp(person.lastOrderAt), asOf = timestamp(input.asOf)!;
    if (orders === null) issues.push('历史购买次数未知或无效');
    const contradiction = orders === 0 && person.lastOrderAt !== null || last !== null && last > asOf;
    if (contradiction) issues.push('购买次数与最近购买时间矛盾，相关字段待核实');
    if (orders && (last === null || last > asOf)) issues.push('最近购买时间未知或无效，间隔不填0');
    const facts: ProfileRow['facts'] = invalid ? { country: null, orders: null, recencyDays: null, advertisingConsent: null } : { country: person.country, orders: contradiction ? null : orders, recencyDays: !contradiction && last !== null && last <= asOf && orders !== 0 ? Math.floor((asOf - last) / 86400000) : null, advertisingConsent: typeof person.advertisingConsent === 'boolean' ? person.advertisingConsent : null };
    const results = policy.rules.filter(rule => rule.enabled).map(rule => invalid ? { rule: structuredClone(rule), value: null, knownValue: null, complete: false, reasons: ['消费者身份来源冲突或无效'], evidence: [], uncertain: [] } : calculateRule(rule, person, facts, input, query, groups));
    const tags = results.filter(result => result.value === true).map(result => result.rule.label), unknown = results.filter(result => result.value === null).length;
    const status = invalid ? 'invalid' : unknown || facts.orders === null || facts.country === null || facts.advertisingConsent === null ? 'partial' : 'ready';
    return { id: person.id, status, facts, factIssues: invalid ? ['同ID输入有冲突，不采用任一份身份事实'] : issues, results, tags, variants: variants.length > 1 ? structuredClone(variants) : [], summary: invalid ? '来源身份待核实，未生成可用于圈选的画像。' : `输入截至${input.asOf}；历史购买${facts.orders === null ? '未知' : facts.orders + '次'}。${tags.length ? `已见记录命中：${tags.join('、')}。` : '没有可确认命中的启用标签。'}${unknown ? `${unknown}项标签数据不足，保持未知。` : '启用规则均有明确结果。'}` };
  });
  return { run: structuredClone({ id, version, at, input, policy, query, contextKey: JSON.stringify({ input, policy, query }), algorithmVersion: profileAlgorithmVersion, modelVersion: null, rows, eventIssues, duplicatesIgnored: groups.reduce((n, group) => n + group.duplicates, 0) + identityDuplicates, status: rows.some(row => row.status !== 'ready') || eventIssues.length ? 'partial' : 'ready', origin }), errors };
}
export function runProfiles(state: ProfileState, id: string, at: string): { state: ProfileState; errors: Record<string, string>; run: ProfileRun | null } {
  const chosen = state.policies.find(item => item.id === state.policyId);
  if (chosen && JSON.stringify(state.ruleDrafts[chosen.id] || chosen.rules) !== JSON.stringify(chosen.rules)) return { state, errors: { rules: '规则草稿有未保存修改，先保存新版本或恢复已保存规则后计算。' }, run: null };
  const context = activeProfileContext(state);
  if (!context) return { state, errors: { input: '先核对最新输入并选择已保存规则。历史来源不能作为当前画像依据。' }, run: null };
  if (state.runs.some(run => run.id === id)) return { state, errors: { run: '该运行已保存，不能重复创建。' }, run: null };
  const input = state.inputs.find(item => item.id === state.selectedInputId)!, policy = state.policies.find(item => item.id === state.policyId)!;
  const result = calculateProfileRun(input, policy, state.query, id, Math.max(0, ...state.runs.map(run => run.version)) + 1, at);
  return { state: result.run ? { ...state, runs: [...state.runs, result.run].slice(-30), selectedRunId: id, selectedPersonId: result.run.rows[0]?.id || '' } : state, errors: result.errors, run: result.run };
}
export function saveProfilePlan(state: ProfileState, draft: { name: string; anchor: string; intervalHours: string; lookbackDays: string; policyId: string }, id: string, at: string) {
  if (!draft.name.trim() || draft.name.length > 60 || timestamp(draft.anchor) === null || !['24', '168'].includes(draft.intervalHours) || !/^\d+$/.test(draft.lookbackDays) || +draft.lookbackDays < 1 || +draft.lookbackDays > 365 || !state.policies.some(policy => policy.id === draft.policyId) || state.plans.length >= 20 || state.plans.some(plan => plan.id === id)) return { state, error: '填写计划名称、带时区起点、24/168小时间隔、1–365天回看范围及已保存规则。' };
  const plan: ProfilePlan = { id, version: state.plans.length + 1, name: draft.name.trim(), anchor: draft.anchor, intervalHours: +draft.intervalHours, lookbackDays: +draft.lookbackDays, policyId: draft.policyId, enabled: true, at, nextAt: draft.anchor };
  return { state: { ...state, plans: [...state.plans, plan], selectedPlanId: id }, error: null };
}
export function checkProfilePlan(state: ProfileState, id: string, at: string, scenario: 'success' | 'failed'): { state: ProfileState; error: string | null } {
  const plan = state.plans.find(item => item.id === state.selectedPlanId), input = state.inputs.at(-1), now = timestamp(at);
  if (!plan?.enabled || !input || state.selectedInputId !== input.id || state.confirmedKey !== profileInputKey(input) || now === null) return { state, error: '先核对最新输入，并选择可检查的本地预演计划。' };
  if (state.jobs.some(job => job.id === id)) return { state, error: '任务标识已存在，未重复创建。' };
  if (now < timestamp(plan.nextAt)!) return { state, error: '计划尚未到期，本次没有运行或生成画像。' };
  const interval = plan.intervalHours * 3600000, due = timestamp(plan.anchor)! + Math.floor((now - timestamp(plan.anchor)!) / interval) * interval, slot = new Date(due).toISOString();
  const existing = state.jobs.find(job => job.plan.id === plan.id && job.scheduledFor === slot);
  if (existing) return { state, error: existing.status === 'failed' ? '此时点已有失败任务，请核对原输入后重试，不重复建任务。' : '此计划时点已完成，未重复生成画像。' };
  const policy = state.policies.find(item => item.id === plan.policyId)!, query = { start: new Date(timestamp(input.asOf)! - plan.lookbackDays * 86400000).toISOString(), end: input.asOf };
  const contextKey = JSON.stringify({ input, policy, query }), result = calculateProfileRun(input, policy, query, id + ':run', Math.max(0, ...state.runs.map(run => run.version)) + 1, at, { kind: 'plan', planId: plan.id, jobId: id, scheduledFor: slot });
  if (!result.run) return { state, error: Object.values(result.errors).join(' ') };
  const failed = scenario === 'failed', status = failed ? 'failed' as const : result.run.status;
  const job: ProfileJob = structuredClone({ id, plan, input, policy, query, contextKey, scheduledFor: slot, skippedSlots: Math.max(0, Math.round((due - timestamp(plan.nextAt)!) / interval)), status, runId: failed ? null : result.run.id, attempts: [{ id: id + ':attempt-1', at, outcome: status, error: failed ? '本地失败场景：处理器未完成，未生成新画像' : null }] });
  return { state: { ...state, jobs: [...state.jobs, job].slice(-30), ...(failed ? {} : { query, policyId: policy.id, runs: [...state.runs, result.run].slice(-30), selectedRunId: result.run.id, selectedPersonId: result.run.rows[0]?.id || '', plans: state.plans.map(item => item.id === plan.id ? { ...item, nextAt: new Date(due + interval).toISOString() } : item) }) }, error: null };
}
export function retryProfileJob(state: ProfileState, jobId: string, attemptId: string, at: string, scenario: 'success' | 'failed'): { state: ProfileState; error: string | null } {
  const job = state.jobs.find(item => item.id === jobId), plan = state.plans.find(item => item.id === job?.plan.id), input = state.inputs.at(-1);
  if (!job || job.status !== 'failed' || !plan?.enabled || !input || state.selectedInputId !== input.id || state.confirmedKey !== profileInputKey(input)) return { state, error: '只有启用计划的失败任务可在核对最新输入后重试。' };
  if (state.jobs.some(item => item.plan.id === plan.id && item.status !== 'failed' && timestamp(item.scheduledFor)! >= timestamp(job.scheduledFor)!)) return { state, error: '该计划已有更新的完成时点，旧失败只保留审阅，不能倒退计划游标或发布旧时点画像。' };
  if (job.attempts.some(item => item.id === attemptId)) return { state, error: '该重试已记录，不重复运行。' };
  const policy = state.policies.find(item => item.id === plan.policyId)!;
  const query = { start: new Date(timestamp(input.asOf)! - plan.lookbackDays * 86400000).toISOString(), end: input.asOf };
  if (JSON.stringify({ input, policy, query }) !== job.contextKey) return { state, error: '任务固定输入或规则已变化。旧失败保留，不能用新资料悄悄重试；可另存计划新版本。' };
  const result = calculateProfileRun(job.input, job.policy, job.query, job.id + ':run', Math.max(0, ...state.runs.map(run => run.version)) + 1, at, { kind: 'plan', planId: plan.id, jobId, scheduledFor: job.scheduledFor });
  if (!result.run) return { state, error: Object.values(result.errors).join(' ') };
  const run = result.run, failed = scenario === 'failed', status = failed ? 'failed' as const : run.status;
  return { state: { ...state, jobs: state.jobs.map(item => item.id === jobId ? { ...item, status, runId: failed ? null : run.id, attempts: [...item.attempts, { id: attemptId, at, outcome: status, error: failed ? '本地失败场景仍未完成' : null }] } : item), ...(failed ? {} : { query: job.query, policyId: job.policy.id, runs: [...state.runs, run].slice(-30), selectedRunId: run.id, selectedPersonId: run.rows[0]?.id || '', plans: state.plans.map(item => item.id === plan.id ? { ...item, nextAt: new Date(timestamp(job.scheduledFor)! + plan.intervalHours * 3600000).toISOString() } : item) }) }, error: null };
}
const audienceContext = (root: ConsumerWorkspaceState) => JSON.stringify({ draft: root.audience.draft, source: root.audience.source || null });
export function prepareProfileAudience(root: ConsumerWorkspaceState, run: ProfileRun, id: string) {
  if (!profileRunCurrent(root.profiles, run) || JSON.stringify(root.profiles.runs.find(item => item.id === run.id)) !== JSON.stringify(run)) return { prepared: null, error: '该画像不是最新已核对输入及当前规则/窗口的最新运行。' };
  const source: AudienceSource = { version: 'profile-output:' + run.id, profiles: run.rows.filter(row => row.status !== 'invalid').map(row => ({ id: row.id, country: row.facts.country, orders: row.facts.orders, recency: row.facts.recencyDays, advertisingConsent: row.facts.advertisingConsent, tags: [...row.tags], tagResults: Object.fromEntries(row.results.map(result => [result.rule.label, result.value])) })), provenance: { kind: 'profile_output', runId: run.id, runVersion: run.version, inputVersion: run.input.id, policyVersion: run.policy.version, asOf: run.input.asOf, start: run.query.start, end: run.query.end } };
  return { prepared: structuredClone({ id, run, audienceContext: audienceContext(root), source }), error: null };
}
export function applyProfileAudience(root: ConsumerWorkspaceState, prepared: PreparedProfileAudience, acknowledged: boolean, at: string) {
  if (!acknowledged) return { state: root, error: '先核对画像来源、广告许可和受众条件。' };
  if (root.profiles.uses.some(item => item.id === prepared.id)) return { state: root, error: '此导入已记录，未重复替换来源。' };
  const fresh = prepareProfileAudience(root, prepared.run, prepared.id);
  if (!fresh.prepared || JSON.stringify(fresh.prepared) !== JSON.stringify(prepared) || audienceContext(root) !== prepared.audienceContext) return { state: root, error: fresh.error || '画像或受众条件已经变化，请重新核对导入差异。' };
  return { state: { profiles: { ...root.profiles, uses: [...root.profiles.uses, { id: prepared.id, runId: prepared.run.id, at, sourceVersion: prepared.source.version }].slice(-30) }, audience: { ...root.audience, source: structuredClone(prepared.source) } }, error: null };
}
