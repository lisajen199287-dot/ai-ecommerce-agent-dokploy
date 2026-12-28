import { parseCsv } from './data-preparation.ts';

export const groups: Record<string, { title: string; desc: string; tabs: Record<string, string> }> = {
  '/insights/budget': {
    title: '智能投放决策',
    desc: '根据广告组表现分预算，按业务目标计算每次竞价的出价上限。',
    tabs: { budget: '智能预算分配', bid: '智能出价' },
  },
  '/insights/forecast': {
    title: '市场趋势预测',
    desc: '用历史销量预测需求，从社交内容中找出正在升温的概念。',
    tabs: { forecast: '趋势预测智能体', concepts: '新兴概念挖掘', calendar: '事件日历' },
  },
  '/insights/competitors': {
    title: '竞品动态监控',
    desc: '添加竞品，跟踪公开指标，分析用户评价和获客方式。',
    tabs: { monitor: '竞品监控配置', capture: '竞品数据采集', reviews: '竞品评论', marketing: '营销策略逆向分析' },
  },
  '/insights/opportunities': {
    title: '蓝海市场发现',
    desc: '先找需求旺、商品少的细分市场，再评估新品和改进方向。',
    tabs: { supply: '供需分析', score: '爆款潜力评分', difference: '差异化策略建议' },
  },
  '/insights/profit': {
    title: '智能供应链',
    desc: '比较不同售价下的利润，及时发现可能影响交货的风险。',
    tabs: { profit: '成本利润模拟器', risk: '供应链风险预警' },
  },
  '/insights/reports': {
    title: '数据洞察与协同',
    desc: '把关注的指标放到看板，定期生成报告，异常时收到通知。',
    tabs: {
      dashboard: '自定义数据看板',
      reports: '自动化报告生成',
      export: '报告导出',
      alerts: '智能预警中心',
      notices: '多渠道警报通知',
    },
  },
};
export function marketTab(path: string, params: URLSearchParams) {
  const tabs = groups[path].tabs;
  const old: Record<string, string> = { local: Object.keys(tabs)[0], notifications: 'notices' };
  const key = params.get('tab') || params.get('panel') || params.get('run') || '';
  return Object.hasOwn(tabs, key) ? key : old[key] || Object.keys(tabs)[0];
}
export function readMarketCsv(raw: string, headers: string[]) {
  const { document: doc, error } = parseCsv(raw, ',', { records: 3000, bytes: 900000, columns: 40 });
  if (!doc) throw new Error(error || '文件无法读取。');
  const positions = headers.map((h) => doc.headers.indexOf(h));
  if (positions.includes(-1))
    throw new Error('缺少「' + headers.filter((_, i) => positions[i] === -1).join('、') + '」列，请参考模板。');
  if (!doc.records.length) throw new Error('请填写至少一行数据。');
  return doc.records.map((r) => positions.map((i) => r.cells[i]?.trim() || ''));
}
export function pricing(costs: string[]) {
  if (
    costs.length !== 6 ||
    costs.some(
      (v) => !v.trim() || !Number.isFinite(Number(v)) || +v < 0 || +v > 1e9 || !/^\d+(\.\d{1,2})?$/.test(v),
    )
  )
    return null;
  const [price, goods, shipping, other, commission, promo] = costs.map(Number);
  if (price < 0.01 || commission + promo >= 100) return null;
  const fixed = Math.round((goods + shipping + other) * 100);
  const rate = (commission + promo) / 100;
  const options = [0.8, 0.9, 1, 1.1, 1.2].map((f) => {
    const amount = Math.max(1, Math.round(price * f * 100));
    const profit = amount - fixed - Math.round(amount * rate);
    return { price: amount / 100, profit: profit / 100, margin: (profit * 100) / amount };
  });
  return { options, breakEven: Math.ceil(fixed / (1 - rate) - 1e-7) / 100 };
}

export type Cell = string | number;
export type ChartData = { type: 'bar' | 'line'; values: number[]; labels: string[]; unit: string };
export type Result = {
  title: string;
  headers: string[];
  rows: Cell[][];
  summary: string;
  chart?: ChartData;
  at: string;
  growth?: number | null;
  category?: string;
  outdated?: boolean;
};
export type Item = { id: string; name: string; enabled: boolean };
export type Source = Item & {
  source: string;
  url: string;
  interval: number;
  next: number;
  status: string;
  last: string | null;
  metrics?: string[];
  terms?: string[];
  keyword?: string;
};
export type RecordRow = {
  name: string;
  at: string;
  price?: number;
  currency?: string;
  rank?: number;
  sales?: number;
  title?: string;
  words?: string;
};
export type Doc = { id: string; at: string; sections: Result[]; automatic: boolean; example: boolean };
export type Data = {
  rev: number;
  example: boolean;
  shopReady: boolean;
  smsReady: boolean;
  decisionReady: boolean;
  columns: Record<string, string[]>;
  tables: Record<string, Cell[][]>;
  inputs: Record<string, Record<string, Cell>>;
  results: Record<string, Result>;
  titles: Record<string, string>;
  events: (Item & { day: string; repeat: boolean; builtin?: boolean })[];
  monitors: Source[];
  feeds: Source[];
  captures: RecordRow[];
  risks: RecordRow[];
  charts: string[];
  plan: { day: number; cycle: string; hour: number; enabled: boolean; next: number } | null;
  reports: Doc[];
  rules: (Item & { metric: string; sms: boolean; threshold: number; op: string; ref: string })[];
  notices: { id: string; name: string; message: string; at: string; read: boolean; sms: string }[];
};
export const when = (time: string | number) =>
  new Date(typeof time === 'number' ? time * 1000 : time).toLocaleString('zh-CN', {
    timeZone: 'Asia/Shanghai',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
