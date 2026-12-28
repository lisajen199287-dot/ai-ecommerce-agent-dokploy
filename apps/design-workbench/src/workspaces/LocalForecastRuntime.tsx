import { useEffect, useRef, useState } from 'react';
import { Download, RefreshCw } from 'lucide-react';
import { Status } from '../components/Shared';
import { command, localRequest, type Job, type Page, type Session } from '../local-api';
import { forecastInput, forecastMetric, mergeForecastJobs, newerForecastSetup, parseForecastLedger, type ForecastLedger, type ForecastResult, type ForecastSetup } from '../local-forecast';
import '../local-forecast.css';
import { LocalCalendarRuntime } from './LocalCalendarRuntime';
import type { EventCalendar } from '../local-calendar';
import { dispositionNames } from '../local-calendar';
import { LocalSalesForecast } from './LocalSalesForecast';

function readSession(): Session | null { try { const s = JSON.parse(sessionStorage.getItem('aiec-local-session') || 'null'); return typeof s?.token === 'string' && Array.isArray(s.workspaces) ? s : null; } catch { return null; } }
function stored(key: string) { try { return sessionStorage.getItem(key) || ''; } catch { return ''; } }
const jobNames: Record<string, string> = { queued: '等待后台运行', running: '三模型运行中', succeeded: '报告已保存', failed: '运行失败', cancelled: '已停止' };
const engines: Record<string, string> = { arima: 'ARIMA', prophet: 'Prophet', lstm: 'LSTM' };

