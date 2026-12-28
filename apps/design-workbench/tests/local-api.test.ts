import test from 'node:test';
import assert from 'node:assert/strict';
import { localRequest, defaultControl, standardizationDefinition, mergePages, mergeJobPages, refreshLoadedJobs, type Job } from '../src/local-api.ts';

test('本地运行不自动转换或填补身份标识', () => {
  assert.deepEqual(defaultControl({ id: 'variant', label: 'variant_id', type: 'identifier' }), { operation: '', fill: '' });
  const fields = [{ id: 'variant', label: 'variant_id', type: 'identifier' }, { id: 'price', label: 'price', type: 'text' }];
  const definition = standardizationDefinition(fields, Object.fromEntries(fields.map(f => [f.id, defaultControl(f)])), ['variant']);
  assert.deepEqual(definition.duplicate_keys, ['variant']);
  assert.deepEqual(definition.transformations, [{ field_id: 'price', operation: 'parse_decimal' }]);
  assert.deepEqual(definition.imputations, []);
});

test('显式填写0才创建填补规则，并使用转换后的类型', () => {
  const definition = standardizationDefinition([{ id: 'price', label: 'price', type: 'text' }], { price: { operation: 'parse_decimal', fill: '0' } }, ['variant']);
  assert.deepEqual(definition.imputations, [{ method: 'constant', field_id: 'price', value: { type: 'decimal', value: '0' } }]);
});

test('SKU按标识原文保留，但去重只使用映射中明确指定的身份键', () => {
  const fields = ['variant_id', 'sku'].map(id => ({ id, label: id, type: 'identifier' }));
  const controls = Object.fromEntries(fields.map(f => [f.id, defaultControl(f)]));
  const rule = standardizationDefinition(fields, controls, ['variant_id']);
  assert.deepEqual(rule.duplicate_keys, ['variant_id']);
  assert.deepEqual(rule.transformations, []);
  assert.deepEqual(rule.imputations, []);
});

test('后台刷新更新新记录且保留已加载的旧页', () => {
  assert.deepEqual(mergePages([{ id: 'new', state: 'done' }, { id: 'current', state: 'done' }],
    [{ id: 'current', state: 'queued' }, { id: 'old', state: 'failed' }], x => x.id),
    [{ id: 'new', state: 'done' }, { id: 'current', state: 'done' }, { id: 'old', state: 'failed' }]);
});

test('追加历史页保留当前记录版本并去掉跨页重复', () => {
  assert.deepEqual(mergePages([{ id: 'current', state: 'done' }], [{ id: 'current', state: 'old' }, { id: 'old', state: 'failed' }], x => x.id),
    [{ id: 'current', state: 'done' }, { id: 'old', state: 'failed' }]);
});

test('旧页中的排队任务完成后会刷新为可查看结果的成功状态', async () => {
  const job = (id: string, state: string, revision: number) => ({ id, state, revision, operation_id: 'registerDataset', created_at: '', retry_of: null, problems: [] }) as Job;
  const head = Array.from({ length: 50 }, (_, i) => job('new-' + i, 'succeeded', 3));
  const old = job('old', 'queued', 1);
  const savedFetch = globalThis.fetch;
  const requested: string[] = [];
  globalThis.fetch = async input => {
    requested.push(String(input));
    return new Response(JSON.stringify({ data: { items: [job('old', 'succeeded', 3)], page: { next_cursor: null, has_more: false } } }));
  };
  try {
    const updated = await refreshLoadedJobs('/local/workspaces/test/jobs', 'test-session', [...head, old], head);
    assert.equal(requested.length, 1);
    assert.ok(requested[0].endsWith('?ids=old'));
    assert.equal(updated.find(j => j.id === 'old')?.state, 'succeeded');
    assert.equal(updated.length, 51);
  } finally { globalThis.fetch = savedFetch; }
});

test('延迟到达的旧任务响应不能将已取消状态回退为排队', () => {
  const queued = { id: 'same', state: 'queued', revision: 1 } as Job;
  const cancelled = { id: 'same', state: 'cancelled', revision: 3 } as Job;
  assert.equal(mergeJobPages([queued], [cancelled])[0].state, 'cancelled');
});

test('旧连接和旧任务响应不能恢复已经完成的读取状态', async () => {
  const { mergeShopifyState } = await import('../src/local-api.ts');
  const previous = { connection: { id: 'connection', revision: 3 }, latest_job: { id: 'job', revision: 4, created_at: '2026-10-30T08:00:00Z' }, active_job: null } as never;
  assert.equal(mergeShopifyState(previous, { connection: { id: 'connection', revision: 2 } } as never), previous);
  assert.equal(mergeShopifyState(previous, { connection: { id: 'connection', revision: 3 }, latest_job: { id: 'job', revision: 2 } } as never), previous);
});

test('连接定义使用PUT且保留本地会话和提交标识', async () => {
  const { command } = await import('../src/local-api.ts');
  const saved = globalThis.fetch;
  let request: RequestInit | undefined;
  globalThis.fetch = async (_input, options) => { request = options; return new Response(JSON.stringify({ data: { saved: true } })); };
  try {
    assert.deepEqual(await command('/v1/workspaces/test/connections/id', 'local-session', { name: 'sample' }, 'PUT'), { saved: true });
    assert.equal(request?.method, 'PUT');
    const headers = new Headers(request?.headers);
    assert.equal(headers.get('Authorization'), 'Bearer local-session');
    assert.equal(headers.get('X-AIEC-Local'), '1');
    assert.equal(headers.get('Idempotency-Key')?.length, 64);
  } finally { globalThis.fetch = saved; }
});

test('工作台获取业务会话时保留网关端口和应用目录', async () => {
  const original = globalThis.fetch;
  let requested = '';
  globalThis.fetch = async input => {
    requested = String(input);
    return Response.json({ mode: 'sso' });
  };
  try {
    await localRequest('/local/session', '', { method: 'POST' });
    for (const base of ['https://shop.invalid/', 'https://portal.invalid:51260/apps/shop/']) {
      for (const entry of ['#/', 'index.html#/support/inbox']) {
        assert.equal(new URL(requested, base + entry).href, base + '__aiec/local/session');
      }
    }
  } finally {
    globalThis.fetch = original;
  }
});
