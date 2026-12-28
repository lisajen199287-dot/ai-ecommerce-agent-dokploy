import {useEffect, useRef, useState} from 'react';
import {Check, Copy, Sparkles, TriangleAlert} from 'lucide-react';
import {PageHeader} from '../components/Shared';
import {connect, type Context} from '../integration-service';
import {localRequest, type Page, type Version} from '../local-api';
import type {ProductRead} from '../local-selling-points';
import '../member.css';
import '../guided-copy.css';

type Product = {id: string; title: string; version: Version; points: {category: string; claim: string}[]};
type Risk = {term: string; start: number; end: number; reason: string};
type Candidate = {style: string; text: string; risks: Risk[]};
const categories: Record<string, string> = {function:'功能', material:'材质', audience:'适用人群', scenario:'使用场景', other:'其他特点'};
const example = '随行保温杯，容量 450ml。采用 316 不锈钢内胆，旋盖防漏，可保温 6 小时。适合上班族和学生，方便通勤或上课时随身携带。';
const root = (ctx: Context) => '/local/workspaces/' + encodeURIComponent(ctx.workspace);
function post<T>(ctx: Context, action: string, data: Record<string, string>, signal?: AbortSignal) {
  return localRequest<T>(root(ctx) + '/guided-copy/' + action, ctx.session.token, {
    method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(data), signal,
  });
}

function Draft({item, ctx, title}: {item: Candidate; ctx: Context; title: string}) {
  const [text, edit] = useState(item.text);
  const [risks, setRisks] = useState<Risk[] | null>(item.risks);
  const [error, warn] = useState('');
  const [copied, setCopied] = useState('');
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (text === item.text) { setRisks(item.risks); return; }
    if (!text.trim()) { setRisks([]); return; }
    const task = new AbortController();
    const timer = window.setTimeout(() => {
      post<Risk[]>(ctx, 'check', {text}, task.signal).then(data => {
        if (!task.signal.aborted) setRisks(data);
      }).catch(() => { if (!task.signal.aborted) warn('检查未完成，请重试。'); });
    }, 350);
    return () => { window.clearTimeout(timer); task.abort(); };
  }, [text, item, ctx]);
  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(text);
    } catch {
      area.current?.select();
      setCopied('manual');
    }
  }
  return <article className="gc-draft">
    <div className="mp-between">
      <div className="mp-inline">
        <h3>{item.style}</h3>
        <span className={risks?.length || error ? 'gc-risk' : 'gc-check'} role="status">
          {error || (!text.trim() ? '' : risks === null ? '正在检查…' : risks.length ?
            <><TriangleAlert size={14}/>发现 {risks.length} 处风险词</> : <><Check size={14}/>未命中风险词</>)}
        </span>
      </div>
      <div className="mp-inline">
        <button className="text-button" disabled={!text.trim() || !risks} onClick={() => {
          sessionStorage.setItem('aiec-art-copy:' + ctx.workspace, JSON.stringify({title, style:item.style, text, risks, picked:true}));
          location.hash = '#/ads/creative?workspace=' + encodeURIComponent(ctx.workspace);
        }}>用于图文</button>
      <button className="text-button" disabled={!text.trim()} onClick={copy} aria-label={'复制' + item.style + '文案'}>
        <Copy size={14}/>{copied && copied === text ? '已复制' : copied === 'manual' ? '已选中，请手动复制' : '复制文案'}
      </button>
      </div>
    </div>
    <textarea ref={area} aria-label={item.style + '文案'} rows={2} maxLength={2000} value={text}
      onChange={e => { setRisks(null); warn(''); setCopied(''); edit(e.target.value); }}/>
    {!!risks?.length && <div className="gc-warnings">
      {risks.map((r, index) => <div key={index}>
        <button title="定位到文案中的风险词" onClick={() => {
          area.current?.focus(); area.current?.setSelectionRange(r.start, r.end);
        }}>{text.slice(r.start, r.end)}</button>
        {r.reason}
      </div>)}
    </div>}
  </article>;
}

