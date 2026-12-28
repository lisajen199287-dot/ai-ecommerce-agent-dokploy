import { useEffect, useRef, useState } from 'react';
import { Database, Play, RefreshCw, X } from 'lucide-react';
import { Status } from '../components/Shared';
import { command, defaultControl, localRequest, standardizationDefinition, restoreStandardizationControls, mergePages, mergeJobPages, refreshLoadedJobs,
  type Session, type Version, type Snapshot, type Summary, type DataRecord, type Job, type Page, type RuleControl, type Quality, type CurrentSource } from '../local-api';
import '../local-runtime.css';
import { LocalShopifyConnection } from './LocalShopifyConnection';
import { LocalApiConnections } from './LocalApiConnections';
import { LocalCsvImport } from './LocalCsvImport';
import { LocalImputationControls } from './LocalImputationControls';
import { LocalSourceChoices } from './LocalSourceChoices';
import {LocalStandardizationPolicies} from './LocalStandardizationPolicies';
import {definitionKey,type PolicyRead} from '../local-policies';
import {restoreSourceChoices,sourceVersions,sourceRecordLabel,type SourceChoice} from '../local-source-batch';
import { importCsvSource } from '../import-csv-source';
import { rawKindLabels,type CsvImportDraft,type RawKind } from '../local-datasets';
import type { Connection } from '../local-api';
import { clearStoredLocalSession, isLocalScopeDenial, reconnectLocalContext } from '../local-session';

const names: Record<string, string> = { queued: '等待处理', running: '正在处理', succeeded: '已完成', failed: '处理失败', cancelled: '已停止' };
const cellText = (cell: DataRecord['cells'][number]['cell']) => cell.state === 'unknown' ? '（缺失）' : String(cell.value);

