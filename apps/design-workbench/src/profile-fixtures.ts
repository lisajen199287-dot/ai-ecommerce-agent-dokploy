import { sampleProfiles } from './audience-model.ts';
import type { ProfileInput, ProfileEvent } from './profile-model';
export function profileInputFixture(version: 1 | 2): ProfileInput {
  const dates: Record<string, string> = { 'DEMO-U01': '2026-10-18T00:00:00+08:00', 'DEMO-U02': '2026-09-25T00:00:00+08:00', 'DEMO-U03': '2026-10-22T00:00:00+08:00', 'DEMO-U05': '2026-08-21T00:00:00+08:00', 'DEMO-U08': '2026-10-10T00:00:00+08:00' };
  // Existing manual tags and recency are deliberately not used as input to the new calculations.
  const people = sampleProfiles.map(row => ({ id: row.id, country: row.country, orders: row.orders, advertisingConsent: row.advertisingConsent, lastOrderAt: dates[row.id] || null, coverage: { state: row.id === 'DEMO-U06' ? 'unavailable' as const : row.id === 'DEMO-U03' ? 'partial' as const : 'complete' as const, start: '2026-10-01T00:00:00+08:00', end: version === 1 ? '2026-10-30T00:00:00+08:00' : '2026-10-30T01:00:00+08:00' } }));
  const event = (id: string, personId: string, category: string | null, at: string | null, type: ProfileEvent['type'] = 'product_view'): ProfileEvent => ({ id, personId, category, at, type });
  const events = [event('view-u1-a', 'DEMO-U01', '户外露营', '2026-10-28T10:00:00+08:00'), event('view-u1-b', 'DEMO-U01', '户外露营', '2026-10-29T10:00:00+08:00'), event('view-u2-a', 'DEMO-U02', '户外露营', '2026-10-29T09:00:00+08:00'), event('view-u3-a', 'DEMO-U03', '户外露营', '2026-10-29T08:00:00+08:00'), event('view-u4-a', 'DEMO-U04', '家居收纳', '2026-10-29T07:00:00+08:00'), event('view-u5-unknown', 'DEMO-U05', '户外露营', null), event('offer-u5', 'DEMO-U05', null, '2026-10-29T11:00:00+08:00', 'offer_question'), event('view-u7-a', 'DEMO-U07', '户外露营', '2026-10-28T14:00:00+08:00'), event('view-u7-b', 'DEMO-U07', '户外露营', '2026-10-29T14:00:00+08:00'), event('view-u8-a', 'DEMO-U08', '家居收纳', '2026-10-29T15:00:00+08:00')];
  events.push(structuredClone(events[0]));
  if (version === 2) { people.find(row => row.id === 'DEMO-U02')!.advertisingConsent = false; events.push(event('view-u2-b', 'DEMO-U02', '户外露营', '2026-10-30T00:30:00+08:00')); }
  return { id: `profile-input-${version}`, version, namespace: 'demo-consumers', asOf: version === 1 ? '2026-10-30T00:00:00+08:00' : '2026-10-30T01:00:00+08:00', origin: 'fictional_fixture', people, events, note: version === 1 ? '独立虚构行为及明确购买事实；未从旧标签反造事件。' : '虚构变更：U02新增浏览记录，广告用途许可从允许改为拒绝。' };
}
