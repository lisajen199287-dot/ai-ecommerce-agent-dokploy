export type Truth = boolean | null;
export type RuleField = 'tag' | 'country' | 'orders' | 'recency';
export type Rule = {
  id: string; field: RuleField; op: 'eq' | 'gte' | 'lte'; value: string; negate: boolean;
};
export type RuleGroup = { id: string; mode: 'all' | 'any'; rules: Rule[] };
export type AudienceDraft = { name: string; mode: 'all' | 'any'; groups: RuleGroup[] };
export type SampleProfile = {
  id: string; country: string | null; tags: string[] | null;
  orders: number | null; recency: number | null; advertisingConsent: Truth;
  tagResults?: Record<string, Truth>;
};
export type AudienceSource = { version: string; profiles: SampleProfile[]; provenance?: { kind: 'profile_output'; runId: string; runVersion: number; inputVersion: string; policyVersion: number; asOf: string; start: string; end: string } };
export type AudienceSnapshot = {
  ruleFingerprint: string; draft: AudienceDraft; sampleVersion: string;
  inputFingerprint: string;
  matched: SampleProfile[]; unknown: SampleProfile[]; eligible: SampleProfile[];
  excludedForConsent: SampleProfile[];
};
export type AudienceVersion = { id: string; version: number; snapshot: AudienceSnapshot };
export type AudienceState = {
  draft: AudienceDraft; snapshot: AudienceSnapshot | null; versions: AudienceVersion[];
  source?: AudienceSource;
};
export const sampleVersion = 'fictional-audience-20261029-v1';
export const sampleProfiles: SampleProfile[] = [
  { id: 'DEMO-U01', country: 'US', tags: ['户外兴趣', '复购'], orders: 3, recency: 12, advertisingConsent: true },
  { id: 'DEMO-U02', country: 'US', tags: ['户外兴趣'], orders: 1, recency: 35, advertisingConsent: true },
  { id: 'DEMO-U03', country: 'CA', tags: ['户外兴趣'], orders: 2, recency: 8, advertisingConsent: false },
  { id: 'DEMO-U04', country: 'US', tags: ['旅行收纳'], orders: 0, recency: null, advertisingConsent: true },
  { id: 'DEMO-U05', country: 'GB', tags: ['户外兴趣', '价格敏感'], orders: 1, recency: 70, advertisingConsent: null },
  { id: 'DEMO-U06', country: null, tags: null, orders: null, recency: null, advertisingConsent: null },
  { id: 'DEMO-U07', country: 'US', tags: ['户外兴趣'], orders: 0, recency: null, advertisingConsent: true },
  { id: 'DEMO-U08', country: 'CA', tags: ['旅行收纳', '复购'], orders: 4, recency: 20, advertisingConsent: true },
];
export const initialAudienceState: AudienceState = {
  draft: { name: '户外兴趣已购样本人群', mode: 'all', groups: [
    { id: 'group-initial', mode: 'all', rules: [
      { id: 'rule-tag', field: 'tag', op: 'eq', value: '户外兴趣', negate: false },
      { id: 'rule-order', field: 'orders', op: 'gte', value: '1', negate: false },
    ] },
  ] }, snapshot: null, versions: [],
};

export const fingerprintAudience = (draft: AudienceDraft) => JSON.stringify(draft);
export const defaultAudienceSource: AudienceSource = { version: sampleVersion, profiles: sampleProfiles };
export const fingerprintAudienceInput = (source: AudienceSource) => JSON.stringify(source);
export const audienceSnapshotCurrent = (draft: AudienceDraft, snapshot: AudienceSnapshot, source: AudienceSource = defaultAudienceSource, sourceCurrent = true) => sourceCurrent && snapshot.ruleFingerprint === fingerprintAudience(draft) && snapshot.sampleVersion === source.version && snapshot.inputFingerprint === fingerprintAudienceInput(source);

