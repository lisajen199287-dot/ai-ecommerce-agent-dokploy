import type { Session, Version } from './local-api';

export type ProfitMoney = { amount: string; currency: string };
export type ProfitRules = { rounding_rule_version: Version; formula_version: Version; other_cost_policy_version: Version; currencies: Record<string, number>; rounding_mode: string; evaluation_only: boolean };
export type ProfitRequest = { price: ProfitMoney; purchase: ProfitMoney; logistics: ProfitMoney; advertising: ProfitMoney; tax: ProfitMoney; platform_fee_ratio: number; rounding_rule_version: Version; other_costs: { name: string; amount: ProfitMoney; policy_version: Version }[] };
export type ProfitResult = { requirement_id: string; operation_id: string; data: { profit: ProfitMoney; fee: ProfitMoney; break_even_advertising: ProfitMoney; margin: { state: string; value: number | null; reason?: string }; formula_version: Version } };
export type ProfitBasis = { dataset_version: Version; record_id: string; name: string; variant_title: string | null; sku: string | null; variant_id: string | null; observed_at?: string | null; observed_price: ProfitMoney; origin: string; source_name: string };
export type ProfitScenario = { name: string; input: ProfitRequest; result: ProfitResult; price_is_scenario: boolean };
export type SavedProfit = { version: Version; workspace_id: string; name: string; basis: ProfitBasis | null; scenarios: ProfitScenario[]; created_at: string; evaluation_only: boolean; provenance: { inputs: { origin: string }[] }; availability: { current_source_origins: { current_origin: string }[] } };
export type ProfitSummary = Pick<SavedProfit, 'version' | 'name' | 'created_at'> & { currency: string; scenario_count: number; basis_name: string | null };
export type ProfitDraft = { workspace: string; currency: string; name: string; price: string; purchase: string; logistics: string; advertising: string; tax: string; feePercent: string; alternativeA: string; alternativeB: string; other: { name: string; amount: string }[]; basis: ProfitBasis | null; confirmed: boolean };
export type QuotedProfit = { name: string; input: ProfitRequest; result: ProfitResult };
export const costLabels = { price: '销售单价', purchase: '采购成本', logistics: '物流成本', advertising: '单件投放成本', tax: '单件税费', feePercent: '平台费率' };
export type CostField = keyof typeof costLabels;

export function emptyProfitDraft(workspace: string, currency = 'USD'): ProfitDraft {
  return { workspace, currency, name: '单件利润试算', price: '', purchase: '', logistics: '', advertising: '', tax: '', feePercent: '', alternativeA: '', alternativeB: '', other: [], basis: null, confirmed: false };
}

export function restoreProfitDraft(value: unknown, workspace: string): ProfitDraft {
  if (!value || typeof value !== 'object') return emptyProfitDraft(workspace);
  const draft = value as Partial<ProfitDraft>;
  if (draft.workspace !== workspace) return emptyProfitDraft(workspace);
  const result = emptyProfitDraft(workspace);
  for (const key of ['currency', 'name', 'price', 'purchase', 'logistics', 'advertising', 'tax', 'feePercent', 'alternativeA', 'alternativeB'] as const) {
    const text = draft[key]; if (typeof text === 'string' && text.length <= 200) result[key] = text;
  }
  if (Array.isArray(draft.other) && draft.other.length <= 100) result.other = draft.other.filter(v => v && typeof v.name === 'string' && typeof v.amount === 'string' && v.name.length <= 200 && v.amount.length <= 40).map(v => ({ name: v.name, amount: v.amount }));
  if (draft.basis && typeof draft.basis.name === 'string' && typeof draft.basis.record_id === 'string' && typeof draft.basis.dataset_version?.id === 'string' && typeof draft.basis.dataset_version.sha256 === 'string' && draft.basis.dataset_version.sha256.length === 64 && typeof draft.basis.dataset_version.revision === 'number' && typeof draft.basis.observed_price?.currency === 'string' && typeof draft.basis.observed_price.amount === 'string' && typeof draft.basis.origin === 'string' && typeof draft.basis.source_name === 'string') result.basis = draft.basis;
  // Stored draft data is not a fresh confirmation or source verification.
  return result;
}

export function profitDraftEdited(draft: ProfitDraft): boolean {
  return !!draft.basis || draft.name !== '单件利润试算' || Object.keys(costLabels).some(key => draft[key as CostField] !== '') || !!draft.alternativeA || !!draft.alternativeB || !!draft.other.length;
}

export function minorAmount(value: string, scale: number): bigint | null {
  const raw = value.trim();
  if (raw.length > 40 || !/^(0|[1-9][0-9]*)(\.[0-9]{1,6})?$/.test(raw)) return null;
  const [whole, fraction = ''] = raw.split('.');
  if (fraction.slice(scale).replaceAll('0', '')) return null;
  return BigInt(whole + fraction.slice(0, scale).padEnd(scale, '0'));
}

