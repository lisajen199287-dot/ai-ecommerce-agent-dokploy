import {useEffect,useRef,useState} from 'react';
import {PageHeader,Status} from '../components/Shared';
import {command,localRequest,mergePages,type Session,type Version,type Page,type Field} from '../local-api';
import './local-dashboard.css';
type Source={version:Version;name:string;fields:Field[];records:number;origin:string;state:string};
type Point={record_id:string;label:string;value:string|null;reason:string|null;geometry:{x:number;y:number;zero:number}|null};
type Metric={version:Version;definition:{name:string;unit:string;basis:string;source_version:Version;label_field:string;value_field:string;unit_field:string|null;aggregation:string};points:Point[];known:number;total:number;summary:string|null;known_subtotal:string|null;line_available:boolean;line_unavailable_reason:string|null;axis_kind:string;unit_verified_from_source:boolean;geometry_range:{minimum:string;maximum:string}};
type Widget={id:string;kind:'metric'|'line'|'bar'|'table';metric_version:Version;x:number;y:number;width:number;height:number};
type Board={dashboard_id:string;version:Version;name:string;widgets:Widget[];created_at:string};
type Read={dashboard:Board;metrics:Metric[];is_current:boolean;current_version:Version};
type Trace = {
  dashboard_version: Version;
  metrics: {
    metric_version: Version; source_version: Version; name: string; unit: string; basis: string;
    aggregation: string; known: number; total: number; summary: string | null; known_subtotal: string | null;
    records: { record_id: string; value: string | null; upstream: {
      dataset_version: Version; record_id: string; source_position: string | null;
    } | null }[];
  }[];
  producers: { id: string; operation: string; output: string }[];
  events: { id: number; at: string; actor: string; event: string; target: string }[];
  events_truncated: boolean;
  missing_audit_targets: string[];
};
type Draft={id:string;name:string;widgets:Widget[];expected:Version|null};
function safePlacement(w:Widget){return [w.x,w.y,w.width,w.height].every(Number.isInteger)&&w.x>=0&&w.y>=0&&w.width>=1&&w.height>=1&&w.x+w.width<=12&&w.y+w.height<=200&&w.height<=8;}
const kinds={metric:'指标卡',line:'折线图',bar:'柱状图',table:'数值表'},fresh=():Draft=>({id:crypto.randomUUID(),name:'我的数据看板',widgets:[],expected:null});
function restored(key:string):Draft{try{const raw=localStorage.getItem(key);if(!raw||raw.length>80000)return fresh();const d=JSON.parse(raw);if(!/^[-a-f0-9]{36}$/.test(d.id)||typeof d.name!=='string'||d.name.length>200||!Array.isArray(d.widgets)||d.widgets.length>100||d.widgets.some((w:Widget)=>!w||!/^[-a-f0-9]{36}$/.test(w.id)||!(w.kind in kinds)||!w.metric_version||typeof w.metric_version.id!=='string'||!['x','y','width','height'].every(k=>Number.isInteger(w[k as keyof Widget])))||d.expected!==null&&(!d.expected||typeof d.expected.id!=='string'))return fresh();return d;}catch{return fresh();}}
function fromRead(r:Read):Draft{return {id:r.dashboard.dashboard_id,name:r.dashboard.name,widgets:r.dashboard.widgets,expected:r.dashboard.version};}
export function LocalDashboardRuntime(){
 const [session,setSession]=useState<Session|null>(null),[workspace,setWorkspace]=useState(''),[error,setError]=useState('');
 const connect=async()=>{try{const s=await localRequest<Session>('/local/session','',{method:'POST'});setSession(s);const requested=new URLSearchParams(location.hash.split('?')[1]||'').get('workspace');setWorkspace(w=>s.workspaces.some(x=>x.id===(requested||w))?(requested||w):s.workspaces[0].id);setError('');}catch(e){setError(e instanceof Error?e.message:'本机服务无法连接。');}};
 useEffect(()=>{void connect();},[]);
 return <section className="local-dashboard"><PageHeader title="自定义数据看板" description="从固定数据选择图表，保存布局，逐项核对来源与口径。"/><div className="nd-toolbar">{session&&<label>经营空间<select value={workspace} onChange={e=>{setWorkspace(e.target.value);const p=new URLSearchParams(location.hash.split('?')[1]||'');p.set('workspace',e.target.value);location.hash='/insights/reports?'+p;}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>}<Status tone="attention">本机固定资料 · 业务口径待核</Status><button className="button secondary" onClick={()=>void connect()}>重新连接</button></div>{error&&<p role="alert">{error}</p>}{session&&workspace&&<DashboardEditor key={session.token+workspace} session={session} workspace={workspace}/>}</section>;
}
function DashboardEditor({session,workspace}:{session:Session;workspace:string}){
 const local='/local/workspaces/'+workspace+'/dashboards',storageKey='aiec-native-dashboard:'+workspace;
 const [draft,setDraft]=useState<Draft>(()=>restored(storageKey)),[view,setView]=useState<Read|null>(null),[boards,setBoards]=useState<Read[]>([]),[boardCursor,setBoardCursor]=useState<string|null>(null),[metrics,setMetrics]=useState<Metric[]>([]),[metricCursor,setMetricCursor]=useState<string|null>(null),[sources,setSources]=useState<Source[]>([]),[sourceCursor,setSourceCursor]=useState<string|null>(null),[history,setHistory]=useState<Read[]>([]),[historyCursor,setHistoryCursor]=useState<string|null>(null);
 const [sourceId,setSourceId]=useState(''),[metricName,setMetricName]=useState(''),[labelField,setLabelField]=useState(''),[valueField,setValueField]=useState(''),[unit,setUnit]=useState(''),[unitField,setUnitField]=useState(''),[aggregate,setAggregate]=useState('sum'),[basis,setBasis]=useState(''),[selectedMetric,setSelectedMetric]=useState('');
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[blocked,setBlocked]=useState(false),[storageWarning,setStorageWarning]=useState(false);const alive=useRef(true),guard=useRef(false),errorRef=useRef<HTMLDivElement>(null);
 const [trace, setTrace] = useState<Trace | null>(null);
 const act=async(fn:()=>Promise<void>)=>{if(guard.current)return;guard.current=true;setBusy(true);setError('');try{await fn();}catch(e){if(alive.current){const status=(e as {status?:number}).status;setError(!status?'未收到完整回执。草稿已保留，可按原内容重试或载入当前版本核对。':e instanceof Error?e.message:'看板操作未完成。');if([403,404].includes(status||0)){setBlocked(true);setView(null);setBoards([]);setMetrics([]);setSources([]);}}}finally{if(alive.current){guard.current=false;setBusy(false);}}};
 const refresh=async()=>{const [b,m,s]=await Promise.all([localRequest<Page<Read>>(local+'?limit=20',session.token),localRequest<Page<Metric>>(local+'/metrics?limit=20',session.token),localRequest<Page<Source>>(local+'/sources?limit=20',session.token)]);if(!alive.current)return;setBoards(b.items);setBoardCursor(b.page.next_cursor);setMetrics(m.items);setMetricCursor(m.page.next_cursor);setSources(s.items);setSourceCursor(s.page.next_cursor);};
 useEffect(()=>{alive.current=true;void act(refresh);return()=>{alive.current=false;};},[]);
 useEffect(()=>{if(error)errorRef.current?.focus();},[error]);
 useEffect(()=>{try{localStorage.setItem(storageKey,JSON.stringify(draft));}catch{setStorageWarning(true);}},[storageKey,draft]);
 const source=sources.find(s=>s.version.id===sourceId),catalog=mergePages(metrics,view?.metrics||[],m=>m.version.id),metric=catalog.find(m=>m.version.id===selectedMetric),stale=!!view&&!view.is_current;
 const edit=(patch:Partial<Draft>)=>{setDraft(d=>({...d,...patch}));setNotice('');};
 const loadTrace = async (version: Version) => {
   setTrace(null);
   const value = await localRequest<Trace>(local + '/versions/' + version.id + '/trace', session.token);
   if (alive.current) setTrace(value);
 };
 const load=async(r:Read)=>{if(!alive.current)return;setView(r);setDraft(fromRead(r));setNotice('已载入固定看板及图表来源；旧数据不会被新来源自动替换。');const h=await localRequest<Page<Read>>(local+'/'+r.dashboard.dashboard_id+'/history?limit=10',session.token);if(alive.current){setHistory(h.items);setHistoryCursor(h.page.next_cursor);}};
 const createMetric=async()=>{if(!source)throw Object.assign(new Error('请选择已接入的固定数据版本。'),{status:422});const result=await command<{metric_version:Version}>(local+'/metrics',session.token,{name:metricName,source_version:source.version,label_field:labelField,value_field:valueField,unit,unit_field:unitField||null,aggregation:aggregate,basis});if(!alive.current)return;await refresh();if(alive.current){setSelectedMetric(result.metric_version.id);setNotice('指标口径及来源已固定。可以将它加入看板，业务含义仍需核对。');}};
 const save=async()=>{const result=await command<{data:{dashboard_version:Version}}>('/v1/workspaces/'+workspace+'/dashboards/'+draft.id+'/versions',session.token,{name:draft.name,widgets:draft.widgets,expected_version:draft.expected},'PUT');if(!alive.current)return;const r=await localRequest<Read>(local+'/versions/'+result.data.dashboard_version.id,session.token);if(!alive.current)return;await refresh();await load(r);if(alive.current)setNotice('看板布局与固定图表版本已保存。刷新后可载入同一看板。');};
 const add=()=>{if(!metric)return;const previous=draft.widgets.at(-1),right=previous&&previous.x===0&&previous.width===6;const y=right?previous.y:Math.max(0,...draft.widgets.map(w=>w.y+w.height));edit({widgets:[...draft.widgets,{id:crypto.randomUUID(),kind:'bar',metric_version:metric.version,x:right?6:0,y,width:6,height:2}]});};
 const updateWidget=(id:string,patch:Partial<Widget>)=>edit({widgets:draft.widgets.map(w=>w.id===id?{...w,...patch}:w)});
 const shown=[...draft.widgets].sort((a,b)=>a.y-b.y||a.x-b.x),disabled=busy||blocked,dirty=!view||JSON.stringify(draft.widgets)!==JSON.stringify(view.dashboard.widgets)||draft.name!==view.dashboard.name;
 return <>{error&&<div className="nd-error" role="alert" tabIndex={-1} ref={errorRef}><strong>看板操作未完成</strong><p>{error}</p></div>}{notice&&<p role="status">{notice}</p>}{storageWarning&&<p>浏览器无法保存草稿；离开前请保存到本机服务。</p>}
 <p>图表只读取固定数据版本。未知值保留缺口，明确0保留；来源更新后需另建指标并保存新看板。自动报告、智能结论和通知仍按各自工作项推进。</p>
 <div className="nd-toolbar"><button className="button secondary" disabled={busy} onClick={()=>void act(refresh)}>刷新看板与数据</button><button className="button secondary" disabled={disabled} onClick={()=>{setDraft(fresh());setView(null);setHistory([]);setNotice('新看板草稿，尚未保存。');}}>新建看板</button>{draft.expected&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>load(await localRequest<Read>(local+'/'+draft.id,session.token)))}>载入当前看板</button>}</div>
 <section className="nd-card"><h2>已保存的看板</h2>{boards.length?<div className="nd-toolbar">{boards.map(b=><button className="button secondary" key={b.dashboard.version.id} disabled={busy} onClick={()=>void act(()=>load(b))}>{b.dashboard.name} · 版本{b.dashboard.version.revision}{b.is_current?'':'（固定旧列表）'}</button>)}</div>:<p>尚无保存的看板，先创建图表指标并添加组件。</p>}{boardCursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>{const p=await localRequest<Page<Read>>(local+'?limit=20&cursor='+encodeURIComponent(boardCursor),session.token);if(alive.current){setBoards(v=>mergePages(v,p.items,x=>x.dashboard.dashboard_id));setBoardCursor(p.page.next_cursor);}})}>加载更多看板</button>}</section>
 <details className="nd-card"><summary><strong>创建固定图表指标</strong><span>选择来源、字段、单位和汇总口径</span></summary>{!sources.length?<p>尚无可用数据。请先到<a href="#/data/connections">数据与设置</a>完成接入与标准化；这里不会生成样例值。</p>:<><div className="nd-fields"><label>固定数据版本<select value={sourceId} disabled={disabled} onChange={e=>{setSourceId(e.target.value);setLabelField('');setValueField('');setUnitField('');}}><option value="">请选择</option>{sources.map(s=><option key={s.version.id} value={s.version.id}>{s.name} · 版本{s.version.revision} · {s.records}行</option>)}</select></label><label>指标名称<input value={metricName} maxLength={200} disabled={disabled} onChange={e=>setMetricName(e.target.value)}/></label><label>标签或时刻字段<select value={labelField} disabled={disabled||!source} onChange={e=>setLabelField(e.target.value)}><option value="">请选择</option>{source?.fields.map(f=><option key={f.id} value={f.id}>{f.label} · {f.type}</option>)}</select></label><label>数值字段<select value={valueField} disabled={disabled||!source} onChange={e=>setValueField(e.target.value)}><option value="">请选择</option>{source?.fields.filter(f=>['integer','decimal'].includes(f.type)).map(f=><option key={f.id} value={f.id}>{f.label} · {f.type}</option>)}</select></label><label>单位<input value={unit} maxLength={40} disabled={disabled} onChange={e=>setUnit(e.target.value)} placeholder="例如：件、USD"/></label><label>来源单位字段<select value={unitField} disabled={disabled||!source} onChange={e=>setUnitField(e.target.value)}><option value="">由我明确填写单位，仍待业务核对</option>{source?.fields.map(f=><option key={f.id} value={f.id}>{f.label}</option>)}</select></label><label>指标卡汇总<select value={aggregate} disabled={disabled} onChange={e=>setAggregate(e.target.value)}><option value="sum">求和（缺任一值则总量未知）</option><option value="latest">最新值（需完整绝对时刻）</option><option value="none">不汇总（多条记录显示未知）</option></select></label></div><label>业务口径与统计范围<textarea value={basis} maxLength={2000} disabled={disabled} onChange={e=>setBasis(e.target.value)} placeholder="说明指标含义、单位、统计范围及哪些部分仍未知"/></label>{source&&<p>固定来源{source.version.id} · {source.records}条记录 · 来源类型{source.origin}。文本数值请先标准化，未猜测币种或日期。</p>}<button className="button secondary" disabled={disabled||!source||!metricName.trim()||!labelField||!valueField||!unit.trim()||!basis.trim()} onClick={()=>void act(createMetric)}>保存指标口径</button></>}{sourceCursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>{const p=await localRequest<Page<Source>>(local+'/sources?limit=20&cursor='+encodeURIComponent(sourceCursor),session.token);if(alive.current){setSources(v=>mergePages(v,p.items,x=>x.version.id));setSourceCursor(p.page.next_cursor);}})}>加载更多数据版本</button>}</details>
 <section className="nd-card"><h2>组件与布局</h2><label>看板名称<input value={draft.name} maxLength={200} disabled={disabled} onChange={e=>edit({name:e.target.value})}/></label><div className="nd-toolbar"><label>已保存指标<select value={selectedMetric} disabled={disabled} onChange={e=>setSelectedMetric(e.target.value)}><option value="">请选择</option>{catalog.map(m=><option key={m.version.id} value={m.version.id}>{m.definition.name} · {m.definition.unit} · 已知{m.known}/{m.total}</option>)}</select></label><button className="button secondary" disabled={disabled||!metric||draft.widgets.length>=100} onClick={add}>添加图表组件</button>{metricCursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>{const p=await localRequest<Page<Metric>>(local+'/metrics?limit=20&cursor='+encodeURIComponent(metricCursor),session.token);if(alive.current){setMetrics(v=>mergePages(v,p.items,x=>x.version.id));setMetricCursor(p.page.next_cursor);}})}>加载更多指标</button>}</div><p>12列布局，位置从0计；组件不能重叠。手机按行列顺序排列，桌面保留保存的位置和尺寸。</p>{draft.widgets.map((w,i)=><fieldset className="nd-widget-control" key={w.id} disabled={disabled}><legend>组件{i+1} · {catalog.find(m=>m.version.id===w.metric_version.id)?.definition.name||'固定指标尚未载入'}</legend><div className="nd-fields"><label>图表类型<select value={w.kind} onChange={e=>updateWidget(w.id,{kind:e.target.value as Widget['kind']})}>{Object.entries(kinds).map(([k,v])=><option key={k} value={k} disabled={k==='line'&&!catalog.find(m=>m.version.id===w.metric_version.id)?.line_available}>{v}</option>)}</select></label>{(['x','y','width','height'] as const).map((k,n)=><label key={k}>{['所在列','所在行','宽度（列）','高度（行）'][n]}<input type="number" min={k==='width'||k==='height'?1:0} max={k==='y'?199:k==='height'?8:12} value={w[k]} onChange={e=>updateWidget(w.id,{[k]:e.target.value===''?0:Number(e.target.value)})}/></label>)}</div><button className="button secondary" onClick={()=>edit({widgets:draft.widgets.filter(v=>v.id!==w.id)})}>移除组件{i+1}</button></fieldset>)}{stale&&<p className="field-error">当前为历史看板，保存前请载入当前看板；旧布局保留。</p>}<button className="button primary" disabled={disabled||stale||!draft.widgets.length||!draft.name.trim()} onClick={()=>void act(save)}>保存看板布局</button></section>
 <section aria-label="固定数据图表预览"><h2>{draft.name||'未命名看板'}</h2><p>{dirty?'当前为未保存草稿预览。':'按固定保存版本显示。'}</p>{!draft.widgets.length?<p>添加组件后显示固定数据预览。</p>:<div className="nd-chart-grid">{shown.map(w=>{const m=catalog.find(m=>m.version.id===w.metric_version.id);return <article className="nd-chart" style={safePlacement(w)?{gridColumn:`${w.x+1}/span ${w.width}`,gridRow:`${w.y+1}/span ${w.height}`}:{gridColumn:'1/-1',gridRow:'auto'}} key={w.id} tabIndex={0} role="region" aria-label={m?.definition.name||'图表来源尚未载入'}>{!safePlacement(w)&&<p role="status">此组件位置或尺寸超出可预览范围，草稿保留，请修正后保存。</p>}{m?<MetricGraphic widget={w} metric={m}/>:<p>图表指标尚未载入，未显示默认数据。请载入当前看板。</p>}</article>;})}</div>}</section>
 {view&&<section className="nd-card"><h2>看板版本与来源</h2><p>版本{view.dashboard.version.revision} · {view.dashboard.created_at} · {view.is_current?'当前保存版本':'固定历史版本'}。草稿修改需保存后才成为新版本。</p><div className="nd-toolbar">{history.map(h=><button className="button secondary" key={h.dashboard.version.id} disabled={busy} onClick={()=>void act(()=>load(h))}>查看看板版本{h.dashboard.version.revision}</button>)}{historyCursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>{const p=await localRequest<Page<Read>>(local+'/'+draft.id+'/history?limit=10&cursor='+encodeURIComponent(historyCursor),session.token);if(alive.current){setHistory(v=>mergePages(v,p.items,x=>x.dashboard.version.id));setHistoryCursor(p.page.next_cursor);}})}>加载更早看板版本</button>}</div></section>}
 {view && <section className="nd-card">
   <h2>统计对账与事件链路</h2>
   <button className="button secondary" disabled={busy || blocked} onClick={() => void act(() => loadTrace(view.dashboard.version))}>核对固定看板链路</button>
   {trace?.dashboard_version.id === view.dashboard.version.id && <DashboardTrace trace={trace} />}
 </section>}
 </>;
}
function DashboardTrace({trace}: {trace: Trace}) {
 return <>
   <p>固定看板 {trace.dashboard_version.id}。按保存的指标版本与记录核对。</p>
   {trace.metrics.map(metric => <details key={metric.metric_version.id}>
     <summary>{metric.name} · {metric.known}/{metric.total} 条已知</summary>
     <p>{metric.basis}。口径 {metric.aggregation}，统计值 {metric.summary ?? '未知'}，已知小计 {metric.known_subtotal ?? '未知'} {metric.unit}。</p>
     <p>指标版本 {metric.metric_version.id} · 数据版本 {metric.source_version.id}</p>
     <div className="nd-table" tabIndex={0}>
       <table>
         <caption>{metric.name}的原记录对账</caption>
         <thead><tr><th>指标记录</th><th>值</th><th>上游记录</th></tr></thead>
         <tbody>{metric.records.map(record => <tr key={record.record_id}>
           <td>{record.record_id}</td>
           <td>{record.value ?? '未知'}</td>
           <td>{record.upstream ? <>
             {record.upstream.source_position ?? record.upstream.record_id}<br />
             数据版本 {record.upstream.dataset_version.id} · 记录 {record.upstream.record_id}
           </> : '当前版本缺少上游记录映射'}</td>
         </tr>)}</tbody>
       </table>
     </div>
   </details>)}
   <details>
     <summary>来源处理与保存事件（{trace.events.length} 条）</summary>
     {trace.producers.map(job => <p key={job.id}>{job.operation} · 任务 {job.id} · 输出 {job.output}</p>)}
     {trace.events.map(event => <p key={event.id}>{event.at} · {event.event} · 操作人 {event.actor} · 目标 {event.target}</p>)}
     {trace.events_truncated && <p>仅显示最近 1000 条已关联事件。</p>}
     {trace.missing_audit_targets.length > 0 && <p>历史日志缺少结构化目标：{trace.missing_audit_targets.join('、')}。</p>}
   </details>
 </>;
}
function MetricGraphic({widget,metric:m}:{widget:Widget;metric:Metric}){
 const y=(v:number)=>240-v*.2,x=(v:number)=>60+v*.88,segments=m.points.flatMap((p,i)=>p.geometry&&i>0&&m.points[i-1].geometry?[[m.points[i-1].geometry!,p.geometry]]:[]),zero=m.points.find(p=>p.geometry)?.geometry?.zero||0;
 return <><h3>{m.definition.name}</h3><p className="nd-summary">{widget.kind==='metric'?(m.summary===null?'未知':m.summary):`已知${m.known} / ${m.total}条`} <span>{widget.kind==='metric'?m.definition.unit:'指标单位：'+m.definition.unit}</span></p>{m.summary===null&&m.definition.aggregation==='sum'&&m.known_subtotal!==null&&<p>总量未知；已知部分 {m.known_subtotal} {m.definition.unit}</p>}{m.total===0&&<p>来源无记录，未显示0或推算数据。</p>}{['line','bar'].includes(widget.kind)&&m.total>0&&<svg className="nd-graphic" role="img" aria-label={m.definition.name+'；未知处断开，精确值见数值表'} viewBox="0 0 1000 280"><line x1="60" x2="940" y1={y(zero)} y2={y(zero)} stroke="currentColor" opacity=".3"/>{widget.kind==='line'?<>{segments.map(([a,b],i)=><line key={i} x1={x(a.x)} x2={x(b.x)} y1={y(a.y)} y2={y(b.y)} stroke="var(--primary)" strokeWidth="3"/>)}{m.points.map((p,i)=>p.geometry&&<circle key={i} cx={x(p.geometry.x)} cy={y(p.geometry.y)} r="4" fill="var(--primary)"><title>{p.label+'：'+p.value+' '+m.definition.unit}</title></circle>)}</>:m.points.map((p,i)=>p.geometry&&<rect key={i} x={60+(i+.5)*880/m.total-Math.min(36,700/m.total)/2} width={Math.min(36,700/m.total)} y={Math.min(y(p.geometry.y),y(p.geometry.zero))} height={Math.max(p.value!==null&&/^-?0+(?:\.0+)?$/.test(p.value)?1:0,Math.abs(y(p.geometry.y)-y(p.geometry.zero)))} fill="var(--primary)"><title>{p.label+'：'+p.value+' '+m.definition.unit}</title></rect>)}<text x="60" y="270" fontSize="14">{m.axis_kind==='time'?'按明确时刻排列':'按原记录顺序；缺失未补0'}</text></svg>}{widget.kind==='table'?<MetricTable metric={m}/>:<details><summary>逐项数值与口径</summary><MetricTable metric={m}/><p>{m.definition.basis}</p><p>值域{m.geometry_range.minimum}至{m.geometry_range.maximum} {m.definition.unit}；坐标按精确数值的相对差计算。</p></details>}<p className="nd-basis">固定来源{m.definition.source_version.id} · {m.definition.unit_field?'单位按来源字段逐条核对':'单位为运营人员声明，待业务核对'} · {m.axis_kind==='time'?'绝对时刻':'分类标签'}</p></>;
}
function MetricTable({metric:m}:{metric:Metric}){return <div className="nd-table" tabIndex={0}><table><caption>{m.definition.name}，单位{m.definition.unit}</caption><thead><tr><th scope="col">标签或时刻</th><th scope="col">精确数值</th><th scope="col">来源记录</th></tr></thead><tbody>{m.points.map((p,i)=><tr key={i}><th scope="row">{p.label}</th><td>{p.value===null?'未知':p.value}</td><td>{p.record_id}</td></tr>)}</tbody></table></div>;}
