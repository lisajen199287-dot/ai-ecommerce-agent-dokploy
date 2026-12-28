import { useState } from 'react';
import {
  ArrowRight, ArrowUpRight, BarChart3, CalendarDays, ChevronRight, ClipboardList,
  Headphones, Megaphone, MessageCircle, Package, ShoppingBag, ShoppingCart,
  Triangle, Wallet, type LucideIcon,
} from 'lucide-react';
import { products, type Product } from '../fixtures';
import { flows } from '../guided-strategy';

const channels: [string, string, LucideIcon, string][] = [
  ['Shopify', '待授权商品数据', ShoppingBag, 'green'],
  ['Google Ads', '待完成开户', Triangle, 'blue'],
  ['Zendesk', '待授权消息', Headphones, 'slate'],
];

type OverviewProps = {
  go: (route: string) => void;
  conversationCount: number; count: number;
  onProfit: (product: Product) => void;
  onConversation: () => void; onProduct: (id: string) => void;
};

export function Overview({ go, count, conversationCount, onProfit, onConversation, onProduct }: OverviewProps) {
  const [metric, setMetric] = useState<'orders' | 'growth'>('orders');
  const ranked = [...products].sort((a, b) => b[metric] - a[metric]);
  const max = Math.max(1, ...products.map(p => Math.abs(p[metric])));
  const table = products.find(p => p.id === 'camp-table')!;

  const stats = [
    { label: '近 7 天销量', value: products.reduce((n, p) => n + p.orders, 0), unit: '件', icon: ShoppingCart, color: 'teal', route: '/insights/opportunities' },
    { label: '在看商品', value: products.length, unit: '款', icon: Package, color: 'blue', route: '/insights/opportunities' },
    { label: '营销策略生成', value: flows.length, unit: '类', icon: Megaphone, color: 'violet', route: '/ads/strategies' },
    { label: '客服会话', value: conversationCount, unit: '个', icon: MessageCircle, color: 'amber', route: '/support/inbox' },
  ];
  const todo = [
    { icon: Wallet, color: 'teal', type: '利润核验', object: table.name, title: '核算露营桌的获客成本上限',
      detail: '补齐平台费用，比较两种售价下的利润。', action: '核算利润', onClick: () => onProfit(table) },
    { icon: Headphones, color: 'amber', type: '人工协助', object: 'Alex · CS-1042', title: '跟进顾客的人工协助请求',
      detail: '顾客需要核对订单，查看会话后决定是否接管。', action: '查看会话', onClick: onConversation },
  ];
  return <div className="overview">
    <div className="overview-heading">
      <h1>今日经营</h1>
      <div><CalendarDays size={15}/><span>截至 10 月 29 日</span><span className="sample-tag">演示数据</span></div>
    </div>
    <section className="metric-grid" aria-label="经营概览">
      {stats.map(({ label, value, unit, icon: Icon, color, route }) =>
        <button className="metric-card surface" key={label} onClick={() => go(route)}>
          <span className={'overview-icon ' + color}><Icon size={21}/></span>
          <span className="metric-label">{label}</span>
          <span className="metric-value">{value.toLocaleString('zh-CN')}<small>{unit}</small></span>
          <ArrowUpRight className="metric-link" size={16}/>
        </button>)}
    </section>
    <div className="overview-body">
      <section className="surface priorities">
        <header className="panel-heading">
          <h2><ClipboardList size={18}/>待处理事项<span>{count}</span></h2>
          <button onClick={() => go('/tasks')}>全部任务<ChevronRight size={15}/></button>
        </header>
        {todo.map(({ icon: Icon, color, type, object, title, detail, action, onClick }) =>
          <article className="todo-line" key={type}>
            <div className={'overview-icon ' + color}><Icon size={18}/></div>
            <div className="todo-content">
              <div><span>{type}</span><i/>{object}</div>
              <h3>{title}</h3><p>{detail}</p>
            </div>
            <button onClick={onClick}>{action}<ArrowRight size={14}/></button>
          </article>)}
      </section>
      <section className="surface ranking">
        <header className="panel-heading">
          <h2><BarChart3 size={18}/>商品表现</h2>
          <div className="chart-toggle" role="group" aria-label="商品排序">
            <button aria-pressed={metric === 'orders'} onClick={() => setMetric('orders')}>销量</button>
            <button aria-pressed={metric === 'growth'} onClick={() => setMetric('growth')}>增长率</button>
          </div>
        </header>
        <div className="ranking-rows">
          {ranked.map((p, index) => <button key={p.id} onClick={() => onProduct(p.id)}>
            <span className="rank-number">{index + 1}</span><span>{p.name}</span>
            <strong className={p[metric] < 0 ? 'negative' : ''}>{p[metric]}{metric === 'growth' && '%'}</strong>
            <span className="rank-track" aria-hidden="true"><i style={{ width: Math.abs(p[metric]) / max * 100 + '%' }}/></span>
          </button>)}
        </div>
        <button className="rank-more" onClick={() => go('/insights/opportunities')}>查看商品机会<ArrowUpRight size={15}/></button>
      </section>
    </div>
    <section className="surface channel-overview">
      <header className="panel-heading">
        <h2>渠道连接</h2><button onClick={() => go('/data/connections')}>管理渠道<ChevronRight size={15}/></button>
      </header>
      <div className="channel-grid">{channels.map(([name, state, Icon, color]) =>
        <div className="channel-item" key={name}>
          <span className={'overview-icon ' + color}><Icon size={19}/></span>
          <div><h3>{name}</h3><p><i/>{state}</p></div>
        </div>)}
      </div>
    </section>
  </div>;
}
