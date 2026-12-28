import test from 'node:test';
import assert from 'node:assert/strict';
import { addressedObject, navigationIndex, navigationSection, previewTasks, searchNavigation, targetAddress } from '../src/navigation-model.ts';
import { initialConversations, initialPlans, products } from '../src/fixtures.ts';
const pages = [{ route: '/support/inbox', title: '会话收件箱', detail: '客服运营' }, { route: '/support/inbox', title: '智能客服', detail: '工作区' }, { route: '/tasks', title: '任务中心', detail: '本地待办' }];
const index = () => navigationIndex(pages, products, initialConversations, initialPlans, previewTasks(products, initialPlans, initialConversations));
test('task targets name the exact existing object, never just its module', () => {
  const tasks = previewTasks(products, initialPlans, initialConversations);
  assert.deepEqual(tasks.map(item => item.target), [{ kind: 'product', id: 'camp-table' }, { kind: 'plan', id: 'PLAN-021' }, { kind: 'conversation', id: 'CS-1042' }]);
  assert.equal(tasks[2].status, '待人工接管');
});
test('missing task objects do not fall back to the first product, plan or conversation', () => {
  assert.deepEqual(previewTasks(products.slice(1), initialPlans.slice(1), initialConversations.filter(item => item.id !== 'CS-1042')), []);
});
test('task status reflects the current selected plan/conversation without mutating them', () => {
  const conversations = structuredClone(initialConversations); conversations[1].ownership = 'human';
  const plans = structuredClone(initialPlans); plans[0].status = '草稿';
  const tasks = previewTasks(products, plans, conversations);
  assert.equal(tasks[1].status, '草稿'); assert.equal(tasks[2].status, '人工处理中');
  assert.equal(initialConversations[1].ownership, 'pending'); assert.equal(initialPlans[0].status, '待审核');
});
test('existing conversation ID and task title can be found by global search', () => {
  assert.equal(searchNavigation(index(), 'CS-1042').items.find(item => item.type === '会话')?.key, 'conversation:CS-1042');
  assert.equal(searchNavigation(index(), '预算审核').items[0]?.key, 'task:budget-review');
});
test('duplicate page routes merge searchable aliases while distinct object kinds remain separate', () => {
  const entries = index(); assert.equal(entries.filter(item => item.target.kind === 'page' && item.target.route === '/support/inbox').length, 1);
  assert.equal(searchNavigation(entries, '智能客服').items[0]?.title, '会话收件箱');
  assert.equal(searchNavigation(entries, '露营桌新品测试').items.length, 2);
});
test('literal search handles case/full-width/multiple terms and reports truncated matches', () => {
  assert.equal(searchNavigation(index(), ' ｃｓ－１０４２  alex ').items[0]?.key, 'conversation:CS-1042');
  const result = searchNavigation(index(), '会话', 1); assert.equal(result.items.length, 1); assert.ok(result.total > 1);
  assert.deepEqual(searchNavigation(index(), '  '), { items: [], total: 0 }); assert.equal(searchNavigation(index(), '[A+B]').total, 0);
});
test('explicit product target preserves list filters and replaces only object identity', () => {
  const address = targetAddress({ kind: 'product', id: 'camp-table' }, { '/insights/opportunities': '/insights/opportunities?q=lamp&category=家居收纳&product=camp-lamp' });
  const query = new URLSearchParams(address.split('?')[1]); assert.equal(query.get('q'), 'lamp'); assert.equal(query.get('category'), '家居收纳'); assert.equal(query.get('product'), 'camp-table');
});
test('conversation and plan identities are URL encoded, including reserved characters', () => {
  assert.equal(targetAddress({ kind: 'conversation', id: 'CS-1042' }), '/support/inbox?conversation=CS-1042');
  const address = targetAddress({ kind: 'plan', id: 'x&y?z' }); assert.equal(addressedObject(address, 'plan'), 'x&y?z');
  assert.equal(addressedObject('/support/replies?conversation=CS-1042', 'conversation'), null);
});
test('task and unknown routes do not masquerade as data/settings navigation', () => {
  assert.equal(navigationSection('/tasks', [{ route: '/data/connections', module: 'settings' }]), 'tasks');
  assert.equal(navigationSection('/missing', [{ route: '/data/connections', module: 'settings' }]), null);
});
test('data/settings navigation follows route ownership even when the screen serves advertising', () => {
  assert.equal(navigationSection('/data/connections', [{ route: '/data/connections', module: 'ads' }]), 'settings');
});
