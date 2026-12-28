import { clickCredits } from './attribution-credit.ts';
import { parseCsv, type CsvDocument } from './data-preparation.ts';

export const models = [
  { id: 'first', name: '首次点击', help: '全部计给第一次点击' },
  { id: 'last', name: '末次点击', help: '全部计给最后一次点击' },
  { id: 'linear', name: '线性分配', help: '每次点击平均分' },
] as const;
type Credit = Record<typeof models[number]['id'], number>;
type Entry = { key: string; channel: string; ad: string; amounts: Credit };
type Click = { key: string; position: number; channel: string; ad: string };
type Order = { amount: number; clicks: Map<number, Click> };
const columns = ['订单号', '成交金额', '点击顺序', '渠道', '广告名称'];
export const exampleCsv = '\ufeff' + [
  columns.join(','),
  'A001,200,1,TikTok,露营桌开箱',
  'A001,200,2,Google,露营桌搜索广告',
  'A002,300,1,TikTok,露营桌开箱',
  'A002,300,2,Meta,购物车提醒',
  'A002,300,3,Google,露营桌搜索广告',
  'A003,250,1,Meta,周末露营图文',
  'A003,250,2,TikTok,限时优惠短视频',
  'A004,150,1,Google,露营桌搜索广告',
  'A004,150,2,Meta,购物车提醒',
  'A005,100,1,TikTok,限时优惠短视频',
].join('\r\n') + '\r\n';

export const limits = { bytes: 10 * 1024 * 1024, records: 100000, columns: 40 };

function readOrders(doc: CsvDocument) {
  const indexes = columns.map(name => {
    const i = doc.headers.indexOf(name);
    if (i < 0) throw new Error('缺少「' + name + '」列，请按模板填写。');
    return i;
  });
  if (!doc.records.length) throw new Error('文件里只有表头，请添加订单点击记录。');
  const currencyIndex = doc.headers.indexOf('币种');
  let currency = '';
  const orders = new Map<string, Order>();
  for (const { cells, startLine } of doc.records) {
    const [orderId, raw, sequence, channel, ad] = indexes.map(i => cells[i].trim());
    const line = '第 ' + startLine + ' 行';
    if (currencyIndex !== -1) {
      const unit = cells[currencyIndex].trim().toUpperCase();
      if (!unit || (currency && currency !== unit)) throw new Error(line + '的币种为空或与其他行不同。请按币种分别导入。');
      currency = unit;
    }
    if (!orderId) throw new Error(line + '缺少订单号。');
    if (!/^\d+(\.\d{1,2})?$/.test(raw)) throw new Error(line + '的成交金额请填写非负数字，最多两位小数。');
    const [whole, fraction = ''] = raw.split('.');
    const amount = Number(whole) * 100 + Number(fraction.padEnd(2, '0'));
    if (!Number.isSafeInteger(amount)) throw new Error(line + '的成交金额过大，请检查。');
    const order = orders.get(orderId) ?? { amount, clicks: new Map<number, Click>() };
    if (order.amount !== amount) throw new Error(line + '与同一订单的成交金额不一致，请每行填写相同的订单总额。');
    // A single row with all click fields blank represents an unmatched order.
    if (!sequence && !channel && !ad) {
      if (orders.has(orderId)) throw new Error(line + '的订单已记录，请删除多余的空白点击行。');
    } else {
      if (orders.has(orderId) && !order.clicks.size) throw new Error(line + '的订单之前有空白点击行，请核对。');
      if (!channel) throw new Error(line + '缺少渠道。没有点击的订单请将后三列一起留空。');
      const position = Number(sequence);
      if (!/^\d+$/.test(sequence) || !Number.isSafeInteger(position) || position < 1)
        throw new Error(line + '的点击顺序应从 1 开始，按先后填写整数。');
      if (order.clicks.has(position)) throw new Error(line + '的点击顺序与同一订单中的记录重复，请核对。');
      order.clicks.set(position, { key: String(position).padStart(10, '0'), position, channel, ad });
    }
    orders.set(orderId, order);
  }
  return { orders, currency };
}

function entry(rows: Map<string, Entry>, channel: string, ad = '') {
  const key = JSON.stringify([channel, ad]);
  let value = rows.get(key);
  if (!value) {
    value = { key, channel, ad, amounts: { first: 0, last: 0, linear: 0 } };
    rows.set(key, value);
  }
  return value;
}

export function analyzeOrders(csv: string) {
  const parsed = parseCsv(csv, ',', limits);
  if (!parsed.document) throw new Error(parsed.error || '无法读取订单，请检查 CSV 格式。');
  const { orders, currency } = readOrders(parsed.document);
  const channels = new Map<string, Entry>(), ads = new Map<string, Entry>();
  let total = 0, unmatched = 0;
  for (const [id, order] of orders) {
    const clicks = [...order.clicks.values()].sort((a, b) => a.position - b.position);
    if (clicks.some((click, i) => click.position !== i + 1))
      throw new Error('订单「' + id + '」的点击顺序不连续，请从 1 开始依次填写。');
    total += order.amount;
    if (!Number.isSafeInteger(total)) throw new Error('订单总额过大，请拆分文件后再分析。');
    if (!clicks.length) {
      unmatched++;
      for (const { id } of models) {
        entry(channels, '').amounts[id] += order.amount;
        entry(ads, '').amounts[id] += order.amount;
      }
      continue;
    }
    for (const model of models) {
      for (const { click, amountMinor } of clickCredits(clicks, order.amount, model.id, c => c.position)) {
        entry(channels, click.channel).amounts[model.id] += amountMinor;
        entry(ads, click.channel, click.ad).amounts[model.id] += amountMinor;
      }
    }
  }
  const sorted = (rows: Map<string, Entry>) => [...rows.values()].sort((a, b) =>
    Number(!a.channel) - Number(!b.channel) || b.amounts.linear - a.amounts.linear || a.key.localeCompare(b.key));
  return { channels: sorted(channels), ads: sorted(ads), total, currency, unmatched, count: orders.size };
}

export type OrderReport = ReturnType<typeof analyzeOrders>;
