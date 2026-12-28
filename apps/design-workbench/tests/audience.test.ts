import test from 'node:test';
import assert from 'node:assert/strict';
import { buildAudiencePackage, calculateAudience, combineTruth, evaluateRule, initialAudienceState, type AudienceDraft, type AudienceVersion, type Rule } from '../src/audience-model.ts';

test('与、或组合保留三值逻辑，未知不会自动等于否', () => {
  assert.equal(combineTruth([true, null], 'all'), null);
  assert.equal(combineTruth([false, null], 'all'), false);
  assert.equal(combineTruth([true, null], 'any'), true);
  assert.equal(combineTruth([false, null], 'any'), null);
});
test('排除条件不能把缺失标签变成符合条件', () => {
  const rule: Rule = { id: 'x', field: 'tag', op: 'eq', value: '户外兴趣', negate: true };
  assert.equal(evaluateRule(rule, { id: 'missing', tags: null, country: null, orders: null, recency: null, advertisingConsent: null }), null);
});
test('符合圈选条件也必须单独检查广告用途许可', () => {
  const result = calculateAudience(initialAudienceState.draft)!;
  assert.deepEqual(result.matched.map(profile => profile.id), ['DEMO-U01', 'DEMO-U02', 'DEMO-U03', 'DEMO-U05']);
  assert.equal(result.unknown.length, 1);
  assert.deepEqual(result.eligible.map(profile => profile.id), ['DEMO-U01', 'DEMO-U02']);
  assert.equal(result.excludedForConsent.length, 2);
});
test('空数值、负数和小数不产生有效圈选快照', () => {
  for (const value of ['', '-1', '1.5']) {
    const draft: AudienceDraft = structuredClone(initialAudienceState.draft);
    draft.groups[0].rules[1].value = value;
    assert.equal(calculateAudience(draft), null);
  }
});
test('演示包来自保存快照，后续编辑不能改变已保存的输出', () => {
  const draft = structuredClone(initialAudienceState.draft);
  const version: AudienceVersion = { id: 'AUD-DEMO-01', version: 1, snapshot: calculateAudience(draft)! };
  draft.groups[0].rules[0].value = '旅行收纳';
  const file = buildAudiencePackage(version);
  assert.equal(file.criteria.groups[0].rules[0].value, '户外兴趣');
  assert.equal(file.count, 2);
  assert.deepEqual(file.sample_ids, ['DEMO-U01', 'DEMO-U02']);
  assert.equal(file.kind, 'fictional_design_review_only');
});
