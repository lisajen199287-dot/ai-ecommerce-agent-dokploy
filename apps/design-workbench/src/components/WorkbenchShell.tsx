import { useEffect, useRef, useState, type ReactNode } from 'react';
import {
  Bell, Check, ChevronDown, ChevronRight, ChevronsUpDown, CircleHelp, ClipboardList,
  Database, Headset, LayoutDashboard, Megaphone, Menu, Monitor, PanelLeft, Search,
  Package, Settings2, SlidersHorizontal, Store,
} from 'lucide-react';
import {account,mayVisit,roles} from '../identity';
import {AccountDialog} from './Account';
import {UsersRound} from 'lucide-react';
import { Modal } from './Shared';
import {careGroups} from '../care';
import {groups as marketGroups} from '../market';
import { workspaceModes } from '../workspace-modes';

export const primaryNav = [
  { key: 'home', title: '工作台', route: '/', icon: LayoutDashboard },
  { key: 'insights', title: '商品中心', route: '/insights/opportunities', icon: Package },
  { key: 'ads', title: '广告投放', route: '/ads/integration', icon: Megaphone },
  { key: 'support', title: '智能客服', route: '/support/inbox', icon: Headset },
  { key: 'settings', title: '数据与设置', route: '/data/connections', icon: Database },
  { key: 'tasks', title: '任务中心', route: '/tasks', icon: ClipboardList },
];

const sizes = [['desktop', '自适应'], ['laptop', '小屏'], ['tablet', '平板'], ['phone', '手机']] as const;
type Screen = { key: string; module: string; route: string; title: string };
type ShellProps = {
  children: ReactNode; path: string; params: URLSearchParams; screens: Screen[];
  activeNav: string | null; count: number; go: (route: string, restore?: boolean) => void;
  onSearch: () => void;
};

function Switcher({ label, trigger, children, name }: {
  label: string; trigger: ReactNode; children: ReactNode; name: string;
}) {
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    const node = ref.current!;
    function onOutside(e: Event) {
      if (node.open && !node.contains(e.target as Node)) node.open = false;
    }
    function escape(e: KeyboardEvent) {
      if (e.key === 'Escape' && node.open) {
        node.open = false;
        node.querySelector('summary')?.focus({ preventScroll: true });
      }
    }
    document.addEventListener('pointerdown', onOutside);
    document.addEventListener('focusin', onOutside);
    document.addEventListener('keydown', escape);
    return () => {
      document.removeEventListener('pointerdown', onOutside);
      document.removeEventListener('focusin', onOutside);
      document.removeEventListener('keydown', escape);
    };
  }, []);
  return <details ref={ref} className={'switcher ' + name}>
    <summary aria-label={label} title={label}>{trigger}<ChevronDown size={14} /></summary>
    <div className="switcher-menu" onClick={e => {
      if ((e.target as Element).closest('a,button')) {
        ref.current!.open = false;
        ref.current!.querySelector('summary')?.focus({ preventScroll: true });
      }
    }}>{children}</div>
  </details>;
}

