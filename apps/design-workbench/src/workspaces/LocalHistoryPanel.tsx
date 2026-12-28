import {useEffect,useRef,useState} from 'react';
import {command,localRequest,type Session} from '../local-api';
import type {SupportView} from '../local-support';
import {historyDraft,historySearchInput,type HistoryArchived,type HistoryConversation,type HistoryDraft,type HistoryRead,type HistorySearch,type HistorySetup} from '../local-support-history';
import './local-support-history.css';
import {LocalHistoryAnalysisPanel} from './LocalHistoryAnalysisPanel';

const short=(id:string)=>id.slice(0,12);
const storageRead=(key:string)=>{try{return sessionStorage.getItem(key);}catch{return null;}};
export function LocalHistoryPanel({workspace,session,view,disabled}:{workspace:string;session:Session;view:SupportView|null;disabled:boolean}){
  const base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace+'/support/history',storage='aiec-support-history:'+workspace;
  const [setup,setSetup]=useState<HistorySetup|null>(null),[draft,setDraft]=useState<HistoryDraft>(()=>{
    const initial=historyDraft();try{const value=JSON.parse(storageRead(storage)||'null');if(value&&typeof value.connection==='string'&&typeof value.start==='string'&&typeof value.end==='string'&&typeof value.timezone==='string'&&typeof value.keyword==='string'&&[10,20,50].includes(value.limit))return {...initial,...value};}catch{}return initial;
  });
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[confirmation,setConfirmation]=useState('');
  const [items,setItems]=useState<HistoryConversation[]>([]),[next,setNext]=useState<string|null>(null),[searchKey,setSearchKey]=useState(''),[searched,setSearched]=useState(false),[page,setPage]=useState(0),[selected,setSelected]=useState<HistoryRead|null>(null),[messagePage,setMessagePage]=useState(1);
  const alive=useRef(true),working=useRef(false);const get=<T,>(path:string)=>localRequest<T>(path,session.token);
  const formKey=JSON.stringify([draft,setup?.retention_policy_ref]);
  const archiveKey=view&&setup?JSON.stringify([view.conversation.version,setup.retention_policy_ref,setup.access_policy_ref]):'';
  const current=searched&&formKey===searchKey;
  const run=async(fn:()=>Promise<void>)=>{if(working.current)return;working.current=true;setBusy(true);setError('');try{await fn();}catch(e){if(alive.current){setError((e as Error).message);if([401,403,404,409].includes((e as {status?:number}).status||0)){setItems([]);setSelected(null);setNext(null);setSearched(false);setConfirmation('');}}}finally{working.current=false;if(alive.current)setBusy(false);}};
  const refresh=async()=>{setConfirmation('');setItems([]);setSelected(null);setSearched(false);setNext(null);const value=await get<HistorySetup>(local+'/setup');if(!alive.current)return;setSetup(value);setDraft(old=>({...old,connection:value.connections.some(c=>c.id===old.connection)?old.connection:value.connections[0]?.id||''}));};
  useEffect(()=>{alive.current=true;void run(refresh);return()=>{alive.current=false;};},[]);
  useEffect(()=>{try{sessionStorage.setItem(storage,JSON.stringify(draft));}catch{}},[draft,storage]);
  const edit=(patch:Partial<HistoryDraft>)=>setDraft(old=>({...old,...patch}));
  const archive=async()=>{
    if(!view||!setup||!archiveKey||confirmation!==archiveKey)throw new Error('先核对当前固定上下文与本机虚构资料保留范围。');
    const payload={conversation_version:view.conversation.version,retention_policy_ref:setup.retention_policy_ref,access_policy_ref:setup.access_policy_ref};setConfirmation('');
    const result=await command<HistoryArchived>(base+'/conversation-history:archive',session.token,payload);const value=await get<HistoryRead>(local+'/archives/'+result.data.archive_version.id);
    if(!alive.current)return;setSelected(value);setMessagePage(1);setNotice('当前固定上下文已归档。再次归档同一版本会复用原记录；新消息会保留为另一版本。');
  };
  const search=async(more=false)=>{
    if(!setup)throw new Error('先重新核对归档依据。');if(more&&(!current||!next))throw new Error('查询条件已改变，请重新检索。');
    const payload=historySearchInput(draft,setup,more?next:null),key=formKey;
    const result=await command<HistorySearch>(base+'/conversation-history:search',session.token,payload);
    if(!alive.current)return;setItems(result.data.items);setNext(result.data.page.next_cursor);setSearchKey(key);setSearched(true);setPage(p=>more?p+1:1);setSelected(null);setNotice('已按同一条消息的发生时间和关键词检索；打开记录可查看完整固定会话。');
  };
  const inspect=async(value:HistoryConversation)=>{setSelected(null);const result=await get<HistoryRead>(local+'/contexts/'+value.version.id);if(alive.current){setSelected(result);setMessagePage(1);}};
  const locked=busy||disabled;
  return <section className="support-card support-history-panel" aria-label="对话归档与历史检索"><h2>对话归档与历史检索</h2><p>{setup?.meaning||'正在核对本机归档的访问与保留范围…'}</p>
    {error&&<p role="alert" className="support-error">{error}</p>}{notice&&<p role="status" className="support-notice">{notice}</p>}
    <div className="support-history-archive"><p>{view?`当前打开 ${view.conversation.messages.length} 条原话 · 上下文 ${short(view.conversation.version.id)}`:'先在会话队列中打开要归档的固定上下文。'}</p><label className="support-check"><input type="checkbox" checked={!!archiveKey&&confirmation===archiveKey} disabled={locked||!view||!setup} onChange={e=>setConfirmation(e.target.checked?archiveKey:'')}/>已核对这份固定上下文，内容为允许本机保存的虚构资料。</label><div className="support-toolbar"><button className="button primary" disabled={locked||!archiveKey||confirmation!==archiveKey} onClick={()=>void run(archive)}>归档当前上下文</button><button className="button secondary" disabled={locked} onClick={()=>void run(refresh)}>重新核对归档依据</button></div></div>
    <fieldset disabled={locked||!setup}><legend>检索已归档原话</legend><div className="support-history-fields"><label className="form-field">会话来源<select value={draft.connection} onChange={e=>edit({connection:e.target.value})}><option value="">选择本机会话来源</option>{setup?.connections.map(c=><option key={c.id} value={c.id}>{c.account_id}</option>)}</select></label><label className="form-field">开始时刻（含开始，需带时区）<input value={draft.start} onChange={e=>edit({start:e.target.value})}/></label><label className="form-field">结束时刻（不含结束，需带时区）<input value={draft.end} onChange={e=>edit({end:e.target.value})}/></label><label className="form-field">展示时区<select value={draft.timezone} onChange={e=>edit({timezone:e.target.value})}><option value="UTC">UTC</option><option value="Asia/Shanghai">Asia/Shanghai</option><option value="America/New_York">America/New_York</option></select></label><label className="form-field">原话关键词<input value={draft.keyword} maxLength={1000} onChange={e=>edit({keyword:e.target.value})}/></label><label className="form-field">每页条数<select value={draft.limit} onChange={e=>edit({limit:Number(e.target.value)})}>{[10,20,50].map(n=><option key={n} value={n}>{n} 条</option>)}</select></label></div><button className="button primary" onClick={()=>void run(()=>search())}>检索归档会话</button></fieldset>
    {searched&&!current&&<p role="status">查询条件已改变，下面仍是原查询的固定结果；重新检索后可继续分页。</p>}
    {searched&&<div className="support-history-results"><h3>归档检索结果 · 第 {page} 页</h3>{!items.length&&<p>当前条件下没有已归档的会话。</p>}{items.map(c=><article key={c.version.id}><div><strong>{c.topic}</strong><p>{c.messages.length} 条原话 · 消费者标识 {short(c.consumer_id)}（身份未核验）</p><small>固定上下文 {short(c.version.id)}</small></div><button className="button secondary" disabled={locked} onClick={()=>void run(()=>inspect(c))}>查看归档原话</button></article>)}{next&&<button className="button secondary" disabled={locked||!current} onClick={()=>void run(()=>search(true))}>下一页归档结果</button>}</div>}
    {selected&&<div className="support-history-inspector"><h3>固定归档原话</h3><p>归档于 {selected.archive.archived_at} · 会话 {short(selected.archive.conversation_id)} · 消费者标识 {short(selected.archive.consumer_id)}（本机分配、身份未核验）</p><p>共 {selected.analysis.message_count} 条：顾客 {selected.analysis.sender_counts.consumer}、人工 {selected.analysis.sender_counts.agent}、助手 {selected.analysis.sender_counts.assistant}、系统 {selected.analysis.sender_counts.system}；内部备注 {selected.analysis.internal_messages} 条。此处为原始记录计数，语义与服务效果尚未判定。</p><ol className="support-messages" start={(messagePage-1)*20+1}>{selected.conversation.messages.slice((messagePage-1)*20,messagePage*20).map(m=><li key={m.id} className={'support-message '+(m.visibility==='internal'?'internal':'')}><strong>{({consumer:'顾客原话',agent:'人工回复',assistant:'助手回复',system:'系统消息'} as Record<string,string>)[m.sender]} · {m.visibility==='internal'?'内部备注':'公开消息'}</strong><p className="support-raw">{m.text}</p><small>发生 {m.occurred_at} · 外部消息 {m.external.external_id}</small></li>)}</ol>{selected.conversation.messages.length>20&&<div className="support-toolbar"><button className="button secondary" disabled={messagePage<=1||locked} onClick={()=>setMessagePage(p=>p-1)}>上一页归档原话</button><span>第 {messagePage} / {Math.ceil(selected.conversation.messages.length/20)} 页</span><button className="button secondary" disabled={messagePage*20>=selected.conversation.messages.length||locked} onClick={()=>setMessagePage(p=>p+1)}>下一页归档原话</button></div>}<details><summary>归档与保留依据</summary><p>归档版本 {selected.archive.version.id}</p><p>原上下文 {selected.archive.context_version.id} · 摘要 {selected.archive.context_version.sha256}</p>{selected.conversation.provenance.gaps.map((g,i)=><p key={i}>{g}</p>)}</details></div>}
    <LocalHistoryAnalysisPanel workspace={workspace} session={session} draft={draft} setup={setup} disabled={locked}/>
  </section>;
}
