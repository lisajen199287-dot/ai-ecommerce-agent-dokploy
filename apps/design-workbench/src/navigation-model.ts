export type NavigationTarget = { kind: 'page'; route: string } | { kind: 'product' | 'conversation' | 'plan'; id: string };
type ProductRef = { id: string; name: string; english: string; sku: string };
type ConversationRef = { id: string; name: string; subject: string; ownership: 'assistant' | 'pending' | 'human' };
type PlanRef = { id: string; name: string; status: string };
type PageRef = { route: string; title: string; detail: string };
export type PreviewTask = { id: string; title: string; object: string; status: string; target: NavigationTarget };
export type NavigationEntry = { key: string; type: string; title: string; detail: string; aliases: string[]; target: NavigationTarget };
const objectRoutes = { product: '/insights/opportunities', conversation: '/support/inbox', plan: '/ads/strategies' } as const;
const ownership = { assistant: '待回复', pending: '待人工接管', human: '人工处理中' };

export function previewTasks(products: readonly ProductRef[], plans: readonly PlanRef[], conversations: readonly ConversationRef[]): PreviewTask[] {
  const tasks: PreviewTask[] = [];
  const product = products.find(item => item.id === 'camp-table');
  const plan = plans.find(item => item.id === 'PLAN-021');
  const conversation = conversations.find(item => item.id === 'CS-1042');
  if (product) tasks.push({ id: 'profit-review', title: '利润核验', object: product.name, status: '核对商品后测算', target: { kind: 'product', id: product.id } });
  if (plan) tasks.push({ id: 'budget-review', title: '预算审核', object: plan.name, status: plan.status, target: { kind: 'plan', id: plan.id } });
  if (conversation) tasks.push({ id: 'handoff-review', title: '人工接续', object: `会话${conversation.id}`, status: ownership[conversation.ownership], target: { kind: 'conversation', id: conversation.id } });
  return tasks;
}

export function navigationIndex(pages: readonly PageRef[], products: readonly ProductRef[], conversations: readonly ConversationRef[], plans: readonly PlanRef[], tasks: readonly PreviewTask[]): NavigationEntry[] {
  const entries: NavigationEntry[] = [];
  for (const page of pages) {
    const existing = entries.find(item => item.target.kind === 'page' && item.target.route === page.route);
    if (existing) { existing.aliases.push(page.title, page.detail); continue; }
    entries.push({ key: `page:${page.route}`, type: '功能', title: page.title, detail: page.detail, aliases: [], target: { kind: 'page', route: page.route } });
  }
  entries.push(...products.map(item => ({ key: `product:${item.id}`, type: '商品', title: item.name, detail: item.sku, aliases: [item.english], target: { kind: 'product' as const, id: item.id } })));
  entries.push(...conversations.map(item => ({ key: `conversation:${item.id}`, type: '会话', title: `${item.id} / ${item.name}`, detail: item.subject, aliases: [ownership[item.ownership]], target: { kind: 'conversation' as const, id: item.id } })));
  entries.push(...plans.map(item => ({ key: `plan:${item.id}`, type: '计划', title: item.name, detail: `${item.id} / ${item.status}`, aliases: [], target: { kind: 'plan' as const, id: item.id } })));
  entries.push(...tasks.map(item => ({ key: `task:${item.id}`, type: '任务', title: item.title, detail: `${item.object} / ${item.status}`, aliases: [], target: item.target })));
  return entries;
}

const normalized = (text: string) => text.normalize('NFKC').toLocaleLowerCase().trim();
export function searchNavigation(entries: readonly NavigationEntry[], query: string, limit = 9) {
  const terms = normalized(query).split(/\s+/).filter(Boolean);
  const matches = terms.length ? entries.filter(item => { const text = normalized([item.type, item.title, item.detail, ...item.aliases].join(' ')); return terms.every(term => text.includes(term)); }) : [];
  return { items: matches.slice(0, Number.isFinite(limit) ? Math.max(1, Math.floor(limit)) : 9), total: matches.length };
}

export function targetAddress(target: NavigationTarget, remembered: Readonly<Record<string, string>> = {}) {
  if (target.kind === 'page') return remembered[target.route] || target.route;
  const route = objectRoutes[target.kind];
  const previous = remembered[route] || route;
  const at = previous.indexOf('?');
  const query = new URLSearchParams(at < 0 ? '' : previous.slice(at + 1));
  query.set(target.kind, target.id);
  return `${route}?${query}`;
}

export function addressedObject(address: string, kind: keyof typeof objectRoutes) {
  const at = address.indexOf('?');
  if ((at < 0 ? address : address.slice(0, at)) !== objectRoutes[kind] || at < 0) return null;
  return new URLSearchParams(address.slice(at + 1)).get(kind);
}

export function navigationSection(path: string, screens: readonly { route: string; module: string }[]) {
  if (path === '/') return 'home';
  if (path === '/tasks') return 'tasks';
  if (!screens.some(item => item.route === path)) return null;
  return ({ insights: 'insights', ads: 'ads', support: 'support', data: 'settings' } as Record<string, string>)[path.split('/')[1]] || null;
}