export function WorkbenchShell({ children, path, params, activeNav, screens, go, count, onSearch }: ShellProps) {
  const [size, setSize] = useState<typeof sizes[number][0]>('desktop');
  const [rail, setRail] = useState(false);
  const [openGroup, setOpenGroup] = useState(path === '/ads/integration' ? 'ads' : careGroups[path]?'support':'');
  const [dialog, setDialog] = useState<'nav' | 'display' | 'help' | 'account' | null>(null);
  const area = primaryNav.find(item => item.key === activeNav);
  const pages = screens.filter(item => mayVisit(item.route)&&item.route !== '/data/connections').map(item =>
    item.route === '/ads/strategies' ? { ...item, title: '营销策略生成' } :
    item.route === '/ads/scenarios' ? { ...item, title: '场景化定向' } :
    item.route === '/ads/lookalike' ? { ...item, title: 'Lookalike 扩展' } :
    item.route === '/ads/audiences' ? { ...item, title: '核心受众定向' } :
    item.route === '/ads/profiles' ? { ...item, title: '用户画像建模' } : item);
  const sections = pages.filter(item => item.module === activeNav);
  const inCatalog=path==='/insights/opportunities'&&(params.has('catalog')||params.has('product'));
  const screen = inCatalog ? {title:'商品与选品'} : sections.find(item => item.route === path);
  const modes = workspaceModes(path, params);
  const current = modes.find(mode => mode.active);
  const local = current && current !== modes[0];
  function visit(route: string, restore = true) {
    setDialog(null);
    go(route, restore);
  }
  // Sidebar and breadcrumb switcher share the same page hierarchy and routes.
  function pageLinks(items: Screen[], menu = false) {
    const link = (s: Screen) => <a key={s.key} href={'#' + s.route}
      aria-current={s.route === path && !inCatalog ? 'page' : undefined}
      onClick={e => { e.preventDefault(); visit(s.route+(marketGroups[s.route]&&params.has('demo')?'?demo=1':'')); }}>
      {s.title}
      {menu && !inCatalog && s.route === path && <Check size={16}/>}
    </a>;
    const catalog = items.find(item => item.route === '/insights/opportunities');
    if(items.some(s=>careGroups[s.route]))return Object.keys(careGroups).map(route=>items.find(s=>s.route===route)).filter((s):s is Screen=>!!s).map(link)
    if (!catalog) return items.map(link);
    return <>
      <a href="#/insights/opportunities?catalog=1" aria-current={inCatalog?'page':undefined} onClick={e=>{e.preventDefault();visit('/insights/opportunities?catalog=1',false)}}>商品与选品</a>
      <div className="insight-caption">AI 市场洞察</div>
      {Object.keys(marketGroups).map(route=>items.find(item=>item.route===route)).filter((s):s is Screen=>!!s).map(link)}
    </>;
  }

  const navigation = (mobile: boolean) => <div className="side-content">
    <a className="shell-brand" href="#/" aria-label="AI 电商智能体，回到工作台" onClick={e => { e.preventDefault(); visit('/'); }}>
      <svg width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
        <path d="M2 27 15 5Q17 1 21 5L34 27 23 23 18 14 10 28Q6 34 2 27Z" fill="#57E1C4"/>
        <path d="M18 14 23 5 34 25Q36 30 30 30H14L19 22H23Z" fill="#78A9FF"/>
        <path d="M18 14 22 21 13 21Z" fill="#F1FFFA"/>
      </svg>
      <span className="side-label"><strong>AI 电商智能体</strong><small>电商经营工作台</small></span>
    </a>
    <button className="space-selector" onClick={() => setDialog(account?'account':'display')} title={account?.workspace.name||'演示空间与显示设置'}>
      <Store size={18} /><span className="side-label ac-side-name">{account?.workspace.name||'演示空间'}</span><ChevronsUpDown size={15} />
    </button>
    <nav aria-label="主要导航" className="side-links">
      {primaryNav.filter(item=>mayVisit(item.route)).map(({ key, title, route, icon: Icon }, index) => {
        const subs = pages.filter(s => s.module === key);
        const expanded = openGroup === key;
        return <div className="side-section" key={key}>
          {(index === 0 || index === 4) && <div className="side-caption"><span>{index ? '管理' : '业务导航'}</span></div>}
          <div className={'nav-line' + (key === activeNav ? ' is-current' : '')}>
            <a href={'#' + route} aria-current={key === activeNav ? 'page' : undefined}
              onClick={e => { e.preventDefault(); if (key === 'ads'||key==='insights'||key==='support') setOpenGroup(key); visit(route); }} title={title} aria-label={title}>
              <Icon size={18} aria-hidden="true" /><span className="side-label">{title}</span>
              {!account&&key === 'tasks' && <span className="nav-total">{count}</span>}
            </a>
            {subs.length > 0 && <button className="nav-expand" type="button" aria-label={title + '子菜单'}
              aria-expanded={expanded} onClick={() => setOpenGroup(expanded ? '' : key)}><ChevronRight size={15} /></button>}
          </div>
          {expanded && (mobile || !rail) && <div className="side-pages">
            {pageLinks(subs)}
          </div>}
        </div>;
      })}
    </nav>
    <div className="side-extras">
      {account&&<button title={account.role==='admin'?'成员与权限':'我的账号'} onClick={()=>setDialog('account')}><UsersRound size={17}/><span className="side-label">{account.role==='admin'?'成员与权限':'我的账号'}</span></button>}
      <button title="显示设置" onClick={() => setDialog('display')}><Settings2 size={17}/><span className="side-label">显示设置</span></button>
      <button title="使用帮助" onClick={() => setDialog('help')}><CircleHelp size={17}/><span className="side-label">使用帮助</span></button>
    </div>
  </div>;

  return <>
    <div className={'preview-shell preview-' + size}>
      <div className={'app-frame' + (rail ? ' is-rail' : '')}>
        <a className="skip-link" href="#main-content" onClick={e => { e.preventDefault(); document.getElementById('main-content')?.focus(); }}>跳到主要内容</a>
        <aside className="shell-side">{navigation(false)}</aside>
        <div className="app-main">
          <header className="shell-header">
            <button className="shell-action desktop-toggle" aria-label={rail ? '展开侧栏' : '收起侧栏'} title={rail ? '展开侧栏' : '收起侧栏'}
              onClick={() => setRail(!rail)}><PanelLeft size={19}/></button>
            <button className="shell-action mobile-toggle" aria-label="打开导航" onClick={() => setDialog('nav')}><Menu size={21}/></button>
            <div className="shell-location">
              <span>{area?.title ?? '工作区'}</span>
              {screen && <><ChevronRight size={14} />
                <Switcher name="page-switch" key={path} label={area!.title + '功能组'} trigger={<strong>{screen.title}</strong>}>
                  <nav aria-label={area!.title + '功能组'}>{pageLinks(sections, true)}</nav>
                </Switcher>
              </>}
            </div>
            {path === '/ads/profiles' && (params.get('panel') || params.has('dataset') || params.get('run') === 'preview') &&
              <a className="text-button" href={'#/ads/profiles?run=local&workspace=' + encodeURIComponent(params.get('workspace') || '')}>返回画像建模</a>}
            {path === '/ads/audiences' && (params.get('panel') || params.has('dataset') || params.get('run') === 'preview') &&
              <a className="text-button" href={'#/ads/audiences?run=local&workspace=' + encodeURIComponent(params.get('workspace') || '') + '&profile=' + encodeURIComponent(params.get('profile') || '')}>返回核心受众定向</a>}
            {path === '/ads/strategies' && params.has('job') &&
              <a className="text-button" href={'#/ads/strategies?workspace='+encodeURIComponent(params.get('workspace') || '')}>返回营销策略生成</a>}
            {path === '/ads/scenarios' && (params.has('panel') || params.has('job') || params.has('evaluation') || params.get('run') === 'preview') &&
              <a className="text-button" href={'#/ads/scenarios?workspace='+encodeURIComponent(params.get('workspace') || '')}>返回场景化定向</a>}
            {path === '/ads/lookalike' && (params.has('panel') || params.has('job') || params.get('run') === 'preview') &&
              <a className="text-button" href={'#/ads/lookalike?workspace='+encodeURIComponent(params.get('workspace') || '')}>返回相似人群扩展</a>}
            {!careGroups[path] && !marketGroups[path] && path !== '/ads/profiles' && path !== '/ads/audiences' && path !== '/ads/lookalike' && path !== '/ads/scenarios' && path !== '/ads/strategies' && path !== '/ads/attribution' && path !== '/ads/copywriting' && path !== '/ads/creative' && current && <Switcher name={'mode-switch' + (local ? ' local' : '')} label="切换运行方式"
              key={path + current.route} trigger={<><SlidersHorizontal size={16}/><span>{local ? '本地运行' : '运行方式'}</span></>}>
              <div role="group" aria-label="运行方式">
                {modes.map((mode, i) => <div key={mode.route}>
                  {i === 1 && <div className="menu-caption">本地运行</div>}
                  <button aria-pressed={mode.active} onClick={() => { if (!mode.active) visit(mode.route, false); }}>
                    {mode.label}{mode.active && <Check size={16}/>}
                  </button>
                </div>)}
              </div>
            </Switcher>}
            {account?.role!=='support'&&<button className="shell-search" aria-label="搜索商品、会话和任务" onClick={onSearch}>
              <Search size={16}/><span>搜索商品、会话和任务</span><kbd>{navigator.platform.includes('Mac') ? '⌘ K' : 'Ctrl K'}</kbd>
            </button>
            }
            {mayVisit('/tasks')&&<button className="shell-action shell-notices" aria-label="查看待处理事项" title="查看待处理事项" onClick={() => visit('/tasks')}>
              <Bell size={19}/>{!account&&count > 0 && <i/>}
            </button>
            }
            {account?<button className="shell-user" aria-label="我的账号" title={account.name+' · '+roles[account.role]} onClick={() => setDialog('account')}>{account.name.slice(0,1)}</button>:<button className="shell-user" aria-label="当前预览用户，演示空间" title="演示空间" onClick={() => setDialog('display')}>我</button>}
          </header>
          {children}
          {!account&&!careGroups[path]&&!marketGroups[path]&&<footer className="shell-footer">仅供本地测试与设计预览 · 经营变更未开放</footer>}
        </div>
      </div>
    </div>
    {dialog==='account'&&account&&<AccountDialog user={account} close={()=>setDialog(null)}/>}
    {dialog === 'nav' && <Modal title="导航" onClose={() => setDialog(null)}><div className="shell-drawer">{navigation(true)}</div></Modal>}
    {dialog === 'display' && <Modal title={account?'显示设置':'演示空间'} onClose={() => setDialog(null)}>
      <div className="modal-body display-info">
        <h3><Monitor size={18}/> 显示设置</h3>
        <div className="viewport-controls" role="group" aria-label="预览宽度">
          {sizes.map(([id, title]) => <button key={id} aria-pressed={size === id} onClick={() => setSize(id)}>{title}</button>)}
        </div>
        {!account&&<p>当前为本地测试与设计预览。预览草稿仅在当前会话中保留，刷新后会重置。</p>}
        {!account&&<p>本地运行可保存测试资料，也可读取指定授权店铺。经营变更未开放。</p>}
      </div>
      <footer className="modal-footer"><button className="button primary" onClick={() => setDialog(null)}>完成</button></footer>
    </Modal>}
    {dialog === 'help' && <Modal title="使用帮助" onClose={() => setDialog(null)}>
      <div className="modal-body display-info">
        <h3>切换功能</h3><p>展开左侧模块的子菜单，或点击顶部的当前功能名称切换页面。按 Ctrl K 或 ⌘ K 搜索商品、会话和任务。</p>
        <h3>查看测试数据</h3><p>在「数据与设置」中选择「本地运行」并连接经营空间。支持本地运行的页面，可使用右上角的「运行方式」切换。</p>
        <p>当前仅供测试和预览。不会向外部渠道提交广告或发送顾客消息。</p>
      </div>
    </Modal>}
  </>;
}

