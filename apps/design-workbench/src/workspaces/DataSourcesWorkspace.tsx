import { useEffect, useRef, useState, type Dispatch, type SetStateAction } from 'react';
import { AlertCircle, ArrowRight, BarChart3, Check, ChevronRight, Database, FileSpreadsheet, History, Link2, MessageSquare, Package, Plus, Save, ShieldCheck, Upload } from 'lucide-react';
import { Modal, PageHeader, Status } from '../components/Shared';
import { autoMap, demoCurrencies, emptyConnector, normalizeProducts, normalizationRuleVersion, parseCsv, preparationFingerprint, previewLimits, targetFields, validateConnector, validateMapping,
  type ConnectorDraft, type DataPreparationState, type DataSnapshot, type DataSource, type NormalizationRules, type QualityRow } from '../data-preparation';
import { malformedCsvSample, productCsvSample } from '../data-fixtures';
import { LocalDataRuntime } from './LocalDataRuntime';

type Replacement = { kind: 'source'; value: DataSource } | { kind: 'snapshot'; value: DataSnapshot } | { kind: 'connector'; value: ConnectorDraft };
const ruleLabels: Record<keyof NormalizationRules, string> = { trimText: '规范标题和SKU的首尾空格', normalizeNumbers: '规范金额与数量文本，保留金额精度', uppercaseCurrency: '规范币种大小写与空格', normalizeStatus: '规范商品状态', mergeExact: '合并同账户、同规格且标准值完全相同的记录' };
const dispositionNames = { ready: '符合当前规则', merged: '相同记录合并', rejected: '保留核对' };
const fieldNames = Object.fromEntries(targetFields.map(field => [field.key, field.label]));
async function digest(input: string | ArrayBuffer) {
  if (!crypto.subtle) throw new Error('当前浏览器无法计算内容摘要，请保留来源后换用支持的浏览器。');
  const bytes = typeof input === 'string' ? new TextEncoder().encode(input) : input;
  return Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256', bytes))).map(value => value.toString(16).padStart(2, '0')).join('');
}
function dataDirty(state: DataPreparationState) {
  return !!state.source && !!state.mapping && !state.snapshots.some(item => item.result.fingerprint === preparationFingerprint(state.source!, state.mapping!, state.rules));
}

