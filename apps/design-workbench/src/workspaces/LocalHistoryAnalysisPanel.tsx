import {useEffect,useRef,useState} from 'react';
import {command,localRequest,type Page,type Session} from '../local-api';
import {verifiedArtifactBytes} from '../local-images';
import type {HistoryDraft,HistorySetup} from '../local-support-history';
import {historyAnalysisInput,historyEvidenceTurn,parseHistoryPending,type HistoryAnalysis,type HistoryAnalysisPending,type HistoryAnalysisSummary,type HistoryEvidence,type HistoryFacet} from '../local-history-analysis';
import {intentNames} from '../local-lifecycle';

const short=(id:string)=>id.slice(0,12);
export function LocalHistoryAnalysisPanel({workspace,session,draft,setup,disabled}:{workspace:string;session:Session;draft:HistoryDraft;setup:HistorySetup|null;disabled:boolean}){
 const path='/local/workspaces/'+workspace+'/support/history/analyses',storage='aiec-history-analysis:'+workspace;
 const [pending,setPending]=useState<HistoryAnalysisPending|null>(()=>{try{return parseHistoryPending(sessionStorage.getItem(storage+':pending'));}catch{return null;}});
 const [report,setReport]=useState<HistoryAnalysis|null>(null),[items,setItems]=useState<HistoryAnalysisSummary[]>([]),[next,setNext]=useState<string|null>(null);
 const [busy,setBusy]=useState(false),[error,setError]=useState(''),[selected,setSelected]=useState(''),[message,setMessage]=useState(''),[facetPage,setFacetPage]=useState(0),[pairPage,setPairPage]=useState(0),[turnPage,setTurnPage]=useState(0);
 const alive=useRef(true),working=useRef(false),errorBox=useRef<HTMLParagraphElement>(null),quoteBox=useRef<HTMLLIElement>(null);
 useEffect(()=>{if(message){quoteBox.current?.scrollIntoView({block:'center'});quoteBox.current?.focus();}},[message,selected,turnPage]);
 const get=<T,>(url:string)=>localRequest<T>(url,session.token),locked=busy||disabled;
 const reset=(value:HistoryAnalysis)=>{setReport(value);setSelected(value.analysis.conversations[0]?.context_version.id||'');setMessage('');setFacetPage(0);setPairPage(0);setTurnPage(0);};
 const perform=async(fn:()=>Promise<void>)=>{
  if(working.current)return;working.current=true;setBusy(true);setError('');
  try{await fn();}catch(e){if(alive.current){setError((e as Error).message);if([401,403,404,409].includes((e as {status?:number}).status||0)){setReport(null);setItems([]);setNext(null);}setTimeout(()=>errorBox.current?.focus(),0);}}
  finally{working.current=false;if(alive.current)setBusy(false);}
 };
 const refresh=async(cursor:string|null=null)=>{const value=await get<Page<HistoryAnalysisSummary>>(path+'?limit=10'+(cursor?'&cursor='+encodeURIComponent(cursor):''));if(alive.current){setItems(value.items);setNext(value.page.next_cursor);}};
 const open=async(id:string)=>{setReport(null);const value=await get<HistoryAnalysis>(path+'/'+id);if(!alive.current)return;reset(value);sessionStorage.setItem(storage+':selected',id);};
 useEffect(()=>{alive.current=true;void perform(async()=>{await refresh();const id=sessionStorage.getItem(storage+':selected');if(id)await open(id);});return()=>{alive.current=false;};},[]);
 const submit=async(recover=false)=>{
  if(!setup)throw new Error('先核对当前归档访问与保留依据。');
  const submission=recover?pending:{key:crypto.randomUUID(),payload:historyAnalysisInput(draft,setup)};
  if(!submission)throw new Error('没有可恢复的原提交。');
  // Persist before sending so unknown outcomes reuse the original key and payload.
  sessionStorage.setItem(storage+':pending',JSON.stringify(submission));setPending(submission);setReport(null);
  const value=await command<HistoryAnalysis>(path,session.token,submission.payload,'POST',submission.key);
  if(!alive.current)return;
  sessionStorage.setItem(storage+':selected',value.version.id);sessionStorage.removeItem(storage+':pending');setPending(null);reset(value);await refresh();
 };
 const download=async()=>{if(!report)return;const value=await get<HistoryAnalysis>(path+'/'+report.version.id);
  const raw=await verifiedArtifactBytes(workspace,session.token,value.artifact);if(!alive.current)return;
  const url=URL.createObjectURL(new Blob([raw],{type:'application/json'})),link=document.createElement('a');link.href=url;link.download='history-analysis-'+value.version.id+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
 };
 const jump=(e:HistoryEvidence,m?:string)=>{const c=report?.analysis.conversations.find(c=>c.context_version.id===e.context_version.id);if(!c)return;setSelected(c.context_version.id);setMessage(m||'');setTurnPage(Math.max(0,Math.floor(c.semantic.public_turns.findIndex(t=>t.message_id===m)/20)));};
 const evidence=(row:HistoryFacet)=><details><summary>查看 {row.evidence.length} 个会话的依据</summary>{row.evidence.map(e=><div key={e.context_version.id}><p>实例 {short(e.connection_id)} · 会话 {short(e.conversation_id)} · 未核验消费者 {short(e.consumer_id)}</p>{e.mentions?.length?e.mentions.map((m,i)=><button className="button quiet" key={i} disabled={locked||!report||!historyEvidenceTurn(report,e,m)} onClick={()=>jump(e,m.message_id)}>查看“{'text' in m?m.text:(intentNames[m.label]||m.label)}”原话</button>):<button className="button quiet" disabled={locked} onClick={()=>jump(e)}>打开完整公开原话</button>}</div>)}</details>;
 const c=report?.analysis.conversations.find(c=>c.context_version.id===selected),a=report?.analysis;
 return <section className="support-history-analysis" aria-label="历史对话分析"><h3>历史对话分析</h3><p>使用上方来源、时间和关键词筛选全部命中归档，再按会话去重。复用已保存的模型结果；未分析会话会保留为未知。</p>
  {error&&<p ref={errorBox} tabIndex={-1} role="alert" className="support-error">{error}</p>}{busy&&<p role="status">正在核对来源并保存或读取分析…</p>}
  <div className="support-toolbar"><button className="button primary" disabled={locked||!setup||!!pending} onClick={()=>void perform(()=>submit())}>生成固定历史分析</button><button className="button secondary" disabled={locked} onClick={()=>void perform(()=>refresh())}>刷新已保存分析</button></div>
  {pending&&<div><p>上次提交尚待核对。恢复使用原查询和提交标识 {short(pending.key)}。</p><button className="button secondary" disabled={locked||!setup} onClick={()=>void perform(()=>submit(true))}>恢复上次历史分析</button><button className="button quiet" disabled={locked} onClick={()=>void perform(async()=>{sessionStorage.removeItem(storage+':pending');setPending(null);})}>放弃恢复，保留服务端已有结果</button></div>}
  <label className="form-field">已保存分析<select value={items.some(v=>v.version.id===report?.version.id)?report?.version.id:''} disabled={locked} onChange={e=>{if(e.target.value)void perform(()=>open(e.target.value));}}><option value="">选择固定报告</option>{items.map(v=><option key={v.version.id} value={v.version.id}>{v.created_at} · {v.counts.selected_conversations} 会话 · {short(v.version.id)}</option>)}</select></label>{next&&<button className="button secondary" disabled={locked} onClick={()=>void perform(()=>refresh(next))}>下一页已保存分析</button>}
  {report&&a&&<><h4>固定报告 · {short(report.version.id)}</h4><p>{report.warning}</p><p>{a.scope}</p><p>命中归档 {a.counts.matched_archives} · 去重会话 {a.counts.selected_conversations} · 已分析 {a.counts.analyzed_conversations} · 未知 {a.counts.unknown_conversations} · 排除旧归档版本 {a.superseded_archives.length}</p><p>{a.unknown_meaning}</p>
   <button className="button secondary" disabled={locked} onClick={()=>void perform(download)}>下载完整历史分析</button><details><summary>固定查询与报告版本</summary><pre>{JSON.stringify({query:report.query,version:report.version},null,2)}</pre></details>
   <h4>主题候选</h4>{!a.topics.length&&<p>没有可汇总的主题候选。</p>}{a.topics.map(row=><article key={row.label}><strong>{intentNames[row.label||'']||row.label}</strong><p>{row.conversation_count} / {row.analyzed_denominator} 个已分析会话 · 多选不可加总</p>{evidence(row)}</article>)}
   <h4>实体候选 · {a.entities.length} 类原文</h4>{!a.entities.length&&<p>没有可汇总的实体候选。</p>}{a.entities.slice(facetPage*10,facetPage*10+10).map(row=><article key={row.kind+':'+row.text}><strong>{row.text}</strong><p>{row.kind} · {row.conversation_count} / {row.analyzed_denominator} 个已分析会话</p>{evidence(row)}</article>)}{a.entities.length>10&&<div className="support-toolbar"><button disabled={locked||facetPage===0} onClick={()=>setFacetPage(p=>p-1)}>上一页实体</button><span>第 {facetPage+1} / {Math.ceil(a.entities.length/10)} 页</span><button disabled={locked||(facetPage+1)*10>=a.entities.length} onClick={()=>setFacetPage(p=>p+1)}>下一页实体</button></div>}
   <h4>实体共现 · {a.cooccurrences.length} 对</h4><p>仅表示同一会话中共同出现的模型实体候选；不代表因果或商品属性。</p>{a.cooccurrences.slice(pairPage*10,pairPage*10+10).map((row,i)=><article key={pairPage*10+i}><strong>{row.left?.text} × {row.right?.text}</strong><p>{row.conversation_count} / {row.analyzed_denominator} 个已分析会话</p>{evidence(row)}</article>)}{a.cooccurrences.length>10&&<div className="support-toolbar"><button disabled={locked||pairPage===0} onClick={()=>setPairPage(p=>p-1)}>上一页共现</button><span>第 {pairPage+1} / {Math.ceil(a.cooccurrences.length/10)} 页</span><button disabled={locked||(pairPage+1)*10>=a.cooccurrences.length} onClick={()=>setPairPage(p=>p+1)}>下一页共现</button></div>}
   <label className="form-field">分析会话<select disabled={locked} value={selected} onChange={e=>{setSelected(e.target.value);setMessage('');setTurnPage(0);}}>{a.conversations.map(v=><option key={v.context_version.id} value={v.context_version.id}>{short(v.conversation_id)} · {v.semantic.meaning_version?'有模型候选':'未知/尚未分析'}</option>)}</select></label>
   {c&&<div aria-label="历史分析原话依据"><p>实例 {c.connection_id} · 会话 {c.conversation_id} · 消费者标识 {c.consumer_id}（身份未核验）</p><p>固定上下文 {c.context_version.id} · 语义视图 {c.semantic.view_sha256} · 排除内部消息 {c.semantic.excluded_nonpublic_messages} 条</p>{c.semantic.unresolved_slots.map((text,i)=><p key={i}>{text}</p>)}<ol className="support-messages" start={turnPage*20+1}>{c.semantic.public_turns.slice(turnPage*20,turnPage*20+20).map(t=><li key={t.message_id} ref={t.message_id===message?quoteBox:undefined} tabIndex={t.message_id===message?-1:undefined} className={'support-message '+(t.message_id===message?'quoted':'')}><strong>{({consumer:'顾客原话',agent:'人工回复',assistant:'助手回复',system:'系统消息'} as Record<string,string>)[t.role]||t.role}</strong><p className="support-raw">{t.text}</p><small>来源 {t.source_version.id} · 消息 {t.message_id}</small></li>)}</ol>{c.semantic.public_turns.length>20&&<div className="support-toolbar"><button disabled={locked||turnPage===0} onClick={()=>setTurnPage(p=>p-1)}>上一页分析原话</button><span>第 {turnPage+1} / {Math.ceil(c.semantic.public_turns.length/20)} 页</span><button disabled={locked||(turnPage+1)*20>=c.semantic.public_turns.length} onClick={()=>setTurnPage(p=>p+1)}>下一页分析原话</button></div>}<details><summary>所用模型结果版本</summary><pre>{JSON.stringify(c.semantic.source_versions,null,2)}</pre></details></div>}
  </>}
 </section>;
}