export function LocalDataRuntime() {
  const [session, setSession] = useState<Session | null>(() => { try { return JSON.parse(sessionStorage.getItem('aiec-local-session') || 'null'); } catch { return null; } });
  const [workspace, setWorkspace] = useState(() => { try { return sessionStorage.getItem('aiec-local-workspace') || ''; } catch { return ''; } });
  const [summaries, setSummaries] = useState<Summary[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [summaryCursor, setSummaryCursor] = useState<string | null>(null);
  const [jobCursor, setJobCursor] = useState<string | null>(null);
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [records, setRecords] = useState<DataRecord[]>([]);
  const [next, setNext] = useState<string | null>(null);
  const [recordPage, setRecordPage] = useState(0);
  const [controls, setControls] = useState<Record<string, RuleControl>>({});
  const [ruleRestoring,setRuleRestoring]=useState(false);
  const [selectedRule,setSelectedRule]=useState<PolicyRead|null>(null);
  const [quality, setQuality] = useState<Quality | null>(null);
  const [currentSources, setCurrentSources] = useState<CurrentSource[]>([]);
  const [mappedIdentity, setMappedIdentity] = useState<string[]>([]);
  const [additional,setAdditional]=useState<SourceChoice[]>([]),[compatible,setCompatible]=useState<SourceChoice[]>([]),[compatibleCursor,setCompatibleCursor]=useState<string|null>(null),[selectionIssue,setSelectionIssue]=useState(''),[editStandardized,setEditStandardized]=useState(false);
  const [receipt, setReceipt] = useState<{ job: string; connection: Connection } | null>(null);
  const receiptHeading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { receiptHeading.current?.focus(); }, [receipt?.job]);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const [busy, setBusy] = useState(false);
  const [controlling, setControlling] = useState('');
  const [online, setOnline] = useState<boolean | null>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const csvEditor=useRef<HTMLTextAreaElement>(null);
  const controlDrafts = useRef<Record<string, Record<string, RuleControl>>>({});
  const loadedScope=useRef('');
  const loadedJobs = useRef<Job[]>(jobs); loadedJobs.current = jobs;
  const live = useRef(true);
  const generation = useRef(0);
  const selectionSequence=useRef(0);
  const base = '/v1/workspaces/' + workspace;
  useEffect(() => { live.current = true; return () => { live.current = false; generation.current++; }; }, []);
  useEffect(() => { if (snapshot&&loadedScope.current===workspace) { controlDrafts.current[snapshot.version.id] = controls;try{sessionStorage.setItem('aiec-standardization:'+workspace+':'+snapshot.version.id,JSON.stringify(controls));}catch{}} }, [controls, snapshot?.version.id]);
  useEffect(()=>{if(snapshot&&loadedScope.current===workspace&&!selectionIssue)try{sessionStorage.setItem('aiec-standardization-sources:'+workspace+':'+snapshot.version.id,JSON.stringify(additional));}catch{}},[additional,snapshot?.version.id,selectionIssue]);
  useEffect(() => { if (snapshot) { heading.current?.focus({ preventScroll: true }); heading.current?.scrollIntoView({ block: 'start' }); } }, [snapshot?.version.id, recordPage]);

  const perform = async (action: () => Promise<void>) => {
    if (busy) return false;
    const epoch = generation.current;
    setBusy(true); setError('');
    try { await action(); return true; } catch (failure) { if (live.current && epoch === generation.current) setError(failure instanceof Error ? failure.message : '请求未完成，输入已保留。'); return false; }
    finally { if (live.current) setBusy(false); }
  };
  const resetScope = () => {
    generation.current++;
    selectionSequence.current++;
    loadedScope.current = '';
    loadedJobs.current = [];
    controlDrafts.current = {};
    setReceipt(null); setSelectedRule(null); setSnapshot(null); setRecords([]);
    setNext(null); setRecordPage(0); setControls({}); setRuleRestoring(false);
    setQuality(null); setCurrentSources([]); setMappedIdentity([]); setAdditional([]);
    setCompatible([]); setCompatibleCursor(null); setSelectionIssue(''); setEditStandardized(false);
    setSummaries([]); setJobs([]); setSummaryCursor(null); setJobCursor(null); setStatus('');
  };
  const disconnect = (failure: unknown) => {
    if (!live.current) return;
    resetScope();
    setSession(null); setWorkspace(''); setOnline(null);
    setError(failure instanceof Error ? failure.message : '本地会话已失效，请重新连接。');
    try { clearStoredLocalSession(sessionStorage); } catch { /* Storage may be unavailable. */ }
  };
  const connect = async () => {
    const context = await reconnectLocalContext(
      () => localRequest<Session>('/local/session', '', { method: 'POST' }),
      workspace,
      disconnect,
    );
    if (!live.current) return;
    resetScope();
    setError(''); setSession(context.session); setWorkspace(context.workspace); setOnline(true);
  };
  const refresh = async (reset = true) => {
    if (!session || !workspace) return;
    const epoch = generation.current;
    const loaded = loadedJobs.current;
    const requestJobs = '/local/workspaces/' + workspace + '/data/jobs';
    const [data, tasks] = await Promise.all([
      localRequest<Page<Summary>>(base + '/datasets?purpose=analytics&limit=100', session.token),
      localRequest<Page<Job>>(requestJobs + '?limit=50', session.token),
    ]).catch(failure => {
      if (epoch === generation.current && isLocalScopeDenial(failure)) disconnect(failure);
      throw failure;
    });
    if (!live.current || epoch !== generation.current) return;
    const taskItems = reset ? tasks.items : await refreshLoadedJobs(requestJobs, session.token, loaded, tasks.items);
    if (live.current && epoch === generation.current) {
      setSummaries(old => reset ? data.items : mergePages(data.items, old, item => item.version.id));
      setJobs(old => reset ? taskItems : mergeJobPages(taskItems, old));
      if (reset) { setSummaryCursor(data.page.next_cursor); setJobCursor(tasks.page.next_cursor); }
      setOnline(true);
    }
  };
  useEffect(() => {
    resetScope();
    if (!session || !workspace) return;
    try { sessionStorage.setItem('aiec-local-session', JSON.stringify(session)); sessionStorage.setItem('aiec-local-workspace', workspace); } catch { /* The current in-memory session still works. */ }
    const scopeEpoch = generation.current;
    let saved='';try{saved=sessionStorage.getItem('aiec-local-dataset:'+workspace)||'';}catch{}
    if(saved){const expected=selectionSequence.current+1;void choose(saved).catch(e=>{if(live.current&&generation.current===scopeEpoch&&selectionSequence.current===expected)setError(e.message);});}
    refresh().catch(e => { if (live.current && scopeEpoch === generation.current) setError(e.message); });
    const timer = setInterval(() => { if (!document.hidden) refresh(false).catch(() => { if (live.current && scopeEpoch === generation.current) setOnline(false); }); }, 1500);
    return () => clearInterval(timer);
  }, [session?.token, workspace]);

  const choose = async (identifier: string) => {
    if (!session) return;
    const epoch = generation.current;
    const sequence=++selectionSequence.current;
    const [value, page] = await Promise.all([
      localRequest<{ snapshot: Snapshot; availability: { current_source_origins: CurrentSource[] } }>(base + '/datasets/' + identifier + '?purpose=analytics', session.token),
      localRequest<Page<DataRecord>>(base + '/datasets/' + identifier + '/records?purpose=analytics&limit=20', session.token),
    ]);
    if(['tagged_consumer','profile','audience'].includes(value.snapshot.kind)) throw new Error('这是消费者标签、画像或圈选固定结果，请从已保存数据进入对应页面核对。');
    const [report, mapping,options] = await Promise.all([
      localRequest<Quality>(base + '/artifacts/' + value.snapshot.quality_artifact.version.id + '/content', session.token),
      localRequest<{ mapping_version: Version; identity_fields: string[] }>('/local/workspaces/' + workspace + '/datasets/' + identifier + '/identity?purpose=analytics', session.token),
      localRequest<Page<SourceChoice>>('/local/workspaces/'+workspace+'/datasets/'+identifier+'/compatible-sources?purpose=analytics&limit=100',session.token),
    ]);
    if (!live.current || epoch !== generation.current || sequence!==selectionSequence.current) return;
    if (mapping.mapping_version.sha256 !== value.snapshot.mapping_version.sha256) throw new Error('字段映射版本不符，请重新载入来源。');
    loadedScope.current=workspace;if(snapshot?.version.id!==identifier)setRuleRestoring(true);
    try{sessionStorage.setItem('aiec-local-dataset:'+workspace,identifier);}catch{}
    setSelectedRule(old=>snapshot?.version.id===identifier?old:null);setSnapshot(value.snapshot); setRecords(page.items); setNext(page.page.next_cursor); setQuality(report); setRecordPage(0);
    setMappedIdentity(mapping.identity_fields);
    setCompatible(options.items);setCompatibleCursor(options.page.next_cursor);setEditStandardized(false);
    let rawChoices:string|null=null;try{rawChoices=sessionStorage.getItem('aiec-standardization-sources:'+workspace+':'+identifier);}catch{}
    const choices=restoreSourceChoices(rawChoices);let issue=choices===null?'附加来源草稿无法恢复。请重新勾选来源，或明确选择仅处理当前来源。':'';
    try{if(choices)sourceVersions(value.snapshot.version,choices);}catch{issue='来源草稿包含重复或无效版本，请重新选择。';}
    setAdditional(issue?[]:choices||[]);setSelectionIssue(issue);
    setCurrentSources(value.availability.current_source_origins || []);
    let restoredControls=null;try{restoredControls=restoreStandardizationControls(sessionStorage.getItem('aiec-standardization:'+workspace+':'+value.snapshot.version.id));}catch{}
    setControls(controlDrafts.current[value.snapshot.version.id] || restoredControls || Object.fromEntries(value.snapshot.fields.map(f => [f.id, defaultControl(f)])));
  };
  const awaitJob = async (job: Job) => {
    if (!session) throw new Error('请连接本地运行。');
    const epoch = generation.current;
    let current = job;
    for (let count = 0; count < 60; count++) {
      if (!live.current || epoch !== generation.current) throw new Error('视图已切换，任务仍保留在后台。');
      setStatus(names[current.state] || current.state);
      if (current.state === 'succeeded') {
        return localRequest<{ snapshot?: Snapshot; connection?: Connection; data?: { dataset_version?: Version } }>(base + '/jobs/' + current.id + '/result', session.token);
      }
      if (current.state === 'failed' || current.state === 'cancelled') throw new Error(current.problems[0]?.detail || '任务已停止，原输入已保留。');
      await new Promise(resolve => setTimeout(resolve, 500));
      current = await localRequest<Job>(base + '/jobs/' + current.id, session.token);
    }
    throw new Error('任务已保存在后台，暂未完成。可以刷新任务，或在需要时停止。');
  };
  const upload = async (value:CsvImportDraft) => {
    if (!session) throw new Error('请先连接本地运行。');
    const sourceEpoch = generation.current;
    const currentSource = () => { if (!live.current || sourceEpoch !== generation.current) throw new Error('经营空间已切换，先前保存的文件或任务仍保留；未继续提交后续步骤。'); };
    const result = await importCsvSource(value, session, workspace, currentSource, setStatus, awaitJob);
    await refresh(); currentSource(); if (result.snapshot) await choose(result.snapshot.version.id);
    setStatus('来源已登记，原始值已保存。');
  };
  const standardize = async () => {
    if (!session || !snapshot) return;
    if(selectionIssue)throw new Error(selectionIssue);
    if(ruleRestoring)throw new Error('固定规则选择尚未恢复，请核对规则提示或明确使用当前编辑。');
    const versions=sourceVersions(snapshot.version,additional);
    const definition = standardizationDefinition(snapshot.fields, controls, mappedIdentity);
    const policy = selectedRule&&definitionKey(definition)===definitionKey(selectedRule.definition.definition)?selectedRule:await command<PolicyRead>(base + '/business-policies', session.token, { name: snapshot.name.slice(0, 150) + ' / 标准化规则', purpose: 'analytics', definition });
    const job = await command<Job>(base + '/datasets:standardize', session.token, { source_versions: versions, rule_version: policy.definition.version, calculation_mode: 'evaluation', purpose: 'analytics' });
    const result = await awaitJob(job);
    if(!result.data?.dataset_version) throw new Error('标准化结果尚未返回固定版本，请核对任务。');
    await refresh(); await choose(result.data.dataset_version.id);
    setStatus(versions.length>1?`${versions.length}个固定来源已共同标准化，原始版本保留。`:'标准化已完成，原始来源版本保留。');
  };
  const sourceOptions=async(more=false)=>{
    if(!session||!snapshot)return;const epoch=generation.current,sequence=selectionSequence.current;
    const page=await localRequest<Page<SourceChoice>>('/local/workspaces/'+workspace+'/datasets/'+snapshot.version.id+'/compatible-sources?purpose=analytics&limit=100'+(more&&compatibleCursor?'&cursor='+encodeURIComponent(compatibleCursor):''),session.token);
    if(!live.current||epoch!==generation.current||sequence!==selectionSequence.current)return;
    setCompatible(old=>more?mergePages(old,page.items,x=>x.version.id):page.items);setCompatibleCursor(page.page.next_cursor);
  };
  const controlJob = async (job: Job, action: 'cancel' | 'retry') => {
    if (!session || controlling) return;
    const epoch = generation.current;
    const current = () => live.current && epoch === generation.current;
    setControlling(job.id);
    try {
      const fresh = await localRequest<Job>(base + '/jobs/' + job.id, session.token);
      if (!current()) return;
      await command(base + '/jobs/' + job.id + ':' + action, session.token, { expected_revision: fresh.revision });
      if (!current()) return;
      await refresh(); setStatus(action === 'cancel' ? '停止请求已记录，请核对任务状态。' : '已建立关联重试任务。');
    } catch (e) { if (current()) setError(e instanceof Error ? e.message : '操作未完成。'); }
    finally { if (live.current) setControlling(value => value === job.id ? '' : value); }
  };

  const more = async (kind: 'datasets' | 'jobs') => {
    if (!session) return;
    const epoch = generation.current;
    if (kind === 'datasets' && summaryCursor) {
      const page = await localRequest<Page<Summary>>(base + '/datasets?purpose=analytics&limit=100&cursor=' + summaryCursor, session.token);
      if (live.current && epoch === generation.current) { setSummaries(old => mergePages(old, page.items, item => item.version.id)); setSummaryCursor(page.page.next_cursor); }
    } else if (kind === 'jobs' && jobCursor) {
      const page = await localRequest<Page<Job>>('/local/workspaces/' + workspace + '/data/jobs?limit=50&cursor=' + jobCursor, session.token);
      if (live.current && epoch === generation.current) { setJobs(old => mergeJobPages(old, page.items)); setJobCursor(page.page.next_cursor); }
    }
  };

  return <div className="local-runtime">
    <section className="local-connection"><div><h2><Database size={19} />本地数据运行</h2><p>保存原始来源、规则与处理结果。服务重启后可继续查看。</p></div>{session ? <label className="form-field">经营空间<select value={workspace} disabled={busy || !!controlling} onChange={e => { resetScope(); setWorkspace(e.target.value); }}>{session.workspaces.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}</select></label> : <button className="button primary" disabled={busy} onClick={() => perform(connect)}>连接本地运行</button>}<Status tone="attention">仅测试资料</Status></section>
    {error && <div className="inline-notice" role="alert"><p>{error}</p><button className="icon-button" aria-label="收起本地运行错误" onClick={() => setError('')}><X size={16} /></button></div>}
    {session && <div className="local-session-status"><span>{online === false ? '本地服务暂时不可达，当前状态可能已过期。' : '本地会话 · 测试数据持久保存'}</span><button className="text-button" disabled={busy} onClick={() => perform(connect)}>重新连接</button></div>}
    <p role="status" aria-atomic="true" className="local-progress">{busy ? status || '正在提交，请稍候…' : status}</p>
    {session && <>
      <LocalShopifyConnection session={session} workspace={workspace} disabled={busy || !!controlling} onChanged={() => refresh(false)} onChoose={async id => { await perform(() => choose(id)); }} onCancel={job => controlJob(job, 'cancel')} />
      <LocalApiConnections session={session} workspace={workspace} disabled={busy || !!controlling} onChanged={() => refresh(false)} onChoose={async id => { await perform(() => choose(id)); }} onCancel={job => controlJob(job, 'cancel')} />
      <LocalCsvImport key={workspace} workspace={workspace} editorRef={csvEditor} disabled={busy||!!controlling} onRegister={value=>perform(()=>upload(value))}/>
      <div className="local-data-layout"><section className="local-sources"><div className="section-heading"><h2>已保存数据</h2><button className="icon-button" aria-label="刷新本地数据" disabled={busy} onClick={() => perform(refresh)}><RefreshCw size={17} /></button></div>{summaries.length ? summaries.map(s => <button key={s.version.id} className={snapshot?.version.id === s.version.id ? 'is-selected' : ''} disabled={busy} onClick={() => ['tagged_consumer','profile','audience'].includes(s.kind) ? (window.location.hash=(s.kind==='audience'?'/ads/audiences?run=local':'/ads/profiles?run=local'+(s.kind==='profile'?'&panel=profiles':''))+'&dataset='+encodeURIComponent(s.version.id)+'&workspace='+encodeURIComponent(workspace)) : perform(() => choose(s.version.id))}><strong>{s.name}</strong><span>{s.kind === 'standardized' ? '标准化版本' : s.kind === 'tagged_consumer' ? '消费者标签' : s.kind === 'profile' ? '消费者画像' : s.kind === 'audience' ? '分析圈选观察' : rawKindLabels[s.kind as RawKind]||s.kind} · {s.accepted_count.value}条</span><small>{s.version.sha256.slice(0, 12)}</small></button>) : <p>登记完成后，来源版本会保存在这里。</p>}{summaryCursor && <button className="button secondary" disabled={busy} onClick={() => perform(() => more('datasets'))}>加载更早版本</button>}</section>
        <section className="local-result">{snapshot ? <><h2 ref={heading} tabIndex={-1}>{snapshot.name}</h2><p>固定版本 {snapshot.version.sha256.slice(0, 16)} · {rawKindLabels[(snapshot.base_kind||snapshot.kind) as RawKind]||snapshot.kind} · 分析试算</p>{(snapshot.base_kind||snapshot.kind)==='product'&&<p><a className="button secondary" href={'#/insights/profit?run=local&dataset=' + encodeURIComponent(snapshot.version.id)}>用此版本测算利润</a></p>}<p title={snapshot.provenance.rule_version?.sha256 || snapshot.mapping_version.sha256}>{snapshot.provenance.rule_version ? '处理规则版本 ' + snapshot.provenance.rule_version.sha256.slice(0, 16) : '字段映射版本 ' + snapshot.mapping_version.sha256.slice(0, 16)} · 第{recordPage + 1}页</p><p>来源标记：{[...new Set(currentSources.map(input => ({ fictional: '已知虚构样例', vendor_test_api: '渠道开发环境API', vendor_sample: '平台测试样品', production_api: '生产渠道API', unverified_upload: '上传来源未核验', first_party: '应用内规则或处理' })[input.current_origin] || input.current_origin))].join('、') || '来源分类未取得'}</p>{currentSources.some(source => source.corrected) && <p>历史来源标记已校正，此处显示当前核验分类；原始版本内容保留。</p>}
          <p className="local-table-help">记录表可横向滚动查看全部字段；长标识按原字符串保存。</p><div className="local-records" tabIndex={0} role="region" aria-label="固定版本的数据记录，可横向滚动"><table><thead><tr><th>源记录</th>{snapshot.fields.map(f => <th key={f.id}>{f.label}</th>)}</tr></thead><tbody>{records.map(r => <tr key={r.record_id}><th>{sourceRecordLabel(r.record_id,quality)}</th>{r.cells.map(c => <td key={c.field_id}>{cellText(c.cell)}{c.cell.derivation === 'imputed' && <small>规则填补</small>}{c.cell.derivation === 'normalized' && <small>已规范</small>}</td>)}</tr>)}</tbody></table></div>
          <div className="local-mobile-records"><p>展开记录，查看完整字段及未知值。</p>{records.map(r => <details key={r.record_id}><summary>{sourceRecordLabel(r.record_id,quality)} · {r.cells.find(c => snapshot.fields.find(f => f.id === c.field_id)?.label === 'title')?.cell.value || '查看字段'}</summary><dl>{r.cells.map(c => <div key={c.field_id}><dt>{snapshot.fields.find(f => f.id === c.field_id)?.label}</dt><dd>{cellText(c.cell)}{c.cell.derivation === 'imputed' && <small>规则填补</small>}</dd></div>)}</dl></details>)}</div>
          {recordPage > 0 && <button className="button secondary" disabled={busy} onClick={() => perform(() => choose(snapshot.version.id))}>返回第一页</button>}
          {next && <button className="button secondary" disabled={busy} onClick={() => perform(async () => { const page = await localRequest<Page<DataRecord>>(base + '/datasets/' + snapshot.version.id + '/records?purpose=analytics&limit=20&cursor=' + next, session.token); setRecords(page.items); setNext(page.page.next_cursor); setRecordPage(v => v + 1); })}>下一页记录</button>}
          {snapshot.kind==='standardized'&&!editStandardized&&<button className="button secondary" disabled={busy} onClick={()=>setEditStandardized(true)}>以此版本再次标准化</button>}{snapshot.state==='quarantined'&&<p role="alert">此版本已隔离，可核对原值和依据，不能提交标准化。</p>}{(snapshot.kind !== 'standardized'||editStandardized) && <><h3>标准化规则</h3><LocalStandardizationPolicies key={workspace+':'+snapshot.version.id} workspace={workspace} token={session.token} source={snapshot.version.id} name={snapshot.name} fields={snapshot.fields} identity={mappedIdentity} controls={controls} selected={selectedRule} restoring={setRuleRestoring} disabled={busy} current={()=>standardizationDefinition(snapshot.fields,controls,mappedIdentity)} apply={(rule,values)=>{setSelectedRule(rule);if(values)setControls(values);}} perform={perform}/><LocalSourceChoices anchor={snapshot} available={compatible} selected={additional} disabled={busy} hasMore={!!compatibleCursor} issue={selectionIssue} onChange={values=>{setAdditional(values);setSelectionIssue('');}} onRefresh={()=>void perform(()=>sourceOptions())} onMore={()=>void perform(()=>sourceOptions(true))}/><p>去重键：{mappedIdentity.map(id => snapshot.fields.find(f => f.id === id)?.label || id).join('、')}</p><p>冲突记录整组保留核对；缺失默认保持未知。可明确选择常量、固定参考中位数或有界前向填补，并保留逐值依据。</p><div className="local-rule-list">{snapshot.fields.map(f => <div key={f.id}><strong>{f.label}</strong>{f.type === 'identifier' ? <span>原样保留的标识字段</span> : <><label className="form-field">转换<select value={controls[f.id]?.operation || ''} disabled={busy} onChange={e => setControls(v => ({ ...v, [f.id]: { ...v[f.id], operation: e.target.value } }))}><option value="">保留原文</option><option value="trim">去首尾空格</option><option value="uppercase">转大写</option><option value="casefold">规范大小写</option><option value="parse_decimal">十进制文本</option><option value="parse_timestamp">解析带时区时间</option></select></label><LocalImputationControls field={f} fields={snapshot.fields} control={controls[f.id]||defaultControl(f)} controls={controls} summaries={summaries} disabled={busy} onChange={patch=>setControls(v=>({...v,[f.id]:{...(v[f.id]||defaultControl(f)),...patch}}))}/></>}</div>)}</div><button className="button primary" disabled={busy || ruleRestoring || !mappedIdentity.length || !!selectionIssue || snapshot.state==='quarantined'} onClick={() => perform(standardize)}><Play size={16} />运行标准化并保存新版本</button></>}
          {quality && <section className="local-quality"><h3>本版本处理记录</h3><button className="button secondary" disabled={busy} onClick={()=>{csvEditor.current?.focus();csvEditor.current?.scrollIntoView({block:"center"});}}>返回当前CSV草稿</button><p>输入{quality.input_count}条 · 输出{quality.output_count}条 · 相同记录合并{quality.merged_count}条 · 保留核对{quality.rejected_count}条</p>{!!quality.source_snapshots?.length&&<details><summary>本次输入来源与上游质量</summary>{quality.source_snapshots.map((source,i)=><p key={source.version.id}>来源{i+1}：{source.name} · {source.version.sha256.slice(0,12)} · 本次可读取{source.accepted_count.value}条 · 上游保留核对{source.rejected_count.value}条{source.state==='partial'?' · 部分数据':''}</p>)}</details>}{quality.upstream_partial&&<p>输入或参考快照包含上游部分结果，当前输出仍标记为部分数据；本次拒绝数不代表上游遗漏已恢复。</p>}{quality.rows.map(row => <details key={row.record_id}><summary>{sourceRecordLabel(row.record_id,quality)} · {row.disposition === 'rejected' ? '保留核对' : row.disposition === 'merged' ? '相同记录合并' : '保留'}</summary>{row.source_version&&<p>来源版本 {row.source_version.sha256.slice(0,12)} · 原记录{row.source_record_id} · {row.source_position}</p>}{row.reasons.map((reason, i) => <p key={i}>{reason}</p>)}{row.imputations?.map((item,i)=><p key={'fill'+i}>{snapshot.fields.find(f=>f.id===item.field_id)?.label||item.field_id} · {{constant:'常量',median:'参考中位数',forward_fill:'前向填补'}[item.method as 'constant']||item.method}：{item.state==='filled'?'已填补':'保留未知'}{item.reason?'；'+item.reason:''}{item.reference_snapshot?'；参考 '+item.reference_snapshot.sha256.slice(0,12)+'，已知'+item.known_count+'条':''}{item.donor_record_ids?'；依据记录 '+item.donor_record_ids.map(id=>sourceRecordLabel(id,quality)).join('、')+'，时间 '+item.donor_time+' → '+item.target_time+'，最大间隔'+item.maximum_gap_seconds+'秒':''}</p>)}{row.after.map(cell => { const before = row.before.find(c => c.field_id === cell.field_id)?.cell; return before && (cellText(before) !== cellText(cell.cell) || cell.cell.derivation === 'imputed') ? <p key={cell.field_id}>{snapshot.fields.find(f => f.id === cell.field_id)?.label}：{cellText(before)} → {cellText(cell.cell)}{cell.cell.derivation === 'imputed' ? '（规则填补）' : ''}</p> : null; })}</details>)}</section>}
        </> : <div className="data-empty"><Database size={28} /><h2>选择已保存来源</h2><p>核对原值，再配置标准化规则。原版本始终保留。</p></div>}</section></div>
      {receipt && <section className="local-receipt"><div className="section-heading"><h2 tabIndex={-1} ref={receiptHeading}>来源读取验证回执</h2><button className="button quiet" onClick={() => setReceipt(null)}>收起回执</button></div><strong>{receipt.connection.external_account.account_id}</strong><p>此任务验证于 {receipt.connection.last_success_at ? new Date(receipt.connection.last_success_at).toLocaleString() : '时间未记录'} · {receipt.connection.granted_scopes.join('、')}</p><p>这是固定的历史回执，当前连接状态见对应来源读取区。</p><details><summary>查看读取依据</summary>{receipt.connection.capabilities.map(cap => <p key={cap.name}>{cap.name} · {cap.evidence?.version.sha256 || '没有可用依据'}</p>)}</details></section>}
      <section className="local-jobs"><h2>本地后台任务</h2>{jobs.length ? jobs.map(job => <div key={job.id}><div><strong>{job.operation_id === 'testConnection' ? '验证来源读取' : job.operation_id === 'registerDataset' ? '读取或登记来源' : '数据标准化'}</strong><span>{new Date(job.created_at).toLocaleString()} · {job.id.slice(0, 8)}{job.retry_of && ' · 关联重试'}</span>{job.problems.map((p, i) => <p key={i} className="field-error">{p.detail}</p>)}</div><Status tone={job.state === 'failed' ? 'attention' : 'neutral'}>{names[job.state] || job.state}</Status>{['queued', 'running'].includes(job.state) && <button className="button secondary" disabled={!!controlling} onClick={() => controlJob(job, 'cancel')}>停止任务</button>}{['failed', 'cancelled'].includes(job.state) && <button className="button secondary" disabled={busy || !!controlling} onClick={() => controlJob(job, 'retry')}>重试</button>}{job.state === 'succeeded' && <button className="button quiet" disabled={busy} onClick={() => perform(async () => { const result = await awaitJob(job); const identifier = result.snapshot?.version.id || result.data?.dataset_version?.id; if (result.connection) setReceipt({ job: job.id, connection: result.connection }); else if (identifier) await choose(identifier); })}>{job.operation_id === 'testConnection' ? '查看验证回执' : '查看结果'}</button>}</div>) : <p>尚未提交后台任务。</p>}{jobCursor && <button className="button secondary" disabled={busy} onClick={() => perform(() => more('jobs'))}>加载更早任务</button>}</section>
    </>}
  </div>;
}