export function DataSourcesWorkspace({ state, setState, notify }: {
  state: DataPreparationState; setState: Dispatch<SetStateAction<DataPreparationState>>; notify: (text: string) => void;
}) {
  const [channelDetail, setChannelDetail] = useState<string | null>(null);
  const [runtime, setRuntime] = useState(() => new URLSearchParams(location.hash.split('?')[1] || '').get('run') === 'local');
  const switchRuntime = (enabled: boolean) => {
    setRuntime(enabled);
    const [route, query = ''] = location.hash.slice(1).split('?');
    const params = new URLSearchParams(query);
    if (enabled) params.set('run', 'local'); else params.delete('run');
    location.hash = route + (params.size ? '?' + params.toString() : '');
  };
  useEffect(() => {
    const update = () => setRuntime(new URLSearchParams(location.hash.split('?')[1] || '').get('run') === 'local');
    window.addEventListener('hashchange', update);
    return () => window.removeEventListener('hashchange', update);
  }, []);
  const [validationInfo, setValidationInfo] = useState(false);
  const [replacement, setReplacement] = useState<Replacement | null>(null);
  const [rowDetail, setRowDetail] = useState<QualityRow | null>(null);
  const [mappingAttempt, setMappingAttempt] = useState(0);
  const [connectorAttempt, setConnectorAttempt] = useState(0);
  const [previewFocusVersion, setPreviewFocusVersion] = useState(0);
  const [sampleKind, setSampleKind] = useState('products');
  const [delimiter, setDelimiter] = useState<DataSource['delimiter']>(',');
  const [reading, setReading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirmedExclusions, setConfirmedExclusions] = useState(false);
  const [saveError, setSaveError] = useState('');
  const fileInput = useRef<HTMLInputElement>(null);
  const mappingSummary = useRef<HTMLDivElement>(null);
  const connectorSummary = useRef<HTMLDivElement>(null);
  const resultHeading = useRef<HTMLHeadingElement>(null);
  const readGeneration = useRef(0);
  const saveBusy = useRef(false);
  const live = useRef(state); live.current = state;
  const source = state.source, mapping = state.mapping, result = state.result;
  const currentFingerprint = source && mapping ? preparationFingerprint(source, mapping, state.rules) : '';
  const currentResult = !!result && result.fingerprint === currentFingerprint;
  const mappingErrors = source && mapping ? validateMapping(mapping, source.document.headers.length) : {};
  const connectorErrors = validateConnector(state.connectorDraft);
  const savedConnector = state.connectors.find(item => item.id === state.connectorDraft.id);
  const connectorDirty = JSON.stringify(state.connectorDraft) !== JSON.stringify(savedConnector?.draft || emptyConnector);
  const savedSnapshot = state.snapshots.find(item => item.result.fingerprint === currentFingerprint);
  useEffect(() => { if (mappingAttempt && Object.keys(mappingErrors).length) mappingSummary.current?.focus(); }, [mappingAttempt]);
  useEffect(() => { if (connectorAttempt && Object.keys(connectorErrors).length) connectorSummary.current?.focus(); }, [connectorAttempt]);
  useEffect(() => {
    if (!previewFocusVersion) return;
    resultHeading.current?.focus({ preventScroll: true });
    resultHeading.current?.scrollIntoView({ block: 'start', behavior: 'auto' });
  }, [previewFocusVersion]);
  useEffect(() => () => { readGeneration.current++; }, []);
  useEffect(() => { setConfirmedExclusions(false); setSaveError(''); }, [currentFingerprint]);
  const editConnector = (patch: Partial<ConnectorDraft>) => setState(current => ({ ...current, connectorDraft: { ...current.connectorDraft, ...patch } }));
  const applyReplacement = (action: Replacement) => {
    if (action.kind === 'source') setState(current => ({ ...current, source: action.value, mapping: autoMap(action.value.document.headers), result: null, sourceError: '', rowFilter: 'all', page: 0 }));
    else if (action.kind === 'snapshot') setState(current => ({ ...current, source: structuredClone(action.value.source), mapping: structuredClone(action.value.mapping), rules: structuredClone(action.value.rules), result: structuredClone(action.value.result), sourceError: '', rowFilter: 'all', page: 0 }));
    else setState(current => ({ ...current, connectorDraft: structuredClone(action.value) }));
    setReplacement(null); setMappingAttempt(0); setConnectorAttempt(0); setSaveError(''); setConfirmedExclusions(false);
  };
  const chooseSource = (candidate: DataSource) => {
    const current = live.current;
    if (current.source?.sha256 === candidate.sha256 && current.source.name === candidate.name && current.source.origin === candidate.origin && current.source.delimiter === candidate.delimiter) { notify('相同来源已载入，当前映射与修改保留。'); return; }
    const action: Replacement = { kind: 'source', value: candidate };
    if (dataDirty(current)) setReplacement(action); else applyReplacement(action);
  };
  const loadSource = async (file?: File) => {
    const generation = ++readGeneration.current; setReading(true);
    const name = file?.name || (sampleKind === 'products' ? 'fictional-product-variants.csv' : 'fictional-broken-quotes.csv');
    try {
      if (file && file.size > previewLimits.bytes) throw new Error('当前预览最多1MB，请缩小文件。');
      const bytes = file ? await file.arrayBuffer() : new TextEncoder().encode(sampleKind === 'products' ? productCsvSample : malformedCsvSample).buffer;
      let text: string;
      try { text = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true }).decode(bytes); } catch { throw new Error('文件不是有效UTF-8文本，请按UTF-8重新保存。'); }
      const parsed = parseCsv(text, delimiter); if (!parsed.document) throw new Error(parsed.error!);
      const sha256 = await digest(bytes);
      if (generation !== readGeneration.current) return;
      chooseSource({ id: crypto.randomUUID(), name, origin: file ? 'local_file' : 'fictional', sha256, byteLength: bytes.byteLength, loadedAt: new Date().toISOString(), delimiter, text, document: parsed.document });
    } catch (error) { if (generation === readGeneration.current) setState(current => ({ ...current, sourceError: `${name}：${error instanceof Error ? error.message : '读取未完成。'}${current.source ? ' 当前来源与映射已保留。' : ''}` })); }
    finally { if (generation === readGeneration.current) setReading(false); }
  };
  const preview = () => {
    setMappingAttempt(attempt => attempt + 1); setSaveError(''); setConfirmedExclusions(false);
    if (!source || !mapping || Object.keys(mappingErrors).length) return;
    const next = normalizeProducts(source, mapping, state.rules);
    setState(current => ({ ...current, result: next, rowFilter: 'all', page: 0 }));
    setPreviewFocusVersion(version => version + 1);
    notify(`预览完成：${next.summary.retained}条符合当前规则，${next.summary.merged}条合并，${next.summary.rejected}条保留核对。`);
  };
  const saveSnapshot = async () => {
    if (!source || !mapping || !result || !currentResult || !result.output.length || saveBusy.current) return;
    if (result.summary.rejected && !confirmedExclusions) { setSaveError('先核对保留核对的来源行，再确认只保存符合当前规则的记录。'); return; }
    if (savedSnapshot) { notify(`当前内容已有快照版本${savedSnapshot.version}。`); return; }
    if (state.snapshots.length >= 5) { setSaveError('当前预览最多保留5版，刷新会清空；请先保留需要的记录。'); return; }
    const frozen = structuredClone({ source, mapping, rules: state.rules, result });
    saveBusy.current = true; setSaving(true); setSaveError('');
    try {
      const outputSha256 = await digest(JSON.stringify(frozen.result.output));
      const current = live.current;
      if (!current.source || !current.mapping || preparationFingerprint(current.source, current.mapping, current.rules) !== frozen.result.fingerprint) throw new Error('输入已改变，此次未保存，请重新预览后再保存。');
      setState(value => ({ ...value, snapshots: [...value.snapshots, { id: crypto.randomUUID(), version: value.snapshots.length + 1, name: frozen.source.name, ...frozen, outputSha256, savedAt: new Date().toISOString() }] }));
      notify('数据快照已保存在当前预览会话，其他工作区尚未接入此快照。');
    } catch (error) { setSaveError(error instanceof Error ? error.message : '保存未完成，输入已保留。'); }
    finally { saveBusy.current = false; setSaving(false); }
  };
  const saveConnector = () => {
    setConnectorAttempt(attempt => attempt + 1); if (Object.keys(connectorErrors).length) return;
    if (!savedConnector && state.connectors.length >= 5) { notify('当前预览最多保留5个连接配置。'); return; }
    const id = state.connectorDraft.id || crypto.randomUUID();
    const draft = { ...state.connectorDraft, id, name: state.connectorDraft.name.trim() };
    setState(current => ({ ...current, connectorDraft: draft, connectors: [...current.connectors.filter(item => item.id !== id), { id, draft: structuredClone(draft), savedAt: new Date().toISOString(), phase: 'configuration_only' }] }));
    setConnectorAttempt(0); notify('连接配置草稿已保存；授权、目标网络范围与连通性仍待核验。');
  };
  const connectorField = (key: keyof ConnectorDraft, label: string, placeholder = '') => <label className="form-field">{label}<input id={`connector-${key}`} aria-label={label} value={state.connectorDraft[key] || ''} onChange={event => editConnector({ [key]: event.target.value })} placeholder={placeholder} aria-invalid={!!connectorAttempt && !!connectorErrors[key]} aria-describedby={connectorAttempt && connectorErrors[key] ? `connector-error-${key}` : undefined} />{connectorAttempt > 0 && connectorErrors[key] && <small className="field-error" id={`connector-error-${key}`}>{connectorErrors[key]}</small>}</label>;

  function channels() {
    return <div className="data-channel-list">{[
      { name: 'Shopify', icon: Package, state: '待完成数据授权', description: '开发店已建立，商品只读应用停在提交前。' },
      { name: 'Google Ads', icon: BarChart3, state: '开户流程已保留', description: '测试经理已生成，子账户验证码连接仍待恢复。' },
      { name: 'Zendesk', icon: MessageSquare, state: '待完成消息授权', description: '试用实例可访问，新开发者条款及实际接口仍待确认。' },
    ].map(item => <section className="data-channel-row" key={item.name}><span className="data-channel-symbol"><item.icon size={23} /></span><div><h2>{item.name}</h2><p>{item.description}</p><small>最近同步：尚未同步 / 业务API：未验证</small></div><Status tone="attention">{item.state}</Status><button className="button secondary" onClick={() => setChannelDetail(item.name)}>查看准备事项<ChevronRight size={15} /></button></section>)}</div>;
  }
  function connectors() {
    return <div className="connector-layout"><aside className="connector-list"><div className="section-heading"><h2>连接配置</h2><button className="icon-button" aria-label="新建连接配置" onClick={() => { const action: Replacement = { kind: 'connector', value: structuredClone(emptyConnector) }; connectorDirty ? setReplacement(action) : applyReplacement(action); }}><Plus size={17} /></button></div>{state.connectors.length ? state.connectors.map(item => <button key={item.id} className={item.id === state.connectorDraft.id ? 'is-selected' : ''} onClick={() => { const action: Replacement = { kind: 'connector', value: item.draft }; connectorDirty ? setReplacement(action) : applyReplacement(action); }}><strong>{item.draft.name}</strong><small>{item.draft.kind === 'mysql' ? 'MySQL' : 'API'} / 尚未验证连通性</small></button>) : <p>填写右侧配置后保存。授权、连接测试和同步结果分别记录。</p>}</aside>
      <section className="connector-editor" aria-label="连接配置草稿"><div className="section-heading"><h2>{state.connectorDraft.id ? '编辑配置草稿' : '新建配置草稿'}</h2><Status tone="attention">{connectorDirty ? '有未保存修改' : savedConnector ? '已保存 / 未验证' : '尚未配置'}</Status></div>
        {connectorAttempt > 0 && Object.keys(connectorErrors).length > 0 && <div className="error-summary" ref={connectorSummary} tabIndex={-1} role="alert"><h3>请修正连接配置</h3>{Object.entries(connectorErrors).map(([key, message]) => <button key={key} onClick={() => document.getElementById(`connector-${key}`)?.focus()}>{message}</button>)}</div>}
        <div className="connector-fields">{connectorField('name', '配置名称', '例如：商品数据只读来源')}<label className="form-field">连接类型<select value={state.connectorDraft.kind} onChange={event => editConnector({ kind: event.target.value as ConnectorDraft['kind'] })}><option value="api">API</option><option value="mysql">MySQL</option></select></label>
          {state.connectorDraft.kind === 'mysql' ? <>{connectorField('host', '数据库主机', 'db.example.invalid')}{connectorField('port', '数据库端口', '3306')}{connectorField('database', '数据库名称')}{connectorField('tables', '候选表名', 'products, variants')}</> : <>{connectorField('baseUrl', 'API基础地址', 'https://example.invalid/api')}{connectorField('resourcePath', '资源路径', '/products')}</>}
        </div><div className="connector-authorization"><ShieldCheck size={18} /><div><strong>受控凭据与读取范围待配置</strong><p>这里先保存目标和字段准备。连通性、可读取对象及目标网络范围需由实际服务核验。</p></div></div><div className="connector-save-actions"><button className="button secondary" onClick={() => setValidationInfo(true)}>查看验证前提</button><button className="button primary" onClick={saveConnector}><Save size={16} />保存配置草稿</button></div></section></div>;
  }
  function quality() {
    const filteredRows = result?.rows.filter(row => state.rowFilter === 'all' || row.disposition === state.rowFilter) || [];
    const pageRows = filteredRows.slice(state.page * 10, state.page * 10 + 10);
    return <>
      <section className="csv-source-bar" aria-label="CSV来源选择"><div><h2>准备来源</h2><p>UTF-8文本，最多1MB、500条数据、40列。</p></div><label className="form-field">新来源分隔符<select value={delimiter} onChange={event => setDelimiter(event.target.value as DataSource['delimiter'])}><option value=",">逗号</option><option value=";">分号</option><option value={'\t'}>制表符</option></select></label><input hidden ref={fileInput} type="file" accept=".csv,.tsv,text/csv,text/plain" onChange={event => { const file = event.target.files?.[0]; if (file) loadSource(file); event.target.value = ''; }} /><button className="button secondary" disabled={reading} onClick={() => fileInput.current?.click()}><Upload size={16} />选择本机CSV</button><div className="csv-demo-loader"><label className="form-field">内置虚构样例<select value={sampleKind} onChange={event => setSampleKind(event.target.value)}><option value="products">商品规格与异常行</option><option value="malformed">结构错误样例</option></select></label><button className="button quiet" disabled={reading} onClick={() => loadSource()}>{reading ? '正在读取…' : '载入样例'}</button></div></section>
      {state.sourceError && <div className="inline-notice data-source-error" role="alert"><AlertCircle size={17} /><p>{state.sourceError}</p><button className="text-button" onClick={() => setState(current => ({ ...current, sourceError: '' }))}>收起</button></div>}
      {!source || !mapping ? <div className="data-empty"><FileSpreadsheet size={34} /><h2>先准备一份可核对的来源</h2><p>选择CSV，或载入内置虚构样例，继续字段映射与处理差异预览。MySQL和API的配置在“自定义连接”中准备。</p></div> : <>
        <div className="csv-current-source"><FileSpreadsheet size={23} /><div><strong>{source.name}</strong><span>{source.origin === 'fictional' ? '内置虚构样例' : '本机文件'} / {source.document.records.length}条数据 / {source.document.headers.length}列 / 已忽略{source.document.ignoredBlank}条空记录</span></div><dl><div><dt>来源摘要</dt><dd title={source.sha256}>{source.sha256.slice(0, 16)}…</dd></div><div><dt>原始大小</dt><dd>{source.byteLength.toLocaleString()}字节</dd></div></dl></div>
        <div className="data-quality-layout"><section className="data-mapping-editor" aria-label="字段映射与规则"><div className="section-heading"><h2>字段映射</h2><button className="text-button" onClick={() => setState(current => ({ ...current, mapping: autoMap(source.document.headers) }))}>按表头匹配</button></div>
          {mappingAttempt > 0 && Object.keys(mappingErrors).length > 0 && <div className="error-summary" ref={mappingSummary} role="alert" tabIndex={-1}><h3>请修正字段映射</h3>{Object.entries(mappingErrors).map(([key, message]) => <button key={key} onClick={() => document.getElementById(`mapping-${key}`)?.focus()}>{message}</button>)}</div>}
          <div className="data-mapping-fields">{targetFields.map(field => <label className="form-field" key={field.key}><span>{field.label}<small>{field.required ? '必填' : '可缺失'}</small></span><select id={`mapping-${field.key}`} aria-label={`${field.label}来源列`} value={mapping[field.key] ?? ''} onChange={event => setState(current => ({ ...current, mapping: { ...current.mapping!, [field.key]: event.target.value === '' ? null : Number(event.target.value) } }))} aria-invalid={mappingAttempt > 0 && !!mappingErrors[field.key]} aria-describedby={mappingAttempt && mappingErrors[field.key] ? `mapping-error-${field.key}` : undefined}><option value="">暂不映射</option>{source.document.headers.map((name, index) => <option key={index} value={index}>{name}</option>)}</select>{mappingAttempt > 0 && mappingErrors[field.key] && <small className="field-error" id={`mapping-error-${field.key}`}>{mappingErrors[field.key]}</small>}</label>)}</div>
          <section className="data-rule-controls"><h2>处理规则</h2>{Object.entries(ruleLabels).map(([key, label]) => <label key={key}><input type="checkbox" checked={state.rules[key as keyof NormalizationRules]} onChange={event => setState(current => ({ ...current, rules: { ...current.rules, [key]: event.target.checked } }))} /><span>{label}</span></label>)}<p>规则：{normalizationRuleVersion}<br />本次演示支持{demoCurrencies.join('、')}。身份标识保留字符串，不自动去空格或按SKU合并。</p></section><button className={`button ${currentResult ? 'secondary' : 'primary'} full-width`} onClick={preview}>预览处理结果<ArrowRight size={16} /></button>
        </section>
        <section className="data-quality-results" aria-label="处理结果与快照"><div className="section-heading"><h2 ref={resultHeading} tabIndex={-1}>处理结果</h2><Status tone={result && !currentResult ? 'attention' : 'neutral'}>{!result ? '尚未预览' : currentResult ? '当前结果' : '输入已变化'}</Status></div>
          {result && !currentResult && <div className="inline-notice"><AlertCircle size={17} /><p>映射或规则已改变，以下保留旧预览。重新预览后再保存。</p></div>}
          {!result ? <div className="data-results-empty"><Database size={28} /><h3>映射后查看差异</h3><p>来源和规则会保留，错误行与冲突行单独核对。</p></div> : <>
            <div className="data-result-counts"><span>输入<strong>{result.summary.input}</strong></span><span>符合规则<strong>{result.summary.retained}</strong></span><span>相同合并<strong>{result.summary.merged}</strong></span><span>保留核对<strong>{result.summary.rejected}</strong></span></div><p className="data-result-caption">{result.summary.unknownInventory}条保留记录的库存仍未知。符合本次格式规则不等于商品可售或事实已获平台核验。</p>{!result.output.length && <div className="inline-notice"><AlertCircle size={17} /><p>本次没有符合规则的记录，先检查映射、币种与冲突行，再重新预览。</p></div>}
            <div className="data-row-filters" aria-label="处理记录筛选">{([['all', '全部'], ['ready', '符合规则'], ['merged', '合并记录'], ['rejected', '保留核对']] as const).map(([key, label]) => <button key={key} aria-pressed={state.rowFilter === key} onClick={() => setState(current => ({ ...current, rowFilter: key, page: 0 }))}>{label}</button>)}</div>
            <div className="data-quality-row-list">{pageRows.length ? pageRows.map(row => <article className="data-quality-row" key={row.source.number}><div className="data-row-origin"><span>源记录{row.source.number}</span><Status tone={row.disposition === 'rejected' ? 'attention' : row.disposition === 'ready' ? 'success' : 'neutral'}>{dispositionNames[row.disposition]}</Status></div><div className="data-row-object"><h3>{row.normalized?.title || '标题待核对'}</h3><p>{row.normalized?.accountId} / {row.normalized?.variantId}</p></div><div className="data-row-facts"><span>{row.normalized?.price || '单价缺失'} {row.normalized?.currency}</span><span>库存：{row.normalized?.quantityState === 'known' ? row.normalized.quantity : row.normalized?.quantityState === 'not_applicable' ? '未追踪' : '未知'}</span></div><p className="data-row-reason">{row.issues[0] || (row.changes.length ? `${row.changes.length}处标准化差异` : '原值符合当前规则')}</p><button className="text-button" onClick={() => setRowDetail(row)}>查看原值与差异<ChevronRight size={14} /></button></article>) : <p className="data-filter-empty">此筛选下没有记录，其他处理记录仍保留。</p>}</div>
            <div className="data-pagination"><span>{filteredRows.length}条记录 / 第{state.page + 1}页</span><button className="button quiet" disabled={state.page === 0} onClick={() => setState(current => ({ ...current, page: current.page - 1 }))}>上一页</button><button className="button quiet" disabled={(state.page + 1) * 10 >= filteredRows.length} onClick={() => setState(current => ({ ...current, page: current.page + 1 }))}>下一页</button></div>
            <section className="data-snapshot-save">{result.summary.rejected > 0 && <label className="data-exclusion-confirm"><input type="checkbox" checked={confirmedExclusions} disabled={!currentResult} onChange={event => { setConfirmedExclusions(event.target.checked); setSaveError(''); }} /><span>已核对{result.summary.rejected}条保留核对记录，只保存符合当前规则的{result.summary.retained}条。</span></label>}{saveError && <p className="field-error" role="alert">{saveError}</p>}<button className="button primary" disabled={!currentResult || !result.output.length || saving || reading} onClick={saveSnapshot}><Save size={16} />{saving ? '正在保存摘要…' : savedSnapshot ? `已保存为版本${savedSnapshot.version}` : '保存数据快照'}</button><p>来源、映射、规则和排除记录保存在同一快照中。当前预览会话最多5版，刷新会清空；其他工作区尚未消费该快照。</p></section>
          </>}
          <section className="data-snapshot-history"><h2><History size={16} />已保存快照</h2>{state.snapshots.length ? [...state.snapshots].reverse().map(snapshot => <div key={snapshot.id}><button onClick={() => { const action: Replacement = { kind: 'snapshot', value: snapshot }; dataDirty(state) && currentFingerprint !== snapshot.result.fingerprint ? setReplacement(action) : applyReplacement(action); }}><strong>快照版本{snapshot.version}</strong><span>{snapshot.result.summary.retained}条 / {snapshot.name}</span><small>载入</small></button><dl><dt>输出摘要</dt><dd title={snapshot.outputSha256}>{snapshot.outputSha256.slice(0, 16)}…</dd><dt>来源摘要</dt><dd title={snapshot.source.sha256}>{snapshot.source.sha256.slice(0, 16)}…</dd></dl></div>) : <p>预览并保存后，可载入来源、映射与规则的固定版本。</p>}</section>
        </section></div>
      </>}
    </>;
  }
  return <>
    <PageHeader title="数据源与质量" description="先看来源与读取范围，再核对处理差异和可用记录。" action={<><a className="button secondary" href="#/ads/integration">多维数据整合</a>{state.view !== 'quality' && <button className="button primary" onClick={() => { switchRuntime(false); setState(current => ({ ...current, view: 'quality' })); }}><FileSpreadsheet size={16} />准备CSV数据</button>}</>} />
    <div className="data-view-switch" aria-label="数据源工作区">{([['channels', '渠道账户'], ['connectors', '自定义连接'], ['quality', 'CSV数据质量']] as const).map(([key, label]) => <button key={key} aria-pressed={!runtime && state.view === key} onClick={() => { switchRuntime(false); setState(current => ({ ...current, view: key })); }}>{label}</button>)}<button aria-pressed={runtime} onClick={() => switchRuntime(true)}>本地运行</button></div>
    {runtime ? <LocalDataRuntime /> : state.view === 'channels' ? channels() : state.view === 'connectors' ? connectors() : quality()}
    {channelDetail && <Modal title={`${channelDetail}准备事项`} onClose={() => setChannelDetail(null)}><div className="modal-body"><p>{channelDetail === 'Shopify' ? '商品只读应用创建表单已准备，仅read_products，尚待提交与安装授权。订单、库存明细和事件按实际接口另行核验。' : channelDetail === 'Zendesk' ? '新开发者条款仍待确认。工单读取、消息、附件、人工接续和长期历史分别核验，网页登录不表示API已可用。' : '测试经理394-892-6994已建立，子账户流程因验证码连接超时保留；本页只展示准备进度。'}</p></div><footer className="modal-footer"><button className="button primary" onClick={() => setChannelDetail(null)}>返回渠道账户</button></footer></Modal>}
    {validationInfo && <Modal title="连接验证前提" onClose={() => setValidationInfo(false)}><div className="modal-body"><p>需要已获授权的凭据绑定、目标网络范围、字段映射和可读取对象。实际连接服务接入后，逐项显示响应、权限、来源及失败原因。</p><p>当前仅保存配置草案，没有执行MySQL/API请求。</p></div><footer className="modal-footer"><button className="button primary" onClick={() => setValidationInfo(false)}>返回配置</button></footer></Modal>}
    {replacement && <Modal title={replacement.kind === 'connector' ? '切换连接配置' : replacement.kind === 'snapshot' ? `载入快照版本${replacement.value.version}` : '更换数据来源'} onClose={() => setReplacement(null)}><div className="modal-body"><p>{replacement.kind === 'connector' ? '当前连接有未保存修改，继续将替换当前编辑字段，已保存配置保留。' : replacement.kind === 'snapshot' ? '当前有未保存的数据准备修改，继续将替换来源、映射、规则及结果；已保存快照保留。' : '当前有未保存的数据准备修改，继续将替换来源与映射，保留规则；已保存快照保留。'}</p></div><footer className="modal-footer"><button className="button secondary" onClick={() => setReplacement(null)}>继续编辑当前内容</button><button className="button primary" onClick={() => applyReplacement(replacement)}>确认载入</button></footer></Modal>}
    {rowDetail && source && <Modal title={`源记录${rowDetail.source.number}的原值与差异`} wide onClose={() => setRowDetail(null)}><div className="modal-body"><p>{source.name} / 文件第{rowDetail.source.startLine}–{rowDetail.source.endLine}行{rowDetail.sourceRows.length > 1 ? ` / 关联源记录${rowDetail.sourceRows.join('、')}` : ''}</p><Status tone={rowDetail.disposition === 'rejected' ? 'attention' : 'neutral'}>{dispositionNames[rowDetail.disposition]}</Status>{rowDetail.issues.map((issue, index) => <p key={index} className="data-detail-issue">{issue}</p>)}<dl className="data-raw-values">{source.document.headers.map((name, index) => <div key={index}><dt>{name}</dt><dd>{rowDetail.source.cells[index] || '（空）'}</dd></div>)}</dl><h3>标准化差异</h3>{rowDetail.changes.length ? <div className="data-change-list">{rowDetail.changes.map((change, index) => <div key={index}><strong>{fieldNames[change.field]}</strong><p><span>{change.before || '（空）'}</span><ArrowRight size={14} /><span>{change.after || '（空）'}</span></p><small>{change.reason}</small></div>)}</div> : <p>这些字段没有格式变化，仍需核对来源事实。</p>}</div><footer className="modal-footer"><button className="button primary" onClick={() => setRowDetail(null)}>返回处理记录</button></footer></Modal>}
  </>;
}
