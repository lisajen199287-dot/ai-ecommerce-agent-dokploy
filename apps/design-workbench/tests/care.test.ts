import test from 'node:test';
import assert from 'node:assert/strict';
import {
  careGroups,
  careAddress,
  preferred,
  pct,
  urgency,
  seconds,
  need,
  type Room,
  type Insight,
} from '../src/care.ts';

test('业务导航只展示接待和统计，旧地址保留经营空间与示例标识', () => {
  assert.deepEqual(
    Object.values(careGroups).map((g) => g.title),
    ['接待工作台', '服务统计'],
  );
  for (const key of ['semantics', 'sentiment', 'replies', 'handoff', 'collaboration', 'interaction']) {
    assert.equal(
      careAddress('/support/' + key + '?tab=intent&workspace=w&demo=1'),
      '/support/inbox?workspace=w&demo=1',
    );
  }
  assert.equal(careAddress('/support/interaction?tab=history'), '/support/inbox?panel=history');
  assert.equal(careAddress('/support/recommendations?tab=match'), '/support/inbox?panel=catalog');
  assert.equal(careAddress('/support/collaboration?tab=performance'), '/support/analytics');
  assert.equal(careAddress('/support/semantics?run=local'), '/support/semantics?run=local');
  assert.equal(careAddress('/ads/copywriting?tab=intent'), '/ads/copywriting?tab=intent');
});
test('按顾客偏好和最新问题提示回复形式', () => {
  const c = { form: '自动', lastQuestion: '发一张图片' } as Room;
  assert.equal(preferred(c), '图片');
  assert.equal(preferred({ ...c, lastQuestion: '语音说一下' }), '语音');
  assert.equal(preferred({ ...c, form: '文字' }), '文字');
  assert.match(
    need({ slots: { 商品: '杯子', 颜色: '白色' }, topic: '商品选择', intent: '购买' } as Insight),
    /白色/,
  );
});
test('队列显示实际处理权，零样本留空', () => {
  const state = { lifecycle: 'active', ownership: 'assistant', topic: '售后' };
  assert.equal(urgency(state, true, true), '高意向');
  assert.equal(urgency({ ...state, ownership: 'transfer_requested' }, true, true), '待接入');
  assert.equal(urgency({ ...state, ownership: 'human' }, true, true), '人工服务');
  assert.equal(urgency({ ...state, lifecycle: 'closed' }, true, true), '已结束');
  assert.equal(pct(null, 0), '—');
  assert.equal(pct(2, 3), '66.7%');
  assert.equal(seconds(null), '—');
  assert.equal(seconds(90), '1.5 分钟');
});
