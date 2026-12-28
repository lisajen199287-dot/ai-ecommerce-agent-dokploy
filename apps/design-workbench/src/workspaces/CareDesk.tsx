import { useState, useEffect, useContext, createContext, useRef, type ReactNode, type FormEvent } from 'react';
import {
  Plus,
  ChevronLeft,
  ChevronRight,
  MessageSquare,
  Settings2,
  History as HistoryIcon,
  Image as ImageIcon,
  Mic,
  Send,
  Sparkles,
  Link2,
  Search,
  Check,
  Headphones,
  UserRound,
  Package,
  Paperclip,
} from 'lucide-react';

import { connect, type Context } from '../integration-service';
import { localRequest, command } from '../local-api';
import {
  careGroups,
  type Policy,
  stages,
  stamp,
  urgency,
  need,
  roles,
  preferred,
  pct,
  seconds,
  type Data,
  type Room,
  type Message,
  type Product,
  type Stats,
} from '../care';
import '../member.css';
import '../care.css';
type Payload = Record<string, unknown>;
type Result = { id?: string; secret?: string; product?: string };
const storage = (id: string, d: boolean) => 'care-' + id + '-' + Number(d);
const base = (ctx: Context) => '/local/workspaces/' + ctx.workspace + '/care';
const err = (e: unknown) => (e instanceof Error ? e.message : '操作未完成，请重试。');
const values = (e: FormEvent<HTMLFormElement>) => {
  e.preventDefault();
  return Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
};
type Drafts = Map<string, { text: string; latest?: string }>;
type Ctx = {
  drafts: Drafts;
  ctx: Context;
  demo: boolean;
  data: Data;

  page: number;
  setPage: (v: number) => void;
  choose: (id: string, p?: number, mark?: string) => void;
  go: (k: string) => void;
  save: (action: string, p?: Payload, msg?: string) => Promise<Result | null>;
  warn: (s: string) => void;
  busy: boolean;
  panel: (name: string) => void;
  mark: string;
  openInvite: () => void;
};
const Desk = createContext<Ctx>(null!);
const useDesk = () => useContext(Desk);
function Line({ title, help, children }: { title: string; help?: string; children?: ReactNode }) {
  return (
    <div className="cs-line">
      <div>
        <h2>{title}</h2>
        {help && <p>{help}</p>}
      </div>
      {children}
    </div>
  );
}
function Empty({ children }: { children: ReactNode }) {
  return <div className="cs-empty">{children}</div>;
}
function Tag({ children, tone = '' }: { children: ReactNode; tone?: string }) {
  return <span className={'cs-tag ' + tone}>{children}</span>;
}
function Pager({
  page,
  count,
  size,
  set,
}: {
  page: number;
  count: number;
  size: number;
  set: (page: number) => void;
}) {
  return count > size ? (
    <div className="cs-pager">
      <button type="button" className="text-button" disabled={!page} onClick={() => set(page - 1)}>
        <ChevronLeft size={15} />
        上一页
      </button>
      <small>
        {page + 1} / {Math.ceil(count / size)}
      </small>
      <button
        type="button"
        className="text-button"
        disabled={(page + 1) * size >= count}
        onClick={() => set(page + 1)}
      >
        下一页
        <ChevronRight size={15} />
      </button>
    </div>
  ) : null;
}
function Slots({ items }: { items: Record<string, string> }) {
  return (
    <div className="cs-tools">
      {Object.entries(items).map(([k, v]) => (
        <span key={k} className="cs-slot">
          {k} <b>{v}</b>
        </span>
      ))}
      {!Object.keys(items).length && <small>还没有提到具体条件</small>}
    </div>
  );
}
function Attach({ id, voice }: { id: string; voice?: boolean }) {
  const { ctx, demo } = useDesk();
  const [src, set] = useState('');
  useEffect(() => {
    let live = true;
    set('');
    localRequest<{ src: string }>(base(ctx) + '/media/' + id + '?demo=' + Number(demo), ctx.session.token)
      .then((x) => {
        if (live) set(x.src);
      })
      .catch(() => {
        if (live) set('error');
      });
    return () => {
      live = false;
    };
  }, [id, ctx, demo]);
  if (!src || src === 'error') return <small>{src ? '附件读取失败' : '正在读取附件…'}</small>;
  return voice ? (
    <audio controls src={src} />
  ) : (
    <a download="客服图片.jpg" href={src} title="下载图片">
      <img alt="商品图片" src={src} />
    </a>
  );
}
function blobData(file: Blob) {
  return new Promise<string>((resolve, reject) => {
    if (!file.size || file.size > 3145728) {
      reject(new Error('请选择 3 MB 以内的文件。'));
      return;
    }
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(new Error('无法读取文件。'));
    reader.readAsDataURL(file);
  });
}
function Modal({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const node = ref.current!;
    node.showModal();
    return () => node.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-label={title}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      className="cs-dialog"
    >
      <Line title={title}>
        <button form="" type="button" className="text-button" onClick={close}>
          关闭
        </button>
      </Line>
      {children}
    </dialog>
  );
}
import { account } from '../identity';
export default function CareDesk({ path, params }: { path: string; params: URLSearchParams }) {
  const requested = params.get('workspace') || '';
  const cached = useRef<Context | undefined>(undefined);
  const demo = params.get('demo') === '1';
  const [ctx, set] = useState<Context>();
  const [error, warn] = useState('');
  const [attempt, retry] = useState(0);
  useEffect(() => {
    let live = true;
    warn('');
    set(undefined);
    if (cached.current && cached.current.workspace === (requested || sessionStorage.getItem('care-space'))) {
      set(cached.current);
      return;
    }
    connect(requested || sessionStorage.getItem('care-space') || '')
      .then((c) => {
        if (live) {
          if (params.get('workspace') && requested !== c.workspace) throw Error('该经营空间无法访问。');
          cached.current = c;
          sessionStorage.setItem('care-space', c.workspace);
          set(c);
        }
      })
      .catch((e) => {
        if (live) warn(err(e));
      });
    return () => {
      live = false;
    };
  }, [requested, attempt]);
  if (error)
    return (
      <div role="alert">
        {error}{' '}
        <button className="button" onClick={() => retry((x) => x + 1)}>
          重新连接
        </button>
      </div>
    );
  if (!ctx || (params.has('workspace') && ctx.workspace !== requested))
    return <p role="status">正在连接客服工作台…</p>;
  return (
    <Workspace
      key={storage(ctx.workspace, demo)}
      ctx={ctx}
      demo={demo}
      path={path}
      initial={params.get('panel') || ''}
    />
  );
}
function Workspace({ ctx, demo, path, initial }: { ctx: Context; demo: boolean; path: string; initial: string }) {
  const group = careGroups[path];
  const key = storage(ctx.workspace, demo);
  const [data, setData] = useState<Data>(),
    [cid, select] = useState(() => sessionStorage.getItem(key) || '');
  const [page, setPage] = useState(0),
    [mark, setMark] = useState('');
  const [status, filter] = useState('all'),
    [search, query] = useState(''),
    [offset, skip] = useState(0);
  const [hist, setHist] = useState({ term: '', start: '', end: '', scope: '0', hpage: 0 }),
    [days, period] = useState(0);
  const [error, warn] = useState(''),
    [note, say] = useState(''),
    [busy, setBusy] = useState(false);
  const [modal, panel] = useState(''),
    [url, link] = useState(''),
    [refresh, reload] = useState(0);
  const drafts = useRef<Drafts>(new Map());
  const sequence = useRef(0),
    posting = useRef(false),
    live = useRef(true);
  const params = new URLSearchParams({
    cid,
    focus: modal === 'history' ? 'history' : path === '/support/analytics' ? 'service' : 'chat',
    search,
    status,
    offset: String(offset),
    page: String(page),
    days: String(days),
    ...hist,
    hpage: String(hist.hpage),
    demo: String(Number(demo)),
  });
  const api = base(ctx) + '?' + params;
  const r = data?.room;
  const focused = path === '/support/analytics';
  const current = useRef('');
  current.current = api;
  function go(to: string) {
    panel('');
    link('');
    if (to === 'chat') {
      if (focused) location.hash = '/support/inbox' + (demo ? '?demo=1' : '');
    } else if (to === 'catalog') panel('catalog');
    else location.hash = '/support/analytics' + (demo ? '?demo=1' : '');
  }
  function choose(id: string, n = 0, hit = '') {
    sequence.current++;
    select(id);
    setPage(n);
    setMark(hit);
    warn('');
    say('');
    if (id) sessionStorage.setItem(key, id);
    else sessionStorage.removeItem(key);
  }
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      sequence.current++;
    };
  }, []);
  useEffect(() => {
    say('');
    warn('');
    panel(initial === 'catalog' || initial === 'history' ? initial : '');
    link('');
  }, [path, initial]);
  useEffect(() => {
    if (!note) return;
    const id = setTimeout(() => say(''), 3200);
    return () => clearTimeout(id);
  }, [note]);
  useEffect(() => {
    let done = false,
      pending = false;
    async function read(quiet = false) {
      if (posting.current || pending || (quiet && document.hidden)) return;
      const v = ++sequence.current;
      pending = true;
      try {
        const next = await localRequest<Data>(api, ctx.session.token);
        if (done || sequence.current !== v || api !== current.current) return;
        setData(next);
        if (!cid && next.room && !focused) {
          sessionStorage.setItem(key, next.room.id);
          select(next.room.id);
        }
      } catch (e) {
        if (!done && sequence.current === v) {
          if (cid && (e as { status?: number }).status === 404) {
            choose('');
            return;
          }
          warn(err(e));
        }
      } finally {
        pending = false;
      }
    }
    void read();
    const timer = setInterval(() => void read(true), focused ? 15500 : 2800);
    return () => {
      done = true;
      clearInterval(timer);
    };
  }, [api, refresh]);
  async function save(action: string, input: Payload = {}, msg = '已保存') {
    if (posting.current || !data) return null;
    posting.current = true;
    setBusy(true);
    warn('');
    say('');
    sequence.current++;
    const origin = location.hash;
    try {
      const out = await command<Result>(
        base(ctx) + '/' + action + '?demo=' + Number(demo),
        ctx.session.token,
        { id: r?.id, rev: r?.rev, input },
        'POST',
        crypto.randomUUID(),
      );
      if (!live.current || origin !== location.hash) return null;
      if (r && ['close', 'transfer', 'answer'].includes(action)) drafts.current.delete(r.id);
      if (action === 'create' && out.id) {
        query('');
        filter('all');
        skip(0);
        choose(out.id);
        go('chat');
      }
      if (['answer', 'customer', 'transfer', 'accept', 'close', 'reopen'].includes(action)) {
        setPage(0);
        setMark('');
      }
      if (action !== 'invite') say(msg);
      return out;
    } catch (e) {
      if (live.current) warn(err(e));
      return null;
    } finally {
      posting.current = false;
      if (live.current) {
        setBusy(false);
        reload((n) => n + 1);
      }
    }
  }
  async function openInvite() {
    if (!confirm('生成一个仅能查看这段会话的顾客链接，有效期 7 天。再次生成将使之前的链接失效。确认生成？'))
      return;
    const result = await save('invite');
    if (result?.secret) {
      link(new URL('./care.html#' + result.secret, location.href).href);
      panel('invite');
    }
  }
  function resetList() {
    choose('');
    skip(0);
  }
  return (
    <section className="mp cs">
      <div className="cs-line cs-top">
        <div className="cs-tools">
          <h1>{group.title}</h1>
          {demo && <Tag tone="warm">示例</Tag>}
          {data && !focused && data.policy.draft && <Tag>{demo ? '模拟拟稿' : '自动拟稿已开'}</Tag>}
        </div>
        <div className="cs-tools">
          {!focused && (
            <>
              <button disabled={!data || busy} className="text-button" onClick={() => panel('history')}>
                <HistoryIcon size={16} />
                历史记录
              </button>
              <button disabled={!data || busy} className="text-button" onClick={() => panel('catalog')}>
                <Package size={16} />
                商品库
              </button>
              {account?.role !== 'support' && (
                <button disabled={!data || busy} className="button" onClick={() => panel('settings')}>
                  <Settings2 size={15} />
                  接待设置
                </button>
              )}
            </>
          )}
          {focused && (
            <button className="button" onClick={() => go('chat')}>
              返回接待
            </button>
          )}
          <button
            disabled={busy}
            className="button"
            onClick={() => (location.hash = path + (demo ? '' : '?demo=1'))}
          >
            {demo ? '退出示例' : '体验示例'}
          </button>
          <select
            aria-label="经营空间"
            disabled={busy}
            value={ctx.workspace}
            onChange={(e) => {
              sessionStorage.setItem('care-space', e.target.value);
              location.hash = path + '?workspace=' + e.target.value + (demo ? '&demo=1' : '');
            }}
          >
            {ctx.session.workspaces.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </select>
        </div>
      </div>
      {note && !modal && (
        <div className="cs-flash" role="status">
          <Check size={16} />
          {note}
        </div>
      )}
      {error && !modal && (
        <div role="alert" className="cs-error">
          {error}{' '}
          <button
            className="text-button"
            onClick={() => {
              warn('');
              reload((n) => n + 1);
            }}
          >
            刷新
          </button>
        </div>
      )}
      {!data ? (
        <p role="status">正在读取会话…</p>
      ) : (
        <Desk.Provider
          value={{
            drafts: drafts.current,
            ctx,
            demo,
            data,
            page,
            setPage,
            choose,
            go,
            save,
            warn,
            busy,
            panel,
            mark,
            openInvite,
          }}
        >
          <fieldset className="cs-body" disabled={busy}>
            {focused ? (
              <section className="cs-stack">
                {data.stats ? (
                  <StatsView s={data.stats} days={days} period={period} />
                ) : (
                  <p role="status">正在读取统计…</p>
                )}
              </section>
            ) : (
              <div className="cs-layout">
                <aside className="cs-box cs-list">
                  <div className="cs-line">
                    <h2>
                      顾客 <small>{data.total}</small>
                    </h2>
                    <button className="text-button" onClick={() => panel('create')}>
                      <Plus size={16} />
                      新建会话
                    </button>
                  </div>
                  <div className="cs-filters">
                    <label>
                      <Search size={15} />
                      <input
                        value={search}
                        aria-label="搜索顾客"
                        placeholder="搜索顾客"
                        maxLength={80}
                        onChange={(e) => {
                          query(e.target.value);
                          resetList();
                        }}
                      />
                    </label>
                    <select
                      aria-label="会话筛选"
                      value={status}
                      onChange={(e) => {
                        filter(e.target.value);
                        resetList();
                      }}
                    >
                      <option value="all">全部</option>
                      <option value="waiting">待回复</option>
                      <option value="pending">待接入</option>
                      <option value="human">人工服务</option>
                      <option value="high">高意向</option>
                      <option value="closed">已结束</option>
                    </select>
                  </div>
                  <div className="cs-people">
                    {data.rooms.map((item) => (
                      <button key={item.id} aria-pressed={item.id === r?.id} onClick={() => choose(item.id)}>
                        <span className="cs-line">
                          <strong>
                            <span className="cs-avatar" aria-hidden="true">
                              {Array.from(item.name)[0]}
                            </span>
                            {item.name}
                          </strong>
                          <Tag
                            tone={
                              item.state.ownership === 'transfer_requested' ? 'hot' : item.waiting ? 'warm' : ''
                            }
                          >
                            {urgency(item.state, item.high, item.waiting)}
                          </Tag>
                        </span>
                        <span className="cs-last">{item.last}</span>
                        <small>{stamp(item.at)}</small>
                      </button>
                    ))}
                    {!data.rooms.length && (
                      <Empty>{status === 'all' && !search ? '暂无会话' : '没有符合条件的会话'}</Empty>
                    )}
                  </div>
                  <Pager
                    count={data.total}
                    size={20}
                    page={offset}
                    set={(n) => {
                      skip(n);
                      choose('');
                    }}
                  />
                </aside>
                <div className="cs-stack">
                  {cid && r?.id !== cid ? (
                    <Empty>正在读取会话…</Empty>
                  ) : r ? (
                    <Conversation key={r.id} r={r} />
                  ) : (
                    <section className="cs-box cs-start">
                      <MessageSquare size={35} />
                      <h2>{status === 'all' && !search ? '开始接待第一位顾客' : '未找到会话'}</h2>
                      {!demo && !search && status === 'all' ? (
                        <>
                          <p>新建会话后，复制顾客链接发给对方，就能在这里收发消息。也可以先用示例练习接待。</p>
                          <div className="cs-tools">
                            <button className="button primary" onClick={() => panel('create')}>
                              新建会话
                            </button>
                            <button className="button" onClick={() => (location.hash = '/support/inbox?demo=1')}>
                              体验示例
                            </button>
                          </div>{' '}
                        </>
                      ) : (
                        <button
                          className="button"
                          onClick={() => {
                            query('');
                            filter('all');
                            resetList();
                          }}
                        >
                          查看全部会话
                        </button>
                      )}
                    </section>
                  )}
                </div>
              </div>
            )}
          </fieldset>
          {modal && (
            <Modal
              title={
                (
                  {
                    create: '新建会话',
                    profile: '顾客资料',
                    invite: '顾客专属链接',
                    close: '结束会话',
                    history: '历史记录',
                    catalog: '商品库',
                    settings: '接待设置',
                    detail: '会话详情',
                  } as Record<string, string>
                )[modal] || '转交人工客服'
              }
              close={() => {
                panel('');
                warn('');
                link('');
              }}
            >
              {error && (
                <div className="cs-error" role="alert">
                  {error}
                </div>
              )}
              {modal === 'settings' ? (
                <ReceptionSettings />
              ) : modal === 'detail' ? (
                <Detail />
              ) : modal === 'catalog' ? (
                <Catalog />
              ) : modal === 'history' ? (
                <History filters={hist} set={setHist} />
              ) : modal === 'invite' ? (
                <div className="cs-stack">
                  <p>仅交给当前顾客。持有链接的人可查看此会话、发送消息并评价回复。7 天后失效。</p>
                  <input aria-label="专属链接" readOnly value={url} onFocus={(e) => e.currentTarget.select()} />
                  <div className="cs-tools">
                    <a className="button" href={url} target="_blank" rel="noreferrer">
                      打开顾客端
                    </a>
                    <button
                      className="button primary"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(url);
                          say('链接已复制');
                        } catch {
                          warn('请选中上方链接复制。');
                        }
                      }}
                    >
                      复制链接
                    </button>
                    {note && <small>{note}</small>}
                  </div>
                </div>
              ) : (
                <RoomForm kind={modal} />
              )}
            </Modal>
          )}
        </Desk.Provider>
      )}
    </section>
  );
}

