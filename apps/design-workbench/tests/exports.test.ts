import test from 'node:test';
import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { createHash } from 'node:crypto';
import { createExportMiddleware, createExportStore } from '../server/design-exports.mjs';
import { buildAudiencePackage, calculateAudience, initialAudienceState } from '../src/audience-model.ts';

const input = () => ({ kind: 'audience_demo', filename: 'aiec-demo-audience-v1.json', content: JSON.stringify(buildAudiencePackage({ id: 'AUD-DEMO-01', version: 1, snapshot: calculateAudience(initialAudienceState.draft)! })) });

test('保存的导出字节及校验值不受后续输入改变影响', () => {
  const store = createExportStore(); const request = input(); const expected = request.content;
  const record = store.create(request); request.content = '{}';
  assert.equal(store.get(record.id).bytes.toString('utf8'), expected);
  assert.equal(record.sha256, createHash('sha256').update(expected).digest('hex'));
});
test('链接到期后不能继续读取，输入文件不写入磁盘', () => {
  let now = 1000; const store = createExportStore({ now: () => now, ttlMs: 100 });
  const file = store.create(input()); now = 1100;
  assert.equal(store.get(file.id), undefined);
});
test('文件名不能注入路径或响应头，非演示用户标识被拒绝', () => {
  const store = createExportStore();
  for (const filename of ['../secret.json', 'aiec-demo-audience-v1.json\r\nX-Test: true']) assert.throws(() => store.create({ ...input(), filename }));
  assert.throws(() => store.create({ ...input(), content: JSON.stringify({ kind: 'fictional_design_review_only', count: 1, sample_ids: ['REAL-USER'] }) }));
});
test('达到数量上限时回收最早文件，保留后续导出', () => {
  const store = createExportStore({ maxEntries: 1 }); const first = store.create(input());
  const request = input(); const value = JSON.parse(request.content); value.version = 2;
  const second = store.create({ ...request, filename: 'aiec-demo-audience-v2.json', content: JSON.stringify(value) });
  assert.equal(store.get(first.id), undefined); assert.ok(store.get(second.id));
});
test('同一文件重复准备复用有效附件，不制造重复副本', () => {
  const store = createExportStore(); const first = store.create(input()), again = store.create(input());
  assert.equal(first.id, again.id); assert.equal(first.expiresAt, again.expiresAt);
});
test('人群包版本必须与文件名一致', () => {
  assert.throws(() => createExportStore().create({ ...input(), filename: 'aiec-demo-audience-v2.json' }));
});
test('HTTP接口拒绝其他来源，返回明确附件头及原始导出内容', async t => {
  const middleware = createExportMiddleware(createExportStore());
  const server = createServer((req, res) => middleware(req, res));
  await new Promise<void>(resolve => server.listen(0, '127.0.0.1', resolve));
  t.after(() => server.close());
  const address = server.address(); if (!address || typeof address === 'string') throw new Error('No test port');
  const base = `http://127.0.0.1:${address.port}`;
  const denied = await fetch(base + '/__design_exports', { method: 'POST', headers: { Origin: 'https://unrelated.example', 'Content-Type': 'application/json' }, body: JSON.stringify(input()) });
  assert.equal(denied.status, 403);
  const prepared = await fetch(base + '/__design_exports', { method: 'POST', headers: { Origin: 'http://127.0.0.1:5175', 'Content-Type': 'application/json' }, body: JSON.stringify(input()) });
  assert.equal(prepared.status, 201); const value = await prepared.json();
  const downloaded = await fetch(base + value.url);
  assert.equal(downloaded.status, 200);
  assert.equal(downloaded.headers.get('Content-Disposition'), 'attachment; filename="aiec-demo-audience-v1.json"');
  assert.equal(downloaded.headers.get('Cache-Control'), 'no-store');
  assert.equal(await downloaded.text(), input().content);
});
test('PNG导出拒绝伪装成图片的非PNG内容', () => {
  const store = createExportStore();
  assert.throws(() => store.create({ kind: 'creative_preview', filename: 'aiec-design-creative-v1.png', content: Buffer.from('<html></html>').toString('base64'), width: 1080, height: 1080 }));
});
