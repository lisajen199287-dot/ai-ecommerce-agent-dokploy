import type { ServiceSnapshot } from './service-analytics-model';
export type ServiceMetric = 'volume' | 'resolution' | 'response' | 'satisfaction';
export type ServiceQuery = { dataset: 'workspace' | 'sample'; channel: string; start: string; end: string; timezone: 'Asia/Shanghai' | 'UTC' | 'America/New_York' };
export type ServiceAnalyticsState = { query: ServiceQuery; snapshots: ServiceSnapshot[]; selectedSnapshotId: string; metric: ServiceMetric; membership: 'all' | 'numerator' | 'denominator' | 'excluded'; keyword: string; page: number; selectedRecordKey: string | null; access: 'allowed' | 'denied' };
export const defaultServiceQuery: ServiceQuery = { dataset: 'workspace', channel: 'all', start: '2026-10-27T00:00:00+08:00', end: '2026-10-31T00:00:00+08:00', timezone: 'Asia/Shanghai' };
export const initialServiceAnalyticsState: ServiceAnalyticsState = { query: defaultServiceQuery, snapshots: [], selectedSnapshotId: '', metric: 'volume', membership: 'all', keyword: '', page: 1, selectedRecordKey: null, access: 'allowed' };