export function profitRequests(draft: ProfitDraft, rules: ProfitRules | null) {
  const errors: Record<string, string> = {};
  if (!rules) return { errors, scenarios: [], key: '' };
  const scale = rules.currencies[draft.currency];
  if (scale === undefined) errors.currency = '请选择已列明的币种。';
  for (const key of ['price', 'purchase', 'logistics', 'advertising', 'tax'] as const) {
    if (minorAmount(draft[key], scale ?? 2) === null) errors[key] = `${costLabels[key]}需明确填写非负金额，最多${scale ?? 2}位有效小数；未知不能填0。`;
  }
  const percent = draft.feePercent.trim();
  let ratio = 0;
  if (!/^(0|[1-9][0-9]*)(\.[0-9]{1,4})?$/.test(percent) || percent.length > 12) errors.feePercent = '平台费率需为0至100%，最多4位小数。';
  else {
    const [whole, fraction = ''] = percent.split('.');
    const units = BigInt(whole + fraction.padEnd(4, '0'));
    if (units > 1000000n) errors.feePercent = '平台费率需为0至100%。';
    else ratio = Number(units) / 1000000;
  }
  draft.other.forEach((item, index) => {
    const name = item.name.trim();
    if (!name || name.length > 200) errors['other-name-' + index] = '请为各项成本填写明确名称。';
    if (minorAmount(item.amount, scale ?? 2) === null) errors['other-amount-' + index] = '请明确填写符合币种分位的非负金额。';
  });
  for (const key of ['alternativeA', 'alternativeB'] as const) if (draft[key].trim() && minorAmount(draft[key], scale ?? 2) === null) errors[key] = '情景售价需符合当前币种分位。';
  if (Object.keys(errors).length) return { errors, scenarios: [], key: '' };
  const money = (value: string) => ({ amount: value.trim(), currency: draft.currency });
  const common = { purchase: money(draft.purchase), logistics: money(draft.logistics), advertising: money(draft.advertising), tax: money(draft.tax), platform_fee_ratio: ratio, rounding_rule_version: rules.rounding_rule_version, other_costs: draft.other.map(item => ({ name: item.name.trim(), amount: money(item.amount), policy_version: rules.other_cost_policy_version })) };
  const scenarios = [{ name: '本次输入售价', input: { ...common, price: money(draft.price) } }, ...(['alternativeA', 'alternativeB'] as const).flatMap((key, i) => draft[key].trim() ? [{ name: '定价情景' + (i ? 'B' : 'A'), input: { ...common, price: money(draft[key]) } }] : [])];
  return { errors, scenarios, key: JSON.stringify({ workspace: draft.workspace, basis: draft.basis && { version: draft.basis.dataset_version, record: draft.basis.record_id }, scenarios }) };
}

export function formatProfitMoney(value: ProfitMoney) { return value.currency + ' ' + value.amount; }
export function marginText(result: ProfitResult) { return result.data.margin.value === null ? '不适用（售价为0）' : (result.data.margin.value * 100).toFixed(2) + '%'; }
export function totalCostText(input: ProfitRequest, result: ProfitResult, scale: number): string {
  const price = minorAmount(input.price.amount, scale)!;
  const negative = result.data.profit.amount.startsWith('-');
  const amount = minorAmount(result.data.profit.amount.replace(/^-/, ''), scale)!;
  const total = price - (negative ? -amount : amount);
  const digits = total.toString().padStart(scale + 1, '0');
  return input.price.currency + ' ' + (scale ? digits.slice(0, -scale) + '.' + digits.slice(-scale) : digits);
}

export function readProfitSession(): Session | null {
  try {
    const value = JSON.parse(sessionStorage.getItem('aiec-local-session') || 'null');
    return value && typeof value.token === 'string' && Array.isArray(value.workspaces) && value.workspaces.every((w: Session['workspaces'][number]) => typeof w.id === 'string' && typeof w.name === 'string') ? value : null;
  } catch { return null; }
}

export function percentFromRatio(ratio: number): string {
  const [base, exponent = '0'] = String(ratio).split('e');
  const [whole, fraction = ''] = base.split('.');
  const digits = whole + fraction;
  const point = whole.length + Number(exponent) + 2;
  const value = point <= 0 ? '0.' + '0'.repeat(-point) + digits : point >= digits.length ? digits + '0'.repeat(point - digits.length) : digits.slice(0, point) + '.' + digits.slice(point);
  const [integer, decimals = ''] = value.split('.');
  const tail = decimals.replace(/0+$/, '');
  return (integer.replace(/^0+(?=\d)/, '') || '0') + (tail ? '.' + tail : '');
}
