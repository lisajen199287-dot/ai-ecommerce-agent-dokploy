import {
  useEffect,
  useMemo,
  useState,
  useRef,
  createContext,
  useContext,
  type ReactNode,
  type FormEvent,
} from 'react';
import {
  ArrowRight,
  Check,
  Download,
  Plus,
  Trash2,
  RefreshCw,
  Bell,
  Upload,
  CalendarDays,
  FileText,
  BarChart3,
  ChevronRight,
  SlidersHorizontal,
} from 'lucide-react';
import { PageHeader } from '../components/Shared';
import { connect, type Context } from '../integration-service';
import { command, localRequest } from '../local-api';
import { downloadFile } from '../growth-service';
import {
  groups,
  marketTab,
  when,
  pricing,
  readMarketCsv,
  type Data,
  type Result,
  type Cell,
  type ChartData,
  type Item,
  type Doc,
} from '../market';
import '../member.css';
import '../market.css';

type Payload = Record<string, unknown>;
type Market = {
  s: Data;
  tab: string;
  ctx: Context;
  busy: boolean;
  go: (key: string) => void;
  send: (kind: string, input?: Payload, success?: string) => Promise<boolean>;
  warn: (message: string) => void;
};
const MarketContext = createContext<Market>(null!);
const useMarket = () => useContext(MarketContext);
const root = (ctx: Context) => '/local/workspaces/' + ctx.workspace + '/market';
const detail = (e: unknown) => (e instanceof Error ? e.message : '未能连接服务，请重试。');
const metrics: Record<string, string> = {
  price: '价格',
  sales: '销量',
  rank: '关键词排名',
  growth: '未来 7 天销量增幅（%）',
  risk: '风险资讯包含关键词',
};
const values = (form: FormEvent<HTMLFormElement>) => {
  form.preventDefault();
  return Object.fromEntries(new FormData(form.currentTarget)) as Record<string, string>;
};
function Field({ title, children }: { title: string; children: ReactNode }) {
  return (
    <label className="mi-input">
      {title}
      {children}
    </label>
  );
}
function Line({ title, children, help }: { title: string; children?: ReactNode; help?: string }) {
  return (
    <div className="mi-row">
      <div>
        <h2>{title}</h2>
        {help && <p>{help}</p>}
      </div>
      {children}
    </div>
  );
}
function Jump({ to, children }: { to: string; children: ReactNode }) {
  const { go } = useMarket();
  return (
    <button type="button" className="text-button" onClick={() => go(to)}>
      {children}
      <ChevronRight size={15} />
    </button>
  );
}
function Action({ children }: { children: ReactNode }) {
  const { busy } = useMarket();
  return (
    <button type="submit" className="button primary" disabled={busy}>
      {busy ? '处理中…' : children}
      {!busy && <ArrowRight size={15} />}
    </button>
  );
}
function Empty({ children }: { children: ReactNode }) {
  return <div className="mi-empty">{children}</div>;
}
function Rows({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  const [page, setPage] = useState(0);
  const start = Math.min(page * 12, Math.floor((rows.length - 1) / 12) * 12);
  return (
    <>
      <div className="mi-table">
        <table>
          <thead>
            <tr>
              {headers.map((h, i) => (
                <th key={i}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(start, start + 12).map((r, i) => (
              <tr key={start + i}>
                {r.map((cell, j) => (
                  <td key={j}>{cell ?? '—'}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {rows.length > 12 && (
        <div className="mi-row">
          <small>共 {rows.length} 条</small>
          <div>
            <button className="text-button" disabled={!start} onClick={() => setPage(start / 12 - 1)}>
              上一页
            </button>{' '}
            {start / 12 + 1} / {Math.ceil(rows.length / 12)}{' '}
            <button
              className="text-button"
              disabled={start + 12 >= rows.length}
              onClick={() => setPage(start / 12 + 1)}
            >
              下一页
            </button>
          </div>
        </div>
      )}
    </>
  );
}
function Chart({ chart, rows }: { chart: ChartData; rows?: Cell[][] }) {
  const max = Math.max(1, ...chart.values);
  if (!chart.values.length) return null;
  if (chart.type === 'line') {
    const min = Math.min(...chart.values) * 0.9;
    const point = (v: number, i: number) => [
      36 + (550 * i) / Math.max(1, chart.values.length - 1),
      154 - (130 * (v - min)) / Math.max(1, max - min),
    ];
    const points = chart.values.map((v, i) => point(v, i).join(',')).join(' ');
    return (
      <svg
        className="mi-line"
        viewBox="0 0 610 185"
        role="img"
        aria-label={'预测销量（件） ' + chart.values.join('、')}
      >
        {[0, 0.5, 1].map((n) => (
          <g key={n}>
            <path d={'M36 ' + (154 - n * 130) + 'h550'} stroke="#dbe6ec" />
            <text x="30" y={158 - n * 130} textAnchor="end">
              {Math.round(min + n * (max - min))}
            </text>
          </g>
        ))}
        <polygon points={'36,154 ' + points + ' 586,154'} fill="#e1f5f1" />
        <polyline points={points} stroke="#038177" strokeWidth="3" fill="none" />
        {chart.values.map((v, i) => {
          const [x, y] = point(v, i);
          return (
            <g key={i}>
              <circle cx={x} cy={y} r={3} fill="#01847b">
                <title>
                  {chart.labels[i]} · {v} 件
                </title>
              </circle>
              {i % Math.ceil(chart.values.length / 7) === 0 && (
                <text x={x} y="177" textAnchor="middle">
                  {chart.labels[i]}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    );
  }
  return (
    <div className="mi-bars">
      {chart.values.slice(0, 6).map((v, i) => (
        <div key={i}>
          <span title={chart.labels[i]}>
            {['优点', '痛点'].includes(String(rows?.[i]?.[2])) ? String(rows?.[i]?.[2]) + ' · ' : ''}
            {chart.labels[i]}
          </span>
          <div>
            <i
              style={{
                width: (v / max) * 100 + '%',
                background: rows?.[i]?.[2] === '痛点' ? '#d88848' : undefined,
              }}
            />
          </div>
          <b>
            {v.toLocaleString('zh-CN')} {chart.unit}
          </b>
        </div>
      ))}
    </div>
  );
}
function Output({ result, compact = false }: { result: Result; compact?: boolean }) {
  return (
    <section className="mp-panel mi-output">
      <div className="mi-row">
        <h2>{result.title}</h2>
        <small>{when(result.at)}</small>
      </div>
      {result.outdated && (
        <div className="mi-note">
          {result.category ? '事件日历有更新，请重新预测。' : '有新评论，请重新分析。'}更新前的结果不会进入新报告。
        </div>
      )}
      <p>{result.summary}</p>
      {result.chart && <Chart chart={result.chart} rows={result.rows} />}
      {(!compact || !result.chart) && result.rows.length > 0 && (
        <Rows
          key={result.at}
          headers={result.headers}
          rows={result.rows.map((row) =>
            row.map((v) =>
              ['优点', '优先关注', '痛点'].includes(String(v)) ? (
                <span className={'mi-badge' + (v === '痛点' ? ' warm' : '')}>{v}</span>
              ) : (
                v
              ),
            ),
          )}
        />
      )}
    </section>
  );
}

export default function MarketWorkspace({ path, params }: { path: string; params: URLSearchParams }) {
  const group = groups[path],
    tab = marketTab(path, params);
  const example = params.get('demo') === '1';
  const [ctx, setCtx] = useState<Context>();
  const [s, setData] = useState<Data>();
  const [busy, setBusy] = useState(false),
    [error, warn] = useState(''),
    [note, say] = useState('');
  const [retry, setRetry] = useState(0);
  const requestedSpace = params.get('workspace');
  const space = useMemo(
    () => requestedSpace || sessionStorage.getItem('market-space') || '',
    [requestedSpace, path],
  );
  const version = useRef(0);
  const query = '?example=' + Number(example);
  function visit(route: string, key: string, w: string, demo: boolean) {
    const search = new URLSearchParams({ tab: key, workspace: w });
    if (demo) search.set('demo', '1');
    location.hash = route + '?' + search;
  }
  function go(key: string) {
    const route = Object.keys(groups).find((p) => Object.hasOwn(groups[p].tabs, key));
    if (route && ctx) visit(route, key, ctx.workspace, example);
  }
  useEffect(() => {
    const v = ++version.current;
    warn('');
    say('');
    setData(undefined);
    setBusy(false);
    connect(space)
      .then(async (c) => {
        if (space && c.workspace !== space && params.has('workspace')) throw new Error('当前经营空间不可访问。');
        const state = await localRequest<Data>(root(c) + query, c.session.token);
        if (v === version.current) {
          sessionStorage.setItem('market-space', c.workspace);
          setCtx(c);
          setData(state);
        }
      })
      .catch((e) => {
        if (v === version.current) warn(detail(e));
      });
    return () => {
      version.current++;
    };
  }, [space, query, retry]);
  useEffect(() => {
    warn('');
    say('');
  }, [path, tab]);
  useEffect(() => {
    if (
      !ctx ||
      !s ||
      busy ||
      !['alerts', 'notices', 'dashboard', 'capture', 'monitor', 'risk', 'reports', 'export'].includes(tab)
    )
      return;
    let alive = true;
    const handle = setInterval(() => {
      localRequest<Data>(root(ctx) + query, ctx.session.token)
        .then((snapshot) => {
          if (alive && snapshot.rev > s.rev) setData(snapshot);
        })
        .catch((e) => {
          if (alive) warn(detail(e));
        });
    }, 12000);
    return () => {
      alive = false;
      clearInterval(handle);
    };
  }, [ctx, s, busy, tab, query]);
  async function send(kind: string, input: Payload = {}, success = '已保存') {
    if (!ctx || !s || busy) return false;
    const active = version.current;
    const origin = location.hash;
    setBusy(true);
    warn('');
    say('');
    try {
      const result = await command<Data>(
        root(ctx) + '/' + kind + query,
        ctx.session.token,
        { rev: s.rev, input },
        'POST',
        crypto.randomUUID(),
      );
      if (active !== version.current) return false;
      setData(result);
      if (origin === location.hash) say(success);
      return true;
    } catch (e) {
      if (active === version.current) {
        warn(detail(e));
        if ((e as { status?: number }).status === 409) {
          const next = await localRequest<Data>(root(ctx) + query, ctx.session.token).catch(() => null);
          if (next && active === version.current) setData(next);
        }
      }
      return false;
    } finally {
      if (active === version.current) setBusy(false);
    }
  }
  const alerts = s?.notices.filter((n) => !n.read).length || 0;
  return (
    <section className="mi mp">
      <PageHeader
        title={group.title}
        description={group.desc}
        action={
          ctx && (
            <div className="mi-tools">
              <button className="button" disabled={busy} onClick={() => visit(path, tab, ctx.workspace, !example)}>
                {example ? '返回我的数据' : '用示例体验'}
              </button>
              <select
                disabled={busy}
                aria-label="经营空间"
                value={ctx.workspace}
                onChange={(e) => visit(path, tab, e.target.value, example)}
              >
                {ctx.session.workspaces.map((x) => (
                  <option key={x.id} value={x.id}>
                    {x.name}
                  </option>
                ))}
              </select>
            </div>
          )
        }
      />
      <nav className="mi-tabs" aria-label={group.title}>
        {Object.entries(group.tabs).map(([key, name]) => (
          <button
            key={key}
            disabled={busy || !ctx}
            aria-current={tab === key ? 'page' : undefined}
            onClick={() => go(key)}
          >
            {name}
            {key === 'notices' && alerts > 0 && <b aria-label={alerts + ' 条未读'}>{alerts}</b>}
          </button>
        ))}
      </nav>
      {example && (
        <div className="mi-note">正在使用示例数据。这里的操作不会影响你的经营数据，也不会向外发送通知。</div>
      )}
      {error && (
        <div role="alert" className="mp-error">
          {error}{' '}
          <button className="text-button" onClick={() => setRetry((n) => n + 1)}>
            刷新数据
          </button>
        </div>
      )}
      {note && !error && (
        <div className="mi-saved" role="status">
          <Check size={16} />
          {note}
        </div>
      )}
      {s && ctx ? (
        <MarketContext.Provider value={{ s, ctx, busy, send, go, tab, warn }}>
          <fieldset disabled={busy} className="mi-work" key={tab + ctx.workspace + query}>
            {s.columns[tab] ? (
              <Analyze />
            ) : tab === 'bid' ? (
              <Bid />
            ) : tab === 'calendar' ? (
              <Calendar />
            ) : tab === 'profit' ? (
              <Profit />
            ) : tab === 'monitor' || tab === 'risk' ? (
              <Monitors />
            ) : tab === 'capture' ? (
              <Captures />
            ) : tab === 'dashboard' ? (
              <Board />
            ) : tab === 'alerts' ? (
              <Alerts />
            ) : tab === 'notices' ? (
              <Notices />
            ) : (
              <Reports />
            )}
          </fieldset>
        </MarketContext.Provider>
      ) : (
        !error && <p role="status">正在读取经营数据…</p>
      )}
    </section>
  );
}

const setups: Record<string, string[]> = {
  budget: ['广告组表现', '填写同一时期、同一币种的表现数据。消耗和成交额以元计。', '分配预算'],
  forecast: ['历史销量', '上传按天统计的销量，每个品类至少连续 28 天。日期格式为 2026-01-01。', '预测销量'],
  concepts: ['社交内容', '导入两个时期的帖子或评论，按日期比较热词提及次数。', '提取并保存热词'],
  reviews: ['竞品评论库', '可直接使用采集到的评论，或导入自己的评论文件。每条评论占一行。', '分析优点与痛点'],
  marketing: ['竞品推广数据', '填写同一时期的广告花费、合作达人数，以及各渠道带来的访问次数。', '生成营销简报'],
  supply: ['细分市场数据', '对比同一平台、同一时期的数据。至少填写两个细分市场。', '发现蓝海市场'],
  score: [
    '品类参考数据',
    '导入各品类的趋势、竞品和供应链数据，之后评估新品可直接复用。增长率填 15 代表增长 15%。',
    '评估新品',
  ],
  difference: [
    '产品改进案例库',
    '先在竞品评论中保存评价，再填写可参考的案例。痛点填一个关键词，如“漏水”。',
    '生成改进建议',
  ],
};
function Editor({ headers, rows, set }: { headers: string[]; rows: string[][]; set: (r: string[][]) => void }) {
  const { warn, tab, s } = useMarket();
  const [page, change] = useState(0);
  const file = useRef<HTMLInputElement>(null);
  const [name, rename] = useState('');
  const count = 6,
    first = Math.min(page, Math.floor((rows.length - 1) / count)) * count;
  const wide = ['concepts', 'reviews', 'difference'].includes(tab);
  const titles = setups[tab];
  async function upload(doc: File) {
    try {
      if (doc.size > 900000) throw new Error('请选择 900 KB 以内的 CSV 文件。');
      const parsed = readMarketCsv(
        new TextDecoder('utf-8', { fatal: true }).decode(await doc.arrayBuffer()),
        headers,
      );
      set(parsed);
      rename(doc.name);
      change(0);
      warn('');
    } catch (error) {
      warn(error instanceof TypeError ? '文件编码无法识别，请另存为 CSV UTF-8 后重新导入。' : detail(error));
    }
  }
  return (
    <>
      <Line title={titles[0]} help={titles[1]}>
        <div className="mi-tools">
          <input
            hidden
            ref={file}
            type="file"
            accept=".csv,text/csv"
            aria-label="上传 CSV"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void upload(f);
              e.target.value = '';
            }}
          />
          <button
            type="button"
            className="text-button"
            onClick={() => downloadFile(titles[0] + '模板.csv', '\uFEFF' + headers.join(',') + '\r\n')}
          >
            <Download size={15} />
            下载模板
          </button>
          <button type="button" className="button" onClick={() => file.current?.click()}>
            <Upload size={15} />
            导入 CSV
          </button>
        </div>
      </Line>
      {name && (
        <small>
          {name} · 已读取 {rows.length} 行{s.tables[tab]?.length ? '，完成分析后将替换该表的原有数据' : ''}
        </small>
      )}
      <div className={'mi-table mi-edit' + (wide ? ' wide' : '')}>
        <table>
          <thead>
            <tr>
              {headers.map((h) => (
                <th key={h}>{h}</th>
              ))}
              <th aria-label="移除" />
            </tr>
          </thead>
          <tbody>
            {rows.slice(first, first + count).map((row, i) => (
              <tr key={first + i}>
                {headers.map((h, j) => (
                  <td key={j}>
                    <input
                      aria-label={h + ' 第' + (first + i + 1) + '行'}
                      type={h === '日期' ? 'date' : 'text'}
                      placeholder={h}
                      value={row[j] || ''}
                      onChange={(e) =>
                        set(
                          rows.map((r, n) =>
                            n === first + i ? r.map((c, m) => (j === m ? e.target.value : c)) : r,
                          ),
                        )
                      }
                    />
                  </td>
                ))}
                <td>
                  <button
                    className="text-button"
                    type="button"
                    aria-label={'删除第' + (first + i + 1) + '行'}
                    onClick={() =>
                      set(rows.length > 1 ? rows.filter((_, n) => n !== first + i) : [headers.map(() => '')])
                    }
                  >
                    <Trash2 size={16} />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mi-row">
        <button
          type="button"
          className="text-button"
          onClick={() => {
            set([...rows, headers.map(() => '')]);
            change(Math.floor(rows.length / count));
          }}
        >
          <Plus size={16} />
          添加一行
        </button>
        {rows.length > count && (
          <div className="mi-tools">
            <button
              type="button"
              className="text-button"
              disabled={first === 0}
              onClick={() => change(first / count - 1)}
            >
              上一页
            </button>
            <small>
              {first + 1}–{Math.min(first + count, rows.length)} / {rows.length}
            </small>
            <button
              type="button"
              className="text-button"
              disabled={first + count >= rows.length}
              onClick={() => change(first / count + 1)}
            >
              下一页
            </button>
          </div>
        )}
      </div>
    </>
  );
}

function DetailsAPI({ bid = false }: { bid?: boolean }) {
  const { s, ctx } = useMarket();
  return (
    <details className="mi-api">
      <summary>第三方服务如何调用{bid ? '出价' : '预算分配'}接口</summary>
      <p>
        由后台服务发送 POST 请求，使用独立的接口令牌。
        {s.decisionReady ? '接口已启用。' : '管理员需先在 Dokploy 中设置 AIEC_MARKET_API_TOKEN。'}
      </p>
      <pre>
        {'POST ' + new URL('./api/market/', location.href).pathname +
          (bid ? 'bid' : 'budget') +
          '\nAuthorization: Bearer <服务令牌>\nContent-Type: application/json\n\n' +
          JSON.stringify(
            bid
              ? {
                  goal: '目标获客成本',
                  target: 60,
                  limit: 80,
                  click: 3,
                  conversion: 5,
                  value: 109,
                  floor: 12,
                  winning: 35,
                }
              : {
                  goal: '成交额',
                  total: 3000,
                  rows: [
                    ['通勤组', 560, 1200, 50, 6000],
                    ['运动组', 430, 920, 32, 3300],
                  ],
                },
            null,
            2,
          )}
      </pre>
      {bid && !s.example && (
        <p>
          已保存目标时，可将 goal、target、limit 三项替换为 workspace 字段，值为 {ctx.workspace}
          。每次计算自动读取这个空间的最新目标。
        </p>
      )}
      <p>
        {bid
          ? '每次竞价传入目标、目标值、最高出价、点击率和转化率（百分数）、客单价和竞价底价。winning 为预计赢标价，可省略。返回 cpm 和是否参与竞价。'
          : '每行依次填写广告组、消耗、点击量、转化量、成交额。返回 rows 中的第二列为建议预算。'}
      </p>
    </details>
  );
}
function Analyze() {
  const { s, tab, send, busy } = useMarket();
  const headers = s.columns[tab],
    initial = s.inputs[tab] || {};
  const [rows, edit] = useState<string[][]>(() =>
    s.tables[tab]?.length
      ? s.tables[tab].map((row) => row.map(String))
      : Array.from({ length: tab === 'supply' || tab === 'budget' ? 2 : 1 }, () => headers.map(() => '')),
  );
  const [changed, dirty] = useState(false);
  const [show, open] = useState(
    !s.tables[tab]?.length || !['forecast', 'score', 'difference', 'reviews'].includes(tab),
  );
  const selector = tab === 'difference' ? s.tables.reviews || [] : rows;
  const names = [
    ...new Set(selector.map((row) => String(row[tab === 'forecast' ? 1 : 0] || '').trim()).filter(Boolean)),
  ];
  const [selected, choose] = useState(String(initial.category || initial.brand || ''));
  const result = s.results[tab];
  const out = useRef<HTMLDivElement>(null);
  const cfg = setups[tab];
  const missing = tab === 'difference' && !names.length;
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onChange={() => dirty(true)}
        onSubmit={async (e) => {
          const payload = values(e);
          if (
            await send(
              tab,
              { ...payload, rows: rows.filter((row) => row.some((x) => x.trim())) },
              '已保存数据和分析结果',
            )
          ) {
            dirty(false);
            requestAnimationFrame(() => out.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }));
          }
        }}
      >
        {missing && (
          <div className="mi-note">
            还没有竞品评论。请先导入评论并完成分析。 <Jump to="reviews">去分析评论</Jump>
          </div>
        )}
        {show ? (
          <Editor
            key={result?.at}
            headers={headers}
            rows={rows}
            set={(r) => {
              dirty(true);
              edit(r);
            }}
          />
        ) : (
          <Line title={cfg[0]} help={'已保存 ' + rows.length + ' 条数据，可直接用于本次分析。'}>
            <button type="button" className="button" onClick={() => open(true)}>
              查看或更换数据
            </button>
          </Line>
        )}
        <div className="mi-fields">
          {tab === 'budget' && (
            <>
              <Field title="总预算（元）">
                <input
                  name="total"
                  type="number"
                  min=".01"
                  step=".01"
                  required
                  defaultValue={initial.total}
                  placeholder="例如 3000"
                />
              </Field>
              <Field title="优先提升">
                <select name="goal" defaultValue={initial.goal}>
                  {['成交额', '转化量', '点击量'].map((x) => (
                    <option key={x}>{x}</option>
                  ))}
                </select>
              </Field>
            </>
          )}
          {tab === 'score' && (
            <Field title="新品名称">
              <input required name="name" defaultValue={initial.name} placeholder="例如 轻量通勤杯" />
            </Field>
          )}
          {['forecast', 'score', 'reviews', 'difference'].includes(tab) && (
            <Field title={['reviews', 'difference'].includes(tab) ? '选择竞品' : '选择品类'}>
              <select
                required
                name={['reviews', 'difference'].includes(tab) ? 'brand' : 'category'}
                value={names.includes(selected) ? selected : names[0] || ''}
                onChange={(e) => choose(e.target.value)}
              >
                {!names.length && <option value="">请先填写数据</option>}
                {names.map((x) => (
                  <option key={x}>{x}</option>
                ))}
              </select>
            </Field>
          )}
          {tab === 'score' && (
            <Field title="预计售价（元）">
              <input
                name="price"
                required
                type="number"
                min=".01"
                step=".01"
                defaultValue={initial.price}
                placeholder="例如 109"
              />
            </Field>
          )}
          {tab === 'forecast' && (
            <Field title="预测周期">
              <select name="horizon" defaultValue={initial.horizon || 14}>
                {[7, 14, 30].map((d) => (
                  <option key={d} value={d}>
                    未来 {d} 天
                  </option>
                ))}
              </select>
            </Field>
          )}
          {tab === 'concepts' && (
            <>
              <Field title="近期至少提及（次）">
                <input
                  name="minimum"
                  type="number"
                  min="1"
                  max="100"
                  required
                  defaultValue={initial.minimum || 2}
                />
              </Field>
              <Field title="排除词（选填）">
                <input name="exclude" placeholder="多个词用逗号隔开" defaultValue={initial.exclude} />
              </Field>
            </>
          )}
        </div>
        <div className="mi-row">
          <small>
            {tab === 'forecast' ? (
              <>
                已启用 {s.events.filter((e) => e.enabled).length} 个事件 <Jump to="calendar">管理事件</Jump>
              </>
            ) : tab === 'difference' ? (
              <Jump to="reviews">查看竞品评论</Jump>
            ) : tab === 'reviews' ? (
              <Jump to="capture">查看竞品采集</Jump>
            ) : (
              '分析后自动保存到当前经营空间'
            )}
          </small>
          <button className="button primary" disabled={busy || missing}>
            {busy ? '正在分析…' : cfg[2]}
            <ArrowRight size={16} />
          </button>
        </div>
      </form>
      <div ref={out}>
        {result && (
          <>
            {changed && <div className="mi-note">输入已修改，以下为上次结果。</div>}
            <Output result={result} />
          </>
        )}
      </div>
      {tab === 'budget' && <DetailsAPI />}
    </>
  );
}

function Bid() {
  const { s, send } = useMarket(),
    v = s.inputs.bid || {};
  const [goal, set] = useState(String(v.goal || '目标获客成本'));
  const [changed, dirty] = useState(false);
  const defs = [
    ['target', goal === '目标获客成本' ? '目标获客成本（元）' : '目标投入产出比', '60'],
    ['limit', '最高千次展示出价（元）', '80'],
    ['click', '预计点击率（%）', '3'],
    ['conversion', '点击后转化率（%）', '5'],
    ['value', '客单价（元）', '109'],
    ['floor', '竞价底价（元）', '12'],
    ['winning', '预计赢标价（元，选填）', '35'],
  ];
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onChange={() => dirty(true)}
        onSubmit={async (e) => {
          if (await send('bid', values(e), '出价建议已更新')) dirty(false);
        }}
      >
        <Line title="设置竞价目标" help="每次按点击、转化机会和成本目标计算。这里只给出建议，不会发起扣费投放。" />
        <div className="mi-fields">
          <Field title="业务目标">
            <select name="goal" value={goal} onChange={(e) => set(e.target.value)}>
              <option>目标获客成本</option>
              <option>目标投入产出比</option>
            </select>
          </Field>
          {defs.map(([k, label, example]) => (
            <Field title={label} key={k === 'target' ? goal : k}>
              <input
                name={k}
                type="number"
                step="any"
                min="0"
                required={k !== 'winning'}
                max={k === 'click' || k === 'conversion' ? 100 : undefined}
                defaultValue={
                  k === 'target' && goal === '目标投入产出比' && v.goal !== goal
                    ? '3'
                    : (v[k] ?? (s.example ? example : ''))
                }
                placeholder={'例如 ' + example}
              />
            </Field>
          ))}
        </div>
        <div className="mi-end">
          <Action>保存目标并计算出价</Action>
        </div>
      </form>
      {s.results.bid && !changed && <Output result={s.results.bid} />}
      <DetailsAPI bid />
    </>
  );
}

function Profit() {
  const { s } = useMarket();
  const [cost, set] = useState(s.example ? ['109', '43', '8', '4', '5', '10'] : ['', '', '0', '0', '0', '0']);
  const data = pricing(cost);
  const peak = Math.max(1, ...(data?.options.map((o) => Math.abs(o.margin)) ?? []));
  return (
    <div className="mi-pair">
      <section className="mp-panel mi-stack">
        <Line title="单件成本与售价" help="填写金额和费率，结果随输入实时更新。" />
        <div className="mi-fields">
          {[
            '售价（元）',
            '进货成本（元）',
            '包装物流（元）',
            '其他成本（元）',
            '平台费率（%）',
            '推广费率（%）',
          ].map((h, i) => (
            <Field title={h} key={h}>
              <input
                type="number"
                min="0"
                step=".01"
                value={cost[i]}
                onChange={(e) => set(cost.map((v, n) => (n === i ? e.target.value : v)))}
                placeholder={i === 0 ? '例如 109' : '例如 43'}
              />
            </Field>
          ))}
        </div>
        <p>单件利润 = 售价 − 固定成本 − 售价 × 两项费率之和</p>
      </section>
      <section className="mp-panel mi-stack">
        <Line title="不同售价下的利润" />
        {data ? (
          <>
            <div className="mi-stats">
              <span>
                单件利润<b>¥{data.options[2].profit.toFixed(2)}</b>
              </span>
              <span>
                利润率<b>{data.options[2].margin.toFixed(1)}%</b>
              </span>
              <span>
                保本价<b>¥{data.breakEven.toFixed(2)}</b>
              </span>
            </div>
            <Rows
              headers={['售价（元）', '利润（元）', '利润率']}
              rows={data.options.map((x, i) => [
                i === 2 ? <strong>{x.price.toFixed(2)} · 当前</strong> : x.price.toFixed(2),
                x.profit.toFixed(2),
                <div className="mi-margin" style={{ color: x.margin < 0 ? '#b7473d' : '#008173' }}>
                  <span style={{ width: (Math.abs(x.margin) / peak) * 100 + '%' }} />
                  <b>{x.margin.toFixed(1)}%</b>
                </div>,
              ])}
            />
          </>
        ) : (
          <Empty>请填写售价和成本，最多两位小数。两项费率之和应低于 100%。</Empty>
        )}
      </section>
    </div>
  );
}

function Manage({ item, group }: { item: Item; group: string }) {
  const { send } = useMarket();
  const args = { group, id: item.id };
  return (
    <div className="mi-tools">
      <button
        type="button"
        className="text-button"
        onClick={() => send('toggle', args, item.enabled ? '已停用' : '已启用')}
      >
        {item.enabled ? '停用' : '启用'}
      </button>
      {!('builtin' in item) && (
        <button
          type="button"
          className="text-button"
          onClick={() => {
            if (confirm('确认删除「' + item.name + '」？')) void send('remove', args, '已删除');
          }}
        >
          删除
        </button>
      )}
    </div>
  );
}
function Calendar() {
  const { s, send } = useMarket();
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onSubmit={async (e) => {
          const f = e.currentTarget,
            p = values(e);
          if (await send('event', { ...p, repeat: p.repeat === 'on' }, '事件已添加，下次预测时生效。')) f.reset();
        }}
      >
        <Line title="添加节日或赛事" help="启用的事件会自动参与销量预测。连续多天的活动可按天添加。">
          <Jump to="forecast">去预测销量</Jump>
        </Line>
        <div className="mi-fields">
          <Field title="事件名称">
            <input name="name" required placeholder="例如 城市马拉松" />
          </Field>
          <Field title="日期">
            <input name="day" type="date" required />
          </Field>
          <label className="mi-check">
            <input type="checkbox" name="repeat" />
            每年重复
          </label>
          <Action>添加事件</Action>
        </div>
      </form>
      <section className="mp-panel">
        <Line title="事件日历" />
        <Rows
          headers={['事件', '日期', '来源', '状态', '操作']}
          rows={[...s.events]
            .sort((a, b) => a.day.slice(5).localeCompare(b.day.slice(5)))
            .map((e) => [
              e.name,
              e.repeat ? '每年 ' + e.day.slice(5) : e.day,
              e.builtin ? '内置' : '自定义',
              e.enabled ? '已启用' : '已停用',
              <Manage group="events" item={e} />,
            ])}
        />
      </section>
    </>
  );
}

function Monitors() {
  const { s, send, tab } = useMarket();
  const risk = tab === 'risk',
    group = risk ? 'feeds' : 'monitors';
  const [source, setSource] = useState(s.example ? 'example' : risk ? 'json' : 'html');
  const [fields, choose] = useState(['price']);
  const list = s[group];
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onSubmit={async (e) => {
          const f = e.currentTarget,
            p = values(e);
          if (
            await send(
              risk ? 'feed' : 'monitor',
              { ...p, interval: Number(p.interval), metrics: fields, source },
              '配置已保存，请查看下方首次检查结果。',
            )
          ) {
            f.reset();
            choose(['price']);
          }
        }}
      >
        <Line
          title={risk ? '添加风险资讯源' : '添加要跟踪的竞品'}
          help={
            risk
              ? '定时检查公开资讯标题，命中风险词后自动发送站内信。'
              : '保存后立即采集一次，后续由服务器按频率自动更新。'
          }
        >
          {risk ? <Jump to="notices">查看通知</Jump> : <Jump to="capture">查看采集结果</Jump>}
        </Line>
        <div className="mi-fields">
          <Field title={risk ? '资讯源名称' : '竞品名称'}>
            <input name="name" required placeholder={risk ? '例如 物流动态' : '例如 云朵轻量杯'} />
          </Field>
          {!s.example && (
            <Field title="数据来源">
              <select value={source} onChange={(e) => setSource(e.target.value)}>
                {risk ? (
                  <>
                    <option value="json">公开资讯 JSON</option>
                    <option value="rss">RSS 订阅</option>
                  </>
                ) : (
                  <>
                    <option value="html">商品链接</option>
                    <option value="shop">店铺 ID</option>
                    <option value="json">公开商品 JSON</option>
                  </>
                )}
              </select>
            </Field>
          )}
          <Field title="检查频率">
            <select name="interval" defaultValue="60">
              <option value="15">每 15 分钟</option>
              <option value="60">每小时</option>
              <option value="360">每 6 小时</option>
              <option value="1440">每天</option>
            </select>
          </Field>
        </div>
        {s.example ? (
          <p>示例模式使用内置的{risk ? '物流资讯' : '商品数据'}。返回我的数据可添加真实来源。</p>
        ) : (
          <>
            <Field title={source === 'shop' ? '店铺 ID' : source === 'html' ? '商品链接' : '公开数据地址'}>
              <input
                name="url"
                type={source === 'shop' ? 'text' : 'url'}
                required
                placeholder={source === 'shop' ? '填写平台的店铺编号' : 'https://…'}
              />
            </Field>
            <small>
              {source === 'shop'
                ? !s.shopReady
                  ? '管理员需先配置店铺数据接口，当前可直接使用公开商品链接。'
                  : '将从已配置的店铺接口读取数据。'
                : source === 'html'
                  ? '支持含结构化商品信息的公开 HTTPS 页面。需要登录或只通过脚本展示的数据无法读取。'
                  : source === 'rss'
                    ? '支持公开 RSS 订阅地址。'
                    : risk
                      ? 'JSON 格式为标题数组，或包含 title 字段的资讯列表。'
                      : '支持 price、sales、rank 和 reviews 字段。排名需提供对应的 keyword。'}
            </small>
          </>
        )}
        {risk ? (
          <Field title="风险关键词">
            <input
              required
              name="terms"
              placeholder="例如 台风，停运，延误"
              defaultValue={s.example ? '台风，停运，延误' : ''}
            />
          </Field>
        ) : (
          <div className="mi-tools">
            <b>监控指标</b>
            {['price', 'sales', 'rank'].map((k) => (
              <label className="mi-check" key={k}>
                <input
                  type="checkbox"
                  checked={fields.includes(k)}
                  onChange={(e) => choose(e.target.checked ? [...fields, k] : fields.filter((n) => n !== k))}
                />
                {metrics[k]}
              </label>
            ))}
            {fields.includes('rank') && (
              <input aria-label="监控关键词" name="keyword" required placeholder="输入要跟踪的关键词" />
            )}
          </div>
        )}
        <div className="mi-end">
          <Action>保存并立即检查</Action>
        </div>
      </form>
      {!!list.length && (
        <section className="mp-panel mi-stack">
          <Line title={risk ? '监控中的资讯源' : '竞品监控列表'} />
          {list.map((item) => (
            <div className="mi-record" key={item.id}>
              <div>
                <strong>{item.name}</strong>{' '}
                <small>{item.enabled ? '下次检查 ' + when(item.next) : '已停用'}</small>
                <p>
                  {item.metrics?.map((k) => metrics[k]).join('、') || item.terms?.join('、')} {item.keyword} · 每{' '}
                  {item.interval === 1440 ? '天' : item.interval + ' 分钟'}
                </p>
                {item.url && <small>{item.url}</small>}
                <p className={item.status.includes('失败') ? 'mi-red' : ''}>{item.status}</p>
              </div>
              <div className="mi-tools">
                <button className="button" onClick={() => send('collect', { group, id: item.id }, '检查已完成')}>
                  <RefreshCw size={14} />
                  立即检查
                </button>
                <Manage group={group} item={item} />
              </div>
            </div>
          ))}
        </section>
      )}
      {risk && s.risks.length > 0 && (
        <section className="mp-panel">
          <Line title="最近风险" />
          <Rows
            headers={['发现时间', '来源', '标题', '命中词']}
            rows={s.risks.map((x) => [when(x.at), x.name, x.title, x.words])}
          />
        </section>
      )}
    </>
  );
}
function Captures() {
  const { s, send } = useMarket();
  const [selected, set] = useState('');
  const rows = s.captures.filter((r) => !selected || r.name === selected);
  return (
    <section className="mp-panel mi-stack">
      <Line title="竞品采集记录" help="显示已成功读取的公开数据，缺失指标用横线表示。">
        <Jump to="monitor">管理竞品</Jump>
      </Line>
      {s.monitors.length > 0 && (
        <div className="mi-tools">
          <select aria-label="筛选竞品" value={selected} onChange={(e) => set(e.target.value)}>
            <option value="">所有竞品</option>
            {s.monitors.map((m) => (
              <option key={m.id}>{m.name}</option>
            ))}
          </select>
          {selected && (
            <button
              className="button"
              onClick={() =>
                send(
                  'collect',
                  { group: 'monitors', id: s.monitors.find((x) => x.name === selected)?.id },
                  '采集已执行',
                )
              }
            >
              <RefreshCw size={15} />
              立即采集
            </button>
          )}
        </div>
      )}
      {selected && <p>{s.monitors.find((x) => x.name === selected)?.status}</p>}
      {rows.length ? (
        <Rows
          key={selected}
          headers={['采集时间', '竞品', '价格', '销量', '关键词排名']}
          rows={rows.map((r) => [
            when(r.at),
            r.name,
            r.price != null ? r.price + ' ' + (r.currency || '') : null,
            r.sales,
            r.rank,
          ])}
        />
      ) : (
        <Empty>
          还没有采集到数据。<Jump to="monitor">添加竞品或检查来源</Jump>
        </Empty>
      )}
      <Jump to="reviews">分析已采集的评论</Jump>
    </section>
  );
}
function Board() {
  const { s, send } = useMarket();
  const [list, set] = useState(s.charts);
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onSubmit={(e) => {
          e.preventDefault();
          void send('dashboard', { charts: list }, '已保存看板');
        }}
      >
        <Line title="选择看板图表" help="勾选图表可预览，保存后用于生成报告。尚无数据或需要重新分析的项目将跳过。">
          <Action>保存看板</Action>
        </Line>
        <div className="mi-tools">
          {Object.entries(s.titles)
            .filter(([key]) => key !== 'bid')
            .map(([key, title]) => (
              <label className="mi-check" key={key}>
                <input
                  type="checkbox"
                  checked={list.includes(key)}
                  onChange={(e) => set(e.target.checked ? [...list, key] : list.filter((x) => x !== key))}
                />
                {title}
              </label>
            ))}
        </div>
      </form>
      <div className="mi-pair">
        {list.map((k) =>
          s.results[k] ? (
            <Output key={k} result={s.results[k]} compact />
          ) : (
            <section key={k} className="mp-panel">
              <h2>{s.titles[k]}</h2>
              <Empty>
                暂无数据 <Jump to={k === 'capture' ? 'monitor' : k}>去添加</Jump>
              </Empty>
            </section>
          ),
        )}
      </div>
    </>
  );
}

function SaveDoc({ doc }: { doc: Doc }) {
  const { ctx, s, warn } = useMarket();
  const [working, set] = useState('');
  const download = async (fmt: string) => {
    try {
      set(fmt);
      const response = await fetch(
        './__aiec' + root(ctx) + '/reports/' + doc.id + '/' + fmt + '?example=' + Number(s.example),
        { headers: { 'X-AIEC-Local': '1', Authorization: 'Bearer ' + ctx.session.token } },
      );
      if (!response.ok) throw new Error((await response.json()).detail);
      downloadFile(
        '市场洞察报告-' + doc.at.slice(0, 10) + '.' + fmt,
        await response.blob(),
        fmt === 'pdf' ? 'application/pdf' : 'text/markdown',
      );
    } catch (error) {
      warn(detail(error));
    } finally {
      set('');
    }
  };
  return (
    <div className="mi-tools">
      {['pdf', 'md'].map((fmt) => (
        <button className="button" disabled={!!working} key={fmt} onClick={() => download(fmt)}>
          <Download size={15} />
          {working === fmt ? '正在导出…' : fmt === 'pdf' ? '下载 PDF' : '下载 Markdown'}
        </button>
      ))}
    </div>
  );
}
function Reports() {
  const { s, send, tab } = useMarket();
  const [cycle, choose] = useState(s.plan?.cycle || '每周'),
    [id, select] = useState('');
  const doc = s.reports.find((d) => d.id === id) || s.reports[0];
  const plan = s.plan;
  return (
    <>
      {tab === 'reports' && (
        <form
          className="mp-panel mi-stack"
          onSubmit={(e) => {
            const p = values(e);
            void send(
              'schedule',
              { cycle, hour: Number(p.hour), day: Number(p.day || 1), enabled: p.enabled === 'on' },
              '报告周期已保存',
            );
          }}
        >
          <Line
            title="自动生成市场洞察报告"
            help="按北京时间汇总看板中最新的有效分析。数据已变更的项目需要重新分析后才能纳入报告。"
          >
            <Jump to="dashboard">选择图表</Jump>
          </Line>
          <div className="mi-fields">
            <Field title="报告周期">
              <select value={cycle} onChange={(e) => choose(e.target.value)}>
                <option>每日</option>
                <option>每周</option>
                <option>每月</option>
              </select>
            </Field>
            {cycle !== '每日' && (
              <Field title="生成日期">
                <select name="day" key={cycle} defaultValue={plan?.day || 1}>
                  {Array.from({ length: cycle === '每周' ? 7 : 31 }, (_, i) => (
                    <option key={i} value={i + 1}>
                      {cycle === '每周' ? '星期' + '一二三四五六日'[i] : i + 1 + ' 日'}
                    </option>
                  ))}
                </select>
              </Field>
            )}
            <Field title="生成时间">
              <select name="hour" defaultValue={plan?.hour ?? 9}>
                {Array.from({ length: 24 }, (_, i) => (
                  <option value={i} key={i}>
                    {String(i).padStart(2, '0') + ':00'}
                  </option>
                ))}
              </select>
            </Field>
            <label className="mi-check">
              <input type="checkbox" defaultChecked={plan?.enabled ?? true} name="enabled" />
              开启自动生成
            </label>
          </div>
          <div className="mi-row">
            <small>{plan?.enabled ? '下次生成 ' + when(plan.next) : '当前未开启自动生成'}</small>
            <Action>保存周期</Action>
          </div>
        </form>
      )}
      <section className="mp-panel mi-stack">
        <Line
          title={tab === 'export' ? '选择要导出的报告' : '市场洞察报告'}
          help={tab === 'export' ? 'PDF 保留固定排版，Markdown 方便编辑和复用。' : undefined}
        >
          <button
            className="button primary"
            onClick={async () => {
              if (await send('report', {}, '报告已生成')) select('');
            }}
          >
            <FileText size={16} />
            立即生成报告
          </button>
        </Line>
        {doc ? (
          <div className="mi-row">
            <select aria-label="选择报告" value={doc.id} onChange={(e) => select(e.target.value)}>
              {s.reports.map((d) => (
                <option key={d.id} value={d.id}>
                  {when(d.at)} · {d.automatic ? '自动' : '手动'}生成 · {d.sections.length} 项
                </option>
              ))}
            </select>
            <SaveDoc doc={doc} />
          </div>
        ) : (
          <Empty>
            还没有报告。先完成分析，再从看板生成。<Jump to="dashboard">查看数据看板</Jump>
          </Empty>
        )}
      </section>
      {doc?.sections.map((r, i) => (
        <Output key={doc.id + i} result={r} />
      ))}
    </>
  );
}

function Alerts() {
  const { s, send } = useMarket();
  const [metric, change] = useState('price'),
    [sms, toggle] = useState(false);
  const choices = s.monitors.filter((x) => x.metrics?.includes(metric));
  const f = s.results.forecast;
  return (
    <>
      <form
        className="mp-panel mi-stack"
        onSubmit={async (e) => {
          const p = values(e);
          if (sms && !confirm('启用后，满足条件时会向管理员配置的号码提交短信，可能产生费用。确认启用？')) return;
          if (
            await send(
              'rule',
              { ...p, metric, op: p.op || '>=', threshold: p.threshold || 0, sms },
              '规则已保存，已开始检测。',
            )
          )
            toggle(false);
        }}
      >
        <Line title="新建预警规则" help="条件首次满足时发出通知。数值恢复正常后，再次达到条件会重新通知。">
          <Jump to="notices">查看通知</Jump>
        </Line>
        <div className="mi-fields">
          <Field title="规则名称">
            <input name="name" required placeholder="例如 竞品降价" />
          </Field>
          <Field title="关注指标">
            <select value={metric} onChange={(e) => change(e.target.value)}>
              {Object.entries(metrics)
                .filter(([k]) => k !== 'rank')
                .map(([k, v]) => (
                  <option value={k} key={k}>
                    {v}
                  </option>
                ))}
            </select>
          </Field>
          {metric === 'risk' ? (
            <Field title="风险关键词">
              <input name="ref" required placeholder="例如 延误" />
            </Field>
          ) : (
            <Field title={metric === 'growth' ? '预测品类' : '竞品'}>
              <select name="ref" required>
                {metric === 'growth' ? (
                  f?.category ? (
                    <option>{f.category}</option>
                  ) : (
                    <option value="">请先预测销量</option>
                  )
                ) : choices.length ? (
                  choices.map((x) => (
                    <option key={x.id} value={x.id}>
                      {x.name}
                    </option>
                  ))
                ) : (
                  <option value="">请先添加竞品</option>
                )}
              </select>
            </Field>
          )}
          {metric !== 'risk' && (
            <>
              <Field title="条件">
                <select name="op">
                  <option value="<=">小于等于</option>
                  <option value=">=">大于等于</option>
                </select>
              </Field>
              <Field title="预警值">
                <input
                  type="number"
                  step="any"
                  name="threshold"
                  required
                  placeholder="填写阈值"
                  defaultValue={s.example ? '100' : ''}
                />
              </Field>
            </>
          )}
        </div>
        <div className="mi-tools">
          <label className="mi-check">
            <input type="checkbox" checked disabled />
            站内信
          </label>
          <label className="mi-check">
            <input
              type="checkbox"
              checked={sms}
              onChange={(e) => toggle(e.target.checked)}
              disabled={!s.smsReady}
            />
            短信
          </label>
          {!s.smsReady && <small>{s.example ? '示例不发送短信' : '短信通道未配置'}</small>}
        </div>
        <div className="mi-row">
          <Jump to={metric === 'growth' ? 'forecast' : metric === 'risk' ? 'risk' : 'monitor'}>
            {metric === 'growth' ? '去预测销量' : metric === 'risk' ? '管理资讯源' : '管理竞品'}
          </Jump>
          <Action>保存并开启预警</Action>
        </div>
      </form>
      {!!s.rules.length && (
        <section className="mp-panel mi-stack">
          <Line title="已配置的规则" />
          {s.rules.map((r) => (
            <div className="mi-record" key={r.id}>
              <div>
                <strong>{r.name}</strong> · {r.enabled ? '监控中' : '已停用'}
                <p>
                  {s.monitors.find((m) => m.id === r.ref)?.name || r.ref} · {metrics[r.metric]}{' '}
                  {r.metric !== 'risk' && r.op + ' ' + r.threshold} · 站内信{r.sms ? '和短信' : ''}
                </p>
              </div>
              <Manage item={r} group="rules" />
            </div>
          ))}
        </section>
      )}
    </>
  );
}
function Notices() {
  const { s, send } = useMarket();
  return (
    <section className="mp-panel mi-stack">
      <Line
        title="站内信与短信记录"
        help={
          s.smsReady
            ? '已配置短信服务，可在预警规则中勾选短信。'
            : '站内信已开启。短信需配置服务地址、令牌和接收号码。'
        }
      >
        <Jump to="alerts">配置预警规则</Jump>
      </Line>
      {s.notices.length ? (
        s.notices.map((n) => (
          <div className="mi-record" key={n.id}>
            <div>
              <h3>
                <Bell size={16} />
                {n.name}
                {!n.read && <span className="mi-badge">未读</span>}
              </h3>
              <p>{n.message}</p>
              <small>
                {when(n.at)} · 站内信已送达 · 短信{n.sms}
              </small>
            </div>
            {!n.read && (
              <button className="text-button" onClick={() => send('read', { id: n.id }, '已标为已读')}>
                标为已读
              </button>
            )}
          </div>
        ))
      ) : (
        <Empty>还没有警报，满足条件时会在这里通知你。</Empty>
      )}
    </section>
  );
}