function RoomForm({ kind }: { kind: string }) {
  const { data, save, busy, panel, demo } = useDesk();
  const r = data.room;
  const current = kind === 'create' ? null : r;
  const closing = kind === 'close';
  return (
    <form
      className="cs-stack"
      onSubmit={async (e) => {
        const p = values(e);
        const saved = await save(
          kind,
          closing ? { resolved: p.resolved === 'yes', correct: p.correct === 'yes' } : p,
          kind === 'create'
            ? '会话已创建'
            : kind === 'transfer'
              ? '已转入待接入队列'
              : closing
                ? '会话已结束'
                : '资料已更新',
        );
        if (saved) panel('');
      }}
    >
      {kind === 'transfer' ? (
        <>
          <p>将同步顾客原话、已知条件和之前的回复。转接后请在待接入队列中接单。</p>
          <label>
            交接说明
            <textarea
              name="note"
              required
              maxLength={360}
              defaultValue={r?.insight ? need(r.insight).slice(0, 295) + ' ' + r.insight.reasons[0] : ''}
            />
          </label>
        </>
      ) : closing ? (
        <>
          <label>
            顾客的问题解决了吗？
            <select required name="resolved" defaultValue="">
              <option value="" disabled>
                请选择
              </option>
              <option value="yes">已解决</option>
              <option value="no">未解决</option>
            </select>
          </label>
          {r?.transfer && (
            <label>
              回顾这次服务，转人工是否必要？
              <select name="correct" required defaultValue="">
                <option value="" disabled>
                  请选择
                </option>
                <option value="yes">需要人工处理</option>
                <option value="no">无需转人工</option>
              </select>
            </label>
          )}
        </>
      ) : (
        <>
          <label>
            顾客昵称
            <input name="name" required maxLength={40} defaultValue={current?.name} placeholder="例如 小林" />
          </label>
          <label>
            偏好与过往需求（选填）
            <input
              name="preference"
              maxLength={180}
              defaultValue={current?.preference}
              placeholder="例如 喜欢蓝色、经常跑步"
            />
          </label>
          <label>
            偏好的回复形式
            <select name="form" defaultValue={current?.form || '自动'}>
              {['自动', '文字', '图片', '语音'].map((x) => (
                <option key={x}>{x}</option>
              ))}
            </select>
          </label>
          {kind === 'create' && demo && (
            <label>
              模拟顾客的第一句话
              <textarea name="text" maxLength={1200} placeholder="例如 帮我推荐一款通勤保温杯" />
            </label>
          )}
          {kind === 'create' && !demo && <p>创建后点「顾客链接」，将专属聊天地址交给对方。</p>}
        </>
      )}
      <button disabled={busy} className="button primary">
        {kind === 'create' ? '创建会话' : kind === 'transfer' ? '确认转人工' : closing ? '确认结束' : '保存资料'}
      </button>
    </form>
  );
}
function ReceptionSettings() {
  const { data, save, panel, demo, busy } = useDesk();
  const [config, set] = useState(() => data.policy);
  const patch = (next: Partial<Policy>) => set((c) => ({ ...c, ...next }));
  const [ok, consent] = useState(false);
  const confirm = !demo && (config.draft || config.automatic);
  return (
    <form
      className="cs-stack cs-config"
      onSubmit={async (e) => {
        e.preventDefault();
        if (
          await save(
            'settings',
            { ...config, confirmed: ok },
            demo ? '已更新示例接待设置' : '已保存接待设置，收到新消息时生效',
          )
        )
          panel('');
      }}
    >
      <p>
        {demo
          ? '仅影响示例会话。拟稿采用本地建议，不调用付费服务。'
          : '当前经营空间收到新消息时生效。人工接入后，自动处理停止。'}
      </p>
      <div className="cs-stack">
        <label className="cs-toggle">
          <input
            type="checkbox"
            checked={config.draft}
            disabled={!data.model && !demo && !config.draft}
            onChange={(e) => {
              patch({ draft: e.target.checked });
              consent(false);
            }}
          />{' '}
          {demo ? '自动准备示例草稿' : '收到新消息后，AI 自动拟回复'}
        </label>
        <small>
          {!demo && !data.model
            ? '请先在服务器配置文字服务。'
            : '草稿由客服确认后发送。关闭后可在会话中按需拟稿。'}
        </small>
        {!demo && (
          <label>
            店铺答复要求（选填）
            <textarea
              value={config.notes}
              maxLength={600}
              placeholder="例如 先确认收货地区，未核实前不承诺到货日期。"
              onChange={(e) => patch({ notes: e.target.value })}
            />
          </label>
        )}
      </div>
      <div className="cs-stack cs-record">
        <h3>哪些会话直接转人工？</h3>
        <small>勾选后符合条件的消息直接进入「待接入」，顾客明确拒绝转接时除外。</small>
        {Object.entries({
          requested: '顾客主动要求人工',
          distress: '顾客不满、重复追问或问题复杂',
          sale: '顾客有明确下单意愿',
        }).map(([key, label]) => (
          <label key={key} className="cs-toggle">
            <input
              type="checkbox"
              checked={config.routes.includes(key)}
              onChange={(e) =>
                patch({
                  routes: e.target.checked ? [...config.routes, key] : config.routes.filter((x) => x !== key),
                })
              }
            />
            {label}
          </label>
        ))}
      </div>
      <div className="cs-stack cs-record">
        <Line title="常见问答">
          <button
            type="button"
            className="text-button"
            disabled={config.faq.length >= 30}
            onClick={() => patch({ faq: [...config.faq, { question: '', answer: '' }] })}
          >
            <Plus size={15} />
            添加问答
          </button>
        </Line>
        <label className="cs-toggle">
          <input
            type="checkbox"
            checked={config.automatic}
            onChange={(e) => {
              patch({ automatic: e.target.checked });
              consent(false);
            }}
          />
          问题完全匹配时，自动发送已保存的答复
        </label>
        <small>
          只忽略首尾空白、末尾句号问号感叹号和英文大小写。遇到投诉、重复追问或需要人工时不自动发送。所有答复也可以在聊天时手动选用。
        </small>
        {config.faq.map((f, i) => (
          <div className="cs-faqrow" key={i}>
            <label>
              顾客问题
              <input
                maxLength={100}
                placeholder="例如 保温杯多少钱"
                required
                value={f.question}
                onChange={(e) =>
                  patch({ faq: config.faq.map((x, j) => (j === i ? { ...x, question: e.target.value } : x)) })
                }
              />
            </label>
            <label>
              店铺答复
              <textarea
                required
                maxLength={500}
                value={f.answer}
                placeholder="填写可以原样发给顾客的答复"
                onChange={(e) => {
                  patch({ faq: config.faq.map((x, j) => (j === i ? { ...x, answer: e.target.value } : x)) });
                  consent(false);
                }}
              />
            </label>
            <button
              type="button"
              className="text-button"
              onClick={() => patch({ faq: config.faq.filter((_, j) => j !== i) })}
            >
              移除
            </button>
          </div>
        ))}
      </div>
      {confirm && (
        <div className="cs-notice">
          {config.draft && (
            <p>
              即使关闭页面，也会将最近 12
              条消息中的对话文字、情绪和反馈、偏好、已知需求、商品资料及店铺答复要求和问答发给文字服务，消耗额度。过去
              24 小时内，每段会话最多 30 次，本空间最多 300 次。
            </p>
          )}
          <label className="cs-toggle">
            <input type="checkbox" required checked={ok} onChange={(e) => consent(e.target.checked)} />
            我确认开启{config.draft ? '自动付费拟稿' : ''}
            {config.draft && config.automatic ? '和' : ''}
            {config.automatic ? '常见问答自动发送' : ''}
          </label>
        </div>
      )}
      <button className="button primary" disabled={busy || (confirm && !ok)}>
        保存设置
      </button>
    </form>
  );
}
function Conversation({ r }: { r: Room }) {
  const { panel, save, openInvite } = useDesk();
  const { state, insight: a, transfer: t } = r;
  const closed = state.lifecycle === 'closed',
    pending = state.ownership === 'transfer_requested',
    human = state.ownership === 'human';
  const urgent = a?.when === '立即转人工' && !human && !pending && !closed;
  const lead = r.poor
    ? '上一条回复没帮到顾客，建议换个处理方式。'
    : urgent
      ? a.human === 'affirmed'
        ? '顾客要求人工接待。'
        : '顾客情绪或问题需要尽快处理。'
      : a?.high
        ? '顾客准备下单，建议优先跟进。'
        : null;
  return (
    <section className="cs-box cs-chat">
      <header className="cs-line cs-roomtitle">
        <div className="cs-tools">
          <button className="cs-name" onClick={() => panel('profile')} title="查看或修改顾客资料">
            {r.name} <UserRound size={14} />
          </button>
          <Tag tone={pending ? 'hot' : ''}>
            {closed
              ? r.resolved
                ? '已解决'
                : '未解决'
              : pending
                ? '待接入'
                : human
                  ? '人工 · ' + t?.agent
                  : stages[state.lifecycle]}
          </Tag>
        </div>
        <div className="cs-tools">
          {!closed && (
            <button className="text-button" onClick={openInvite}>
              <Link2 size={15} />
              顾客链接
            </button>
          )}
          {!closed && !pending && !human && a && (
            <button className={urgent ? 'button primary' : 'text-button'} onClick={() => panel('transfer')}>
              <Headphones size={15} />
              转人工
            </button>
          )}
          {closed ? (
            <button className="button" onClick={() => save('reopen', {}, '会话已重新打开')}>
              重新打开
            </button>
          ) : (
            !pending &&
            state.lifecycle !== 'new' && (
              <button className="text-button" onClick={() => panel('close')}>
                结束会话
              </button>
            )
          )}
        </div>
      </header>
      {a && (
        <div className={'cs-brief ' + (urgent || pending ? 'urgent' : '')}>
          <div>
            {lead && !closed && !pending && !human && <b>{lead}</b>}
            {pending && <b>等待人工接入 · </b>}
            {pending ? t?.note : need(a)}
          </div>
          <button type="button" className="text-button" onClick={() => panel('detail')}>
            会话详情 <ChevronRight size={14} />
          </button>
        </div>
      )}
      <Transcript r={r} />
      {pending && !closed && (
        <form
          className="cs-line cs-accept"
          onSubmit={async (e) => {
            const p = values(e);
            await save('accept', p, '已接入，可继续回复顾客');
          }}
        >
          <div>
            <strong>接入后继续回复</strong>
            <p>交接说明仅客服可见，顾客的新消息会显示在上方。</p>
          </div>
          <div className="cs-tools">
            <input name="agent" aria-label="接待客服姓名" maxLength={32} required placeholder="你的客服姓名" />
            <button className="button primary">接入会话</button>
          </div>
        </form>
      )}
      {!closed && !pending && <Composer r={r} />}
      {closed && (
        <div className="cs-line cs-accept">
          <strong>会话已结束</strong>
          <button className="text-button" onClick={() => panel('detail')}>
            查看处理经过
          </button>
        </div>
      )}
    </section>
  );
}

