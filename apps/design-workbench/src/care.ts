export const careGroups: Record<string, { title: string; desc: string }> = {
  '/support/inbox': { title: '接待工作台', desc: '处理顾客咨询、推荐商品和转接人工。' },
  '/support/analytics': { title: '服务统计', desc: '查看回复质量、人工处理和商品推荐效果。' },
};
const previous = new Set(
  ['semantics', 'sentiment', 'replies', 'recommendations', 'handoff', 'collaboration', 'interaction'].map(
    (key) => '/support/' + key,
  ),
);
export function careAddress(address: string) {
  const [path, query] = address.split('?');
  if (!previous.has(path) && !Object.hasOwn(careGroups, path)) return address;
  const q = new URLSearchParams(query);
  if (['legacy', 'run', 'job'].some((key) => q.has(key))) return address;
  const tab = q.get('tab') || '';
  const analytics = path === '/support/analytics' || ['service', 'performance', 'results', 'review'].includes(tab);
  if (tab === 'history' || tab === 'archive') q.set('panel', 'history');
  if ((path === '/support/recommendations' && !analytics) || tab === 'match') q.set('panel', 'catalog');
  q.delete('tab');
  return (analytics ? '/support/analytics' : '/support/inbox') + (q.size ? '?' + q.toString() : '');
}
export type Policy = {
  version: number;
  draft: boolean;
  automatic: boolean;
  routes: string[];
  notes: string;
  faq: { question: string; answer: string }[];
};
export const stages: Record<string, string> = {
  new: '开始',
  active: '进行中',
  closing: '即将结束',
  closed: '已结束',
};
export const roles: Record<string, string> = { customer: '顾客', staff: '客服', event: '系统' };
export const stamp = (t: number) =>
  new Date(t * 1000).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
export const pct = (a: number | null, b: number | null) =>
  b ? Math.round(((a || 0) * 1000) / b) / 10 + '%' : '—';
export const seconds = (v: number | null) =>
  v == null ? '—' : v < 60 ? v + ' 秒' : Math.round(v / 6) / 10 + ' 分钟';
export type Product = {
  id: string;
  name: string;
  brand: string;
  price: number;
  features: string;
  image?: string;
  color?: string;
  enabled: boolean;
  why: string[];
  likes: number;
  dislikes: number;
  views: number;
  score: number;
};
export type Insight = {
  intent: string;
  topic: string;
  mood: string;
  relation: string;
  slots: Record<string, string>;
  mentions: Record<string, string>;
  when: string;
  high: boolean;
  complex: boolean;
  urgent: boolean;
  repeat: boolean;
  reasons: string[];
  priority: number;
  source: string;
  meaning?: string;
  human: string;
};
type State = { lifecycle: string; ownership: string; topic: string };
type Transfer = {
  at: number;
  agent?: string;
  note: string;
  intent: string;
  topic: string;
  mood: string;
  need: string;
  slots: Record<string, string>;
  accepted?: number;
  correct: boolean | null;
};
export type Room = {
  id: string;
  latest?: string;
  rev: number;
  name: string;
  state: State;
  preference: string;
  form: string;
  insight: Insight | null;
  transfer: Transfer | null;
  resolved: boolean | null;
  events: { at: number; stage: string }[];
  turns: number;
  count: number;
  updated: number;
  waiting: boolean;
  poor: boolean;
  lastQuestion: string;
  draft?: string;
};
export type Message = {
  automated?: boolean;
  id: string;
  role: string;
  at: number;
  text: string;
  analysis?: Insight;
  media?: string;
  kind?: string;
  product?: Product;
  vote?: string;
  viewed?: boolean;
  rating?: number;
  helpful?: boolean;
  relevant?: boolean;
};
export type Stats = Record<
  | 'total'
  | 'closed'
  | 'solved'
  | 'response'
  | 'answered'
  | 'requested'
  | 'accepted'
  | 'reviewed'
  | 'correct'
  | 'manualSolved'
  | 'manualClosed'
  | 'wait'
  | 'rated'
  | 'stars'
  | 'happy'
  | 'manualStars'
  | 'helpful'
  | 'relevant'
  | 'sent'
  | 'viewed'
  | 'likes'
  | 'voted',
  number | null
> &
  Record<'topic' | 'intent' | 'mood', [string, number][]>;
export type Data = {
  policy: Policy;
  working?: boolean;
  problem?: string;
  rooms: { id: string; at: number; name: string; state: State; last: string; waiting: boolean; high: boolean }[];
  total: number;
  room: Room | null;
  posts: Message[];
  products: Product[];
  tips: string[];
  stats?: Stats;
  model: boolean;
  history?: {
    total: number;
    items: { cid: string; name: string; at: number; role: string; text: string; id: string; page: number }[];
  };
};
export const urgency = (s: State, high: boolean, waiting: boolean) =>
  s.lifecycle === 'closed'
    ? '已结束'
    : s.ownership === 'transfer_requested'
      ? '待接入'
      : s.ownership === 'human'
        ? '人工服务'
        : high
          ? '高意向'
          : waiting
            ? '待回复'
            : stages[s.lifecycle];
export function need(a: Insight) {
  if (a.meaning) return a.meaning;
  const s = a.slots;
  const product = [s['品牌'], s['颜色'], s['规格'], s['商品']].filter(Boolean).join(' ');
  if (a.topic === '物流进度' && s['订单号']) return '顾客在查订单 ' + s['订单号'] + '，先核实物流进度。';
  if (a.topic === '物流进度' && s['地点'])
    return (
      [s['数量'], product].filter(Boolean).join(' ') +
      '，顾客想确认能否' +
      (s['时间'] || '') +
      '送到' +
      s['地点'] +
      '。'
    );
  if (product)
    return (
      [a.intent === '购买' ? '想买' : '咨询', s['数量'], product].filter(Boolean).join(' ') +
      (s['价格'] ? '，提到的价格为 ' + s['价格'] : '') +
      '。'
    );
  if (a.human === 'affirmed') return '顾客希望由人工客服处理。';
  if (a.intent === '投诉') return '先核实售后问题，再说明处理方式。';
  return a.topic;
}
export function preferred(r: Room) {
  if (r.form !== '自动') return r.form;
  if (/语音|听一下|读给我/.test(r.lastQuestion)) return '语音';
  if (/图片|照片|看看图|实拍/.test(r.lastQuestion)) return '图片';
  return '文字';
}
