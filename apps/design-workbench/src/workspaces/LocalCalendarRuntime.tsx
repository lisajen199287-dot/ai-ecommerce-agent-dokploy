import { useEffect,useRef,useState } from 'react';
import { Copy,Plus,RefreshCw,Save } from 'lucide-react';
import { Modal,Status } from '../components/Shared';
import { command,localRequest,type Page,type Session } from '../local-api';
import { calendarFields,draftFromEvent,emptyEventDraft,eventDraftDirty,eventPayload,newerCalendar,restoreEventDraft,validateEventDraft,type CalendarEntry,type CalendarEvent,type CalendarSummary,type EventCalendar,type EventDraft,type EventFields } from '../local-calendar';
import '../local-calendar.css';
import {CalendarRecurrenceEditor,CalendarOccurrencePreview} from '../components/CalendarRecurrence';

type Props={session:Session;workspace:string;activeJob:boolean;onCurrent:(value:EventCalendar)=>void;onForecast:()=>void};
function readDraft(workspace:string) { try{return restoreEventDraft(JSON.parse(sessionStorage.getItem('aiec-event-draft:'+workspace)||'null'),crypto.randomUUID());}catch{return emptyEventDraft(crypto.randomUUID());} }
const time=(value:string)=>new Date(value).toLocaleString('zh-CN',{hour12:false});
function EventRows({entries,historical,busy,active,onEdit,onToggle,workspace,token,calendarVersion}:{workspace:string;token:string;calendarVersion:EventCalendar['version'];entries:CalendarEntry[];historical?:boolean;busy:boolean;active:boolean;onEdit:(entry:CalendarEntry,copy:boolean)=>void;onToggle:(entry:CalendarEntry)=>void}) {
  return <div className="local-calendar-rows">{entries.map(entry=><article key={entry.event_id}><div className="local-calendar-event-heading"><h3>{entry.event.name}</h3><div><Status>{entry.event.origin==='built_in'?'内置公开日期':'自定义测试事件'}</Status><Status tone={entry.enabled?'neutral':'attention'}>{entry.enabled?'已启用':'已停用'}</Status></div></div><p className="local-calendar-range">{entry.event.start} 至 {entry.event.end}</p><p>时区 {entry.event.time_zone} / 市场 {entry.event.market}</p><div className="local-calendar-actions">{!historical&&<><button className="button secondary" disabled={busy||active} onClick={()=>onToggle(entry)}>{entry.enabled?'停用':'启用'} {entry.event.name}</button>{entry.event.origin==='custom'&&<button className="button secondary" disabled={busy} onClick={()=>onEdit(entry,false)}>编辑 {entry.event.name}</button>}</>}<button className="button secondary" disabled={busy} onClick={()=>onEdit(entry,true)}><Copy size={15} aria-hidden="true"/>复制为自定义</button></div><CalendarOccurrencePreview workspace={workspace} token={token} eventId={entry.event_id} calendarVersion={calendarVersion}/><details><summary>查看来源与版本</summary><p>{entry.source.label}。{entry.source.note}</p>{entry.source.url&&<a href={entry.source.url} target="_blank" rel="noreferrer">打开公开日期来源</a>}{entry.source.parent_event_version&&<p>复制依据 {entry.source.parent_event_version.id}；原公开来源只描述原版本。</p>}<p>当前事件版本首次可用时间：{time(entry.known_at)}。服务端记录此时间；之后的修改生成新版本，不回填旧时间。</p><p>事件版本 {entry.event.version.id}</p></details></article>)}</div>;
}

