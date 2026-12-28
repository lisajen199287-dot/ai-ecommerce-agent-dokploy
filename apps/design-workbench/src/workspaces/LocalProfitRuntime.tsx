import { useEffect, useMemo, useRef, useState } from 'react';
import { ArrowRight, Copy, Plus, RefreshCw, Save, X } from 'lucide-react';
import { Modal, Status } from '../components/Shared';
import { command, localRequest, mergePages, type Session, type Page, type Summary } from '../local-api';
import { costLabels, emptyProfitDraft, formatProfitMoney, marginText, percentFromRatio, profitDraftEdited, profitRequests, readProfitSession, restoreProfitDraft, totalCostText,
  type CostField, type ProfitBasis, type ProfitDraft, type ProfitResult, type ProfitRules, type ProfitScenario, type ProfitSummary, type QuotedProfit, type SavedProfit } from '../local-profit';
import '../local-profit.css';

type Products = { dataset_version: ProfitBasis['dataset_version']; name: string; items: { available: boolean; basis: ProfitBasis | null; record_id?: string; problem: string | null }[] };
type Change = { kind: 'basis'; basis: ProfitBasis } | { kind: 'manual' } | { kind: 'sample' } | { kind: 'currency'; currency: string } | { kind: 'workspace'; id: string } | { kind: 'copy'; value: SavedProfit };
function storedWorkspace(session: Session | null) { let saved = ''; try { saved = sessionStorage.getItem('aiec-local-workspace') || ''; } catch {} return session?.workspaces.some(w => w.id === saved) ? saved : session?.workspaces[0]?.id || ''; }
const draftKey = (workspace: string) => 'aiec-profit-draft:' + workspace;
function draftFromStorage(workspace: string) { try { return restoreProfitDraft(JSON.parse(sessionStorage.getItem(draftKey(workspace)) || 'null'), workspace); } catch { return emptyProfitDraft(workspace); } }
const originNames: Record<string, string> = { fictional: '虚构样例', vendor_test_api: '渠道开发环境API', unverified_upload: '未核验上传', first_party: '应用内处理', vendor_sample: '厂商样例' };

function Comparison({ scenarios, caption }: { scenarios: (QuotedProfit | ProfitScenario)[]; caption: string }) {
  return <><div className="local-profit-table" role="region" aria-label={caption} tabIndex={0}><table><caption>{caption}</caption><thead><tr><th>定价情景</th><th>销售单价</th><th>平台费用</th><th>单件利润</th><th>利润率</th><th>盈亏平衡投放</th></tr></thead><tbody>{scenarios.map(s => <tr key={s.name}><th scope="row">{s.name}</th><td>{formatProfitMoney(s.input.price)}</td><td>{formatProfitMoney(s.result.data.fee)}</td><td>{formatProfitMoney(s.result.data.profit)}</td><td>{marginText(s.result)}</td><td>{formatProfitMoney(s.result.data.break_even_advertising)}</td></tr>)}</tbody></table></div><div className="local-profit-comparison-mobile" aria-label={caption}>{scenarios.map(s => <article key={s.name}><h3>{s.name}</h3><dl className="local-profit-ledger"><div><dt>销售单价</dt><dd>{formatProfitMoney(s.input.price)}</dd></div><div><dt>单件利润</dt><dd>{formatProfitMoney(s.result.data.profit)}</dd></div><div><dt>利润率</dt><dd>{marginText(s.result)}</dd></div></dl><details><summary>查看平台费用与盈亏平衡投放</summary><p>平台费用：{formatProfitMoney(s.result.data.fee)}</p><p>盈亏平衡投放：{formatProfitMoney(s.result.data.break_even_advertising)}</p></details></article>)}</div></>;
}

