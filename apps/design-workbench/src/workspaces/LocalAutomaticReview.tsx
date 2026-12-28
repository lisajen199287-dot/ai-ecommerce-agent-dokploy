import {useEffect,useRef,useState} from 'react';
import {command,localRequest,fixedVersionKey,type Session} from '../local-api';
import {pendingSubmission,type PendingSubmission} from '../local-versioned';
import type {CopyRead} from '../local-copy';
import {reviewSegments,verifyAutomaticReview,automaticReviewForSelection,type DictionaryRead,type ReviewRecord} from '../local-copy-review';

type Library={selection:{revision:number;dictionary_version:DictionaryRead['definition']['version']};dictionary:DictionaryRead;builtin:{library:{name:string;scope:string;sources:{id:string;title:string;url:string}[]}}};

export function LocalAutomaticReview({session,workspace,selected,dictionary,copyDraftChanged}:{session:Session;workspace:string;selected:CopyRead|null;dictionary:DictionaryRead|null;copyDraftChanged:boolean}){
 const local='/local/workspaces/'+workspace+'/copy';
 const [library,setLibrary]=useState<Library|null>(null),[record,setRecord]=useState<ReviewRecord|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const epoch=useRef(0),pending=useRef<PendingSubmission|null>(null),[reload,setReload]=useState(0);
 useEffect(()=>{const ticket=++epoch.current;setLibrary(null);setRecord(null);setError('');setBusy(true);
  void Promise.all([localRequest<Library>(local+'/review-library',session.token),selected?.automatic_review?localRequest<ReviewRecord>(local+'/automatic-reviews/'+selected.automatic_review.id,session.token):Promise.resolve(null)])
   .then(([l,r])=>{if(epoch.current===ticket){if(r&&selected)verifyAutomaticReview(selected,r);setLibrary(l);setRecord(r);}})
   .catch(e=>{if(epoch.current===ticket)setError(e instanceof Error?e.message:'自动检查读取失败，请重试。');})
   .finally(()=>{if(epoch.current===ticket)setBusy(false);});
  return()=>{epoch.current++;};
 },[session.token,workspace,selected?.copy.version.id,selected?.automatic_review?.id,reload]);
 const select=async()=>{if(!library||!dictionary)return;const ticket=epoch.current;setBusy(true);setError('');
  const payload={expected_revision:library.selection.revision,dictionary_version:dictionary.definition.version};pending.current=pendingSubmission(pending.current,JSON.stringify(payload),crypto.randomUUID());
  try{await command<Library>(local+'/review-library',session.token,payload,'PUT',pending.current.key);const value=await localRequest<Library>(local+'/review-library',session.token);if(epoch.current!==ticket)return;setLibrary(value);pending.current=null;
   if(selected?.automatic_review){const r=await localRequest<ReviewRecord>(local+'/automatic-reviews/'+selected.automatic_review.id,session.token);if(epoch.current===ticket)setRecord(verifyAutomaticReview(selected,r));}
  }catch(e){if(epoch.current===ticket)setError(e instanceof Error?e.message:'切换未完成，请核对当前配置。');}finally{if(epoch.current===ticket)setBusy(false);}
 };
 const same=!!library&&!!dictionary&&fixedVersionKey(library.selection.dictionary_version)===fixedVersionKey(dictionary.definition.version);
 const currentRecord=automaticReviewForSelection(selected,record),review=currentRecord?.result.data.review;
 return <section aria-label="自动词库检查" className="copy-review-result"><h3>自动词库检查</h3>
  <p>新文案生成及编辑另存时自动检查。内置基础风险库可直接使用，也可将下方已保存的词库设为后续自动检查依据。</p>
  {busy&&<p role="status">正在读取或更新自动检查…</p>}{error&&<p role="alert" className="field-error">{error}</p>}
  <button className="button quiet" disabled={busy} onClick={()=>setReload(v=>v+1)}>刷新自动检查</button>
  {library&&<><p>当前自动词库：<strong>{library.dictionary.definition.name}</strong> · v{library.selection.dictionary_version.revision}；配置修订{library.selection.revision}。</p>
   <button className="button secondary" disabled={busy||!dictionary||same} onClick={()=>void select()}>{same?'所选词库已用于自动检查':'将下方已保存词库用于后续自动检查'}</button>
   <details><summary>内置词库来源与适用范围</summary><p>{library.builtin.library.scope}</p><ul>{library.builtin.library.sources.map(s=><li key={s.id}><a href={s.url} target="_blank" rel="noopener noreferrer">{s.title}</a></li>)}</ul></details></>}
  {selected&&!selected.automatic_review&&<p>此历史文案尚无自动检查记录，可使用下方固定版本检查；历史结果不会被补写成已自动检查。</p>}
  {selected&&review&&<><h4>该已保存文案的自动检查</h4><p>{review.checked_at} · {review.findings.length}处命中 · 词库v{review.dictionary_version.revision}。{currentRecord?.applicability.state==='historical_inputs'?'自动配置或固定输入已有变化，保留原检查。':'对应该已保存文案及检查时词库。'}</p>
   {copyDraftChanged&&<p role="status">当前有未保存编辑；这里仍显示已保存文字的检查，请另存后查看新结果。</p>}
   {(['headline','body','cta'] as const).filter(f=>selected.copy[f]).map(field=><div key={field}><h4>{({headline:'标题',body:'正文',cta:'行动文字'})[field]}</h4><p className="copy-reviewed-text">{reviewSegments(selected.copy[field]||'',review.findings,field).map((p,i)=>p.hit?<mark key={i}>{p.text}</mark>:<span key={i}>{p.text}</span>)}</p></div>)}
   {review.findings.length?<ol>{review.findings.map((f,i)=><li key={i}><strong>{f.severity==='blocking'?'阻断词条':'需复核'}</strong><p>{f.message}</p></li>)}</ol>:<p role="status">未命中此版本词库；结果已保存，仍需核对事实与适用业务规则。</p>}
  </>}
 </section>;
}
