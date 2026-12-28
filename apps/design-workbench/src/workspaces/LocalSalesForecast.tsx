import {useEffect,useRef,useState} from 'react';
import {command,localRequest,type Job,type Page,type Session,type Version} from '../local-api';
import {forecastMetric,mergeForecastJobs,type ForecastResult} from '../local-forecast';
import {grainNames,parseSalesLedger,salesDraft,salesLimits,salesPeriodLabel,type SalesDraft,type SalesLedger,type SalesSetup,type SalesSource} from '../local-sales-forecast';
import '../local-sales-forecast.css';
import {dispositionNames} from '../local-calendar';

const names:Record<string,string>={arima:'ARIMA',prophet:'Prophet',lstm:'LSTM'};
const jobNames:Record<string,string>={queued:'等待后台运行',running:'回测与未来模型运行中',succeeded:'报告已保存',failed:'运行失败',cancelled:'已停止'};
function restore(key:string){try{return sessionStorage.getItem(key);}catch{return null;}}

function CalendarReview({ledger}:{ledger:SalesLedger}){
  return <details><summary>核对事件的采用与排除</summary>{(['backtest_event_calendar','event_calendar'] as const).map(key=>{
    const calendar=ledger[key];
    return <div key={key}><h3>{key==='event_calendar'?'未来重训的事件依据':'独立回测的事件依据'}</h3>{calendar?<><p>可用截点 {calendar.known_by}。{calendar.feature.enabled?'训练中有不同的事件暴露，模型接收此特征。':'历史事件暴露缺少变化，未估计事件影响。'}</p>{calendar.entries.map(e=><article key={e.event_id}><strong>{e.name}</strong><p>{dispositionNames[e.disposition]||e.disposition}；匹配{e.active_days}期。</p><small>事件版本 {e.event_version.id} / 首次可用 {e.known_at}</small></article>)}</>:<p>此报告没有额外的事件采用账本。</p>}</div>;
  })}</details>;
}

