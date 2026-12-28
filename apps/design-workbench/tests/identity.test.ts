import test from 'node:test';
import assert from 'node:assert/strict';
import { mayVisit } from '../src/identity.ts';

test('企业岗位限制适用于菜单和带查询参数的直达地址', () => {
  const paths = ['/support/inbox?demo=1', '/support/analytics', '/ads/creative', '/tasks', '/data/connections'];
  for (const role of ['pending', 'disabled'] as const) assert.equal(paths.some(p => mayVisit(p, role)), false);
  assert.deepEqual(paths.filter(p => mayVisit(p, 'support')), paths.slice(0, 2));
  assert.deepEqual(paths.filter(p => mayVisit(p, 'operations')), paths.slice(2));
  for (const role of ['personal', 'admin'] as const) assert.equal(paths.every(p => mayVisit(p, role)), true);
});

test('共享浏览器的成员不会读到其他人的草稿或旧会话', async () => {
  const draft = new Map();
  const storage = {
    getItem: (key: string) => draft.get(key) ?? null,
    setItem: (key: string, value: string) => draft.set(key, value),
    removeItem: (key: string) => draft.delete(key),
  };
  Object.assign(globalThis, { window: { localStorage: storage, sessionStorage: storage } });
  try {
    async function login(member: string) {
      const tag = { content: JSON.stringify({ member }) };
      Object.assign(globalThis, { document: { querySelector: () => tag } });
      return import('../src/identity.ts?member=' + member);
    }
    const first = await login('first');
    first.tabStorage.setItem('workspace', 'team-a');
    first.browserStorage.setItem('draft', 'text');
    const other = await login('second');
    assert.equal(other.tabStorage.getItem('workspace'), null);
    assert.equal(other.browserStorage.getItem('draft'), null);
    other.browserStorage.removeItem('draft');
    assert.equal(first.browserStorage.getItem('draft'), 'text');
  } finally {
    for (const key of ['document','window','aiecTabStorage','aiecBrowserStorage']) Reflect.deleteProperty(globalThis, key);
  }
});

