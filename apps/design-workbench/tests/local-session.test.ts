import { test } from 'node:test';
import assert from 'node:assert/strict';
import { clearStoredLocalSession, isLocalScopeDenial, reconnectLocalContext } from '../src/local-session.ts';

const session = {
  token: 'test-session',
  mode: 'local_test_data_only',
  workspaces: [{ id: 'allowed', name: 'Allowed workspace', org: 'test-org' }],
};

test('reconnection keeps an authorized selection or falls back to the authorized workspace', async () => {
  const context = { ...session, workspaces: [...session.workspaces, { id: 'second', name: 'Second workspace', org: 'second-org' }] };
  const unexpectedDenial = () => assert.fail('an authorized context must reconnect');
  assert.equal((await reconnectLocalContext(async () => context, 'second', unexpectedDenial)).workspace, 'second');
  assert.deepEqual(await reconnectLocalContext(async () => session, 'revoked', unexpectedDenial), { session, workspace: 'allowed' });
});

test('scope denial clears the context while preserving the original error', async () => {
  for (const status of [401, 403, 404]) {
    const error = Object.assign(new Error('access denied'), { status });
    const denials: unknown[] = [];
    await assert.rejects(reconnectLocalContext(async () => { throw error; }, 'allowed', reason => denials.push(reason)), error);
    assert.deepEqual(denials, [error]);
  }
});

test('offline and server failures do not clear the context', async () => {
  for (const error of [new TypeError('network failed'), Object.assign(new Error('server failed'), { status: 500 })]) {
    assert.equal(isLocalScopeDenial(error), false);
    await assert.rejects(reconnectLocalContext(async () => { throw error; }, 'allowed', () => assert.fail('retain the context')), error);
  }
});

test('an empty workspace response cannot establish a session', async () => {
  const denials: unknown[] = [];
  await assert.rejects(reconnectLocalContext(async () => ({ ...session, workspaces: [] }), 'allowed', reason => denials.push(reason)), { status: 403 });
  assert.equal(denials.length, 1);
});

test('disconnect clears session pointers and retains operator drafts', () => {
  const storage = new Map([
    ['aiec-local-session', 'expired-session'],
    ['aiec-local-workspace', 'revoked'],
    ['aiec-standardization:revoked:dataset', 'unsaved-operator-draft'],
  ]);
  clearStoredLocalSession({ removeItem: key => { storage.delete(key); } });
  assert.deepEqual([...storage.entries()], [['aiec-standardization:revoked:dataset', 'unsaved-operator-draft']]);
});