export function LocalForecastRuntime({calendarPanel=false,onPanelChange}:{calendarPanel?:boolean;onPanelChange:(calendar:boolean)=>void}) {
  const [session, setSession] = useState<Session | null>(readSession);
  const [workspace, setWorkspace] = useState(() => { const s = readSession(), w = stored('aiec-local-workspace'); return s?.workspaces.some(v => v.id === w) ? w : s?.workspaces[0]?.id || ''; });
  const [setup, setSetup] = useState<ForecastSetup | null>(null);
  const [cutoff, setCutoff] = useState('2011-10-31');
  const [horizon, setHorizon] = useState(28);
  const [confirmed, setConfirmed] = useState(false);
  const [businessMode,setBusinessMode]=useState(()=>stored('aiec-forecast-local-view')!=='public');
  const [salesActive,setSalesActive]=useState(false);
  const [history, setHistory] = useState<Job[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [selected, setSelected] = useState('');
  const [report, setReport] = useState<{ job: string; value: ForecastLedger; artifact: string } | null>(null);
  const [engine, setEngine] = useState('arima');
  const [dayPage, setDayPage] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const scope = useRef(0), selectedRef = useRef(''), reportSequence = useRef(0);
  const pending = useRef<{ key: string; input: string } | null>(null);
  const pageStarted = useRef(false);
  const heading = useRef<HTMLHeadingElement>(null);
  const base = '/v1/workspaces/' + workspace, local = '/local/workspaces/' + workspace + '/forecast';
  const current = history.find(j => j.id === selected);
  const active = history.find(j => ['queued','running'].includes(j.state));
  selectedRef.current = selected;

  const refresh = async (epoch: number, token: string, space: string) => {
    const path = '/local/workspaces/' + space + '/forecast';
    const [page, profile, sales] = await Promise.all([localRequest<Page<Job>>(path + '/jobs', token), !pageStarted.current ? localRequest<ForecastSetup>(path + '/setup', token) : Promise.resolve(null), localRequest<Page<Job>>(path+'/jobs?profile=sales',token)]);
    const older = selectedRef.current && !page.items.some(j => j.id === selectedRef.current) ? await localRequest<Job>('/v1/workspaces/' + space + '/jobs/' + selectedRef.current, token) : null;
    if (scope.current !== epoch) return;
    setSalesActive(sales.items.some(j=>['queued','running'].includes(j.state)));
    if (profile) setSetup(previous=>newerForecastSetup(previous,profile));
    setHistory(previous => mergeForecastJobs(previous, [...page.items, ...(older ? [older] : [])]));
    if (!pageStarted.current) { setCursor(page.page.next_cursor); pageStarted.current = true; }
    if (!selectedRef.current && page.items[0]) setSelected(page.items[0].id);
  };
  useEffect(() => {
    const epoch = ++scope.current;
    setSetup(null); setHistory([]); setCursor(null); setSelected(''); setReport(null); setConfirmed(false); setError(''); setBusy(false);setSalesActive(false);
    selectedRef.current = '';
    pageStarted.current = false;
    let query; try { query = JSON.parse(stored('aiec-forecast-query:' + workspace) || 'null'); } catch {}
    setCutoff(['2011-09-30','2011-10-31'].includes(query?.cutoff) ? query.cutoff : '2011-10-31');
    setHorizon([7,28].includes(query?.horizon) ? query.horizon : 28);
    if (!session || !workspace) return;
    const saved = stored('aiec-forecast-job:' + workspace); setSelected(saved); selectedRef.current = saved;
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try { await refresh(epoch, session.token, workspace); } catch (e) { if (scope.current === epoch) setError((e as Error).message); }
      if (scope.current === epoch) timer = setTimeout(poll, 1500);
    };
    void poll();
    return () => { ++scope.current; clearTimeout(timer); };
  }, [session, workspace]);
  useEffect(() => { if (selected && workspace) try { sessionStorage.setItem('aiec-forecast-job:' + workspace, selected); } catch {} }, [selected,workspace]);
  useEffect(() => {
    const epoch = scope.current, sequence = ++reportSequence.current;
    setReport(null);
    if (!session || current?.state !== 'succeeded') return;
    const controller = new AbortController();
    (async () => {
      try {
        const result = await localRequest<ForecastResult>(base + '/jobs/' + current.id + '/result', session.token, { signal: controller.signal });
        const artifact = result.data.report.sections[0].charts[0].version.id;
        const ledger = parseForecastLedger(await localRequest<ForecastLedger>(base + '/artifacts/' + artifact + '/content', session.token, { signal: controller.signal }));
        if (scope.current === epoch && reportSequence.current === sequence) setReport({ job: current.id, value: ledger, artifact });
      } catch (e) { if (!controller.signal.aborted && scope.current === epoch && reportSequence.current === sequence) setError((e as Error).message); }
    })();
    return () => controller.abort();
  }, [selected, current?.state, workspace, session]);
  useEffect(() => { setDayPage(0); }, [report?.job]);
  const changeQuery = (date: string, days: number) => { setCutoff(date); setHorizon(days); setConfirmed(false); try { sessionStorage.setItem('aiec-forecast-query:' + workspace, JSON.stringify({ cutoff:date, horizon:days })); } catch {} };
  useEffect(() => { if (error) heading.current?.focus({ preventScroll: true }); }, [error]);
  const action = async (run: () => Promise<void>) => {
    const epoch = scope.current; setBusy(true); setError('');
    try { await run(); } catch (e) { if (scope.current === epoch) setError((e as Error).message); }
    finally { if (scope.current === epoch) setBusy(false); }
  };
  const submit = () => action(async () => {
    if (!setup || !session || !confirmed) throw new Error('请确认公开资料及本次本地回测范围。');
    const epoch = scope.current, payload = forecastInput(setup, cutoff, horizon), text = workspace + JSON.stringify(payload);
    if (pending.current?.input !== text) pending.current = { key: crypto.randomUUID(), input: text };
    const key = pending.current.key;
    const job = await localRequest<Job>(base + '/forecasts', session.token, { method: 'POST', headers: { 'Content-Type':'application/json', 'Idempotency-Key':key }, body: JSON.stringify(payload) });
    if (pending.current?.key === key) pending.current = null;
    if (scope.current !== epoch) return;
    setHistory(previous => mergeForecastJobs(previous,[job])); setSelected(job.id); setConfirmed(false);
  });
  const control = (job: Job, mode: 'cancel' | 'retry') => action(async () => {
    if (!session) return;
    const epoch = scope.current;
    const reply = await command<Job>(base + '/jobs/' + job.id + ':' + mode, session.token, { expected_revision:job.revision });
    if (scope.current !== epoch) return;
    if (mode === 'retry') { setHistory(previous => mergeForecastJobs(previous,[reply])); setSelected(reply.id); }
    await refresh(epoch,session.token,workspace);
  });
  const row = report?.value.engines.find(v=>v.engine===engine);
  const differs = !!report && (report.value.input.training_end.slice(0,10) !== cutoff || report.value.input.horizon_steps !== horizon || report.value.input.event_calendar_version.id !== setup?.input.event_calendar_version.id);
  const adoptCalendar = (value:EventCalendar) => setSetup(previous=>previous?newerForecastSetup(previous,{...previous,input:{...previous.input,event_calendar_version:value.version},calendar:{version:value.version,sequence:value.sequence??1,event_count:value.entries.length,enabled_count:value.entries.filter(e=>e.enabled).length}}):previous);

  const chooseView=(sales:boolean)=>{setBusinessMode(sales);try{sessionStorage.setItem('aiec-forecast-local-view',sales?'sales':'public');}catch{}onPanelChange(false);};

  return <div className="local-forecast">
    <header className="local-forecast-title"><div><h1>{calendarPanel?'事件日历（本地）':businessMode?'销量预测（本地）':'三模型本地回测'}</h1><p>{calendarPanel?'维护事件、固定版本，并核对模型何时能够使用。':businessMode?'固定销量依据，检验历史误差，核对未来的逐期估计。':'固定公开资料，重新运行模型，保存可逐日核对的报告。'}</p></div><Status tone="attention">{calendarPanel?'本地测试 · 固定版本':businessMode?'本地测试 · 回测与未来':'公开样本 · 历史评估'}</Status></header>
    {!session ? <section><h2>连接本机后台</h2><p>任务和报告保存在本机，离开页面后后台继续处理。</p><button className="button primary" disabled={busy} onClick={()=>void action(async()=>{ const s = await localRequest<Session>('/local/session','',{method:'POST'}); try { sessionStorage.setItem('aiec-local-session',JSON.stringify(s)); } catch {} setWorkspace(s.workspaces[0].id); setSession(s); })}>连接本地运行</button></section> : <label className="local-forecast-space">经营空间<select value={workspace} onChange={e=>{const value=e.target.value;selectedRef.current='';setWorkspace(value);try{sessionStorage.setItem('aiec-local-workspace',value);}catch{}}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>}
    {session && <button className="button secondary" disabled={busy} onClick={()=>void action(async()=>{const s=await localRequest<Session>('/local/session','',{method:'POST'});try{sessionStorage.setItem('aiec-local-session',JSON.stringify(s));}catch{}setSession(s);})}>重新连接本地运行</button>}
    {error && <section className="local-forecast-error" role="alert"><h2 tabIndex={-1} ref={heading}>本次操作未完成</h2><p>{error}</p><p>输入与已保存任务保留。若提交结果未知，请先刷新任务状态，再核对本次提交。</p><button className="button secondary" disabled={busy} onClick={()=>session&&void action(()=>{pageStarted.current=false;return refresh(scope.current,session.token,workspace);})}>刷新任务状态</button></section>}
    {session&&<nav className="local-forecast-panels" aria-label="本地趋势与日历"><button className="button secondary" aria-pressed={!calendarPanel&&businessMode} onClick={()=>chooseView(true)}>销量未来预测</button><button className="button secondary" aria-pressed={!calendarPanel&&!businessMode} onClick={()=>chooseView(false)}>公开样本回测</button><button className="button secondary" aria-pressed={calendarPanel} onClick={()=>onPanelChange(true)}>事件日历</button></nav>}
    {calendarPanel&&session&&workspace?<LocalCalendarRuntime key={workspace} session={session} workspace={workspace} activeJob={!!active||salesActive} onCurrent={adoptCalendar} onForecast={()=>chooseView(true)}/>:businessMode&&session&&workspace?<LocalSalesForecast key={workspace} session={session} workspace={workspace}/>:setup && <><section aria-label="公开数据与回测参数"><h2>{setup.source.name}</h2><p><a href={setup.source.url} target="_blank" rel="noreferrer">{setup.source.attribution}</a>。记录日期 {setup.source.first_day} 至 {setup.source.last_day}，2015年公开；目标为正向有价商品件数。</p><p>训练仅使用截止日及以前的数据；留出实际值只用于误差核对。基础日期特征包括星期、月初和月末；维护的日历另按市场、首次可用时间及历史变化筛选，真实商家营销事件尚未接入。</p><p>本次新任务采用当前日历，共{setup.calendar?.event_count??0}个事件、启用{setup.calendar?.enabled_count??0}个。<button className="button secondary" onClick={()=>onPanelChange(true)}>维护当前事件日历</button></p><div className="local-forecast-fields"><label>训练截止<select value={cutoff} onChange={e=>changeQuery(e.target.value,horizon)}>{setup.cutoffs.map(d=><option key={d}>{d}</option>)}</select></label><label>回测窗口<select value={horizon} onChange={e=>changeQuery(cutoff,Number(e.target.value))}>{setup.horizons.map(n=><option key={n} value={n}>{n}天</option>)}</select></label><p>ARIMA、Prophet、LSTM<br/>三种模型一起运行</p></div><label className="local-forecast-check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>本次使用公开聚合进行本机技术回测，保存输入、模型状态与报告；未代表商家业务数据</label><button className="button primary" disabled={busy || !!active || !confirmed || !setup.runtime_enabled} onClick={()=>void submit()}>{busy?'正在提交…':pending.current?'核对本次提交':'运行并保存三模型报告'}</button>{!setup.runtime_enabled&&<p>三模型运行环境尚未配置，请联系本机维护人员。</p>}{active&&<p role="status">已有任务{jobNames[active.state]}；可在下方查看或停止。</p>}</section>
    <section aria-label="回测任务历史"><div className="local-forecast-heading"><h2>后台任务与固定报告</h2><button className="button secondary" disabled={busy} onClick={()=>session&&void action(()=>{pageStarted.current=false;return refresh(scope.current,session.token,workspace);})}><RefreshCw size={16} aria-hidden="true"/>刷新任务状态</button></div>{history.length ? <><label>查看已保存任务<select value={selected} onChange={e=>setSelected(e.target.value)}>{history.map(j=><option value={j.id} key={j.id}>{new Date(j.created_at).toLocaleString('zh-CN')} / {jobNames[j.state]}{j.retry_of?' / 重试':''}</option>)}</select></label>{current&&<div className="local-forecast-job"><p role="status">{current.cancel_requested && current.state === 'running' ? '停止请求已发送，等待后台确认' : jobNames[current.state]} · 修订{current.revision}</p>{current.problems.map((p,i)=><p key={i}>{p.detail}</p>)}{['queued','running'].includes(current.state)&&<button className="button secondary" disabled={busy || current.cancel_requested} onClick={()=>void control(current,'cancel')}>停止此回测任务</button>}{['failed','cancelled'].includes(current.state)&&<button className="button secondary" disabled={busy||!!active} onClick={()=>void control(current,'retry')}>按原输入重试</button>}<small>任务 {current.id}，原任务与失败记录保留。</small></div>}{cursor&&<button className="button secondary" disabled={busy} onClick={()=>void action(async()=>{if(!session)return;const epoch=scope.current;const page=await localRequest<Page<Job>>(local+'/jobs?cursor='+cursor,session.token);if(epoch!==scope.current)return;setHistory(previous=>mergeForecastJobs(previous,page.items));setCursor(page.page.next_cursor);})}>读取更早任务</button>}</> : <p>还没有回测任务。选择截止日和窗口后，明确发起一次运行。</p>}</section>
    {report&&row&&<section aria-label="三模型固定报告"><h2>训练至 {report.value.input.training_end.slice(0,10)}</h2><p>留出从 {report.value.input.holdout_start.slice(0,10)} 开始，共 {report.value.input.horizon_steps} 天。报告已固定，查看和切换模型不会重新训练。</p>{differs&&<p className="local-forecast-note">参数或当前日历已有变化；下列仍为此任务保存的历史报告。</p>}<div className="local-forecast-metrics">{report.value.engines.map(r=><article key={r.engine}><h3>{engines[r.engine]}</h3><dl><div><dt>WAPE</dt><dd>{forecastMetric('WAPE',r.metrics.WAPE)}</dd></div><div><dt>周基准 WAPE</dt><dd>{forecastMetric('WAPE',r.baseline_metrics.WAPE)}</dd></div><div><dt>MAE / RMSE</dt><dd>{forecastMetric('MAE',r.metrics.MAE)} / {forecastMetric('RMSE',r.metrics.RMSE)}</dd></div></dl><p>{r.metrics.WAPE!==null&&r.baseline_metrics.WAPE!==null?(r.metrics.WAPE>r.baseline_metrics.WAPE?'本次误差高于周基准':'本次误差未高于周基准'):'比率不适用，需核对分母'}；质量阈值待确认。</p></article>)}</div><details className="local-calendar-model-audit"><summary>核对本报告采用的事件日历</summary>{report.value.event_calendar?<><p>固定日历 {report.value.event_calendar.calendar_version.id}，可用截点 {report.value.event_calendar.known_by}。</p><p>{report.value.event_calendar.feature.enabled?`训练中有${report.value.event_calendar.feature.training_active_days}个事件暴露日，三模型接收同一事件特征。`:'历史事件暴露缺少变化，未估计事件影响。'}</p>{report.value.event_calendar.entries.map(e=><article key={e.event_id}><strong>{e.name}</strong><p>{dispositionNames[e.disposition]||e.disposition}；匹配{e.active_days}个日期索引日。</p><small>事件版本 {e.event_version.id} / 首次可用 {e.known_at}</small></article>)}</>:<p>此历史报告生成于日历维护接入前，仅保留原日期特征；不追认之后维护的事件。</p>}</details><label>逐日核对模型<select value={engine} onChange={e=>setEngine(e.target.value)}>{Object.entries(engines).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label><p>预测为点估计，没有校准区间。实际记录只用于留出核对，未逐日回填训练。</p><div className="local-forecast-pagination" role="group" aria-label="逐日账本翻页"><button className="button secondary" disabled={dayPage===0} onClick={()=>setDayPage(p=>p-1)}>前7天</button><span>第{dayPage*7+1}–{Math.min((dayPage+1)*7,row.points.length)}天 / 共{row.points.length}天</span><button className="button secondary" disabled={(dayPage+1)*7>=row.points.length} onClick={()=>setDayPage(p=>p+1)}>后7天</button></div><div className="local-forecast-days">{row.points.slice(dayPage*7,(dayPage+1)*7).map(p=><article key={p.date}><h3>{p.date}</h3><dl><div><dt>模型预测</dt><dd>{p.estimate.toFixed(2)}</dd></div><div><dt>公开实测</dt><dd>{p.actual.toFixed(2)}</dd></div><div><dt>周基准</dt><dd>{p.baseline.toFixed(2)}</dd></div></dl></article>)}</div><details><summary>核对模型库、来源和版本</summary><p>{row.metadata.library.library} {row.metadata.library.version}，训练 {row.metadata.training_rows} 天。</p><p>模型状态版本 {row.model_version.id}，摘要 {row.model_version.sha256}</p><p>训练摘要 {row.metadata.training_sha256}</p>{row.metadata.warnings.map((w,i)=><p key={i}>运行提示：{w.message}</p>)}{report.value.gaps.map(g=><p key={g}>{g}</p>)}</details><button className="button secondary" disabled={busy} onClick={()=>void action(async()=>{if(!session)return;const response=await fetch('./__aiec'+base+'/artifacts/'+report.artifact+'/content',{headers:{'X-AIEC-Local':'1',Authorization:'Bearer '+session.token}});if(!response.ok)throw new Error('报告下载未完成，请重新读取任务。');const url=URL.createObjectURL(await response.blob());const link=document.createElement('a');link.href=url;link.download='aiec-public-backtest-'+report.job+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);})}><Download size={16} aria-hidden="true"/>下载固定逐日账本</button></section>}
    <p className="local-forecast-scope">此处验证本地任务与模型链路。指定品类、真实事件、未来经营预测和业务误差验收仍待完成，完整需求范围保留。</p></>}
  </div>;
}