export function LocalSalesForecast({session,workspace}:{session:Session;workspace:string}){
  const storage='aiec-sales-forecast:'+workspace;
  const [draft,setDraft]=useState<SalesDraft>(()=>salesDraft(restore(storage)));
  const [sources,setSources]=useState<SalesSource[]>([]),[setup,setSetup]=useState<SalesSetup|null>(null);
  const [history,setHistory]=useState<Job[]>([]),[cursor,setCursor]=useState<string|null>(null);
  const [selected,setSelected]=useState(()=>restore(storage+':job')||'');
  const [report,setReport]=useState<{job:string;ledger:SalesLedger}|null>(null);
  const [engine,setEngine]=useState('arima'),[part,setPart]=useState<'future'|'backtest'>('future'),[page,setPage]=useState(0);
  const [busy,setBusy]=useState(false),[confirmed,setConfirmed]=useState(false),[trainingConsent,setTrainingConsent]=useState(false);
  const [error,setError]=useState(''),[setupError,setSetupError]=useState(''),[refresh,setRefresh]=useState(0);
  const scope=useRef(0),setupSequence=useRef(0),reportSequence=useRef(0),selectedRef=useRef(selected),sourceRef=useRef(draft.source);
  const pending=useRef<{input:string;key:string}|null>(null),errorHeading=useRef<HTMLHeadingElement>(null),sourceHeading=useRef<HTMLHeadingElement>(null);
  const firstPageLoaded=useRef(false);
  const base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace+'/forecast';
  const active=history.find(j=>['queued','running'].includes(j.state)),current=history.find(j=>j.id===selected);
  selectedRef.current=selected;sourceRef.current=draft.source;
  useEffect(()=>{try{sessionStorage.setItem(storage,JSON.stringify(draft));}catch{}},[draft,storage]);
  useEffect(()=>{if(selected)try{sessionStorage.setItem(storage+':job',selected);}catch{}},[selected,storage]);
  useEffect(()=>{if(error)errorHeading.current?.focus({preventScroll:true});},[error]);
  const change=(value:Partial<SalesDraft>)=>{setDraft(previous=>({...previous,...value}));setConfirmed(false);};
  useEffect(()=>{
    const epoch=++scope.current;let timer:ReturnType<typeof setTimeout>;
    const poll=async()=>{
      try{
        const [list,jobs]=await Promise.all([localRequest<{items:SalesSource[]}>(local+'/sales',session.token),localRequest<Page<Job>>(local+'/jobs?profile=sales',session.token)]);
        const older=selectedRef.current&&!jobs.items.some(j=>j.id===selectedRef.current)?await localRequest<Job>(base+'/jobs/'+selectedRef.current,session.token):null;
        if(scope.current!==epoch)return;
        setSources(previous=>[...list.items,...previous.filter(s=>!list.items.some(v=>v.version.id===s.version.id))]);setHistory(previous=>mergeForecastJobs(previous,[...jobs.items,...(older?[older]:[])]));
        if(!firstPageLoaded.current){firstPageLoaded.current=true;setCursor(jobs.page.next_cursor);}
        if(!sourceRef.current&&list.items[0])change({source:list.items[0].version.id});
        if(!selectedRef.current&&jobs.items[0])setSelected(jobs.items[0].id);
      }catch(e){if(scope.current===epoch)setError((e as Error).message);}
      if(scope.current===epoch)timer=setTimeout(poll,1500);
    };void poll();return()=>{++scope.current;clearTimeout(timer);};
  },[session.token,workspace]);
  useEffect(()=>{
    setConfirmed(false);setSetup(null);setSetupError('');const sequence=++setupSequence.current,controller=new AbortController();
    if(draft.source)void localRequest<SalesSetup>(local+'/sales/'+draft.source+'/setup?grain='+draft.grain+'&horizon='+draft.horizon,session.token,{signal:controller.signal}).then(value=>{if(setupSequence.current===sequence)setSetup(value);}).catch(e=>{if(!controller.signal.aborted&&setupSequence.current===sequence)setSetupError((e as Error).message);});
    return()=>controller.abort();
  },[draft.source,draft.grain,draft.horizon,session.token,refresh]);
  useEffect(()=>{
    const epoch=scope.current,sequence=++reportSequence.current,controller=new AbortController();setReport(null);
    if(current?.state==='succeeded')void(async()=>{try{
      const result=await localRequest<ForecastResult>(base+'/jobs/'+current.id+'/result',session.token,{signal:controller.signal});
      const artifact=result.data.report.sections[0].charts[0].version.id;
      const ledger=parseSalesLedger(await localRequest<SalesLedger>(base+'/artifacts/'+artifact+'/content',session.token,{signal:controller.signal}));
      if(scope.current===epoch&&reportSequence.current===sequence)setReport({job:current.id,ledger});
    }catch(e){if(!controller.signal.aborted&&scope.current===epoch&&reportSequence.current===sequence)setError((e as Error).message);}})();
    return()=>controller.abort();
  },[selected,current?.state,session.token,workspace]);
  useEffect(()=>{setPage(0);},[report?.job,part,engine]);
  const action=async(run:(epoch:number)=>Promise<void>)=>{const epoch=scope.current;setBusy(true);setError('');try{await run(epoch);}catch(e){if(scope.current===epoch)setError((e as Error).message);}finally{if(scope.current===epoch)setBusy(false);}};
  const upload=(file:File)=>action(async epoch=>{
    const form=new FormData();form.append('file',file);form.append('purpose','source_data');
    const artifact=await localRequest<{version:Version}>(base+'/artifacts',session.token,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body:form});
    const info=await localRequest<{headers:string[]}>(local+'/sales/inspect',session.token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({artifact_version:artifact.version})});
    const category=info.headers.includes('category')?'category':'';
    const detail=category?await localRequest<{categories:string[]}>(local+'/sales/inspect',session.token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({artifact_version:artifact.version,category_field:category})}):{categories:[]};
    if(scope.current!==epoch)return;
    change({artifact:artifact.version,headers:info.headers,date_field:info.headers.includes('date')?'date':info.headers[0],units_field:info.headers.includes('units')?'units':info.headers[1]||'',category_field:category,categories:detail.categories,category:detail.categories[0]||'',name:file.name.replace(/\.csv$/i,'')});setTrainingConsent(false);
  });
  const categoryColumn=(field:string)=>action(async epoch=>{
    if(!draft.artifact)return;
    const info=await localRequest<{categories:string[]}>(local+'/sales/inspect',session.token,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({artifact_version:draft.artifact,category_field:field})});
    if(scope.current===epoch)change({category_field:field,categories:info.categories,category:info.categories[0]||''});
  });
  const saveSource=()=>action(async epoch=>{
    if(!trainingConsent||!draft.artifact)throw new Error('请先上传销量文件并确认本地测试与训练用途。');
    const value=await command<SalesSource>(local+'/sales',session.token,{artifact_version:draft.artifact,name:draft.name,date_field:draft.date_field,units_field:draft.units_field,category_field:draft.category_field,category:draft.category,time_zone:draft.time_zone,market:draft.market,confirmed_local_test:true});
    if(scope.current!==epoch)return;
    setSources(previous=>[value,...previous.filter(s=>s.version.id!==value.version.id)]);change({source:value.version.id});setRefresh(v=>v+1);setTrainingConsent(false);sourceHeading.current?.focus();
  });
  const submit=()=>action(async epoch=>{
    if(!setup||!confirmed)throw new Error('请核对固定来源及独立回测、未来重训范围。');
    const input=JSON.stringify(setup.input);if(pending.current?.input!==input)pending.current={input,key:crypto.randomUUID()};
    const job=await localRequest<Job>(base+'/forecasts',session.token,{method:'POST',headers:{'Content-Type':'application/json','Idempotency-Key':pending.current.key},body:input});
    pending.current=null;if(scope.current!==epoch)return;setHistory(previous=>mergeForecastJobs(previous,[job]));setSelected(job.id);setConfirmed(false);
  });
  const control=(mode:'cancel'|'retry')=>action(async epoch=>{if(!current)return;const job=await command<Job>(base+'/jobs/'+current.id+':'+mode,session.token,{expected_revision:current.revision});if(scope.current===epoch){if(mode==='retry'){setHistory(previous=>mergeForecastJobs(previous,[job]));setSelected(job.id);}else setHistory(previous=>previous.map(j=>j.id===current.id?{...j,cancel_requested:true}:j));}});
  const ledger=report?.ledger,row=ledger?.engines.find(e=>e.engine===engine),points=row?.[part].points||[];
  const changed=ledger&&(ledger.input.sales_snapshot.id!==draft.source||ledger.input.grain!==draft.grain||ledger.input.horizon_steps!==draft.horizon||ledger.input.event_calendar_version.id!==setup?.input.event_calendar_version.id);
  return <div className="local-sales">
    <section aria-label="销量资料准备"><div className="local-sales-section-title"><h2>把销量整理成可核对的依据</h2><span>01 / 固定来源</span></div><p>每个品类每天一条记录，销量使用非负整数。缺日和空值需补齐真实含义；文件限1MB、5,000行。</p>
      {error&&<div className="local-forecast-error" role="alert"><h3 tabIndex={-1} ref={errorHeading}>本次操作未完成</h3><p>{error}</p><a href="#sales-import">核对销量资料与字段</a><p>输入、已保存版本和任务保留；提交结果未知时先核对下方任务。</p></div>}
      <details id="sales-import"><summary>上传或补充一个销量版本</summary><label>销量CSV文件<input type="file" accept=".csv,text/csv" disabled={busy} onChange={e=>{const file=e.target.files?.[0];if(file)void upload(file);e.target.value='';}}/></label>
        {draft.artifact&&<><p className="local-sales-note">文件已保存，继续选择字段和范围。重新上传会产生新版本。</p><div className="local-sales-fields"><label>来源名称<input value={draft.name} maxLength={200} disabled={busy} onChange={e=>change({name:e.target.value})}/></label>{(['date_field','units_field'] as const).map((key,i)=><label key={key}>{i?'销量列':'日期列'}<select disabled={busy} value={draft[key]} onChange={e=>change({[key]:e.target.value})}>{draft.headers.map(h=><option key={h}>{h}</option>)}</select></label>)}<label>品类列<select disabled={busy} value={draft.category_field} onChange={e=>void categoryColumn(e.target.value)}><option value="">整个文件作为一个范围</option>{draft.headers.map(h=><option key={h}>{h}</option>)}</select></label>{draft.category_field&&<label>所选品类<select value={draft.category} disabled={busy} onChange={e=>change({category:e.target.value})}>{draft.categories.map(c=><option key={c} value={c}>{c||'（空品类值）'}</option>)}</select></label>}<label>经营时区<input disabled={busy} value={draft.time_zone} onChange={e=>change({time_zone:e.target.value})} aria-describedby="sales-timezone-help"/><small id="sales-timezone-help">IANA名称，如 Asia/Shanghai；日期按此时区归属，不推断原始交易时间。</small></label><label>市场范围<input disabled={busy} maxLength={200} value={draft.market} onChange={e=>change({market:e.target.value})}/></label></div><label className="local-forecast-confirm"><input type="checkbox" checked={trainingConsent} onChange={e=>setTrainingConsent(e.target.checked)}/>确认文件为公开或虚构测试资料，允许本机保存、分析和模型训练；不会据此认定真实成交。</label><button className="button secondary" disabled={busy||!trainingConsent||!draft.name.trim()} onClick={()=>void saveSource()}>保存新的销量依据</button><small>确认不会随草稿恢复。文件版本 {draft.artifact.id}</small></>}
      </details>
      <h3 tabIndex={-1} ref={sourceHeading}>当前预测依据</h3>{sources.length?<><label>销量来源<select disabled={busy} value={draft.source} onChange={e=>change({source:e.target.value})}><option value="">选择已保存来源</option>{sources.map(s=><option key={s.version.id} value={s.version.id}>{s.name} / {s.category_label||s.category||'整个文件'} / 至{s.last_day}</option>)}</select></label><div className="local-sales-fields"><label>汇总粒度<select value={draft.grain} disabled={busy} onChange={e=>change({grain:e.target.value,horizon:Math.min(draft.horizon,salesLimits[e.target.value])})}>{Object.entries(grainNames).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></label><label><span id="sales-horizon-label">未来期数</span><input aria-labelledby="sales-horizon-label" type="number" min={1} max={salesLimits[draft.grain]} value={draft.horizon} disabled={busy} aria-invalid={!Number.isInteger(draft.horizon)||draft.horizon<1||draft.horizon>365} aria-describedby="sales-horizon-help" onChange={e=>change({horizon:Number(e.target.value)})}/><small id="sales-horizon-help">{!Number.isInteger(draft.horizon)||draft.horizon<1||draft.horizon>365?"期数须为1至365的整数。":"1至365期；按所选日、周或月汇总。"}</small></label></div><button className="button secondary" disabled={busy} onClick={()=>setRefresh(v=>v+1)}>刷新预测与日历依据</button></>:<p>还没有销量来源。展开上传区保存一份明确的测试资料，再运行模型。</p>}
      {setupError&&<p role="alert" className="local-sales-note">{setupError}</p>}
    </section>
    {setup&&<section aria-label="回测与未来训练范围"><div className="local-sales-section-title"><h2>先检验历史，再重新训练未来</h2><span>02 / 确认范围</span></div><p>{setup.source.name} · {setup.source.category_label||setup.source.category||'整个文件'} · {setup.source.market} · {setup.source.time_zone}。上传文件来源未核验，仅用于本地测试。</p><ol className="local-sales-timeline"><li><strong>独立历史回测</strong><p>前{setup.training_periods}{grainNames[draft.grain]}训练至 {salesPeriodLabel(setup.input.training_end.slice(0,10),draft.grain)}，随后 {setup.backtest_periods} 期只作留出核对。</p></li><li><strong>全完整历史重训</strong><p>另拟合三份模型，训练至 {salesPeriodLabel(setup.future_training_end,draft.grain)}，预测 {setup.future_dates[0]} 至 {setup.future_dates.at(-1)}，共{setup.future_dates.length}期。</p></li></ol><p>已开始的期间不作为完整未来：{setup.skipped_started_periods.join('、')||'无'}。不完整历史期间不参与汇总。</p><details><summary>核对排除期间与模型用途</summary>{setup.excluded_periods.map(p=><p key={p.start}>{p.start} 至 {p.end}（不含结束日）：仅记录{p.recorded_days}天，整期排除。</p>)}{setup.gaps.map(g=><p key={g}>{g}</p>)}<small>日历第{setup.calendar_sequence}版；未来事件的固定可用截点 {setup.input.as_of}。</small></details><label className="local-forecast-confirm"><input type="checkbox" checked={confirmed} disabled={busy} onChange={e=>setConfirmed(e.target.checked)}/>核对本次来源、品类、时区及训练范围，运行 ARIMA、Prophet、LSTM；共六次本机拟合，不对渠道执行操作。</label><button className="button primary" disabled={busy||!!active||!confirmed||!setup.runtime_enabled} onClick={()=>void submit()}>{busy?'正在提交…':'运行回测与未来预测'}</button>{!setup.runtime_enabled&&<p>本机三模型环境尚未连接，来源和历史报告保留。</p>}</section>}
    <section aria-label="销量模型任务"><div className="local-sales-section-title"><h2>任务与已保存报告</h2><span>03 / 核对结果</span></div>{history.length?<><label>查看任务<select value={selected} onChange={e=>setSelected(e.target.value)}>{history.map(j=><option key={j.id} value={j.id}>{new Date(j.created_at).toLocaleString('zh-CN')} / {jobNames[j.state]}{j.retry_of?' / 重试':''}</option>)}</select></label>{current&&<><p role="status">{current.cancel_requested&&current.state==='running'?'已请求停止，等待后台确认':jobNames[current.state]} · 修订{current.revision}</p>{current.problems.map((p,i)=><p key={i}>{p.detail}</p>)}{['queued','running'].includes(current.state)&&<button className="button secondary" disabled={busy||current.cancel_requested} onClick={()=>void control('cancel')}>停止此模型任务</button>}{['failed','cancelled'].includes(current.state)&&<button className="button secondary" disabled={busy||!!active} onClick={()=>void control('retry')}>按原输入重试</button>}<small>任务 {current.id}；停止和重试均保留原记录。</small></>}{cursor&&<button className="button secondary" disabled={busy} onClick={()=>void action(async epoch=>{const next=await localRequest<Page<Job>>(local+'/jobs?profile=sales&cursor='+encodeURIComponent(cursor),session.token);if(scope.current===epoch){setHistory(previous=>mergeForecastJobs(previous,next.items));setCursor(next.page.next_cursor);}})}>读取更早任务</button>}</>:<p>还没有销量模型任务。已保存来源后，核对范围并明确发起一次运行。</p>}</section>
    {ledger&&row&&<section aria-label="销量未来固定报告"><h2>{ledger.setup.source.name} / {grainNames[ledger.input.grain]}预测</h2><p>固定报告：回测训练至{salesPeriodLabel(row.backtest.metadata.training_end,ledger.input.grain)}；未来重训至{salesPeriodLabel(row.future.metadata.training_end,ledger.input.grain)}。切换查看不会重新训练。</p>{changed&&<p className="local-sales-note">当前选择或日历依据与报告不同；下方保留此任务的原始版本。</p>}<div className="local-sales-models">{ledger.engines.map(e=><article key={e.engine}><h3>{names[e.engine]}</h3><dl><div><dt>回测 WAPE</dt><dd>{forecastMetric('WAPE',e.metrics.WAPE)}</dd></div><div><dt>同期周期基准 WAPE</dt><dd>{forecastMetric('WAPE',e.baseline_metrics.WAPE)}</dd></div><div><dt>回测 MAE / RMSE</dt><dd>{forecastMetric('MAE',e.metrics.MAE)} / {forecastMetric('RMSE',e.metrics.RMSE)}</dd></div></dl></article>)}</div><p>误差仅评价留出段版本；未来尚无实测，未校准区间，质量阈值待确认。</p><CalendarReview ledger={ledger}/><div className="local-sales-fields"><label>核对模型<select value={engine} onChange={e=>setEngine(e.target.value)}>{Object.entries(names).map(([k,n])=><option key={k} value={k}>{n}</option>)}</select></label><label>查看范围<select value={part} onChange={e=>setPart(e.target.value as 'future'|'backtest')}><option value="future">未来点估计</option><option value="backtest">历史留出核对</option></select></label></div><div className="local-forecast-pagination" role="group" aria-label="销量账本翻页"><button className="button secondary" disabled={!page} onClick={()=>setPage(v=>v-1)}>前7期</button><span>第{page*7+1}–{Math.min((page+1)*7,points.length)}期 / 共{points.length}期</span><button className="button secondary" disabled={(page+1)*7>=points.length} onClick={()=>setPage(v=>v+1)}>后7期</button></div><div className="local-sales-points">{points.slice(page*7,(page+1)*7).map(p=><article key={p.date}><h3>{p.date}</h3><dl><div><dt>模型估计</dt><dd>{p.estimate.toFixed(2)}</dd></div><div><dt>{part==='future'?'未来实测':'留出实测'}</dt><dd>{p.actual===undefined?'尚无记录':p.actual.toFixed(2)}</dd></div>{p.baseline!==undefined&&<div><dt>同期周期基准</dt><dd>{p.baseline.toFixed(2)}</dd></div>}</dl></article>)}</div><details><summary>核对两个模型版本与固定依据</summary>{(['backtest','future'] as const).map(p=><div key={p}><h3>{p==='backtest'?'独立回测版本':'未来重训版本'}</h3><p>{row[p].metadata.library.library} {row[p].metadata.library.version}；训练{row[p].metadata.training_rows}期，截止{salesPeriodLabel(row[p].metadata.training_end,ledger.input.grain)}。</p><small>版本 {row[p].model_version.id} / {row[p].model_version.sha256}</small>{row[p].metadata.warnings.map((w,i)=><p key={i}>运行提示：{w.message}</p>)}</div>)}{ledger.gaps.map(g=><p key={g}>{g}</p>)}<small>来源 {ledger.input.sales_snapshot.id} / 日历 {ledger.input.event_calendar_version.id} / 评价依据 {ledger.input.evaluation_policy_version.id}</small></details></section>}
  </div>;
}
