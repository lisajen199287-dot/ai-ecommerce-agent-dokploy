import {useEffect,useRef,useState} from 'react';
import {PageHeader,Status} from '../components/Shared';
import {command,localRequest,mergePages,type Session,type Version,type Page} from '../local-api';
import './local-competitor.css';
import {LocalCompetitorCollections} from './LocalCompetitorCollections';

type Schedule={frequency:'manual'|'hourly'|'daily'|'weekly';time_zone:string;local_time?:string;weekdays?:number[]};
type StoreRef={platform:string;account_id:string;resource_type:string;external_id:string};
type Input={target_url:string|null;external_store:StoreRef|null;metrics:string[];schedule:Schedule;enabled:boolean;expected_version:Version|null};
type Config=Omit<Input,'expected_version'>&{monitor_id:string;version:Version;created_at:string;metric_definitions:{id:string;label:string;meaning:string}[]};
type Read={configuration:Config;current_version:Version;is_current:boolean;collection_runtime:string};
type Setup={metrics:{id:string;label:string;meaning:string}[];can_write:boolean;maximum_monitors:number};
type Draft={id:string;target:'url'|'store';url:string;platform:string;account:string;store:string;resource:string;metrics:string[];frequency:Schedule['frequency'];zone:string;clock:string;days:number[];enabled:boolean;expected:Version|null};
const fresh=():Draft=>({id:crypto.randomUUID(),target:'url',url:'',platform:'shopify',account:'',store:'',resource:'store',metrics:['price'],frequency:'daily',zone:'Asia/Shanghai',clock:'09:00',days:[1],enabled:false,expected:null});
function fromRead(value:Read):Draft{const c=value.configuration;return {id:c.monitor_id,target:c.target_url?'url':'store',url:c.target_url||'',platform:c.external_store?.platform||'shopify',account:c.external_store?.account_id||'',store:c.external_store?.external_id||'',resource:c.external_store?.resource_type||'store',metrics:c.metrics,frequency:c.schedule.frequency,zone:c.schedule.time_zone,clock:c.schedule.local_time||'09:00',days:c.schedule.weekdays||[1],enabled:c.enabled,expected:c.version};}
function input(d:Draft):Input{return {target_url:d.target==='url'?d.url:null,external_store:d.target==='store'?{platform:d.platform,account_id:d.account,resource_type:d.resource,external_id:d.store}:null,metrics:d.metrics,schedule:{frequency:d.frequency,time_zone:d.zone,...(d.frequency!=='manual'?{local_time:d.clock}:{}),...(d.frequency==='weekly'?{weekdays:d.days}:{} )},enabled:d.enabled,expected_version:d.expected};}
function restored(key:string):Draft{
  try{const raw=localStorage.getItem(key);if(!raw||raw.length>20000)return fresh();const s=JSON.parse(raw);
    if(!s||!/^[-a-f0-9]{36}$/.test(s.id)||!['url','store'].includes(s.target)||!['manual','hourly','daily','weekly'].includes(s.frequency)
      ||!['url','platform','account','store','zone','clock'].every(k=>typeof s[k]==='string')||typeof s.enabled!=='boolean'
      ||!Array.isArray(s.metrics)||s.metrics.length>30||s.metrics.some((m:unknown)=>typeof m!=='string')
      ||!Array.isArray(s.days)||s.days.some((d:unknown)=>!Number.isInteger(d)||Number(d)<1||Number(d)>7)
      ||s.expected!==null&&(!s.expected||typeof s.expected.id!=='string'||!Number.isInteger(s.expected.revision)||typeof s.expected.sha256!=='string'))return fresh();
    return {...fresh(),...s,resource:typeof s.resource==='string'?s.resource:'store'};
  }catch{return fresh();}
}
const title=(c:Config)=>c.target_url||`${c.external_store?.platform} / ${c.external_store?.account_id} / ${c.external_store?.external_id}`;
const frequencies={manual:'手动',hourly:'每小时',daily:'每天',weekly:'每周'};

