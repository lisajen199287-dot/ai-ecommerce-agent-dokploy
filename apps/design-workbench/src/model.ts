import { lifecycleCanRespond, observeLifecycleMessage, type ConversationLifecycle } from './conversation-lifecycle.ts';
export type ProfitInputs = {
  price: string; purchase: string; shipping: string;
  feePercent: string; advertising: string; tax: string;
};

export function calculateProfit(input: ProfitInputs) {
  const labels: Record<keyof ProfitInputs, string> = {
    price: '销售单价', purchase: '采购成本', shipping: '物流成本',
    feePercent: '平台费率', advertising: '单件投放成本', tax: '单件税费',
  };
  const errors: Partial<Record<keyof ProfitInputs, string>> = {};
  const values = {} as Record<keyof ProfitInputs, number>;
  for (const key of Object.keys(labels) as (keyof ProfitInputs)[]) {
    const raw = input[key].trim();
    const value = Number(raw);
    if (!raw || !Number.isFinite(value) || value < 0) {
      errors[key] = `${labels[key]}需填写大于或等于0的数值`;
    }
    values[key] = value;
  }
  if (!errors.price && values.price === 0) errors.price = '销售单价需大于0';
  if (!errors.feePercent && values.feePercent > 100) errors.feePercent = '平台费率需在0至100%之间';
  if (Object.keys(errors).length) return { errors, result: null };
  const roundMoney = (amount: number) => Math.round((amount + Number.EPSILON) * 100) / 100;
  const platformFee = roundMoney(values.price * values.feePercent / 100);
  const totalCost = roundMoney(values.purchase + values.shipping + platformFee + values.advertising + values.tax);
  const profit = roundMoney(values.price - totalCost);
  return { errors, result: { ...values, platformFee, totalCost, profit,
    margin: profit / values.price * 100,
    breakEvenAdCost: roundMoney(values.price - values.purchase - values.shipping - platformFee - values.tax),
  } };
}

export type Message = { id: string; from: 'customer' | 'agent'; text: string; time: string; occurredAt?: string | null };
export type Conversation = {
  id: string; name: string; initials: string; subject: string;
  productId: string; priority: '普通' | '优先'; category: string;
  ownership: 'assistant' | 'pending' | 'human';
  lifecycle?: ConversationLifecycle;
  messages: Message[]; draft: string; archivedDraft: string;
  reason: string; note: string;
};

export function requestHandoff(conversation: Conversation, reason: string): Conversation {
  if (conversation.ownership !== 'assistant' || !lifecycleCanRespond(conversation)) return conversation;
  return { ...conversation, ownership: 'pending', reason,
    archivedDraft: conversation.draft || conversation.archivedDraft,
    draft: '', note: '已停止自动起草，等待人工确认接管。' };
}

export function confirmHandoff(conversation: Conversation): Conversation {
  if (conversation.ownership !== 'pending') return conversation;
  return { ...conversation, ownership: 'human', note: '人工已确认接管；历史草稿只作参考。' };
}

export function appendMessage(conversation: Conversation, message: Message): Conversation {
  if (conversation.messages.some(item => item.id === message.id)) return conversation;
  return observeLifecycleMessage({ ...conversation, messages: [...conversation.messages, message],
    archivedDraft: conversation.draft || conversation.archivedDraft,
    draft: '', note: '有新消息，待用草稿已失效，历史草稿保留。' }, message);
}

export function createReplyDraft(conversation: Conversation, productName: string, stock: number | null) {
  if (!lifecycleCanRespond(conversation)) return { conversation, error: '会话已结束或状态依据已变化，请先核对会话轨迹。' };
  if (conversation.ownership !== 'assistant') {
    return { conversation, error: '当前会话已进入人工流程，自动起草已停止。' };
  }
  if (stock === null) return { conversation, error: '缺少有效库存，请先核验商品或转交人工。' };
  const draft = stock > 0
    ? `Hi ${conversation.name}, the ${productName} is listed as in stock. Which size or color would you like me to check?`
    : `Hi ${conversation.name}, the ${productName} is currently listed as out of stock. I can help you check an alternative.`;
  return { conversation: { ...conversation, draft, note: '草稿来自演示商品事实，尚未发送。' }, error: null };
}

export const money = (value: number, currency = 'USD') =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency, maximumFractionDigits: 2 }).format(value);
