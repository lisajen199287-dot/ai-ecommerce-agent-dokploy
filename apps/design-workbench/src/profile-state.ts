import type { ProfileInput, ProfilePolicy, ProfileRun, ProfilePlan, ProfileJob } from './profile-model';
import type { AudienceState } from './audience-model';
export type ProfileQuery = { start: string; end: string };
export type ProfileState = { inputs: ProfileInput[]; selectedInputId: string; confirmedKey: string; policyId: string; policies: ProfilePolicy[]; ruleDrafts: Record<string, ProfilePolicy['rules']>; policyName: string; policyReason: string; query: ProfileQuery; runs: ProfileRun[]; selectedRunId: string; plans: ProfilePlan[]; selectedPlanId: string; jobs: ProfileJob[]; uses: { id: string; runId: string; at: string; sourceVersion: string }[]; selectedPersonId: string; planDraft: { name: string; anchor: string; intervalHours: string; lookbackDays: string; policyId: string }; view: 'inputs' | 'profiles' | 'plans' };
export type ConsumerWorkspaceState = { profiles: ProfileState; audience: AudienceState };
export const initialProfilePolicy: ProfilePolicy = { id: 'profile-policy-1', version: 1, name: '观察记录标签', reason: '虚构设计样例，尚未业务确认', at: null, rules: [
  { id: 'outdoor', label: '户外类目浏览', kind: 'event_count', event: 'product_view', category: '户外露营', op: 'gte', threshold: '2', enabled: true },
  { id: 'repeat', label: '历史多次购买', kind: 'orders_fact', event: 'product_view', category: 'any', op: 'gte', threshold: '2', enabled: true },
  { id: 'organize', label: '收纳类目浏览', kind: 'event_count', event: 'product_view', category: '家居收纳', op: 'gte', threshold: '1', enabled: true },
  { id: 'offer', label: '优惠咨询记录', kind: 'event_count', event: 'offer_question', category: 'any', op: 'gte', threshold: '1', enabled: true },
] };
export const initialProfileState: ProfileState = { inputs: [], selectedInputId: '', confirmedKey: '', policyId: initialProfilePolicy.id, policies: [initialProfilePolicy], ruleDrafts: { [initialProfilePolicy.id]: initialProfilePolicy.rules.map(rule => ({ ...rule })) }, policyName: '', policyReason: '', query: { start: '2026-10-01T00:00:00+08:00', end: '2026-10-30T00:00:00+08:00' }, runs: [], selectedRunId: '', plans: [], selectedPlanId: '', jobs: [], uses: [], selectedPersonId: '', planDraft: { name: '每日画像预演', anchor: '2026-10-30T00:00:00+08:00', intervalHours: '24', lookbackDays: '29', policyId: initialProfilePolicy.id }, view: 'inputs' };
export const profileInputKey = (input: ProfileInput) => JSON.stringify(input);
export function activeProfileContext(state: ProfileState): string | null {
  const input = state.inputs.find(item => item.id === state.selectedInputId), policy = state.policies.find(item => item.id === state.policyId);
  if (!input || input.id !== state.inputs.at(-1)?.id || state.confirmedKey !== profileInputKey(input) || !policy || JSON.stringify(state.ruleDrafts[policy.id] || policy.rules) !== JSON.stringify(policy.rules)) return null;
  return JSON.stringify({ input, policy, query: state.query });
}
export const profileRunCurrent = (state: ProfileState, run: ProfileRun) => state.runs.at(-1)?.id === run.id && activeProfileContext(state) === run.contextKey;