export function LocalProfitRuntime({ requestedDataset }: { requestedDataset?: string | null }) {
  const [session, setSession] = useState<Session | null>(readProfitSession);
  const [workspace, setWorkspace] = useState(() => storedWorkspace(readProfitSession()));
  const [draft, setDraft] = useState<ProfitDraft>(() => draftFromStorage(storedWorkspace(readProfitSession())));
  const [rules, setRules] = useState<ProfitRules | null>(null);
  const [datasets, setDatasets] = useState<Summary[]>([]);
  const [datasetCursor, setDatasetCursor] = useState<string | null>(null);
  const [datasetId, setDatasetId] = useState(requestedDataset || draft.basis?.dataset_version.id || '');
  const [products, setProducts] = useState<Products | null>(null);
  const [recordId, setRecordId] = useState('');
  const [basisVerified, setBasisVerified] = useState(!draft.basis);
  const [history, setHistory] = useState<ProfitSummary[]>([]);
  const [historyCursor, setHistoryCursor] = useState<string | null>(null);
  const [opened, setOpened] = useState<SavedProfit | null>(null);
  const [quote, setQuote] = useState<{ key: string; scenarios: QuotedProfit[] } | null>(null);
  const [calculating, setCalculating] = useState(false);
  const [refreshSerial, setRefreshSerial] = useState(0);
  const [busy, setBusy] = useState(false);
  const busyRef = useRef(false);
  const [serviceError, setServiceError] = useState('');
  const [sourceError, setSourceError] = useState('');
  const [calculationError, setCalculationError] = useState('');
  const [notice, setNotice] = useState('');
  const [pending, setPending] = useState<Change | null>(null);
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [savedKey, setSavedKey] = useState('');
  const scope = useRef(0);
  const extraHeading = useRef<HTMLHeadingElement>(null);
  const historyHeading = useRef<HTMLHeadingElement>(null);
  const errorHeading = useRef<HTMLParagraphElement>(null);
  const base = '/local/workspaces/' + workspace + '/profit';
  const prepared = useMemo(() => profitRequests(draft, rules), [draft, rules]);
  const current = !calculating && !!quote && !!prepared.key && quote.key === prepared.key && basisVerified;
  const saveKey = prepared.key + ':' + draft.name;
  const selectedBasis = (products?.dataset_version.id === datasetId ? products : null)?.items.find(item => item.available && item.basis?.record_id === recordId)?.basis || null;

  useEffect(() => { if (draft.workspace === workspace) try { sessionStorage.setItem(draftKey(workspace), JSON.stringify(draft)); } catch { /* The visible draft remains editable. */ } }, [draft, workspace]);
  useEffect(() => { if (opened) historyHeading.current?.focus(); }, [opened?.version.id]);
  useEffect(() => { if (serviceError) errorHeading.current?.focus({ preventScroll: true }); }, [serviceError]);
  const refresh = async (epoch = scope.current) => {
    if (!session || !workspace) return;
    const [policy, versions, saved] = await Promise.all([
      localRequest<ProfitRules>(base + '/rules', session.token),
      localRequest<Page<Summary>>('/v1/workspaces/' + workspace + '/datasets?purpose=analytics&limit=100', session.token),
      localRequest<Page<ProfitSummary>>(base + '/scenarios?purpose=analytics&limit=20', session.token),
    ]);
    if (epoch !== scope.current) return;
    setRules(policy); setDatasets(versions.items); setDatasetCursor(versions.page.next_cursor); setHistory(saved.items); setHistoryCursor(saved.page.next_cursor); setServiceError(''); setRefreshSerial(value => value + 1);
  };
  useEffect(() => {
    const epoch = ++scope.current;
    setRules(null); setDatasets([]); setProducts(null); setHistory([]); setOpened(null); setQuote(null); setServiceError(''); setSourceError(''); setCalculationError(''); setSavedKey(''); setNotice('');
    void refresh(epoch).catch(error => { if (epoch === scope.current) setServiceError(error.message); });
    return () => { scope.current++; };
  }, [workspace, session?.token]);
  useEffect(() => {
    let stopped = false; const epoch = scope.current;
    setProducts(null); setRecordId(''); setSourceError('');
    if (session && workspace && datasetId) void localRequest<Products>(base + '/products?purpose=analytics&dataset=' + encodeURIComponent(datasetId), session.token).then(value => {
      if (!stopped && epoch === scope.current) { setProducts(value); setRecordId(draft.basis?.dataset_version.id === value.dataset_version.id && value.items.some(item => item.available && item.basis?.record_id === draft.basis?.record_id) ? draft.basis.record_id : value.items.find(item => item.available)?.basis?.record_id || ''); }
    }).catch(error => { if (!stopped && epoch === scope.current) setSourceError(error.message); });
    return () => { stopped = true; };
  }, [datasetId, workspace, session?.token]);
  const basisRef = draft.basis && draft.basis.dataset_version.id + ':' + draft.basis.dataset_version.sha256 + ':' + draft.basis.record_id;
  useEffect(() => {
    let stopped = false; const epoch = scope.current;
    setBasisVerified(!draft.basis);
    const basis = draft.basis;
    if (basis && session) void localRequest<Products>(base + '/products?purpose=analytics&dataset=' + encodeURIComponent(basis.dataset_version.id), session.token).then(value => {
      if (stopped || epoch !== scope.current) return;
      const actual = value.items.find(item => item.available && item.basis?.record_id === basis.record_id)?.basis;
      if (!actual || actual.dataset_version.sha256 !== basis.dataset_version.sha256) { setSourceError('原商品依据当前不可用，请重新选择明确的版本。'); return; }
      setDraft(d => ({ ...d, basis: actual })); setBasisVerified(true);
    }).catch(error => { if (!stopped && epoch === scope.current) setSourceError(error.message); });
    return () => { stopped = true; };
  }, [basisRef, workspace, session?.token]);
  useEffect(() => {
    const abort = new AbortController(); let stopped = false; const epoch = scope.current;
    setCalculationError('');
    if (!session || !prepared.key) { setCalculating(false); return; }
    setCalculating(true);
    const key = prepared.key;
    const timer = setTimeout(() => {
      void Promise.all(prepared.scenarios.map(async item => ({ ...item, result: await localRequest<ProfitResult>('/v1/workspaces/' + workspace + '/profit:calculate', session.token, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(item.input), signal: abort.signal }) }))).then(scenarios => {
        if (!stopped && epoch === scope.current) { setQuote({ key, scenarios }); setCalculating(false); }
      }).catch(error => { if (!stopped && epoch === scope.current) { setCalculationError(error.message); setCalculating(false); } });
    }, 350);
    return () => { stopped = true; clearTimeout(timer); abort.abort(); };
  }, [prepared.key, session?.token, workspace, refreshSerial]);

  const act = async (action: () => Promise<void>) => {
    if (busyRef.current) return;
    busyRef.current = true; setBusy(true); setServiceError(''); const epoch = scope.current;
    try { await action(); } catch (error) { if (epoch === scope.current) setServiceError(error instanceof Error ? error.message : '操作未完成，草稿已保留。'); }
    finally { busyRef.current = false; setBusy(false); }
  };
  const connect = () => act(async () => {
    const next = await localRequest<Session>('/local/session', '', { method: 'POST' });
    const id = next.workspaces.some(w => w.id === workspace) ? workspace : next.workspaces[0].id;
    try { sessionStorage.setItem('aiec-local-session', JSON.stringify(next)); sessionStorage.setItem('aiec-local-workspace', id); } catch { /* The current in-memory connection still works. */ }
    if (id !== workspace) change({ kind: 'workspace', id });
    setSession(next);
  });
  const change = (next: Change) => {
    setTouched({}); setNotice(''); setSavedKey('');
    if (next.kind === 'workspace') {
      scope.current++; setQuote(null); setProducts(null); setOpened(null); setHistory([]); setRules(null);
      try { sessionStorage.setItem(draftKey(workspace), JSON.stringify(draft)); sessionStorage.setItem('aiec-local-workspace', next.id); } catch { /* In-memory selection still works. */ }
      const restored = draftFromStorage(next.id); setWorkspace(next.id); setDraft(restored); setDatasetId(restored.basis?.dataset_version.id || '');
    } else if (next.kind === 'basis') {
      setBasisVerified(false); setDraft({ ...emptyProfitDraft(workspace, next.basis.observed_price.currency), basis: next.basis, price: next.basis.observed_price.amount });
    } else if (next.kind === 'sample') setDraft(d => ({ ...d, purchase: '30', logistics: '8', advertising: '5', tax: '2', feePercent: '3', confirmed: false }));
    else if (next.kind === 'manual' || next.kind === 'currency') { setBasisVerified(true); setDraft(emptyProfitDraft(workspace, next.kind === 'currency' ? next.currency : draft.currency)); }
    else {
      const source = next.value.scenarios[0].input;
      const price = (index: number) => next.value.scenarios[index]?.input.price.amount || '';
      setDraft({ ...emptyProfitDraft(workspace, source.price.currency), name: next.value.name.slice(0, 190) + ' / 新草稿', basis: next.value.basis, price: price(0), purchase: source.purchase.amount, logistics: source.logistics.amount, advertising: source.advertising.amount, tax: source.tax.amount, feePercent: percentFromRatio(source.platform_fee_ratio), alternativeA: price(1), alternativeB: price(2), other: source.other_costs.map(c => ({ name: c.name, amount: c.amount.amount })) });
      setDatasetId(next.value.basis?.dataset_version.id || ''); setRecordId(next.value.basis?.record_id || '');
    }
  };
  const requestChange = (next: Change) => profitDraftEdited(draft) ? setPending(next) : change(next);
  const edit = (key: keyof ProfitDraft, value: string) => { setDraft(d => ({ ...d, [key]: value, confirmed: key === 'name' ? d.confirmed : false })); setTouched(t => ({ ...t, [key]: true })); };
  const save = () => act(async () => {
    if (!session || !current || !draft.confirmed || !draft.name.trim()) return;
    const epoch = scope.current;
    const value = await command<SavedProfit>(base + '/scenarios', session.token, { name: draft.name, basis: draft.basis && { dataset_version: draft.basis.dataset_version, record_id: draft.basis.record_id }, scenarios: prepared.scenarios, costs_confirmed: true });
    if (epoch !== scope.current) return;
    const saved = await localRequest<SavedProfit>(base + '/scenarios/' + value.version.id + '?purpose=analytics', session.token);
    if (epoch !== scope.current) return;
    setSavedKey(saveKey); setNotice('方案已保存为固定版本。可继续修改参数，旧版本保留。'); setOpened(saved); await refresh(epoch);
  });
  const more = (kind: 'versions' | 'history') => act(async () => {
    if (!session) return; const epoch = scope.current;
    if (kind === 'versions' && datasetCursor) {
      const page = await localRequest<Page<Summary>>('/v1/workspaces/' + workspace + '/datasets?purpose=analytics&limit=100&cursor=' + datasetCursor, session.token);
      if (epoch === scope.current) { setDatasets(old => mergePages(old, page.items, v => v.version.id)); setDatasetCursor(page.page.next_cursor); }
    } else if (historyCursor) {
      const page = await localRequest<Page<ProfitSummary>>(base + '/scenarios?purpose=analytics&limit=20&cursor=' + historyCursor, session.token);
      if (epoch === scope.current) { setHistory(old => mergePages(old, page.items, v => v.version.id)); setHistoryCursor(page.page.next_cursor); }
    }
  });
  const sample = () => { const next: Change = { kind: 'sample' }; ['purchase', 'logistics', 'advertising', 'tax', 'feePercent'].some(k => draft[k as CostField] !== '') ? setPending(next) : change(next); };
  const addOther = () => { const index = draft.other.length; setDraft(d => ({ ...d, other: [...d.other, { name: '', amount: '' }], confirmed: false })); requestAnimationFrame(() => document.getElementById('local-profit-other-name-' + index)?.focus()); };
  const removeOther = (index: number) => { setDraft(d => ({ ...d, other: d.other.filter((_, i) => i !== index), confirmed: false })); setTouched({}); requestAnimationFrame(() => extraHeading.current?.focus({ preventScroll: true })); };
  const displayed = quote?.scenarios[0];
  const errorFor = (key: string) => touched[key] && prepared.errors[key] ? prepared.errors[key] : '';
  const historicalOrigins = opened?.availability?.current_source_origins?.map(o => originNames[o.current_origin] || o.current_origin).filter((v, i, all) => all.indexOf(v) === i).join('、');

  return <div className="local-profit">
    <section className="local-profit-scope"><div><strong>本地试算</strong><p>商品依据与成本假设分别保存，费用及舍入口径待业务确认。</p></div><label className="form-field">经营空间<select aria-label="利润经营空间" value={workspace} disabled={!session || busy} onChange={e => requestChange({ kind: 'workspace', id: e.target.value })}>{session?.workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label><button className="button secondary" disabled={busy} onClick={connect}><RefreshCw size={16} />{session ? '重新连接本地服务' : '连接本地服务'}</button></section>
    {serviceError && <p className="field-error" role="alert" tabIndex={-1} ref={errorHeading}>{serviceError}</p>}{(serviceError || calculationError) && session && <button className="button secondary" disabled={busy} onClick={() => act(refresh)}><RefreshCw size={16} />刷新口径并重算</button>}
    {!session ? <p>连接本地服务后，选择已保存商品或填写明确定价，结果与方案可持续查看。</p> : <>
      <section className="local-profit-source"><h2>选择商品依据</h2><div className="local-profit-source-controls"><label className="form-field">已保存的数据版本<select value={datasetId} disabled={busy} onChange={e => setDatasetId(e.target.value)}><option value="">人工定价；暂不选择商品版本</option>{requestedDataset && !datasets.some(d => d.version.id === requestedDataset) && <option value={requestedDataset}>指定版本（等待核对）</option>}{datasets.map(d => <option value={d.version.id} key={d.version.id}>{d.name} / {d.accepted_count.value}条 / {d.version.sha256.slice(0, 8)}</option>)}</select></label>{datasetCursor && <button className="button quiet" disabled={busy} onClick={() => more('versions')}>加载更早版本</button>}{datasetId && <label className="form-field">商品规格<select value={recordId} disabled={busy || !products} onChange={e => setRecordId(e.target.value)}>{products?.items.map((item, index) => <option key={item.basis?.record_id || item.record_id || index} disabled={!item.available} value={item.basis?.record_id || item.record_id}>{item.basis ? item.basis.name + ' / ' + (item.basis.variant_title || item.basis.sku || item.basis.variant_id || item.basis.record_id) + ' / ' + formatProfitMoney(item.basis.observed_price) : '记录' + item.record_id + '：' + item.problem}</option>)}</select></label>}<button className="button secondary" disabled={busy || !selectedBasis} onClick={() => selectedBasis && requestChange({ kind: 'basis', basis: selectedBasis })}>采用所选规格售价<ArrowRight size={16} /></button></div>{sourceError && <p className="field-error" role="status">{sourceError}</p>}{datasetId && !products && !sourceError && <p role="status">正在核对版本中的商品规格…</p>}{products && !products.items.length && <p>该固定版本没有可试算的规格，请先检查数据质量。</p>}{draft.basis ? <div className="local-profit-basis"><div><strong>当前依据：{draft.basis.name} / {draft.basis.variant_title || draft.basis.record_id}</strong><p>{originNames[draft.basis.origin] || draft.basis.origin} · {draft.basis.source_name} · 固定版本 {draft.basis.dataset_version.sha256.slice(0, 12)}</p><p>来源售价 {formatProfitMoney(draft.basis.observed_price)}；下方售价可作独立情景假设。</p>{draft.basis.observed_at && <p>商品读取观察时间：{new Date(draft.basis.observed_at).toLocaleString()}</p>}</div><button className="button quiet" disabled={busy} onClick={() => requestChange({ kind: 'manual' })}>改用人工定价</button></div> : <p>当前为人工定价。采购、物流、投放、税费和费率均需明确填写；未知保持空白。</p>}</section>
      <div className="profit-layout"><section className="profit-form local-profit-form"><div className="section-heading"><h2>单件成本假设</h2><button className="button quiet" disabled={busy || !rules} onClick={sample}>填入虚构成本样例</button></div><p>必填项为售价、采购、物流、投放、税费及平台费率。0表示明确不计该项。</p><label className="form-field">试算币种<select value={draft.currency} disabled={busy || !!draft.basis || !rules} onChange={e => requestChange({ kind: 'currency', currency: e.target.value })}>{rules && rules.currencies[draft.currency] === undefined && <option value={draft.currency}>待核对币种：{draft.currency}</option>}{Object.keys(rules?.currencies || { [draft.currency]: 2 }).map(code => <option key={code}>{code}</option>)}</select>{prepared.errors.currency && <small className="field-error">{prepared.errors.currency}</small>}</label><div className="field-grid">{(Object.keys(costLabels) as CostField[]).map(key => <label className="form-field" key={key} htmlFor={'local-profit-' + key}>{costLabels[key]}（必填）<span className="input-unit"><input id={'local-profit-' + key} inputMode="decimal" type="text" value={draft[key]} maxLength={key === 'feePercent' ? 12 : 40} disabled={busy} aria-required="true" aria-invalid={!!errorFor(key)} aria-describedby={errorFor(key) ? 'local-profit-error-' + key : undefined} onChange={e => edit(key, e.target.value)} /><span>{key === 'feePercent' ? '%' : draft.currency + ' / 件'}</span></span>{errorFor(key) && <small id={'local-profit-error-' + key} className="field-error">{errorFor(key)}</small>}</label>)}</div>
        <div className="local-profit-other"><div className="section-heading"><h3 ref={extraHeading} tabIndex={-1}>额外单件成本</h3><button className="button quiet" disabled={busy || draft.other.length >= 100} onClick={addOther}><Plus size={16} />添加成本项</button></div>{draft.other.length ? draft.other.map((item, index) => <div className="local-profit-other-row" key={index}><label className="form-field">成本名称<input id={'local-profit-other-name-' + index} aria-invalid={!!errorFor('other-name-' + index)} value={item.name} maxLength={200} disabled={busy} onChange={e => { setDraft(d => ({ ...d, other: d.other.map((v, i) => i === index ? { ...v, name: e.target.value } : v), confirmed: false })); setTouched(t => ({ ...t, ['other-name-' + index]: true })); }} />{errorFor('other-name-' + index) && <small className="field-error">{errorFor('other-name-' + index)}</small>}</label><label className="form-field">金额 / {draft.currency}<input aria-invalid={!!errorFor('other-amount-' + index)} inputMode="decimal" value={item.amount} maxLength={40} disabled={busy} onChange={e => { setDraft(d => ({ ...d, other: d.other.map((v, i) => i === index ? { ...v, amount: e.target.value } : v), confirmed: false })); setTouched(t => ({ ...t, ['other-amount-' + index]: true })); }} />{errorFor('other-amount-' + index) && <small className="field-error">{errorFor('other-amount-' + index)}</small>}</label><button className="icon-button" aria-label={'移除成本项' + (index + 1)} disabled={busy} onClick={() => removeOther(index)}><X size={17} /></button></div>) : <p>未添加额外项。结果仅覆盖本页列明的成本。</p>}</div>
        <h3>比较其他售价</h3><div className="field-grid">{(['alternativeA', 'alternativeB'] as const).map((key, i) => <label className="form-field" key={key}>定价情景{ i ? 'B' : 'A'}售价（选填）<input inputMode="decimal" value={draft[key]} maxLength={40} disabled={busy} aria-invalid={!!errorFor(key)} onChange={e => edit(key, e.target.value)} />{errorFor(key) && <small className="field-error">{errorFor(key)}</small>}</label>)}</div>
        <details className="local-profit-rule"><summary>查看试算口径</summary><p>单件利润＝售价－采购－物流－投放－税费－平台费用－额外成本。平台费用按售价×费率，以币种分位四舍五入；输入成本保持其明确值。</p><p>盈亏平衡投放保留负数；售价0时利润率无定义。未推断汇率、真实平台费率、税率或库存。</p>{rules && <p>公式版本 {rules.formula_version.sha256.slice(0, 12)}；舍入版本 {rules.rounding_rule_version.sha256.slice(0, 12)}；{draft.currency}分位 {rules.currencies[draft.currency]}。</p>}</details>
      </section><aside className="profit-result local-profit-result" aria-busy={calculating}><div className="section-heading"><h2>当前试算</h2><Status tone={current ? 'neutral' : 'attention'}>{current ? '当前参数已计算' : quote ? '旧结果待更新' : '等待完整参数'}</Status></div>{displayed ? <><p className="result-label">单件利润 / {displayed.input.price.currency}</p><div className={'profit-number ' + (displayed.result.data.profit.amount.startsWith('-') ? 'negative' : '')}>{displayed.result.data.profit.amount}</div><p className="margin-label">利润率 <strong>{marginText(displayed.result)}</strong></p><dl className="local-profit-ledger">{(['purchase', 'logistics', 'advertising', 'tax'] as const).map(key => <div key={key}><dt>{costLabels[key]}</dt><dd>{formatProfitMoney(displayed.input[key])}</dd></div>)}<div><dt>平台费用</dt><dd>{formatProfitMoney(displayed.result.data.fee)}</dd></div>{displayed.input.other_costs.map((item, index) => <div key={index}><dt>{item.name}</dt><dd>{formatProfitMoney(item.amount)}</dd></div>)}<div className="local-profit-total"><dt>成本合计</dt><dd>{totalCostText(displayed.input, displayed.result, rules?.currencies[displayed.input.price.currency] ?? 2)}</dd></div></dl><p>盈亏平衡单件投放：<strong>{formatProfitMoney(displayed.result.data.break_even_advertising)}</strong></p><p className="muted">此数保留负值；费用及定价假设成立时用于情景比较。</p></> : <p className="local-profit-empty">补齐单件成本后自动计算。空白费用保持未知，结果不包含未列明的成本。</p>}<p className="local-profit-progress" role="status">{calculationError || (calculating ? '正在按当前输入更新；旧结果仅供核对。' : current ? '已按当前口径计算，可比较售价并保存固定方案。' : '补齐或修正必填项后继续。')}</p><label className="form-field">方案名称<input value={draft.name} maxLength={200} disabled={busy} onChange={e => edit('name', e.target.value)} /></label><label className="local-profit-confirm"><input type="checkbox" checked={draft.confirmed} disabled={busy} onChange={e => setDraft(d => ({ ...d, confirmed: e.target.checked }))} /><span>已核对本次纳入的单件成本；这些数值仅作本地试算假设。</span></label><button className="button primary full-width" disabled={busy || !current || !draft.confirmed || !draft.name.trim() || savedKey === saveKey} onClick={save}><Save size={16} />{busy ? '正在保存…' : savedKey === saveKey ? '当前方案已保存' : '保存固定试算方案'}</button>{notice && <p role="status">{notice}</p>}</aside></div>
      {quote && <section className="local-profit-comparison" aria-label="定价情景比较"><div className="section-heading"><h2>同成本定价比较</h2><Status tone={current ? 'neutral' : 'attention'}>{current ? '当前输入' : '旧参数结果'}</Status></div><Comparison scenarios={quote.scenarios} caption="固定其他成本，仅比较销售单价变化" /></section>}
      <section className="local-profit-history"><div className="section-heading"><h2>已保存的固定方案</h2><button className="icon-button" aria-label="刷新已保存试算方案" disabled={busy} onClick={() => act(refresh)}><RefreshCw size={17} /></button></div>{history.length ? history.map(item => <div className="local-profit-history-row" key={item.version.id}><div><strong>{item.name}</strong><p>{item.basis_name || '人工定价'} · {item.currency} · {item.scenario_count}种情景</p><small>{new Date(item.created_at).toLocaleString()} · {item.version.sha256.slice(0, 12)}</small></div><button className="button quiet" disabled={busy} onClick={() => act(async () => { if (!session) return; const epoch = scope.current; const value = await localRequest<SavedProfit>(base + '/scenarios/' + item.version.id + '?purpose=analytics', session.token); if (epoch === scope.current) setOpened(value); })}>查看固定方案</button></div>) : <p>完成试算并明确保存后，方案会保存在这里。</p>}{historyCursor && <button className="button secondary" disabled={busy} onClick={() => more('history')}>加载更早方案</button>}</section>
      {opened && <section className="local-profit-saved"><div className="section-heading"><h2 tabIndex={-1} ref={historyHeading}>{opened.name} · 固定方案</h2><button className="button quiet" disabled={busy} onClick={() => requestChange({ kind: 'copy', value: opened })}><Copy size={16} />复制为新草稿</button></div><p>{new Date(opened.created_at).toLocaleString()} · 版本 {opened.version.sha256.slice(0, 12)} · 本地测试口径</p><p>{opened.basis ? `商品依据：${opened.basis.name} / ${opened.basis.variant_title || opened.basis.record_id}；来源售价 ${formatProfitMoney(opened.basis.observed_price)}` : '人工定价；未绑定商品事实。'}</p>{opened.basis && <p>商品规格标识：{opened.basis.variant_id || opened.basis.record_id}；数据版本 {opened.basis.dataset_version.sha256.slice(0, 12)}。</p>}{historicalOrigins && <p>当前来源标记：{historicalOrigins}</p>}<Comparison scenarios={opened.scenarios} caption="已保存方案的原定价与结果" /><details><summary>核对已保存成本与版本</summary>{opened.scenarios.slice(0, 1).map(item => <dl className="local-profit-ledger" key={item.name}>{(['purchase', 'logistics', 'advertising', 'tax'] as const).map(k => <div key={k}><dt>{costLabels[k]}</dt><dd>{formatProfitMoney(item.input[k])}</dd></div>)}<div><dt>平台费率</dt><dd>{percentFromRatio(item.input.platform_fee_ratio)}%</dd></div>{item.input.other_costs.map((c, index) => <div key={index}><dt>{c.name}</dt><dd>{formatProfitMoney(c.amount)}</dd></div>)}<div><dt>公式版本</dt><dd>{item.result.data.formula_version.sha256}</dd></div><div><dt>舍入版本</dt><dd>{item.input.rounding_rule_version.sha256}</dd></div></dl>)}</details></section>}
    </>}
    {pending && <Modal title={pending.kind === 'workspace' ? '切换经营空间' : '替换当前试算草稿'} onClose={() => setPending(null)}><p>{pending.kind === 'workspace' ? '当前空间草稿会暂存；目标空间使用其独立草稿。' : pending.kind === 'sample' ? `虚构样例：采购30、物流8、投放5、税费2（${draft.currency}/件），平台费率3%。确认后替换这5项输入。` : pending.kind === 'currency' ? '将打开所选币种的空白成本草稿。当前输入可先保存为固定方案。' : '当前参数已有编辑。替换后将载入所选商品或固定方案的输入，已保存的旧方案保留。'}</p><footer className="modal-footer"><button className="button secondary" onClick={() => setPending(null)}>保留当前草稿</button><button className="button primary" onClick={() => { change(pending); setPending(null); }}> {pending.kind === 'workspace' ? '暂存并切换空间' : '替换为新草稿'}</button></footer></Modal>}
  </div>;
}
