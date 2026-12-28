// Run only on the trusted Cangshan authorization site, before rendering its login form.
// Both the registered app and the customer session must come from the platform.
// No customer credential, session cookie or CSRF value crosses into the shop.
function single(params, key) {
  const all = params.getAll(key);
  return all.length === 1 ? all[0] : null;
}

function isCallback(url, registered, state) {
  const code = single(url.searchParams, 'code');
  return url.origin + url.pathname === registered && !url.username && !url.password &&
    !url.hash && url.searchParams.size === 2 && single(url.searchParams, 'state') === state &&
    !!code?.trim() && code.length <= 4096;
}

/**
 * Call from the customer login page with its own current session and registration.
 * Return null to use the existing interactive flow. The platform owns consent,
 * identity selection and the authoritative /oauth/authorize decision.
 */
export async function resumeCustomer({ registration, session, loginUrl = location.href,
  apiBase = '/identity/connect/api/platform/v1/', request = fetch }) {
  if (!session || session.realm !== 'customer' || !session.csrf ||
      typeof session.csrf !== 'string' || !session.csrf.trim() ||
      !registration || session.projectId !== registration.projectId ||
      session.canAuthorizeWithoutPrompt !== true) return null;

  const url = new URL(loginUrl);
  if (globalThis.location && url.origin !== globalThis.location.origin) return null;
  const q = url.searchParams;
  const { appInstanceId, projectId, redirectUri } = registration;
  const challenge = single(q, 'challenge');
  const state = single(q, 'state');
  // Only accept the five V2 parameters. Never use an arbitrary return URL or API host.
  if (url.protocol !== 'https:' || url.username || url.password || q.size !== 5 ||
      !appInstanceId || !projectId || !redirectUri ||
      single(q, 'app') !== appInstanceId || single(q, 'project_id') !== projectId ||
      single(q, 'redirect_uri') !== redirectUri ||
      !/^[A-Za-z0-9_-]{20,128}$/.test(state ?? '') ||
      !/^[A-Za-z0-9_-]{43}$/.test(challenge ?? '')) return null;
  const target = new URL(redirectUri);
  const api = new URL(apiBase, url.origin);
  if (target.protocol !== 'https:' || target.username || target.password ||
      target.origin + target.pathname !== redirectUri ||
      api.origin !== url.origin || api.search || api.hash || api.username || api.password ||
      !api.pathname.endsWith('/')) return null;

  const response = await request(new URL('oauth/authorize', api), {
    method: 'POST',
    credentials: 'same-origin',
    redirect: 'error',
    cache: 'no-store',
    referrerPolicy: 'no-referrer',
    headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': session.csrf },
    body: JSON.stringify({ appInstanceId, redirectUri, challenge, state, realm: 'customer' }),
    signal: AbortSignal.timeout(10000),
  });
  if ([401, 403].includes(response.status)) return null;
  if (!response.ok) throw new Error('仓山授权暂不可用。');
  const redirect = (await response.json())?.data?.redirect_uri;
  if (typeof redirect !== 'string' || !isCallback(new URL(redirect), redirectUri, state)) {
    throw new Error('仓山授权回调校验失败。');
  }
  return redirect;
}


// Call on the platform before mounting its existing interactive login UI.
// Do not preserve a previous page containing an authorization request in history.
export async function enterFromPortal({ registration, session, apiBase }) {
  if (window.top !== window.self) return false;
  const next = await resumeCustomer({ registration, session, apiBase });
  if (!next) return false;
  window.location.replace(next);
  return true;
}