export function LocalCalendarRuntime({session,workspace,activeJob,onCurrent,onForecast}:Props) {
  const [current,setCurrent]=useState<EventCalendar|null>(null);
  const [history,setHistory]=useState<CalendarSummary[]>([]);
  const [cursor,setCursor]=useState<string|null>(null);
  const [draft,setDraft]=useState<EventDraft>(()=>readDraft(workspace));
  const [confirmed,setConfirmed]=useState(false),[attempted,setAttempted]=useState(false),[busy,setBusy]=useState(false);
  const [error,setError]=useState(''),[notice,setNotice]=useState('');
  const [pending,setPending]=useState<EventDraft|null>(null);
  const [historyId,setHistoryId]=useState(''),[historical,setHistorical]=useState<EventCalendar|null>(null);
  const epoch=useRef(0),viewSequence=useRef(0),nameRef=useRef<HTMLInputElement>(null),errorRef=useRef<HTMLHeadingElement>(null);
  const onCurrentRef=useRef(onCurrent);onCurrentRef.current=onCurrent;
  const local='/local/workspaces/'+workspace+'/calendar',base='/v1/workspaces/'+workspace;
  const errors=attempted?validateEventDraft(draft):{};
  const dirty=eventDraftDirty(draft);
  const refresh=async(generation=epoch.current)=>{
    const [value,list]=await Promise.all([localRequest<EventCalendar>(local,session.token),localRequest<Page<CalendarSummary>>(local+'/versions',session.token)]);
    if(generation!==epoch.current)return;
    setCurrent(previous=>newerCalendar(previous,value));setHistory(previous=>[...list.items,...previous.filter(p=>!list.items.some(v=>v.version.id===p.version.id))]);setCursor(list.page.next_cursor);onCurrentRef.current(value);
  };
  useEffect(()=>{const generation=++epoch.current;setCurrent(null);setHistory([]);setHistorical(null);setHistoryId('');setBusy(false);setError('');setConfirmed(false);void refresh(generation).catch(e=>{if(generation===epoch.current)setError(e.message);});return()=>{++epoch.current;};},[workspace,session.token]);
  useEffect(()=>{try{sessionStorage.setItem('aiec-event-draft:'+workspace,JSON.stringify(draft));}catch{}},[draft,workspace]);
  useEffect(()=>{if(error)errorRef.current?.focus();},[error]);
  useEffect(()=>{
    const generation=epoch.current,sequence=++viewSequence.current;setHistorical(null);if(!historyId)return;
    const controller=new AbortController();
    localRequest<EventCalendar>(local+'/versions/'+historyId,session.token,{signal:controller.signal}).then(value=>{if(generation===epoch.current&&sequence===viewSequence.current)setHistorical(value);}).catch(e=>{if(!controller.signal.aborted&&generation===epoch.current&&sequence===viewSequence.current)setError(e.message);});
    return()=>controller.abort();
  },[historyId,workspace,session.token]);
  const action=async(run:()=>Promise<void>)=>{const generation=epoch.current;setBusy(true);setError('');try{await run();}catch(e){if(generation===epoch.current)setError((e as Error).message);}finally{if(generation===epoch.current)setBusy(false);}};
  const replace=(next:EventDraft)=>{setDraft(next);setPending(null);setConfirmed(false);setAttempted(false);setNotice('');requestAnimationFrame(()=>nameRef.current?.focus());};
  const request=(next:EventDraft)=>{if(dirty)setPending(next);else replace(next);};
  const edit=(entry:CalendarEntry,copy:boolean)=>request(draftFromEvent(entry,copy?crypto.randomUUID():undefined));
  const save=()=>action(async()=>{
    setAttempted(true);
    const validation=validateEventDraft(draft);
    if(Object.keys(validation).length){requestAnimationFrame(()=>document.getElementById('local-event-'+Object.keys(validation)[0])?.focus());throw new Error('请修正事件字段，原草稿已保留。');}
    if(activeJob)throw new Error('请等待或停止当前回测任务后，再维护日历。');
    if(!confirmed)throw new Error('请确认本地保存及首次可用时间范围。');
    const generation=epoch.current;let event:CalendarEvent;
    if(draft.copied_from){const value=await command<{event:CalendarEvent}>(local+'/events/'+draft.id+':copy',session.token,{source_event_version:draft.copied_from,event:eventPayload(draft)});event=value.event;}
    else {const value=await command<{data:{event:CalendarEvent}}>(base+'/events/'+draft.id+'/versions',session.token,eventPayload(draft),'PUT');event=value.data.event;}
    if(generation!==epoch.current)return;
    setDraft(draftFromEvent({event_id:draft.id,event}));setConfirmed(false);setAttempted(false);setNotice('事件版本已保存，正在核对当前日历。');
    await refresh(generation);
    if(generation===epoch.current)setNotice('已保存新的固定日历。回到三模型回测后，新任务使用当前版本；历史报告保留原依据。');
  });
  const toggle=(entry:CalendarEntry)=>void action(async()=>{if(activeJob)throw new Error('请先停止或结束当前回测。');const generation=epoch.current;const value=await command<EventCalendar>(local+'/events/'+entry.event_id+':set-enabled',session.token,{expected_version:entry.event.version,enabled:!entry.enabled});if(generation!==epoch.current)return;setCurrent(previous=>newerCalendar(previous,value));onCurrentRef.current(value);setNotice('启停状态已保存为新版本，旧日历与报告保留。');await refresh(generation);});

  return <div className="local-calendar">
    <section className="local-calendar-intro"><div className="local-calendar-heading"><h2>当前日历与维护范围</h2><button className="button secondary" disabled={busy} onClick={()=>void action(()=>refresh())}><RefreshCw size={16} aria-hidden="true"/>刷新当前日历</button></div><p>内置日期来自公开来源。自定义事件用于本地测试；保存不会向店铺、广告或客服平台提交动作。</p>{current&&<p>当前日历第{current.sequence??1}版，创建于 {time(current.created_at)}，共 {current.entries.length} 个事件，启用 {current.entries.filter(e=>e.enabled).length} 个。修改会生成新版本。</p>}<p>模型只采用市场一致、在截点前已可用的事件。历史暴露缺少变化时，不估计事件效果；不回填已发生事件的首次可用时间。</p>{activeJob&&<p role="status">回测任务尚未结束。草稿可以编辑，保存与启停请等待任务结束或先停止任务。</p>}<button className="button secondary" onClick={onForecast}>回到三模型回测</button></section>
    {error&&<section className="local-calendar-error" role="alert"><h2 ref={errorRef} tabIndex={-1}>本次维护未完成</h2><p>{error}</p><p>草稿保留。版本冲突或提交结果未知时，先刷新当前日历，再核对保存的事件；不自动覆盖其他修改。</p><button className="button secondary" onClick={()=>document.getElementById('local-event-start')?.focus()}>返回事件时间与时区</button></section>}
    {notice&&<p className="local-calendar-notice" role="status">{notice}</p>}
    <div className="local-calendar-layout"><section aria-label="当前日历事件"><div className="local-calendar-heading"><h2>当前事件</h2><button className="button secondary" disabled={busy} onClick={()=>request(emptyEventDraft(crypto.randomUUID()))}><Plus size={16} aria-hidden="true"/>新建自定义事件</button></div>{current?<EventRows workspace={workspace} token={session.token} calendarVersion={current.version} entries={current.entries} busy={busy} active={activeJob} onEdit={edit} onToggle={toggle}/>:<p role="status">正在读取当前日历…</p>}</section>
    <section aria-label="事件编辑案头"><h2>{draft.expected_version?'编辑自定义事件':draft.copied_from?'复制为自定义事件':'新建自定义事件'}</h2><p>{dirty?'草稿有未保存修改。':'当前没有未保存修改。'} 草稿只在当前浏览器会话中保留；固定版本由本机后台保存。</p><form onSubmit={e=>{e.preventDefault();void save();}}><div className="local-calendar-fields">{Object.entries(calendarFields).map(([key,label])=><label key={key} htmlFor={'local-event-'+key}>{label}<input id={'local-event-'+key} ref={key==='name'?nameRef:undefined} value={draft[key as keyof EventFields]} onChange={e=>{setDraft(previous=>({...previous,[key]:e.target.value}));setConfirmed(false);}} maxLength={key==='name'?400:80} aria-invalid={!!errors[key as keyof EventFields]} aria-describedby={errors[key as keyof EventFields]?'local-event-error-'+key:undefined} list={key==='time_zone'?'local-event-zones':key==='market'?'local-event-markets':undefined}/>{errors[key as keyof EventFields]&&<small className="field-error" id={'local-event-error-'+key}>{errors[key as keyof EventFields]}</small>}</label>)}</div><datalist id="local-event-zones"><option>Asia/Shanghai</option><option>America/New_York</option><option>Europe/London</option><option>UTC</option></datalist><datalist id="local-event-markets"><option value="US">美国公开日历范围</option><option value="GLOBAL">全球赛事日历范围</option><option value="LOCAL-TEST">本地虚构市场</option><option value="offline_public_date_index">当前公开回测研究样本，无经营市场</option></datalist><p>例如北京时间：2026-11-01T00:00:00+08:00。时区填写 Asia/Shanghai；夏令时切换需核对偏移。结束时刻不包含。</p><CalendarRecurrenceEditor value={draft.repetition} onChange={repetition=>{setDraft(previous=>({...previous,repetition}));setConfirmed(false);}} error={errors.recurrence}/><label className="local-calendar-check"><input type="checkbox" checked={confirmed} onChange={e=>setConfirmed(e.target.checked)}/>确认保存本地测试日历，当前版本首次可用时间由后台记录，不能事后回填</label><button className="button primary" disabled={busy||activeJob||!current||!dirty} type="submit"><Save size={16} aria-hidden="true"/>{busy?'正在保存…':'保存事件版本'}</button></form></section></div>
    <section aria-label="固定日历历史"><h2>历史日历</h2><p>读取历史不覆盖当前草稿或当前日历。需要沿用旧内容时，复制为新的自定义事件。</p><label>读取固定日历<select value={historyId} onChange={e=>setHistoryId(e.target.value)}><option value="">选择版本查看（只读）</option>{history.map(v=><option key={v.version.id} value={v.version.id}>{time(v.created_at)} / {v.event_count}个事件 / {v.version.id.slice(0,8)}</option>)}</select></label>{cursor&&<button className="button secondary" disabled={busy} onClick={()=>void action(async()=>{const generation=epoch.current;const page=await localRequest<Page<CalendarSummary>>(local+'/versions?cursor='+cursor,session.token);if(generation!==epoch.current)return;setHistory(previous=>[...previous,...page.items.filter(v=>!previous.some(p=>p.version.id===v.version.id))]);setCursor(page.page.next_cursor);})}>读取更早版本</button>}{historyId&&!historical&&<p role="status">正在读取固定版本…</p>}{historical&&<div className="local-calendar-historical"><h3>历史版本 / {time(historical.created_at)}</h3><p>此版本只读，{historical.version.id}</p><EventRows workspace={workspace} token={session.token} calendarVersion={historical.version} entries={historical.entries} historical busy={busy} active={activeJob} onEdit={edit} onToggle={()=>{}}/></div>}</section>
    {pending&&<Modal title="替换未保存的事件草稿" onClose={()=>setPending(null)}><div className="modal-body"><p>当前草稿“{draft.name||'未命名事件'}”有未保存修改。替换后会载入所选事件，已保存日历与报告保留。</p></div><footer className="modal-footer"><button className="button secondary" onClick={()=>setPending(null)}>返回继续编辑</button><button className="button primary" onClick={()=>replace(pending)}>替换本地草稿</button></footer></Modal>}
  </div>;
}
