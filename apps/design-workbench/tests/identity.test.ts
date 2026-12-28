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


test('非单点登录不启动身份轮询', async () => {
  const { watchIdentity } = await import('../src/identity.ts');
  assert.doesNotThrow(() => watchIdentity());
});

test('其他标签页退出或后退恢复缓存时先核验身份，避免自动重登', async () => {
  const handlers = new Map<string, (event?: { persisted: boolean }) => unknown>();
  const listen = (name: string, fn: () => unknown) => handlers.set(name, fn);
  const root = { hidden: false };
  const user = { member: 'first', role: 'admin' };
  const navigations: string[] = [];
  let response = Response.json(user);
  const original = globalThis.fetch;
  const requests: string[] = [];
  Object.assign(globalThis, {
    window: { addEventListener: listen, setInterval: (fn: () => unknown) => listen('poll', fn) },
    document: {
      querySelector: () => ({ content: JSON.stringify(user) }),
      getElementById: () => root,
      addEventListener: listen,
    },
    location: { replace: (path: string) => navigations.push(path) },
  });
  globalThis.fetch = async input => {
    requests.push(String(input));
    return response;
  };
  try {
    const { watchIdentity } = await import('../src/identity.ts?watch');
    watchIdentity();
    const restore = async () => {
      handlers.get('pagehide')!({ persisted: true });
      assert.equal(root.hidden, true);
      handlers.get('pageshow')!({ persisted: true });
      await new Promise(resolve => setImmediate(resolve));
    };
    await restore();
    assert.equal(root.hidden, false);
    assert.deepEqual(navigations, []);
    response = new Response(null, { status: 401 });
    await restore();
    assert.equal(root.hidden, true);
    response = new Response(null, { status: 403 });
    await handlers.get('visibilitychange')!();
    response = Response.json({ ...user, role: 'support' });
    await handlers.get('poll')!();
    assert.deepEqual(requests, Array(4).fill('./auth/me'));
    assert.deepEqual(navigations, ['./auth/cangshan/signed-out', './auth/cangshan/signed-out', './']);
    const base = 'https://portal.invalid/dokpoly/aiec/';
    assert.equal(new URL(navigations[0], base + 'index.html#/tasks').href, base + 'auth/cangshan/signed-out');
  } finally {
    globalThis.fetch = original;
    for (const key of ['document', 'window', 'location', 'aiecTabStorage', 'aiecBrowserStorage'])
      Reflect.deleteProperty(globalThis, key);
  }
});
