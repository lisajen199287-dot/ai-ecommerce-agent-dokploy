import type { Job, Version } from './local-api';

export type ForecastInput = { sales_snapshot: Version; event_calendar_version: Version; evaluation_policy_version: Version; target_metric: string; grain: string; horizon_steps: number; engines: string[]; training_end: string; holdout_start: string };
export type ForecastSetup = { runtime_enabled: boolean; calendar?:{version:Version;sequence?:number;event_count:number;enabled_count:number}; profile: string; evaluation_only: boolean; source: { name: string; attribution: string; url: string; first_day: string; last_day: string }; input: ForecastInput; cutoffs: string[]; horizons: number[]; gaps: string[] };
export const newerForecastSetup=(previous:ForecastSetup|null,next:ForecastSetup)=>previous&&(previous.calendar?.sequence??1)>(next.calendar?.sequence??1)?previous:next;
export type ForecastLedger = { event_calendar?:{calendar_version:Version;known_by:string;feature:{enabled:boolean;training_active_days:number};entries:{event_id:string;name:string;event_version:Version;known_at:string;disposition:string;active_days:number}[]}; profile: string; input: ForecastInput; gaps: string[]; engines: { engine: string; model_version: Version; metadata: { library: { library: string; version: string }; training_rows: number; training_sha256: string; model_version: string; warnings: { message: string }[] }; metrics: Record<string, number | null>; baseline_metrics: Record<string, number | null>; points: { date: string; estimate: number; actual: number; baseline: number }[] }[] };
export type ForecastResult = { operation_id: string; data: { report: { version: Version; sections: { charts: { version: Version }[] }[] } } };

export function forecastInput(setup: ForecastSetup, cutoff: string, horizon: number): ForecastInput {
  if (!setup.cutoffs.includes(cutoff) || !setup.horizons.includes(horizon)) throw new Error('请选择已列出的训练截止和回测窗口。');
  const date = new Date(cutoff + 'T00:00:00Z'); date.setUTCDate(date.getUTCDate() + 1);
  return { ...setup.input, horizon_steps: horizon, training_end: cutoff + 'T00:00:00+00:00', holdout_start: date.toISOString().replace('.000Z', '+00:00') };
}
export const forecastMetric = (key: string, value: number | null) => value === null ? '不适用（分母为0）' : key === 'WAPE' ? (value * 100).toFixed(2) + '%' : value.toFixed(2);
export function mergeForecastJobs(previous: Job[], next: Job[]) {
  const map = new Map(previous.map(j => [j.id, j]));
  for (const job of next) if (!map.has(job.id) || map.get(job.id)!.revision <= job.revision) map.set(job.id, job);
  return [...map.values()].sort((a,b) => b.created_at.localeCompare(a.created_at) || b.id.localeCompare(a.id));
}
export function parseForecastLedger(value: ForecastLedger): ForecastLedger {
  if (value.profile !== 'uci-daily-backtest-v1' || value.engines.length !== 3 || new Set(value.engines.map(v=>v.engine)).size!==3 || !['arima','prophet','lstm'].every(k=>value.engines.some(v=>v.engine===k))) throw new Error('回测报告不完整，请刷新任务状态。');
  for (const row of value.engines) if (row.points.length !== value.input.horizon_steps || row.points.some(v=>[v.estimate,v.actual,v.baseline].some(n=>!Number.isFinite(n)||n<0))) throw new Error('逐日账本数值不完整，请重新读取报告。');
  return value;
}
