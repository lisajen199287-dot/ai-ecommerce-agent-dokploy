import { useEffect, useState } from 'react';
import {
  LogOut,
  UsersRound,
  RefreshCw,
  ChevronRight,
  Headset,
  Database,
  Megaphone,
  Package,
} from 'lucide-react';
import { signedOutPath, roles, type Role, type Account, canManageMembers } from '../identity';
import { Modal } from './Shared';
import '../account.css';

type Member = Pick<Account, 'member' | 'account' | 'name' | 'role'> & {
  revision: number;
  lastLogin: string;
  disabled: boolean;
};
type Change = { role: Role } | { disabled: boolean };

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
const links = [
  { title: '多维数据整合', detail: '导入商品与消费者资料', icon: Database, path: '/ads/integration' },
  { title: '市场洞察', detail: '查看趋势与经营机会', icon: Package, path: '/insights/opportunities' },
  { title: '广告创意', detail: '生成商品文案与图片', icon: Megaphone, path: '/ads/creative' },
  { title: '客服接待', detail: '回复顾客和处理转接', icon: Headset, path: '/support/inbox' },
];
export function AccountHome({ user }: { user: Account }) {
  return (
    <section className="ac-home">
      <small>电商经营工作台 · {user.team ? '企业空间' : '个人空间'}</small>
      <h1>{user.workspace.name}</h1>
      <p>
        {user.name}，欢迎回来。你正以{roles[user.role]}身份使用工作台。
      </p>
      <div className="ac-links">
        {links.map(({ icon: Icon, title, detail, path }) => (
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
  const admin = canManageMembers(user);
  const [members, setMembers] = useState<Member[]>([]),
    [busy, setBusy] = useState(false),
    [query, find] = useState('');
  const [error, warn] = useState(''),
    [notice, say] = useState('');
  async function load(m?: Member, change?: Change) {
    if (!admin || busy || m?.member === user.member) return;
    if (m && change) {
      const message = 'role' in change
        ? '将「' + m.name + '」的角色改为「' + roles[change.role] + '」？该成员需重新登录。'
        : change.disabled
          ? '停用「' + m.name + '」？该成员将立即失去本企业的访问权限。'
          : '启用「' + m.name + '」？该成员将恢复「' + roles[m.role] + '」权限。';
      if (!confirm(message)) return;
    }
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
              body: JSON.stringify({ member: m.member, revision: m.revision, ...change }),
            }
          : { cache: 'no-store', headers: { 'X-AIEC-Member': user.member } },
      );
      if (response.status === 401) {
        location.replace(signedOutPath);
        return;
      }
      const data = await response.json();
      if (!response.ok) throw Error(data.detail || '无法读取成员');
      setMembers(data.members);
      if (m && change) {
        const result = 'role' in change ? '角色已更新为' + roles[change.role] : change.disabled ? '已停用' : '已启用';
        say('「' + m.name + '」' + result + '。');
      }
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
          {user.team ? '企业空间' : '个人空间'}　<strong>{user.workspace.name}</strong>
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
              普通用户可使用全部业务功能。管理员还可以更改成员角色、停用或启用账号。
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
                    {m.disabled && <span className="ac-disabled">已停用</span>}
                  </div>
                  <small>
                    上次登录
                    <br />
                    {new Date(m.lastLogin).toLocaleString('zh-CN', { hour12: false })}
                  </small>
                  {m.member === user.member ? (
                    <b>{roles[m.role]}</b>
                  ) : (
                    <>
                      <select
                        aria-label={m.name + '的角色'}
                        disabled={busy || m.disabled}
                        value={m.role}
                        onChange={(e) => load(m, { role: e.target.value as Role })}
                      >
                        <option value="user">普通用户</option>
                        <option value="admin">管理员</option>
                      </select>
                      <button
                        type="button"
                        className={'text-button' + (m.disabled ? '' : ' ac-stop')}
                        aria-label={(m.disabled ? '启用' : '停用') + m.name}
                        disabled={busy}
                        onClick={() => load(m, { disabled: !m.disabled })}
                      >
                        {m.disabled ? '启用' : '停用'}
                      </button>
                    </>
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
