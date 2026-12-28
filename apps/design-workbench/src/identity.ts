export const roles = {
  personal: '个人账号',
  admin: '企业管理员',
  operations: '运营',
  support: '客服',
  pending: '待分配',
  disabled: '已停用',
};
export type Role = keyof typeof roles;
export type Account = {
  member: string;
  name: string;
  account: string;
  role: Role;
  team: string;
  workspace: { id: string; name: string; org: string };
};
const marker =
  typeof document !== 'undefined' && document.querySelector<HTMLMetaElement>('meta[name="aiec-user"]');
export const account: Account | null = marker ? JSON.parse(marker.content) : null;

export function mayVisit(route: string, role = account?.role) {
  const path = route.split('?')[0];
  if (role === 'pending' || role === 'disabled') return false;
  if (role === 'support') return path === '/support/inbox' || path === '/support/analytics';
  if (role === 'operations') return !path.startsWith('/support/');
  return true;
}

// A browser may serve several colleagues. Keep each member's drafts separate.
function scoped(type: 'sessionStorage' | 'localStorage') {
  const prefix = account ? 'aiec:' + account.member + ':' : '';
  return {
    getItem: (k: string) => window[type].getItem(prefix + k),
    setItem: (k: string, v: string) => window[type].setItem(prefix + k, v),
    removeItem: (k: string) => window[type].removeItem(prefix + k),
  };
}
export const tabStorage = scoped('sessionStorage');
export const browserStorage = scoped('localStorage');
if (typeof window !== 'undefined')
  Object.assign(globalThis, { aiecTabStorage: tabStorage, aiecBrowserStorage: browserStorage });

export const signedOutPath = './auth/cangshan/signed-out';

export function watchIdentity() {
  if (!account) return;
  const current = account;
  let pending: AbortController | undefined;
  const root = document.getElementById('root');

  async function check() {
    if (pending || document.hidden) return;
    const request = new AbortController();
    pending = request;
    try {
      const r = await fetch('./auth/me', { cache: 'no-store', signal: request.signal });
      if (request.signal.aborted) return;
      if (r.status === 401 || r.status === 403) {
        location.replace(signedOutPath);
        return;
      }
      if (!r.ok) return;
      const next: Account = await r.json();
      if (request.signal.aborted) return;
      if (next.member !== current.member || next.role !== current.role) location.replace('./');
      else if (root) root.hidden = false;
    } catch {
      // Retry on the next poll. A restored page stays hidden until identity is confirmed.
    } finally {
      if (pending === request) pending = undefined;
    }
  }

  // A cached tab may belong to a previous user. Reloading the home URL starts SSO.
  window.addEventListener('pagehide', (e) => {
    if (!e.persisted) return;
    pending?.abort();
    pending = undefined;
    if (root) root.hidden = true;
  });
  window.addEventListener('pageshow', (e) => {
    if (e.persisted) void check();
  });
  document.addEventListener('visibilitychange', check);
  window.setInterval(check, 60000);
}
