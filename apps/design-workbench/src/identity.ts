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
