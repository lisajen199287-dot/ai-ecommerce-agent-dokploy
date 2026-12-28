import { sampleProfiles, type AudienceSource } from './audience-model.ts';
export const seedCsvFixture = 'consumer_id\nDEMO-U01\nDEMO-U02\nDEMO-U01\nDEMO-U03\nDEMO-NOT-IN-POOL\ninvalid-id\n';
export function expansionPoolFixture(version: 1 | 2): AudienceSource {
  return structuredClone({ version: `lookalike-fictional-pool-v${version}`, profiles: [...sampleProfiles,
    { id: 'DEMO-C01', country: 'US', orders: 2, recency: 15, tags: ['户外兴趣'], advertisingConsent: version === 1 },
    { id: 'DEMO-C02', country: 'US', orders: 2, recency: 20, tags: ['户外兴趣'], advertisingConsent: false },
    { id: 'DEMO-C03', country: 'GB', orders: 0, recency: 160, tags: ['旅行收纳'], advertisingConsent: true },
    { id: 'DEMO-C04', country: 'US', orders: null, recency: null, tags: null, advertisingConsent: true },
  ] });
}