export default function GuidedCopy({params}: {params: URLSearchParams}) {
  const [ctx, setCtx] = useState<Context>();
  const [catalog, setCatalog] = useState<Product[]>([]);
  const [source, input] = useState('');
  const [product, choose] = useState<Product>();
  const [items, show] = useState<Candidate[]>([]);
  const [busy, status] = useState('');
  const [error, warn] = useState('');
  const [retry, reconnect] = useState(0);
  const active = useRef(0);
  const requested = params.get('workspace') || '';
  useEffect(() => {
    const ticket = ++active.current;
    const controller = new AbortController();
    warn('');
    (async() => {
      const c = await connect(requested || sessionStorage.getItem('aiec-local-workspace') || '');
      if (ticket !== active.current) return;
      if (requested && requested !== c.workspace) throw new Error('当前经营空间不可用，请重新进入。');
      sessionStorage.setItem('aiec-local-workspace', c.workspace);
      setCtx(c);
      const products: Product[] = [];
      let cursor: string | null = null;
      do {
        const page: Page<ProductRead> = await localRequest(root(c) + '/selling-points/products?limit=100' +
          (cursor ? '&cursor=' + encodeURIComponent(cursor) : ''), c.session.token, {signal: controller.signal});
        for (const {product:p} of page.items) if (p.selling_points.length) {
          products.push({id:p.product_id, title:p.title, version:p.version, points:p.selling_points});
        }
        cursor = page.page.has_more ? page.page.next_cursor : null;
      } while (cursor && ticket === active.current);
      if (ticket === active.current) setCatalog(prev => [...prev, ...products.filter(p => !prev.some(v => v.id === p.id))]);
    })().catch(e => { if (ticket === active.current) warn(e.message); });
    return () => { active.current++; controller.abort(); };
  }, [requested, retry]);

  function change(value: string, saved?: Product) {
    input(value); choose(saved); show([]); warn('');
  }
  async function generate() {
    if (!ctx || busy) return;
    if (!product && !source.trim()) { warn('请粘贴商品链接或详情，也可以点击「填入示例」。'); return; }
    const ticket = active.current;
    show([]); warn('');
    let saved = product;
    try {
      if (!saved) {
        status('正在提取商品卖点…');
        const value = await post<Product>(ctx, 'extract', {source:source.trim()});
        if (ticket !== active.current) return;
        saved = value;
        choose(value);
        setCatalog(old => [value, ...old.filter(p => p.id !== value.id)]);
      }
      status('正在生成三种文案并检查风险词…');
      const result = await post<Candidate[]>(ctx, 'generate', {id:saved.id, version:saved.version.id});
      if (ticket === active.current) show(result);
    } catch(e) { if (ticket === active.current) warn((e as Error).message); }
    finally { if (ticket === active.current) status(''); }
  }

  return <section className="mp gc">
    <PageHeader title="AI 文案生成" description="粘贴商品详情或链接，自动提取卖点、生成三种文案并检查广告违禁词。"
      action={ctx && ctx.session.workspaces.length > 1 ? <select aria-label="经营空间" value={ctx.workspace}
        disabled={!!busy} onChange={e => {location.hash = '#/ads/copywriting?workspace=' + encodeURIComponent(e.target.value);}}>
        {ctx.session.workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
      </select> : undefined}/>
    <section className="mp-panel">
      <div className="mp-between gc-tools">
        <h2>商品资料</h2>
        <div className="mp-inline">
          {catalog.length > 0 && <select aria-label="使用已保存的商品卖点" disabled={!!busy} value={source ? '' : product?.id || ''}
            onChange={e => change('', catalog.find(p => p.id === e.target.value))}>
            <option value="">选择已存商品</option>
            {catalog.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>}
          <button className="text-button" disabled={!!busy} onClick={() => change(example)}>填入示例</button>
        </div>
      </div>
      {(!product || source) && <textarea aria-label="商品详情或链接" disabled={!!busy} rows={3} maxLength={12000}
        value={source} onChange={e => change(e.target.value)}
        placeholder="粘贴公开的 HTTPS 商品链接，或填写商品名称、功能、材质和适用人群等信息。"/>}
      {product && <div className="gc-points">
        <div className="mp-between"><strong>{product.title}</strong><span><Check size={14}/>卖点已存入商品库</span></div>
        <dl>{product.points.map((point,i) => <div key={i}><dt>{categories[point.category] || '特点'}</dt><dd>{point.claim}</dd></div>)}</dl>
      </div>}
      {error && <div className="mp-error" role="alert">{error} {!ctx && <button className="text-button" onClick={() => reconnect(n => n+1)}>重新连接</button>}</div>}
      <div className="mp-between gc-submit">
        <p role="status">{busy || (product ? '文案模型将根据以上卖点生成三种风格的文案。' : '生成时会将商品资料发送给文案模型并保存卖点，请使用公开或示例资料。')}</p>
        <button className="button primary" disabled={!ctx || !!busy} onClick={generate}>
          <Sparkles size={16}/>{busy ? '生成中…' : items.length ? '重新生成' : '生成 3 版文案'}
        </button>
      </div>
    </section>
    {!!items.length && ctx && <section className="mp-panel gc-output">
      <h2>备选文案</h2>
      <p>可直接修改，系统会重新检查风险词。请核实文案中的商品描述。</p>
      {items.map(item => <Draft key={item.style} title={product?.title || ''} item={item} ctx={ctx}/>)}
    </section>}
  </section>;
}
