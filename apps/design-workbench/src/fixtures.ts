import type { Conversation, ProfitInputs } from './model';

// Fictional review fixtures. These are not synchronized store/platform records.
export const products = [
  { id: 'camp-table', name: '轻量折叠露营桌', english: 'Folding Camp Table', sku: 'DEMO-CT-021',
    category: '户外露营', price: 49.9, purchase: 18, shipping: 6, orders: 320,
    growth: 18.4, competition: '适中', status: '适合继续研究', stock: 120, tone: 'sand',
    description: '铝合金框架，可折叠收纳。尺寸与承重仍需供应商确认。' },
  { id: 'trail-pack', name: '日用轻量徒步包', english: 'Trail Pack', sku: 'DEMO-BP-104',
    category: '户外露营', price: 39.9, purchase: 14, shipping: 4.5, orders: 250,
    growth: 12.6, competition: '适中', status: '待测算利润', stock: 42, tone: 'pine',
    description: '20L日用背包，多隔层。防水等级与材质报告尚未提供。' },
  { id: 'storage-bag', name: '旅行分装收纳袋', english: 'Travel Organizer', sku: 'DEMO-OR-038',
    category: '家居收纳', price: 12.9, purchase: 4.2, shipping: 2.5, orders: 740,
    growth: 29.2, competition: '偏高', status: '关注成本', stock: 0, tone: 'blue',
    description: '三件套分装袋，适合旅行整理。薄利商品需核对物流和获客成本。' },
  { id: 'camp-lamp', name: '便携营地照明灯', english: 'Camp Lantern', sku: 'DEMO-LT-017',
    category: '户外露营', price: 29.9, purchase: 11, shipping: 5, orders: 140,
    growth: -4.2, competition: '偏高', status: '补充资料后评估', stock: null, tone: 'ochre',
    description: '便携照明灯。电池运输、认证及库存资料仍需补充。' },
];
export type Product = typeof products[number];

export const initialProfit: ProfitInputs = {
  price: '49.90', purchase: '18.00', shipping: '6.00',
  feePercent: '15', advertising: '8.00', tax: '0.00',
};

export const initialConversations: Conversation[] = [
  { id: 'CS-1048', name: 'Morgan', initials: 'MO', subject: '背包颜色与库存咨询',
    productId: 'trail-pack', priority: '优先', category: '商品咨询', ownership: 'assistant',
    messages: [
      { id: 'msg-1048-1', from: 'customer', text: 'Hi, is the Trail Pack available in green? I am planning a trip next week.', time: '10:24', occurredAt: '2026-10-29T10:24:00+08:00' },
      { id: 'msg-1048-2', from: 'customer', text: 'Could you check the available options for me?', time: '10:26', occurredAt: '2026-10-29T10:26:00+08:00' },
    ], draft: '', archivedDraft: '', reason: '', note: '' },
  { id: 'CS-1042', name: 'Alex', initials: 'AL', subject: '需要人工协助确认订单',
    productId: 'camp-table', priority: '优先', category: '人工协助', ownership: 'pending',
    messages: [{ id: 'msg-1042-1', from: 'customer', text: 'I need to speak with a person about my order, please.', time: '10:18', occurredAt: '2026-10-28T10:18:00+08:00' }],
    draft: '', archivedDraft: '', reason: '顾客明确要求人工', note: '等待人工确认接管。' },
  { id: 'CS-1039', name: 'Jamie', initials: 'JA', subject: '收纳袋补货时间咨询',
    productId: 'storage-bag', priority: '普通', category: '库存咨询', ownership: 'assistant',
    messages: [{ id: 'msg-1039-1', from: 'customer', text: 'Do you know when the travel organizer will be back in stock?', time: '09:52', occurredAt: '2026-10-27T09:52:00+08:00' }],
    draft: '', archivedDraft: '', reason: '', note: '' },
];

export const initialPlans = [
  { id: 'PLAN-021', name: '露营桌新品测试', productId: 'camp-table',
    objective: '验证商品卖点与咨询意向', budget: 100, previousBudget: 80,
    status: '待审核', updated: '今天 10:10' },
  { id: 'PLAN-018', name: '徒步包人群与创意准备', productId: 'trail-pack',
    objective: '对比两组文案与受众假设', budget: 60, previousBudget: 60,
    status: '草稿', updated: '昨天 16:40' },
];
