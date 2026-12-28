import {useEffect,useState} from 'react';
import {localRequest,type Session} from '../local-api';
import {sameSupportVersion,type SupportView} from '../local-support';
import {contextMentionSource,type ContextAnalysisView} from '../local-context-analysis';
import {intentNames} from '../local-lifecycle';

export function LocalContextAnalysisPanel({workspace,session,view,disabled,onQuote}:{workspace:string;session:Session;view:SupportView;disabled:boolean;onQuote:(id:string)=>void}){
 const [data,setData]=useState<ContextAnalysisView|null>(null),[error,setError]=useState(''),[busy,setBusy]=useState(false),[revision,setRevision]=useState(0);
 const version=view.context.version,conversation=view.context.conversation_id;
 useEffect(()=>{
  let active=true;setData(null);setError('');setBusy(true);
  void localRequest<ContextAnalysisView>('/local/workspaces/'+workspace+'/support/conversations/'+conversation+'/semantic-context?context_version='+encodeURIComponent(version.id),session.token).then(v=>{
   if(!active)return;
   if(!sameSupportVersion(v.context_version,version))throw new Error('语义视图不是所选上下文版本，未展示旧候选。');
   setData(v);
  }).catch(e=>{if(active){setData(null);setError((e as Error).message||'语义上下文暂不可读。');}}).finally(()=>{if(active)setBusy(false);});
  return()=>{active=false;};
 },[workspace,session.token,conversation,version.id,version.sha256,version.revision,revision]);
 return <section className="support-card" aria-label="多轮语义上下文"><h2>多轮语义上下文</h2><p>按所选原话版本自动关联已保存的意图、实体和语义结果；不会为读取视图重新调用模型。新消息或依据失效后，旧候选不补入当前上下文。</p>
  <div className="support-toolbar"><button className="button secondary" disabled={disabled||busy} onClick={()=>setRevision(v=>v+1)}>核对语义上下文</button><a className="button secondary" href={'#/support/semantics?run=meaning&workspace='+encodeURIComponent(workspace)}>打开既有语义工作流</a></div>
  {busy&&<p role="status">正在核对原话与分析版本…</p>}{error&&<p role="alert">{error}</p>}
  {data&&<><p>{({not_analyzed:'所选原话尚无联合分析',analysis_not_current:'分析依据已变化',current_candidates:'当前原话的模型候选',historical_candidates:'历史原话的模型候选'} as Record<string,string>)[data.state]} · 上下文 {version.sha256.slice(0,12)} · 视图 {data.view_sha256.slice(0,12)}</p><p>{data.warning}</p>
   <h3>语义主题候选</h3><p>由同一原话的意图分类和实体线索提供候选主题，不宣称通用主题模型已验证准确性。</p>{!data.topic_candidates.length&&<p>主题依据不足，未用最后一句原话节选冒充语义主题。</p>}{data.topic_candidates.map((topic,i)=><blockquote key={topic.label+i}>{intentNames[topic.label]||topic.label}<p>{topic.quote}</p><button className="button quiet" disabled={disabled||!view.conversation.messages.some(m=>m.id===topic.message_id&&m.visibility==='public'&&m.text===topic.quote)} onClick={()=>onQuote(topic.message_id)}>查看主题原话</button></blockquote>)}
   <h3>一般实体与原话位置</h3>{!data.entities.length&&<p>没有可用实体候选，未知保持未知。</p>}{data.entities.map((entity,i)=>{const m=contextMentionSource(view.conversation.messages,entity);return <div className="support-quote" key={entity.message_id+i}><div><strong>{entity.text}</strong><p>{entity.kind} · 原话 UTF-16 {entity.position.start}–{entity.position.end} · 候选待核对</p></div><button className="button secondary" disabled={disabled||!m} onClick={()=>m&&onQuote(m.id)}>查看实体原话</button></div>;})}
   <h3>多轮引用与待补信息</h3>{data.conditions.map((text,i)=><p key={'condition'+i}>{text}</p>)}{data.relations.filter(v=>v.kind==='reference').map((r,i)=><p key={'reference'+i}>{r.expression?.text||'指代表达'}：{r.state==='candidate'?'单一候选':r.state==='ambiguous'?'多个候选，未强配':'未知'}{r.candidates?.length?' · '+r.candidates.map(v=>v.text).join('、'):''}。候选不证明实际对象归属。</p>)}{data.unresolved_slots.map((text,i)=><p key={'unknown'+i}>{text}</p>)}
   <p>内部消息排除 {data.excluded_nonpublic_messages} 条；未自动回复或执行渠道动作。</p><details><summary>固定分析版本</summary><pre>{JSON.stringify(data.source_versions,null,2)}</pre></details>
  </>}
 </section>;
}
