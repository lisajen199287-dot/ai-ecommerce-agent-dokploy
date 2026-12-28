import { useEffect, useState } from 'react';
import {
  LogOut,
  UsersRound,
  RefreshCw,
  ShieldCheck,
  ChevronRight,
  Headset,
  Database,
  Megaphone,
  Package,
} from 'lucide-react';
import { account, roles, type Role, type Account, mayVisit } from '../identity';
import { Modal } from './Shared';
import '../account.css';

type Member = Pick<Account, 'member' | 'account' | 'name' | 'role'> & { revision: number; lastLogin: string };
function SignOut() {
  return (
    <form action="./auth/cangshan/logout" method="post">
      <button className="button" type="submit">
        <LogOut size={16} />
        退出登录
      </button>
    </form>
  );
}
function Profile({ user }: { user: Account }) {
  return (
    <div className="ac-profile">
      <span aria-hidden="true">{user.name.slice(0, 1)}</span>
      <div>
        <strong>{user.name}</strong>
        <small>平台账号 ID　{user.account}</small>
      </div>
      <b>{roles[user.role]}</b>
    </div>
  );
}
export function PermissionGate({ user }: { user: Account }) {
  const [checking, setChecking] = useState(false);
  return (
    <main className="ac-gate">
      <section className="ac-box">
        <ShieldCheck size={30} />
        <h1>等待企业分配岗位</h1>
        <p>你已登录「{user.workspace.name}」。请联系企业管理员，在「成员与权限」中为你分配岗位后重新登录。</p>
        <Profile user={user} />
        <div className="ac-buttons">
          <SignOut />
          <button
            className="button primary"
            disabled={checking}
            onClick={() => {
              setChecking(true);
              location.reload();
            }}
          >
            <RefreshCw size={16} />
            刷新授权状态
          </button>
        </div>
      </section>
    </main>
  );
}

const links = [
  { title: '多维数据整合', detail: '导入商品与消费者资料', icon: Database, path: '/ads/integration' },
  { title: '市场洞察', detail: '查看趋势与经营机会', icon: Package, path: '/insights/opportunities' },
  { title: '广告创意', detail: '生成商品文案与图片', icon: Megaphone, path: '/ads/creative' },
  { title: '客服接待', detail: '回复顾客和处理转接', icon: Headset, path: '/support/inbox' },
];
export function AccountHome({ user }: { user: Account }) {
  return (
    <section className="ac-home">
      <small>电商经营工作台</small>
      <h1>{user.workspace.name}</h1>
      <p>
        {user.name}，欢迎回来。你正以{roles[user.role]}身份使用工作台。
      </p>
      <div className="ac-links">
        {links
          .filter((x) => mayVisit(x.path))
          .map(({ icon: Icon, title, detail, path }) => (
            <a key={path} href={'#' + path}>
              <Icon size={21} />
              <div>
                <strong>{title}</strong>
                <small>{detail}</small>
              </div>
              <ChevronRight size={18} />
            </a>
          ))}
      </div>
    </section>
  );
}
export function AccountDialog({ user, close }: { user: Account; close: () => void }) {
  const admin = user.role === 'admin';
  const [members, setMembers] = useState<Member[]>([]),
    [busy, setBusy] = useState(false),
    [query, find] = useState('');
  const [error, warn] = useState(''),
    [notice, say] = useState('');
  async function load(m?: Member, role?: Role) {
    if (m && role && !confirm('将「' + m.name + '」的岗位更新为「' + roles[role] + '」？当前登录会立即失效。'))
      return;
    setBusy(true);
    warn('');
    say('');
    try {
      const response = await fetch(
        './auth/members',
        m
          ? {
              method: 'POST',
              headers: { 'Content-Type': 'application/json', 'X-AIEC-Member': user.member },
              body: JSON.stringify({ member: m.member, revision: m.revision, role }),
            }
          : { cache: 'no-store', headers: { 'X-AIEC-Member': user.member } },
      );
      if (response.status === 401) {
        location.reload();
        return;
      }
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '无法读取成员');
      setMembers(data.members);
      if (m && role) say(m.name + ' 已更新为' + roles[role] + '。');
    } catch (e) {
      warn(e instanceof Error ? e.message : '更新失败，请重试。');
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (admin) void load();
  }, [admin]);
  const rows = members.filter((m) =>
    (m.name + ' ' + m.account).toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <Modal wide={admin} title={admin ? '成员与权限' : '我的账号'} onClose={close}>
      <div className="modal-body ac-body">
        <Profile user={user} />
        <p>
          当前空间　<strong>{user.workspace.name}</strong>
          {user.team && <small>企业 ID　{user.team}</small>}
        </p>
        {admin && (
          <>
            <div className="ac-heading">
              <h3>
                <UsersRound size={17} />
                企业成员 · {members.length}
              </h3>
              <button className="text-button" disabled={busy} onClick={() => load()}>
                <RefreshCw size={14} />
                刷新
              </button>
            </div>
            <p>
              成员使用仓山企业账号首次登录后会出现在这里。运营负责商品、广告与数据，客服负责接待与统计。管理员可管理全部业务和成员权限。
            </p>
            <input
              type="search"
              value={query}
              onChange={(e) => find(e.target.value)}
              aria-label="搜索企业成员"
              placeholder="搜索姓名或平台账号 ID"
            />
            {error && <div role="alert">{error}</div>}
            {notice && <div role="status">{notice}</div>}
            <div aria-busy={busy}>
              {rows.map((m) => (
                <div key={m.member} className="ac-row">
                  <div>
                    <strong>
                      {m.name}
                      {m.member === user.member ? '（我）' : ''}
                    </strong>
                    <small>账号 ID　{m.account}</small>
                  </div>
                  <small>
                    上次登录
                    <br />
                    {new Date(m.lastLogin).toLocaleString('zh-CN', { hour12: false })}
                  </small>
                  {m.member === user.member ? (
                    <b>{roles[m.role]}</b>
                  ) : (
                    <select
                      aria-label={m.name + '的岗位'}
                      disabled={busy}
                      value={m.role}
                      onChange={(e) => load(m, e.target.value as Role)}
                    >
                      {m.role === 'pending' && (
                        <option value="pending" disabled>
                          待分配
                        </option>
                      )}
                      <option value="operations">运营</option>
                      <option value="support">客服</option>
                      <option value="admin">企业管理员</option>
                      <option value="disabled">停用账号</option>
                    </select>
                  )}
                </div>
              ))}
              {!rows.length && <p>{busy ? '正在读取成员…' : '暂无匹配成员'}</p>}
            </div>
          </>
        )}
      </div>
      <div className="modal-footer ac-buttons">
        <SignOut />
        <button className="button primary" onClick={close}>
          完成
        </button>
      </div>
    </Modal>
  );
}

export function watchIdentity() {
  if (!account) return;
  let checking = false;
  async function check() {
    if (checking || document.hidden) return;
    checking = true;
    try {
      const r = await fetch('./auth/me', { cache: 'no-store' });
      if (r.status === 401 || r.status === 403) {
        location.replace('./');
        return;
      }
      if (r.ok) {
        const next: Account = await r.json();
        if (next.member !== account?.member || next.role !== account.role) location.replace('./');
      }
    } catch {
    } finally {
      checking = false;
    }
  }
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) location.reload();
  });
  document.addEventListener('visibilitychange', check);
  window.setInterval(check, 60000);
}
