import {useEffect,useRef,useState} from 'react';
import {command,localRequest,mergePages,type Page,type Session,type Version} from '../local-api';
import {restorePendingSubmission,type PendingSubmission} from '../local-versioned';
import type {SupportView} from '../local-support';
import {allowedStateCommands,commandNames,intentNames,phaseNames,statePayload,restoreStateControl,type LifecycleCommand,type StateSetup,type StateTransition,type TransitionResult,type ServiceState} from '../local-lifecycle';
import './local-lifecycle.css';
const stored=(k:string)=>{try{return sessionStorage.getItem(k);}catch{return null;}};
const remember=(k:string,v:unknown)=>{try{sessionStorage.setItem(k,JSON.stringify(v));return true;}catch{return false;}};
const short=(v:string)=>v.slice(0,12);
type Props={workspace:string;session:Session;view:SupportView;setup:StateSetup|undefined|null;isCurrent:boolean;disabled:boolean;runOperation:(f:()=>Promise<void>)=>Promise<void>;onChanged:(v:Version)=>Promise<void>;onAccessFailure:(e:unknown)=>void};
export function LocalLifecyclePanel({workspace,session,view,setup,isCurrent,disabled,runOperation,onChanged,onAccessFailure}:Props){
 const c=view.conversation,conversation=view.context.conversation_id,base='/v1/workspaces/'+workspace+'/conversations/'+conversation,local='/local/workspaces/'+workspace+'/support/conversations/'+conversation,storage='aiec-support-state:'+workspace+':'+conversation;
 const allowed=setup?allowedStateCommands(setup,c.lifecycle):[];
 const [restored]=useState(()=>restoreStateControl(stored(storage+':draft'),view,setup));
 const [action,setAction]=useState<LifecycleCommand>(restored.action),[topic,setTopic]=useState(restored.topic),[labels,setLabels]=useState<string[]>(restored.labels),[reviewIntent,setReviewIntent]=useState(restored.reviewIntent),[reason,setReason]=useState(restored.reason),[confirm,setConfirm]=useState(false);
 const [pending,setPending]=useState<PendingSubmission|null>(()=>restorePendingSubmission(stored(storage+':pending'))),[events,setEvents]=useState<StateTransition[]>([]),[cursor,setCursor]=useState<string|null>(null),[service,setService]=useState<ServiceState|null>(null),[reading,setReading]=useState(true),[ready,setReady]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState('');
 const completed=useRef(false),alive=useRef(true),alert=useRef<HTMLParagraphElement>(null),evidence=[...c.messages].reverse().find(m=>m.sender==='consumer'&&m.visibility==='public');
 const get=<T,>(path:string)=>localRequest<T>(path,session.token);
 const denied=(e:unknown)=>{setError((e as Error).message);onAccessFailure(e);};
 const load=async(more=false)=>{
  if(!setup){setReading(false);setReady(false);return;}
  setReading(true);setError('');try{
   const page=c.latest_transition?await get<Page<StateTransition>>(base+'/transitions?version='+c.version.revision+'&limit=20'+(more&&cursor?'&cursor='+encodeURIComponent(cursor):'')):{items:[],page:{next_cursor:null,has_more:false}};
   const state=isCurrent?await get<ServiceState>(local+'/service-context?context_version='+c.version.id):null;
   if(!alive.current)return;setEvents(v=>more?mergePages(v,page.items,x=>x.version.id):page.items);setCursor(page.page.next_cursor);setService(state);setReady(true);
  }catch(e){if(alive.current){setReady(false);denied(e);}}finally{if(alive.current)setReading(false);}
 };
 useEffect(()=>{alive.current=true;void load();return()=>{alive.current=false;};},[c.version.id]);
 useEffect(()=>{if(error)alert.current?.focus();},[error]);
 useEffect(()=>{if(!pending&&!completed.current)remember(storage+':draft',{action,topic,labels,reviewIntent,reason,basis:c.version});},[action,topic,labels,reviewIntent,reason,pending]);
 const invalidate=()=>{setConfirm(false);setError('');};
 const changeLabels=(value:string,checked:boolean)=>{const next=checked?(value==='unknown'?['unknown']:[...labels.filter(x=>x!=='unknown'),value]):labels.filter(x=>x!==value);setLabels(next.length?next:['unknown']);invalidate();};
 const attempt=async()=>{
  if(!confirm||!setup)throw Object.assign(new Error('先核对当前阶段与最新顾客原话。'),{status:422});
  const p=pending||{key:crypto.randomUUID(),body:JSON.stringify(statePayload(view,setup,action,topic,labels,reviewIntent,reason))};
  if(!remember(storage+':pending',p))throw Object.assign(new Error('浏览器无法保存原状态操作，未发起提交。'),{status:422});setPending(p);setConfirm(false);
  let result:TransitionResult;try{result=await command<TransitionResult>(base+':transition',session.token,JSON.parse(p.body),'POST',p.key);}catch(e){if(alive.current)setNotice('原操作内容和标识已保留；先重查原操作，或尝试停止尚未记录的操作。');throw e;}
  if(!alive.current)return;completed.current=true;remember(storage+':draft',null);remember(storage+':pending',null);setPending(null);setNotice('原状态操作回执已经确认，正在核对最新界面；无需重复记录。');await onChanged(result.data.conversation.version);
 };
 const stop=async()=>{
  if(!pending) return;
  const result=await command<{state:string;original_key:string;can_create_another:boolean;meaning:string}>(local+'/state-commands:stop',session.token,{submission_key:pending.key,payload:JSON.parse(pending.body)});
  if(!alive.current)return;if(result.original_key!==pending.key)throw new Error('停止回执与原操作标识不同，原提交继续保留。');setNotice(result.meaning);setConfirm(false);
  if(result.state==='stopped_before_recorded'&&result.can_create_another){remember(storage+':pending',null);setPending(null);}
 };
 let original:Record<string,unknown>|null=null;try{original=pending?JSON.parse(pending.body):null;}catch{}
 const changing=['start','update_topic','reopen'].includes(action),frozen=c.assistant_frozen,legacy=!c.latest_transition;
 return <section className="support-card local-lifecycle"><h2>会话状态与意图轨迹</h2><a href="#/support/semantics?run=intents">打开本机NLP意图分类</a><p>生命周期与处理权分别记录。待结束或已结束均不证明问题已解决，人工意图复核不代表模型识别。</p>
 <dl className="lifecycle-facts"><div><dt>本机阶段</dt><dd>{phaseNames[c.lifecycle]||c.lifecycle}{legacy?' · 旧版展示默认值':''}</dd></div><div><dt>处理权</dt><dd>{({assistant:'助手',transfer_requested:'转接待确认',transfer_failed:'转接失败',human:'人工'} as Record<string,string>)[c.ownership]} · {frozen?'助手已冻结':'助手未冻结'}</dd></div><div><dt>当前意图依据</dt><dd>{c.intent_state?c.intent_state.labels.map(v=>intentNames[v]||v).join('、'):'未复核'} · {c.intent_state?.source==='model_output'?'神经模型候选 · ':''}{c.intent_state?.current?'对应当前原话':'待重新核对'}</dd></div></dl>
 {legacy&&<p className="support-notice">这份旧版上下文没有持久化状态事件；保留其原展示阶段，不补写历史。请先核对原话并记录本机主题或意图。</p>}
 {service&&<div className="lifecycle-service"><strong>后续服务读取</strong><p>{service.can_prepare_manual_reply?'当前本机阶段允许准备人工答复。':'当前阶段、冻结状态或未核验轨迹不满足人工答复流程条件。'} 自动回复尚未验证。</p><p>已核对上下文 {short(service.context_version.id)}；{service.legacy_history_unverified?'早期状态轨迹仍未核验。':'本机状态事件可追溯。'}</p></div>}
 {restored.basis.id!==c.version.id&&<p className="support-notice">已保留较早的表单输入，请按当前原话重新核对；原确认不会恢复。</p>}
 {!isCurrent&&<p className="support-notice">正在查看固定历史状态，操作需回到最新上下文。意图的“对应当前原话”仅针对该历史版本。</p>}
 {!setup&&<p role="status">状态规则尚未配置，未允许本机状态操作。</p>}{error&&<p role="alert" ref={alert} tabIndex={-1} className="support-error">{error}</p>}{notice&&<p role="status" className="support-notice">{notice}</p>}
 {pending&&<div className="support-notice"><strong>原状态操作待核对</strong><p>结果未确认时保留原内容与标识；已经记录的操作不能通过“停止”撤回。</p><p>原操作：{typeof original?.command==='string'&&Object.hasOwn(commandNames,original.command)?commandNames[original.command as LifecycleCommand]:'格式待核对'} · 原依据 {short(typeof (original?.expected_version as Version|undefined)?.id==='string'?(original!.expected_version as Version).id:'未载入')}</p><details><summary>核对保留的原操作</summary><pre>{pending.body}</pre></details></div>}
 <fieldset disabled={disabled||!!pending||!isCurrent||!ready||!setup?.can_review}>
 <label className="form-field">状态操作<select value={action} onChange={e=>{setAction(e.target.value as LifecycleCommand);invalidate();}}>{allowed.map(k=><option key={k} value={k}>{commandNames[k]}</option>)}</select></label>
 {changing&&<><label className="form-field">人工复核主题<input value={topic} onChange={e=>{setTopic(e.target.value);invalidate();}}/></label><label className="support-check"><input type="checkbox" checked={reviewIntent} onChange={e=>{setReviewIntent(e.target.checked);invalidate();}}/>本次同时记录人工意图复核</label>{reviewIntent&&<fieldset className="lifecycle-intents"><legend>人工复核意图</legend>{Object.entries(intentNames).map(([value,name])=><label className="support-check" key={value}><input type="checkbox" checked={labels.includes(value)} onChange={e=>changeLabels(value,e.target.checked)}/>{name}</label>)}</fieldset>}</>}
 {['resolve','close'].includes(action)&&<p>本次只推进结束阶段，保留已有主题与意图，不将“结束”解释为问题解决。</p>}
 <label className="form-field">复核原因<textarea rows={3} value={reason} onChange={e=>{setReason(e.target.value);invalidate();}}/></label>
 </fieldset>
 <p><strong>最新顾客公开原话</strong></p>{evidence?<blockquote className="lifecycle-evidence support-raw" tabIndex={0} aria-label="状态操作依据的最新顾客公开原话">{evidence.text}</blockquote>:<p>没有可核对的顾客公开原话，不能人工转换状态。</p>}
 <label className="support-check"><input type="checkbox" checked={confirm} disabled={disabled||!setup?.can_review||!evidence||!pending&&(!isCurrent||!ready)} onChange={e=>setConfirm(e.target.checked)}/>我已核对{pending?'原状态操作':'当前阶段'}与最新顾客原话，仅记录本机测试状态</label>
 <div className="support-toolbar"><button className="button primary" disabled={disabled||!confirm||!setup?.can_review||!pending&&(!isCurrent||!ready)} onClick={()=>void runOperation(attempt)}>{pending?'重查原状态操作':'记录状态操作'}</button>{pending&&<button className="button secondary" disabled={disabled||!setup?.can_review} onClick={()=>void runOperation(stop)}>停止尚未记录的操作</button>}<button className="button secondary" disabled={disabled||reading} onClick={()=>void load()}>核对状态轨迹与服务依据</button></div>
 <details><summary>固定规则与来源范围</summary><p>规则版本 {setup?short(setup.rule_version.id):'未配置'}。{setup?.meaning}</p></details>
 <h3>固定版本的事件轨迹</h3>{reading&&<p role="status">正在核对轨迹与服务依据…</p>}{!reading&&!events.length&&<p>此版本没有可展示的状态事件，未补写未知的历史。</p>}{events.map(event=><article className="lifecycle-event" key={event.version.id}><strong>{phaseNames[event.previous_lifecycle||'']||'未记录'} → {phaseNames[event.next_lifecycle]}</strong><p>{event.command==='import'?'首次本机接入':event.command==='ingest_messages'?'新消息到达':commandNames[event.command as LifecycleCommand]} · {event.source==='operator_review'?'运营人员复核':event.source==='verified_adapter'?'本机签名入站':'模型来源'}</p><p className="support-raw">{event.reason}</p><p>{event.previous_topic||'未记录'} → {event.next_topic}</p><p>意图来源 {event.next_intent?.source==='model_output'?'神经模型候选引用':'人工复核或未标注'} · 意图：{event.next_intent?.labels.map(x=>intentNames[x]||x).join('、')||'未复核'} · {event.next_intent?.current?'对应该版本原话':'待复核'}</p><small>记录 {event.recorded_at} · 来源发生时间 {event.source_occurred_at.state==='known'?event.source_occurred_at.value:'未知'} · 版本 {short(event.conversation_version.id)}</small></article>)}{cursor&&<button className="button secondary" disabled={reading||disabled} onClick={()=>void load(true)}>加载更多状态事件</button>}
 </section>;
}
