import test from 'node:test';
import assert from 'node:assert/strict';
import { copyFingerprint, getDemoCopy, initialCopyState, reviewCopy } from '../src/copy-model.ts';

test('检查保留重复词及字符位置，支持定位英文大小写和中文', () => {
  const content = { context: initialCopyState.context, headline: 'Best pack', body: '🎒 Best fit. 防水 guaranteed.' };
  const result = reviewCopy(content);
  assert.equal(result.issues.length, 4);
  for (const issue of result.issues) assert.equal(content[issue.field].slice(issue.start, issue.end), issue.word);
  assert.equal(result.issues.find(issue => issue.word === '防水')?.start, content.body.indexOf('防水'));
});
test('单词边界避免把无关英文词误记为best命中', () => {
  assert.equal(reviewCopy({ context: initialCopyState.context, headline: 'A day pack', body: 'A bestowed title.' }).issues.length, 0);
});
test('改动文本或商品配置后，旧检查不能冒充当前结果', () => {
  const content = getDemoCopy(initialCopyState.context, 'Trail Pack');
  const review = reviewCopy(content);
  assert.equal(review.fingerprint, copyFingerprint(content));
  assert.notEqual(review.fingerprint, copyFingerprint({ ...content, body: content.body + ' New text.' }));
  assert.notEqual(review.fingerprint, copyFingerprint({ ...content, context: { ...content.context, productId: 'camp-table' } }));
});
