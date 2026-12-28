import test from 'node:test';
import assert from 'node:assert/strict';
import { fitImage, parseCreativeTemplate, validateCreative, initialCreativeState, wrapCanvasText } from '../src/creative-model.ts';

test('主体完整适应图片区，保持横竖比例', () => {
  const box = { x: 10, y: 20, width: 400, height: 600 };
  for (const [width, height] of [[1200, 400], [400, 1200], [500, 500]]) {
    const result = fitImage(width, height, box)!;
    assert.ok(Math.abs(result.width / result.height - width / height) < 1e-9);
    assert.ok(result.x >= box.x && result.y >= box.y);
    assert.ok(result.x + result.width <= box.x + box.width + 1e-8);
    assert.ok(result.y + result.height <= box.y + box.height + 1e-8);
  }
});
test('无效尺寸和超过100%的占比不会产生可用放置结果', () => {
  const box = { x: 0, y: 0, width: 400, height: 500 };
  assert.equal(fitImage(0, 100, box), null);
  assert.equal(fitImage(100, 100, box, 1.5), null);
});
test('模板只接收受支持布局与颜色，不执行任意模板内容', () => {
  const template = { kind: 'aiec_design_template', schema_version: 1, name: '本地样例', layout: 'split', background: '#ffffff', textColor: '#163f46', accent: '#246449' };
  assert.equal(parseCreativeTemplate(JSON.stringify(template)).template?.layout, 'split');
  assert.ok(parseCreativeTemplate(JSON.stringify({ ...template, layout: '<script>' })).error);
  assert.ok(parseCreativeTemplate(JSON.stringify({ ...template, accent: 'url(https://example.com)' })).error);
});
test('商品变化后，自选图片不能静默归属于新商品', () => {
  const draft = { ...initialCreativeState.draft, productId: 'camp-table', image: { dataUrl: 'data:image/png;base64,AA==', name: 'demo.png', width: 10, height: 10, productId: 'trail-pack' } };
  assert.ok(validateCreative(draft).image);
});
test('换行保留字符顺序并避免切断Unicode代理对', () => {
  const source = 'A day pack for short trips';
  const lines = wrapCanvasText(source, 12, text => Array.from(text).length);
  assert.ok(lines.every(line => Array.from(line).length <= 12));
  assert.equal(lines.join(' ').replace(/\s+/g, ' '), source);
  assert.deepEqual(wrapCanvasText('露营🎒背包', 2, text => Array.from(text).length), ['露营', '🎒背', '包']);
});