export function LocalCompetitorRuntime(){
  const [session,setSession]=useState<Session|null>(null),[workspace,setWorkspace]=useState(''),[error,setError]=useState('');
  const alive=useRef(true);
  const connect=async()=>{try{const s=await localRequest<Session>('/local/session','',{method:'POST'});if(alive.current){setSession(s);setWorkspace(w=>s.workspaces.some(v=>v.id===w)?w:s.workspaces.find(v=>v.id===new URLSearchParams(window.location.hash.split('?')[1]||'').get('workspace'))?.id||s.workspaces[0].id);setError('');}}catch(e){if(alive.current)setError(e instanceof Error?e.message:'本机运行暂不可用。');}};
  useEffect(()=>{alive.current=true;void connect();return()=>{alive.current=false;};},[]);
  useEffect(()=>{if(!workspace)return;const q=new URLSearchParams(window.location.hash.split('?')[1]||'');q.set('workspace',workspace);window.history.replaceState(null,'',window.location.hash.split('?')[0]+'?'+q.toString());},[workspace]);
  return <section className="local-monitors"><PageHeader eyebrow="市场洞察 / 竞品" title="竞品监控配置" description="保存目标、指标和频率，每次修改保留固定版本。" />
    <div className="monitor-toolbar">{session&&<label>经营空间<select value={workspace} onChange={e=>setWorkspace(e.target.value)}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>}<Status tone="attention">本机监控 · 采集需单独激活</Status><button className="button secondary" onClick={()=>void connect()}>重新连接</button></div>
    {error&&<p className="field-error" role="alert">{error}</p>}{session&&workspace&&<MonitorEditor key={session.token+workspace} session={session} workspace={workspace} />}
  </section>;
}

