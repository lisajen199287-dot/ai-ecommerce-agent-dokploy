import type { Session } from './local-api';

export function isLocalScopeDenial(error: unknown): boolean {
  return typeof error === 'object' && error !== null && 'status' in error
    && (error.status === 401 || error.status === 403 || error.status === 404);
}

export async function reconnectLocalContext(
  request: () => Promise<Session>,
  previousWorkspace: string,
  onAccessDenied: (error: unknown) => void,
) {
  try {
    const session = await request();
    const workspace = session.workspaces.find(item => item.id === previousWorkspace) ?? session.workspaces[0];
    if (!workspace) {
      throw Object.assign(new Error('当前本地操作人没有可用经营空间。'), { status: 403 });
    }
    return { session, workspace: workspace.id };
  } catch (error) {
    if (isLocalScopeDenial(error)) onAccessDenied(error);
    throw error;
  }
}

export function clearStoredLocalSession(storage: Pick<Storage, 'removeItem'>) {
  storage.removeItem('aiec-local-session');
  storage.removeItem('aiec-local-workspace');
}