export function combineTruth(values: Truth[], mode: 'all' | 'any'): Truth {
  if (!values.length) return null;
  if (mode === 'all') return values.includes(false) ? false : values.includes(null) ? null : true;
  return values.includes(true) ? true : values.includes(null) ? null : false;
}

export function validateAudience(draft: AudienceDraft) {
  const errors: Record<string, string> = {};
  if (!draft.name.trim()) errors.name = '填写人群名称，便于以后复用。';
  if (!draft.groups.length) errors.groups = '至少保留一个条件组。';
  for (const group of draft.groups) {
    if (!group.rules.length) errors[group.id] = '至少增加一个条件。';
    for (const rule of group.rules) {
      const numeric = rule.field === 'orders' || rule.field === 'recency';
      if (!rule.value.trim()) errors[rule.id] = '请填写或选择条件值。';
      else if (numeric && (!Number.isSafeInteger(Number(rule.value)) || Number(rule.value) < 0)) {
        errors[rule.id] = '填写大于或等于0的整数。';
      }
    }
  }
  return errors;
}

export function evaluateRule(rule: Rule, profile: SampleProfile): Truth {
  let result: Truth;
  if (rule.field === 'tag') result = profile.tagResults ? Object.hasOwn(profile.tagResults, rule.value) ? profile.tagResults[rule.value] : null : profile.tags === null ? null : profile.tags.includes(rule.value);
  else if (rule.field === 'country') result = profile.country === null ? null : profile.country === rule.value;
  else {
    const actual = profile[rule.field];
    result = actual === null ? null : rule.op === 'gte' ? actual >= Number(rule.value)
      : rule.op === 'lte' ? actual <= Number(rule.value) : actual === Number(rule.value);
  }
  return result === null ? null : rule.negate ? !result : result;
}

export function calculateAudience(draft: AudienceDraft, profiles: SampleProfile[] = sampleProfiles, source: AudienceSource = { ...defaultAudienceSource, profiles }): AudienceSnapshot | null {
  if (Object.keys(validateAudience(draft)).length) return null;
  if (JSON.stringify(source.profiles) !== JSON.stringify(profiles) || new Set(profiles.map(profile => profile.id)).size !== profiles.length) return null;
  const matched: SampleProfile[] = []; const unknown: SampleProfile[] = [];
  for (const profile of profiles) {
    const result = combineTruth(draft.groups.map(group => combineTruth(group.rules.map(rule => evaluateRule(rule, profile)), group.mode)), draft.mode);
    if (result === true) matched.push(profile);
    else if (result === null) unknown.push(profile);
  }
  return {
    ruleFingerprint: fingerprintAudience(draft), draft: structuredClone(draft), sampleVersion: source.version, inputFingerprint: fingerprintAudienceInput(source),
    matched: structuredClone(matched), unknown: structuredClone(unknown), eligible: structuredClone(matched.filter(profile => profile.advertisingConsent === true)),
    excludedForConsent: structuredClone(matched.filter(profile => profile.advertisingConsent !== true)),
  };
}

export function buildAudiencePackage(version: AudienceVersion, source: AudienceSource = defaultAudienceSource, sourceCurrent = true) {
  if (!audienceSnapshotCurrent(version.snapshot.draft, version.snapshot, source, sourceCurrent)) return null;
  return {
    schema_version: 1, kind: 'fictional_design_review_only', audience_id: version.id,
    version: version.version, name: version.snapshot.draft.name,
    sample_version: version.snapshot.sampleVersion, criteria: version.snapshot.draft,
    input_fingerprint: version.snapshot.inputFingerprint, source: source.provenance || { kind: 'fixed_fictional_fixture' },
    count: version.snapshot.eligible.length,
    sample_ids: version.snapshot.eligible.map(profile => profile.id),
    exclusions: { consent_missing_or_denied: version.snapshot.excludedForConsent.length, unknown_conditions: version.snapshot.unknown.length },
  };
}
