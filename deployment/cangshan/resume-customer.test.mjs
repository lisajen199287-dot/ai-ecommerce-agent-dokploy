import test from 'node:test';
import assert from 'node:assert/strict';
import { enterFromPortal, resumeCustomer } from './resume-customer.mjs';

const registration = {
  appInstanceId: 'sample-shop', projectId: 'cangshan-ai',
  redirectUri: 'https://shop.example/aiec/auth/cangshan/callback',
};
const session = {
  realm: 'customer', projectId: registration.projectId,
  csrf: 'test-customer-csrf', canAuthorizeWithoutPrompt: true,
};
const state = 's'.repeat(32);
const challenge = 'c'.repeat(43);
const query = new URLSearchParams({ app: registration.appInstanceId, project_id: registration.projectId,
  redirect_uri: registration.redirectUri, state, challenge });
const loginUrl = 'https://customer.example/identity/connect/login?' + query;
const callback = registration.redirectUri + '?code=test-code&state=' + state;
const success = (redirect_uri) => Response.json({ data: { redirect_uri } });
const args = { registration, session, loginUrl, request: () => assert.fail('unexpected request') };

test('uses the signed-in customer and the existing same-origin V2 authorize endpoint', async () => {
  let calls = 0;
  const redirect = await resumeCustomer({ ...args, request: async (url, init) => {
    calls++;
    assert.equal(String(url), 'https://customer.example/identity/connect/api/platform/v1/oauth/authorize');
    assert.equal(init.method, 'POST');
    assert.equal(init.credentials, 'same-origin');
    assert.equal(init.redirect, 'error');
    assert.equal(init.headers['X-CSRF-Token'], session.csrf);
    assert.deepEqual(JSON.parse(init.body), { appInstanceId: registration.appInstanceId,
      redirectUri: registration.redirectUri, challenge, state, realm: 'customer' });
    return success(callback);
  }});
  assert.equal(calls, 1);
  assert.equal(redirect, callback);
});

test('no automatic authorization without an eligible customer session and prior approval', async () => {
  for (const s of [null, {}, { ...session, realm: 'admin' }, { ...session, csrf: '' },
    { ...session, projectId: 'other' }, { ...session, canAuthorizeWithoutPrompt: false }]) {
    assert.equal(await resumeCustomer({ ...args, session: s }), null);
  }
});

test('rejects substituted apps, callback, malformed requests and an off-site API', async () => {
  for (const link of [loginUrl + '&state=other', loginUrl + '&extra=1',
    loginUrl.replace('sample-shop', 'other'), loginUrl.replace('shop.example', 'other.example'),
    loginUrl.replace(challenge, 'short'), loginUrl.replace('https:', 'http:')]) {
    assert.equal(await resumeCustomer({ ...args, loginUrl: link }), null);
  }
  assert.equal(await resumeCustomer({ ...args, apiBase: 'https://other.example/' }), null);
});

test('expired, denied and unavailable sessions never return a redirect', async () => {
  for (const status of [401, 403]) {
    assert.equal(await resumeCustomer({ ...args, request: () => new Response(null, { status }) }), null);
  }
  await assert.rejects(resumeCustomer({ ...args, request: () => new Response(null, { status: 503 }) }));
});

test('only accepts the registered callback with one code and the initiating state', async () => {
  for (const link of [callback + '&code=2', callback + '#leak', callback.replace(state, 'wrong'),
    callback.replace('shop.', 'wrong.'), callback.replace('test-code', ''), callback.replace('callback', 'other')]) {
    await assert.rejects(resumeCustomer({ ...args, request: () => success(link) }));
  }
});

test('browser entry only replaces the current trusted top-level page for an approved session', async (t) => {
  const navigations = [];
  const location = { href: loginUrl, origin: new URL(loginUrl).origin, replace: url => navigations.push(url) };
  const window = { location };
  window.self = window.top = window;
  const old = { location: globalThis.location, window: globalThis.window, fetch: globalThis.fetch };
  t.after(() => Object.assign(globalThis, old));
  Object.assign(globalThis, { location, window, fetch: async () => success(callback) });
  assert.equal(await resumeCustomer({ ...args, loginUrl: loginUrl.replace('customer.example', 'other.example') }), null);
  assert.equal(await enterFromPortal({ registration, session: null }), false);
  assert.equal(navigations.length, 0);
  assert.equal(await enterFromPortal({ registration, session }), true);
  window.top = {};
  assert.equal(await enterFromPortal({ registration, session }), false);
  assert.deepEqual(navigations, [callback]);
});