function Detail() {
  const { data, panel, page, setPage } = useDesk();
  const r = data.room!,
    a = r.insight,
    t = r.transfer;
  if (!a) return <Empty>收到新消息后再查看。</Empty>;
  return (
    <div className="cs-stack">
      <Line title={r.name} help={r.preference || '未填写顾客偏好'}>
        <button className="text-button" onClick={() => panel('profile')}>
          编辑顾客资料
        </button>
      </Line>
      <div>
        <h3>{need(a)}</h3>
        <p>{a.source === 'AI 分析' ? 'AI 根据最近的对话整理' : '根据本地规则整理'}，请结合顾客原话核对。</p>
      </div>
      <Slots items={a.slots} />
      {t ? (
        <div className="cs-record">
          <strong>{t.agent ? '接待客服 · ' + t.agent : '等待人工接入'}</strong>
          <p>{t.note}</p>
          <p>转接时顾客说「{t.need}」</p>
        </div>
      ) : (
        r.waiting && (
          <div>
            <strong>{a.when}</strong>
            <p>{a.reasons.join('，')}。</p>
          </div>
        )
      )}
      <section className="cs-stack cs-record">
        <h3>顾客需求与情绪变化</h3>
        {data.posts
          .filter((m) => m.analysis)
          .map((m) => (
            <div key={m.id}>
              <div className="cs-tools">
                <small>{stamp(m.at)}</small>
                <Tag>{m.analysis!.intent}</Tag>
                <Tag tone={['不满', '愤怒'].includes(m.analysis!.mood) ? 'hot' : ''}>{m.analysis!.mood}</Tag>
                <small>{m.analysis!.relation}</small>
              </div>
              <p>{m.text}</p>
            </div>
          ))}
        <Pager page={page} size={40} count={r.count} set={setPage} />
      </section>
      <section className="cs-stack cs-record">
        <h3>处理经过</h3>
        {r.events.map((event, i) => (
          <div key={i} className="cs-line">
            <span>{stages[event.stage]}</span>
            <small>{stamp(event.at)}</small>
          </div>
        ))}
      </section>
    </div>
  );
}
function Transcript({ r }: { r: Room }) {
  const { data, page, setPage, mark } = useDesk();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const container = box.current;
    if (container) {
      const target = mark && container.querySelector('.cs-highlight');
      container.scrollTop =
        target instanceof HTMLElement ? Math.max(0, target.offsetTop - 20) : page ? 0 : container.scrollHeight;
    }
  }, [data.posts.at(-1)?.id, mark, page]);
  return (
    <>
      {r.count > 40 && (
        <div className="cs-line">
          <button className="text-button" disabled={(page + 1) * 40 >= r.count} onClick={() => setPage(page + 1)}>
            更早消息
          </button>
          <small>每页 40 条</small>
          <button className="text-button" disabled={!page} onClick={() => setPage(0)}>
            最新消息
          </button>
        </div>
      )}
      <div className="cs-thread" ref={box} role="log" aria-label="聊天记录">
        {!data.posts.length && (
          <Empty>{page ? '这页没有更多记录。' : '等待顾客提问。可在上方生成顾客链接。'}</Empty>
        )}
        {data.posts.map((m) => (
          <Bubble key={m.id} m={m} />
        ))}
      </div>
    </>
  );
}
function Bubble({ m }: { m: Message }) {
  const { demo, mark, save } = useDesk();
  const [rate, open] = useState(false);
  const staff = m.role === 'staff';
  if (m.role === 'event')
    return (
      <div className="cs-event">
        {m.text} · {stamp(m.at)}
      </div>
    );
  return (
    <article className={'cs-msg ' + (staff ? 'mine ' : '') + (mark === m.id ? 'cs-highlight' : '')}>
      <small>
        {m.automated ? '自动回复' : roles[m.role]} · {stamp(m.at)}{' '}
        {m.analysis && ['愤怒', '不满'].includes(m.analysis.mood) ? ' · ' + m.analysis.mood : ''}
      </small>
      <div className="cs-bubble">
        {m.text}
        {m.media && <Attach id={m.media} voice={m.kind === 'voice'} />}
        {m.product && (
          <div className="cs-inside">
            {m.product.image && <Attach id={m.product.image} />}
            <strong>
              {m.product.name} · ¥{m.product.price}
            </strong>
            <div>{m.product.features}</div>
          </div>
        )}
      </div>
      {staff && (
        <div className="cs-tools">
          {m.rating && (
            <small>
              满意度 {m.rating} 星 · {m.helpful ? '有帮助' : '没帮助'} · {m.relevant ? '相关' : '答非所问'}
            </small>
          )}
          {m.vote && <Tag>{m.vote}</Tag>}
          {demo && (
            <button type="button" className="text-button" onClick={() => open(!rate)}>
              模拟评价
            </button>
          )}
        </div>
      )}
      {rate && (
        <form
          className="cs-rate"
          onSubmit={async (e) => {
            const p = values(e);
            if (
              await save(
                'feedback',
                { message: m.id, rating: +p.rating, helpful: p.helpful === 'yes', relevant: p.relevant === 'yes' },
                '评价已更新',
              )
            )
              open(false);
          }}
        >
          <select name="helpful" aria-label="是否有帮助">
            <option value="yes">有帮助</option>
            <option value="no">没帮助</option>
          </select>
          <select name="relevant" aria-label="相关性">
            <option value="yes">回答相关</option>
            <option value="no">答非所问</option>
          </select>
          <select required name="rating" aria-label="满意度" defaultValue="">
            <option value="" disabled>
              满意度
            </option>
            {[5, 4, 3, 2, 1].map((n) => (
              <option key={n} value={n}>
                {n} 星
              </option>
            ))}
          </select>
          <button className="button">提交评价</button>
          {m.product &&
            ['喜欢', '不感兴趣'].map((v) => (
              <button
                type="button"
                key={v}
                className="text-button"
                onClick={() => save('feedback', { message: m.id, vote: v }, '推荐反馈已保存')}
              >
                {v}
              </button>
            ))}
        </form>
      )}
    </article>
  );
}
function Composer({ r }: { r: Room }) {
  const { go, data, save, warn, demo, busy, drafts } = useDesk();
  const [customer, role] = useState(false),
    [draft, setDraft] = useState(drafts.get(r.id)?.text ?? r.draft ?? ''),
    [question, ask] = useState('');
  const [file, attach] = useState<{ src: string; name: string; kind: string }>();
  const [recording, record] = useState(false),
    [loading, setLoading] = useState(false);
  const [tips, expand] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const live = useRef(true);
  const kind = preferred(r);
  const canAI = r.state.ownership === 'assistant' && r.waiting;
  const text = customer ? question : draft;
  const latest = useRef(drafts.get(r.id)?.latest ?? r.latest);
  const stale = !!draft && latest.current !== r.latest;
  function edit(value: string) {
    latest.current = r.latest;
    if (value) drafts.set(r.id, { text: value, latest: r.latest });
    else drafts.delete(r.id);
    setDraft(value);
  }
  const input = customer ? ask : edit;
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
      recorder.current?.stream.getTracks().forEach((t) => t.stop());
    };
  }, []);
  async function receive(blob: Blob, name: string, type: string) {
    try {
      const src = await blobData(blob);
      if (live.current) attach({ src, name, kind: type });
    } catch (e) {
      warn(err(e));
    }
  }
  async function voice() {
    if (recording) {
      recorder.current?.stop();
      return;
    }
    let microphone: MediaStream | undefined;
    try {
      if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder)
        throw Error('此浏览器无法录音，请选择语音文件。');
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      microphone = stream;
      if (!live.current) {
        stream.getTracks().forEach((t) => t.stop());
        return;
      }
      const rec = new MediaRecorder(stream);
      recorder.current = rec;
      const chunks: Blob[] = [];
      rec.ondataavailable = (e) => chunks.push(e.data);
      rec.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        if (live.current) {
          record(false);
          void receive(new Blob(chunks, { type: rec.mimeType }), '录音', 'voice');
        }
      };
      rec.start();
      record(true);
      setTimeout(() => {
        if (rec.state === 'recording') rec.stop();
      }, 60000);
    } catch {
      microphone?.getTracks().forEach((t) => t.stop());
      warn('无法使用麦克风，可以上传现成的语音文件。');
    }
  }
  async function generate() {
    if (
      !confirm(
        '将对话文字（最近 12 条消息）、情绪、商品反馈、偏好、已知需求、候选商品和店铺问答及答复要求发给文字服务。拟稿消耗额度并替换当前草稿，确认继续？',
      )
    )
      return;
    setLoading(true);
    if (await save('model', { confirmed: true }, '已生成草稿，请核对后发送')) {
      drafts.delete(r.id);
      setDraft('');
      expand(false);
    }
    setLoading(false);
  }
  useEffect(() => {
    if (r.draft && !drafts.has(r.id)) edit(r.draft);
  }, [r.draft, r.rev]);
  const easy = (s: string) => {
    edit(s);
    area.current?.focus();
  };
  return (
    <form
      className="cs-composer"
      onSubmit={async (e) => {
        e.preventDefault();
        if (!text.trim() && (customer || !file)) return;
        if (!customer && stale && !confirm('顾客又发来了新消息，请核对草稿。仍要发送这条回复吗？')) return;
        if (
          await save(
            customer ? 'customer' : 'answer',
            customer ? { text } : { text, file: file?.src, kind: file?.kind },
            customer ? '已收到模拟顾客的消息' : '已发送到当前会话',
          )
        ) {
          input('');
          if (customer) role(false);
          else attach(undefined);
        }
      }}
    >
      {!customer && data.problem && <small className="cs-notice">{data.problem}</small>}
      {!customer && canAI && (loading || data.working) && <small role="status">正在结合对话准备回复…</small>}
      {!customer &&
        canAI &&
        !loading &&
        !data.working &&
        !tips &&
        (!draft || (draft !== r.draft && !!r.draft)) && (
          <div className="cs-pick">
            <Sparkles size={15} />
            <span>
              <b>{r.draft ? (demo ? '示例草稿' : 'AI 草稿') : demo ? '示例建议' : '快捷建议'}</b>{' '}
              {r.draft || data.tips[0]}
            </span>
            <button className="text-button" type="button" onClick={() => easy(r.draft || data.tips[0])}>
              填入
            </button>
          </div>
        )}
      <div className="cs-line">
        <div className="cs-tools">
          {demo ? (
            <div className="cs-switch">
              {['客服回复', '模拟顾客'].map((v, i) => (
                <button
                  type="button"
                  key={v}
                  disabled={recording}
                  aria-pressed={customer === !!i}
                  onClick={() => role(!!i)}
                >
                  {v}
                </button>
              ))}
            </div>
          ) : (
            <strong>{r.state.ownership === 'human' ? '人工回复' : '回复顾客'}</strong>
          )}
          {!customer && kind !== '文字' && <small>建议用{kind}回复</small>}
        </div>
        {!customer && (
          <div className="cs-tools">
            <button type="button" className="text-button" aria-expanded={tips} onClick={() => expand(!tips)}>
              快捷回复
            </button>
            <button className="text-button" type="button" onClick={() => go('catalog')}>
              <Package size={15} />
              推荐商品
            </button>
          </div>
        )}
      </div>
      {!customer && tips && (
        <div className="cs-suggest">
          {data.policy.faq.map((f) => (
            <button
              key={'faq' + f.question}
              type="button"
              onClick={() => {
                easy(f.answer);
                expand(false);
              }}
            >
              <b>{f.question}</b> · {f.answer}
            </button>
          ))}
          {data.tips
            .filter((s) => !data.policy.faq.some((f) => f.answer === s))
            .map((s) => (
              <button
                type="button"
                key={s}
                onClick={() => {
                  easy(s);
                  expand(false);
                }}
              >
                {s}
              </button>
            ))}
        </div>
      )}
      {!customer && stale && <small className="cs-notice">顾客有新消息，请核对草稿再发送。</small>}
      {customer && (
        <div className="cs-tools">
          {[
            ...new Set([
              ...data.policy.faq.slice(0, 1).map((x) => x.question),
              '那换成白色的呢？',
              '我要买两件，怎么下单？',
              '非常生气，请转人工！',
              '谢谢，很满意！',
            ]),
          ].map((t) => (
            <button className="text-button" key={t} type="button" onClick={() => ask(t)}>
              {t}
            </button>
          ))}
        </div>
      )}
      <textarea
        maxLength={1200}
        ref={area}
        value={text}
        aria-label={customer ? '模拟顾客消息' : '回复内容'}
        onChange={(e) => input(e.target.value)}
        placeholder={customer ? '输入顾客想问的问题' : '输入回复，或选择上方的快捷回复'}
      />
      {file && !customer && (
        <div className="cs-tools">
          {file.kind === 'image' ? (
            <img className="cs-thumb" alt="待发送图片" src={file.src} />
          ) : (
            <audio controls src={file.src} />
          )}
          <small>{file.name}</small>
          <button type="button" className="text-button" onClick={() => attach(undefined)}>
            移除
          </button>
        </div>
      )}
      <div className="cs-line">
        <div className="cs-tools">
          {!customer && (
            <>
              {canAI && data.model && !data.working && (
                <button type="button" className="text-button" onClick={generate}>
                  <Sparkles size={15} />
                  {loading ? '正在生成…' : 'AI 拟回复'}
                </button>
              )}
              {['image', 'voice'].map((type) => (
                <label className="cs-file" key={type}>
                  {type === 'image' ? (
                    <>
                      <ImageIcon size={15} />
                      图片
                    </>
                  ) : (
                    <>
                      <Paperclip size={15} />
                      语音文件
                    </>
                  )}
                  <input
                    type="file"
                    aria-label={type === 'image' ? '选择图片' : '选择语音文件'}
                    accept={type === 'image' ? 'image/png,image/jpeg,image/webp' : 'audio/*'}
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) void receive(f, f.name, type);
                      e.target.value = '';
                    }}
                  />
                </label>
              ))}
              <button type="button" className="text-button" onClick={voice}>
                <Mic size={15} />
                {recording ? '停止录音' : '录音'}
              </button>
            </>
          )}
        </div>
        <button className="button primary" disabled={recording || busy || (!text.trim() && (customer || !file))}>
          <Send size={15} />
          {customer ? '发送模拟消息' : '发送回复'}
        </button>
      </div>
      {!customer && r.draft && r.draft === draft && (
        <small>{demo ? '示例草稿，使用本地建议。' : 'AI 已拟稿，请核对后发送。'}</small>
      )}
    </form>
  );
}
function Catalog() {
  const { save, data, go, warn } = useDesk();
  const [item, set] = useState<Product | null>(),
    [chosen, choose] = useState<Product>();
  const r = data.room;
  const possible = r && r.state.lifecycle !== 'closed' && r.state.ownership !== 'transfer_requested';
  async function submit(e: FormEvent<HTMLFormElement>) {
    const form = e.currentTarget;
    const p = values(e);
    const photo = (form.elements.namedItem('photo') as HTMLInputElement).files?.[0];
    try {
      const file = photo ? await blobData(photo) : undefined;
      if (await save('product', { ...p, id: item?.id, photo: file }, '商品资料已保存')) set(undefined);
    } catch (e) {
      warn(err(e));
    }
  }
  return (
    <section className="cs-box cs-stack">
      <Line
        title={r ? '给' + r.name + '推荐商品' : '客服商品库'}
        help="优先匹配商品描述、图片颜色、顾客预算和历史反馈。发送前请核实规格。"
      >
        {account?.role !== 'support' && (
          <button className="button" onClick={() => set(null)}>
            <Plus size={15} />
            添加商品
          </button>
        )}
      </Line>
      {r?.insight && <Slots items={r.insight.slots} />}
      {item !== undefined && (
        <form key={item?.id || 'create'} className="cs-stack cs-form" onSubmit={submit}>
          <div className="cs-tools">
            <label>
              商品名称
              <input name="name" required maxLength={80} defaultValue={item?.name} />
            </label>
            <label>
              品牌（选填）
              <input name="brand" maxLength={40} defaultValue={item?.brand} />
            </label>
            <label>
              售价（元）
              <input type="number" step=".01" min=".01" required name="price" defaultValue={item?.price} />
            </label>
          </div>
          <label>
            规格及特点
            <textarea
              required
              name="features"
              placeholder="例如 蓝色 500ml，单手开盖、通勤防漏"
              maxLength={300}
              defaultValue={item?.features}
            />
          </label>
          <label>
            商品图片（选填，3 MB 以内）
            <input type="file" accept="image/jpeg,image/png,image/webp" name="photo" />
          </label>
          <div className="cs-tools">
            <button className="button primary">保存商品</button>
            <button className="text-button" type="button" onClick={() => set(undefined)}>
              取消
            </button>
          </div>
        </form>
      )}
      {data.products.map((p) => (
        <div className="cs-record cs-stack" key={p.id}>
          <div className="cs-product">
            {p.image ? (
              <Attach id={p.image} />
            ) : (
              <span className="cs-icon">
                <Package size={24} />
              </span>
            )}
            <div>
              <h3>
                {p.name} · ¥{p.price}
              </h3>
              <p>
                {p.brand} {p.features}
              </p>
              {p.color && <small>图片主色 · {p.color}</small>}
            </div>
          </div>
          <div className="cs-tools">
            {p.enabled ? (
              p.why.map((x) => (
                <Tag key={x} tone={/高于|不感兴趣|不符/.test(x) ? 'warm' : ''}>
                  {x}
                </Tag>
              ))
            ) : (
              <Tag>已停用</Tag>
            )}
          </div>
          <div className="cs-line">
            {account?.role !== 'support' && (
              <div className="cs-tools">
                <button className="text-button" onClick={() => set(p)}>
                  编辑
                </button>
                <button className="text-button" onClick={() => save('product', { id: p.id, toggle: true })}>
                  {p.enabled ? '停用' : '启用'}
                </button>
              </div>
            )}
            {possible && p.enabled && (
              <button className="button" onClick={() => choose(p)}>
                推荐给顾客
              </button>
            )}
          </div>
          {chosen?.id === p.id && possible && p.enabled && (
            <form
              className="cs-stack cs-form"
              onSubmit={async (e) => {
                const input = values(e);
                if (await save('answer', { ...input, product: p.id }, '商品已发到会话')) {
                  choose(undefined);
                  go('chat');
                }
              }}
            >
              <label>
                随商品卡片发送
                <textarea
                  required
                  name="text"
                  maxLength={1200}
                  defaultValue={'您可以看看' + p.name + '，售价 ' + p.price + ' 元。' + p.features}
                />
              </label>
              <div className="cs-tools">
                <button className="button primary">确认发送</button>
                <button type="button" className="text-button" onClick={() => choose(undefined)}>
                  取消
                </button>
              </div>
            </form>
          )}
        </div>
      ))}
      {!data.products.length && <Empty>先添加可推荐的商品，系统会根据当前会话自动匹配。</Empty>}
      <button className="text-button" onClick={() => go('stats')}>
        查看推荐反馈
      </button>
    </section>
  );
}
type Filters = { term: string; start: string; end: string; scope: string; hpage: number };
function History({ filters: f, set }: { filters: Filters; set: (v: Filters) => void }) {
  const { data, choose, go } = useDesk();
  const h = data.history;
  const [version, reset] = useState(0);
  return (
    <section className="cs-box cs-stack">
      <Line title="查找历史消息" help="按北京时间筛选。点击记录会回到当时的对话位置。" />
      <form
        className="cs-tools cs-search"
        key={version}
        onSubmit={(e) => {
          const p = values(e);
          set({ term: p.term, start: p.start, end: p.end, scope: p.scope, hpage: 0 });
        }}
      >
        <label>
          关键词
          <input name="term" placeholder="商品、订单号或消息内容" maxLength={100} defaultValue={f.term} />
        </label>
        <label>
          开始日期
          <input name="start" type="date" defaultValue={f.start} />
        </label>
        <label>
          结束日期
          <input name="end" type="date" defaultValue={f.end} />
        </label>
        <label>
          范围
          <select name="scope" defaultValue={f.scope}>
            <option value="0">所有会话</option>
            {data.room && <option value="1">仅 {data.room.name}</option>}
          </select>
        </label>
        <button className="button primary">搜索</button>
        <button
          className="text-button"
          type="button"
          onClick={() => {
            reset((n) => n + 1);
            set({ term: '', start: '', end: '', scope: '0', hpage: 0 });
          }}
        >
          清空条件
        </button>
      </form>
      {h && (
        <>
          <small>共 {h.total} 条消息</small>
          <div>
            {h.items.map((x) => (
              <button
                key={x.id}
                className="cs-record cs-hit"
                onClick={() => {
                  choose(x.cid, x.page, x.id);
                  go('chat');
                }}
              >
                <div className="cs-line">
                  <strong>
                    {x.name} · {roles[x.role]}
                  </strong>
                  <small>{stamp(x.at)}</small>
                </div>
                <p>{x.text}</p>
              </button>
            ))}
          </div>
          {!h.items.length && <Empty>没有找到匹配内容，请尝试其他关键词或日期。</Empty>}
          <Pager size={10} page={f.hpage} count={h.total} set={(n) => set({ ...f, hpage: n })} />
        </>
      )}
    </section>
  );
}
function StatsView({ s, days, period }: { s: Stats; days: number; period: (d: number) => void }) {
  const { data } = useDesk();
  const star = (x: number | null) => (x == null ? '暂无评价' : x + ' / 5');
  const config: Record<string, { title: string; cards: [string, string | number, string][]; hint: string }> = {
    service: {
      title: '客服概览',
      cards: [
        ['对话量', s.total || 0, '有顾客提问的会话'],
        ['问题解决率', pct(s.solved, s.closed), (s.solved || 0) + ' / ' + s.closed + ' 个已结束会话'],
        ['平均首次响应', seconds(s.response), s.answered + ' 个已回复会话'],
        ['满意率', pct(s.happy, s.rated), s.rated + ' 条评价中 4 星及以上'],
      ],
      hint: '未结束会话不计入解决率。首次响应从首条顾客消息算到首条客服回复。',
    },
    review: {
      title: '顾客对回复的评价',
      cards: [
        ['收到评价', s.rated || 0, '每条回复保留最新评价'],
        ['有帮助', pct(s.helpful, s.rated), '顾客认为解决了问题'],
        ['回答相关', pct(s.relevant, s.rated), '顾客认为回答切题'],
        ['平均满意度', star(s.stars), '满分 5 星'],
      ],
      hint: '低分或答非所问的回复会提醒客服重新核对需求，也会作为下次拟回复的参考。',
    },
    performance: {
      title: '人工接入后的服务效果',
      cards: [
        ['转接准确率', pct(s.correct, s.reviewed), '人工判断有必要的占比，共复核 ' + s.reviewed + ' 次'],
        ['人工解决率', pct(s.manualSolved, s.manualClosed), '人工已结束 ' + s.manualClosed + ' 次'],
        ['平均接入耗时', seconds(s.wait), s.requested + ' 次转接，已接入 ' + s.accepted + ' 次'],
        ['人工回复满意度', star(s.manualStars), '仅统计人工接入后的回复'],
      ],
      hint: '转接准确率来自结束会话时的人工复核。已解决且有必要的转接会作为同类问题的参考。',
    },
    results: {
      title: '推荐效果',
      cards: [
        ['发送商品卡片', s.sent || 0, '累计发送次数'],
        ['查看或反馈', s.viewed || 0, '按卡片去重'],
        ['收到反馈', s.voted || 0, '每张卡片保留最近选择'],
        ['喜欢占比', pct(s.likes, s.voted), '喜欢次数 ÷ 反馈次数'],
      ],
      hint: '顾客的喜欢或不感兴趣会调整下一次排序。浏览和其他顾客的反馈只做辅助参考。',
    },
    archive: {
      title: '历史会话分析',
      cards: [],
      hint: '按顾客每次提问统计主题和意图。可用下方搜索找到当时的原话。',
    },
  };
  return (
    <>
      {['service', 'performance', 'review', 'results'].map((tab) => {
        const c = config[tab];
        return (
          <section key={tab} className="cs-box cs-stack">
            {tab === 'service' ? (
              <Line title={c.title} help="按会话首次提问日期统计，使用北京时间。">
                <select aria-label="统计周期" value={days} onChange={(e) => period(+e.target.value)}>
                  <option value={0}>全部时间</option>
                  <option value={7}>近 7 天</option>
                  <option value={30}>近 30 天</option>
                </select>
              </Line>
            ) : (
              <h2>{c.title}</h2>
            )}
            {c.cards.length > 0 && (
              <div className="cs-cards">
                {c.cards.map(([label, n, help]) => (
                  <div key={label}>
                    <small>{label}</small>
                    <strong>{n}</strong>
                    <small>{help}</small>
                  </div>
                ))}
              </div>
            )}
            <p>{c.hint}</p>
            {['archive', 'service'].includes(tab) && (
              <div className="cs-charts">
                {(['topic', 'intent', 'mood'] as const).map((k, i) => (
                  <div key={k}>
                    <h3>{['热门话题', '顾客意图', '情绪分布'][i]}</h3>
                    {s[k].map(([name, count]) => (
                      <div key={name}>
                        <span>{name}</span>
                        <div>
                          <i style={{ width: (count / s[k][0][1]) * 100 + '%' }} />
                        </div>
                        <strong>{count}</strong>
                      </div>
                    ))}
                    {!s[k].length && <small>暂无顾客消息</small>}
                  </div>
                ))}
              </div>
            )}
            {tab === 'results' && (
              <>
                <h3>各商品累计反馈（全部时间）</h3>
                {data.products.map((p) => (
                  <div key={p.id} className="cs-line cs-record">
                    <strong>{p.name}</strong>
                    <span>
                      查看或反馈 {p.views} · 喜欢 {p.likes} · 不感兴趣 {p.dislikes}
                    </span>
                  </div>
                ))}
              </>
            )}
            {tab === 'service' && !s.total && <Empty>此时间段没有会话。</Empty>}
          </section>
        );
      })}
    </>
  );
}
