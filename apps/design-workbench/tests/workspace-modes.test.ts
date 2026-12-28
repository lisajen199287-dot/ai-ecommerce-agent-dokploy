import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { workspaceModes } from '../src/workspace-modes.ts';

test('every business screen has distinct deep links with a single active choice', () => {
  const source = new URL('../src/product-ui-map.json', import.meta.url);
  const screens: { route: string }[] = JSON.parse(readFileSync(source, 'utf8')).screens;
  for (const { route } of screens) {
    if (route === '/data/connections') continue; // This page owns the connection form.
    const modes = workspaceModes(route, new URLSearchParams());
    assert.ok(modes.length > 1, route);
    assert.equal(modes[0].route, route);
    assert.equal(new Set(modes.map(m => m.route)).size, modes.length);
    for (const mode of modes) {
      const selected = workspaceModes(route, new URLSearchParams(mode.route.split('?')[1]));
      assert.deepEqual(selected.filter(m => m.active).map(m => m.route), [mode.route]);
    }
  }
});

test('keep the selected workspace between local views and clear it in preview', () => {
  const route = '/support/collaboration';
  const [preview, handoff, metrics] = workspaceModes(route, new URLSearchParams('run=metrics&workspace=store+1'));
  assert.equal(preview.route, route);
  assert.equal(handoff.route, route + '?run=handoff&workspace=store+1');
  assert.equal(metrics.active, true);
});

test('forecast navigation retains filters without leaking local panel selection', () => {
  const route = '/insights/forecast';
  const modes = workspaceModes(route, new URLSearchParams('run=local&panel=calendar&category=books'));
  assert.equal(modes[0].route, route + '?category=books');
  assert.equal(modes.find(m => m.active)?.route, route + '?run=local&category=books');
});