function MonitorEditor({session,workspace}:{session:Session;workspace:string}){
  const local='/local/workspaces/'+workspace+'/competitor-monitors';
  const storageKey='aiec-monitor-config-v1:'+workspace;
  const [setup,setSetup]=useState<Setup|null>(null),[items,setItems]=useState<Read[]>([]),[cursor,setCursor]=useState<string|null>(null);
  const [view,setView]=useState<Read|null>(null),[draft,setDraft]=useState<Draft>(()=>restored(storageKey)),[history,setHistory]=useState<Read[]>([]),[historyCursor,setHistoryCursor]=useState<string|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[blocked,setBlocked]=useState(false),[draftWarning,setDraftWarning]=useState(false);
  const alive=useRef(true),guard=useRef(false),pending=useRef<{body:string;key:string}|null>(null),errorRef=useRef<HTMLDivElement>(null);
  const fail=(e:unknown)=>{setError(e instanceof Error?e.message:'操作未完成，输入保留。');if([403,404].includes((e as {status?:number}).status||0)){setBlocked(true);setItems([]);setView(null);setHistory([]);}};
  const act=async(fn:()=>Promise<void>)=>{if(guard.current)return;guard.current=true;setBusy(true);setError('');try{await fn();}catch(e){if(alive.current)fail(e);}finally{if(alive.current){guard.current=false;setBusy(false);}}};
  const refresh=async()=>{const [s,p]=await Promise.all([localRequest<Setup>(local+'/setup',session.token),localRequest<Page<Read>>(local+'?limit=20',session.token)]);if(!alive.current)return;setSetup(s);setItems(p.items);setCursor(p.page.next_cursor);};
  useEffect(()=>{alive.current=true;void act(refresh);return()=>{alive.current=false;};},[]);
  useEffect(()=>{if(error)errorRef.current?.focus();},[error]);
  useEffect(()=>{try{localStorage.setItem(storageKey,JSON.stringify(draft));}catch{setDraftWarning(true);}},[storageKey,draft]);
  const edit=(patch:Partial<Draft>)=>{setDraft(d=>({...d,...patch}));setNotice('');};
  const loadHistory=async(id:string,more=false)=>{const p=await localRequest<Page<Read>>(local+'/'+id+'/history?limit=10'+(more&&historyCursor?'&cursor='+encodeURIComponent(historyCursor):''),session.token);if(alive.current){setHistory(v=>more?mergePages(v,p.items,x=>x.configuration.version.id):p.items);setHistoryCursor(p.page.next_cursor);}};
  const load=async(value:Read)=>{if(!alive.current)return;setView(value);setDraft(fromRead(value));setNotice('已载入固定配置。修改后保存为新版本。');await loadHistory(value.configuration.monitor_id);};
  const save=async()=>{if(!setup?.can_write)return;
    if(draft.target==='url'){
      try{const u=new URL(draft.url);if(!/^https?:\/\//.test(draft.url)||!['http:','https:'].includes(u.protocol)||!u.hostname||u.username||u.password||/[^\x21-\x7e]/.test(draft.url)||draft.url.includes('\\'))throw new Error();}
      catch{throw new Error('竞品链接需为完整HTTP(S)地址，不能包含登录信息或空格。请核对后重试，当前输入已保留。');}
    }
    if(draft.target==='store'&&(!draft.account.trim()||!draft.store.trim()))throw new Error('请填写店铺的来源范围和店铺ID，当前输入已保留。');
    if(!draft.metrics.length)throw new Error('至少选择一项监控指标，当前输入已保留。');
    const body=input(draft),fingerprint=JSON.stringify({id:draft.id,body});if(pending.current?.body!==fingerprint)pending.current={body:fingerprint,key:crypto.randomUUID()};
    const result=await command<{data:{configuration_version:Version}}>('/v1/workspaces/'+workspace+'/competitor-monitors/'+draft.id,session.token,body,'PUT',pending.current.key);
    if(!alive.current)return;pending.current=null;const value=await localRequest<Read>(local+'/versions/'+result.data.configuration_version.id,session.token);if(!alive.current)return;await refresh();await load(value);if(alive.current)setNotice('监控配置已保存；实际读取需在采集执行区单独绑定并激活。');};
  const stale=!!view&&!view.is_current,disabled=busy||blocked||!setup?.can_write;
  return <>{!setup&&!blocked?<p role="status">正在读取监控配置…</p>:blocked?<p>当前身份无法继续访问监控配置，请重新连接并核对权限。</p>:<>
    <p>这里的启停保存配置意向。后台只会运行在下方单独绑定并激活的固定版本；修改配置后需要重新核对激活。</p>
    <div className="monitor-toolbar"><button className="button secondary" disabled={busy} onClick={()=>void act(refresh)}>刷新监控配置</button><button className="button secondary" disabled={disabled} onClick={()=>{setDraft(fresh());setView(null);setHistory([]);setHistoryCursor(null);setNotice('新配置草稿，尚未保存。');}}>新建监控配置</button></div>
    <div className="monitor-columns"><aside className="monitor-card"><h2>已保存的监控</h2>{items.length?items.map(item=><button className="monitor-list-item" key={item.configuration.version.id} disabled={busy} aria-pressed={draft.id===item.configuration.monitor_id} onClick={()=>void act(()=>load(item))}><strong>{title(item.configuration)}</strong><span>版本{item.configuration.version.revision} · {item.configuration.enabled?'配置启用':'配置停用'} · {frequencies[item.configuration.schedule.frequency]}</span>{!item.is_current&&<span>列表为固定旧版本，可载入当前配置</span>}</button>):<p>尚无保存的监控配置。</p>}{cursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>{const p=await localRequest<Page<Read>>(local+'?limit=20&cursor='+encodeURIComponent(cursor),session.token);if(alive.current){setItems(v=>mergePages(v,p.items,x=>x.configuration.monitor_id));setCursor(p.page.next_cursor);}})}>加载更多监控配置</button>}</aside>
    <section className="monitor-card"><h2>{draft.expected?'编辑监控配置':'新建监控配置'}</h2>{!setup?.can_write&&<p>当前身份只可读取，不能保存配置。</p>}
      <fieldset disabled={disabled}><label>监控目标类型<select value={draft.target} onChange={e=>edit({target:e.target.value as Draft['target']})}><option value="url">竞品链接</option><option value="store">店铺标识</option></select></label>
      {draft.target==='url'?<label>竞品链接<input type="url" value={draft.url} maxLength={2000} onChange={e=>edit({url:e.target.value})} placeholder="https://…" /></label>:<div className="monitor-fields"><label>店铺来源平台<select value={draft.platform} onChange={e=>edit({platform:e.target.value})}><option value="shopify">Shopify</option><option value="http">通用公开店铺</option><option value="first_party">自有店铺资料</option></select></label><label>来源范围<input value={draft.account} maxLength={256} onChange={e=>edit({account:e.target.value})} placeholder="店铺域名或已确认的来源范围" /></label><label>店铺ID<input value={draft.store} maxLength={512} onChange={e=>edit({store:e.target.value})} /></label></div>}
      <fieldset className="monitor-metrics"><legend>监控指标</legend>{setup?.metrics.map(m=><label key={m.id}><input type="checkbox" checked={draft.metrics.includes(m.id)} onChange={e=>edit({metrics:e.target.checked?[...draft.metrics,m.id]:draft.metrics.filter(k=>k!==m.id)})}/>{m.label}</label>)}</fieldset>
      <div className="monitor-fields"><label>监控频率<select value={draft.frequency} onChange={e=>{const frequency=e.target.value as Schedule['frequency'];edit({frequency,clock:frequency==='hourly'?'00:00':draft.clock});}}>{Object.entries(frequencies).map(([key,name])=><option key={key} value={key}>{name}</option>)}</select></label><label>计划时区<input value={draft.zone} maxLength={80} onChange={e=>edit({zone:e.target.value})}/></label>{draft.frequency!=='manual'&&<label>{draft.frequency==='hourly'?'每小时分钟（00:MM）':'本地时刻（HH:MM）'}<input type="time" value={draft.clock} onChange={e=>edit({clock:e.target.value})}/></label>}</div>
      {draft.frequency==='weekly'&&<fieldset className="monitor-metrics"><legend>监控星期</legend>{['周一','周二','周三','周四','周五','周六','周日'].map((name,i)=><label key={name}><input type="checkbox" checked={draft.days.includes(i+1)} onChange={e=>edit({days:e.target.checked?[...draft.days,i+1]:draft.days.filter(d=>d!==i+1)})}/>{name}</label>)}</fieldset>}
      <label className="monitor-check"><input type="checkbox" checked={draft.enabled} onChange={e=>edit({enabled:e.target.checked})}/>启用这份监控配置</label></fieldset>
      {stale&&<p className="field-error">正在查看历史配置，编辑草稿保留。保存前请载入当前版本。</p>}
      <div className="monitor-toolbar"><button className="button primary" disabled={disabled||stale} onClick={()=>void act(save)}>保存监控配置</button>{draft.expected&&<button className="button secondary" disabled={busy} onClick={()=>void act(async()=>load(await localRequest<Read>(local+'/'+draft.id,session.token)))}>载入当前配置</button>}</div>
      {notice&&<p role="status">{notice}</p>}{draftWarning&&<p>浏览器无法保存草稿，请在离开前保存配置。</p>}
    </section></div>
    <section className="monitor-card"><h2>配置版本与指标口径</h2>{view?<><p>版本{view.configuration.version.revision} · {view.configuration.created_at} · {view.is_current?'当前保存版本':'固定历史版本'}</p>{view.configuration.metric_definitions.map(m=><p key={m.id}><strong>{m.label}：</strong>{m.meaning}</p>)}{history.map(v=><button className="button secondary" disabled={busy} key={v.configuration.version.id} onClick={()=>void act(()=>load(v))}>查看配置版本{v.configuration.version.revision} · {v.configuration.enabled?'启用':'停用'}</button>)}{historyCursor&&<button className="button secondary" disabled={busy} onClick={()=>void act(()=>loadHistory(draft.id,true))}>加载更早配置版本</button>}</>:<p>保存后可回看每次修改的固定版本和指标定义。</p>}</section>
    {view&&<LocalCompetitorCollections key={view.configuration.version.id} session={session} workspace={workspace} configuration={view.configuration} isCurrent={view.is_current}/>}
    </>}{error&&<div className="monitor-error" role="alert" tabIndex={-1} ref={errorRef}><strong>配置未完成，请核对后重试</strong><p>{error}</p></div>}
  </>;
}
