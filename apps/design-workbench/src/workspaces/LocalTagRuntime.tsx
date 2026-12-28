import {useEffect,useRef,useState} from 'react';
import {PageHeader,Status} from '../components/Shared';
import {command,localRequest,mergePages,mergeJobPages,refreshLoadedJobs,type Session,type Version,type Snapshot,type Summary,type Page,type Job,type DataRecord} from '../local-api';
import {tagDefinition,sameTagDefinition,draftFromTagRule,restoreTagDraft,newTagDraft,tagTruth,tagOperatorName,tagValueText,type TagRuleDraft,type TagSource,type SavedTagRule,type TagQuality} from '../local-tagging';
import {consumerTagCsv} from '../local-tagging-sample';
import {LocalTagRuleEditor} from './LocalTagRuleEditor';
import '../local-tagging.css';
const query=()=>new URLSearchParams(window.location.hash.split('?')[1]||'');
function tagLocation(workspace:string,dataset=''){const params=new URLSearchParams({run:'local',workspace});if(dataset)params.set('dataset',dataset);window.history.replaceState(null,'','#/ads/profiles?'+params.toString());}
const stored=(key:string)=>{try{return sessionStorage.getItem(key);}catch{return null;}};
const names:Record<string,string>={queued:'等待处理',running:'正在计算',succeeded:'已完成',failed:'失败',cancelled:'已停止'};
type RuleSummary={version:Version;name:string;created_at:string;tag_count:number};
type Result={snapshot:Snapshot;quality:TagQuality;records:DataRecord[];cursor:string|null;page:number};

export function LocalTagRuntime(){
  const [session,setSession]=useState<Session|null>(()=>{try{return JSON.parse(stored('aiec-local-session')||'null');}catch{return null;}});
  const [workspace,setWorkspace]=useState(()=>{const requested=query().get('workspace');return session?.workspaces.some(w=>w.id===requested)?requested!:stored('aiec-local-workspace')||'';});
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const requestedWorkspace=query().get('workspace'),requestedDataset=query().get('dataset')||'';
  useEffect(()=>{if(requestedWorkspace&&session?.workspaces.some(w=>w.id===requestedWorkspace))setWorkspace(requestedWorkspace);},[requestedWorkspace,session?.token]);
  const connect=async()=>{setBusy(true);setError('');try{const s=await localRequest<Session>('/local/session','',{method:'POST'});setSession(s);setWorkspace(s.workspaces.find(w=>w.id===workspace)?.id||s.workspaces[0].id);}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  useEffect(()=>{if(session&&workspace){try{sessionStorage.setItem('aiec-local-session',JSON.stringify(session));sessionStorage.setItem('aiec-local-workspace',workspace);}catch{}}},[session,workspace]);
  return <div className="local-tag-runtime"><PageHeader title="消费者标签" description="从标准化资料计算明确标签，逐项核对命中、未命中与未知。" action={<button className="button secondary" disabled={busy} onClick={()=>void connect()}>{session?'重新连接':'连接本地运行'}</button>}/>
    {error&&<p role="alert" className="field-error">{error}</p>}
    {!session?<div className="empty-state"><h2>先连接本机测试空间</h2><p>固定资料、规则、后台任务和结果保存在本机。此处使用公开或虚构测试资料。</p></div>:<><label className="form-field local-tag-space">经营空间<select value={workspace} disabled={busy} onChange={e=>{tagLocation(e.target.value);setWorkspace(e.target.value);}}>{session.workspaces.map(w=><option value={w.id} key={w.id}>{w.name}</option>)}</select></label>{workspace&&<TagWorkspace key={workspace} workspace={workspace} session={session} routeDataset={requestedWorkspace===workspace?requestedDataset:''} onBusy={setBusy}/>}</>}
  </div>;
}
function TagWorkspace({workspace,session,onBusy,routeDataset}:{workspace:string;session:Session;routeDataset:string;onBusy:(value:boolean)=>void}){
  const [imported] = useState(() => {
    const id = query().get('source');
    return query().get('workspace') === workspace && id && /^[0-9a-f-]{36}$/i.test(id) ? id : '';
  });
  const storage='aiec-local-tags:'+workspace + (imported ? ':'+imported : '');
  const [initial]=useState(()=>{
    const draft=restoreTagDraft(stored(storage));
    if (imported) {
      draft.sourceId = imported;
      draft.resultId = '';
    } else if(query().get('workspace')===workspace && query().get('dataset')) draft.resultId=query().get('dataset')!;
    return draft;
  });
  const [draft,setDraft]=useState<TagRuleDraft>(initial.draft),[sourceId,setSourceId]=useState(initial.sourceId),[ruleId,setRuleId]=useState(initial.ruleId),[resultId,setResultId]=useState(initial.resultId);
  const [source,setSource]=useState<TagSource|null>(null),[identity,setIdentity]=useState<string[]>([]),[saved,setSaved]=useState<SavedTagRule|null>(null),[result,setResult]=useState<Result|null>(null);
  const [sources,setSources]=useState<Summary[]>([]),[rules,setRules]=useState<RuleSummary[]>([]),[jobs,setJobs]=useState<Job[]>([]);
  const [sourceCursor,setSourceCursor]=useState<string|null>(null),[ruleCursor,setRuleCursor]=useState<string|null>(null),[jobCursor,setJobCursor]=useState<string|null>(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[status,setStatus]=useState(''),[confirmed,setConfirmed]=useState(false),[storedOk,setStoredOk]=useState(true),[controlling,setControlling]=useState(''),[attempted,setAttempted]=useState(false);
  const [undo,setUndo]=useState<{draft:TagRuleDraft;saved:SavedTagRule|null;ruleId:string}|null>(null),[rejectedLimit,setRejectedLimit]=useState(20);
  const live=useRef(true),selection=useRef(0),resultSequence=useRef(0),ruleSequence=useRef(0),errorHeading=useRef<HTMLHeadingElement>(null),resultHeading=useRef<HTMLHeadingElement>(null),rulesHeading=useRef<HTMLHeadingElement>(null);
  const loaded=useRef(jobs);loaded.current=jobs;
  const base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace+'/tags';
  let dirty=true;try{dirty=!saved||draft.name!==saved.name||!sameTagDefinition(tagDefinition(draft,source?.fields||[]),saved.definition);}catch{}
  useEffect(()=>{try{sessionStorage.setItem(storage,JSON.stringify({draft,sourceId,ruleId,resultId}));setStoredOk(true);}catch{setStoredOk(false);}},[draft,sourceId,ruleId,resultId,storage]);
  useEffect(()=>{if(error)errorHeading.current?.focus();},[error]);
  const perform=async(action:()=>Promise<void>)=>{if(busy)return;setBusy(true);onBusy(true);setError('');try{await action();}catch(e){if(live.current)setError((e as Error).message);}finally{if(live.current){setBusy(false);onBusy(false);}}};
  const refresh=async(reset=false)=>{
    const [ss,rr,jj]=await Promise.all([localRequest<Page<Summary>>(local+'/sources?purpose=analytics&limit=20',session.token),localRequest<Page<RuleSummary>>(local+'/rules?purpose=analytics&limit=20',session.token),localRequest<Page<Job>>(local+'/jobs?limit=20',session.token)]);
    const tasks=reset?jj.items:await refreshLoadedJobs(local+'/jobs',session.token,loaded.current,jj.items);
    if(!live.current)return;
    setSources(old=>reset?ss.items:mergePages(ss.items,old,x=>x.version.id));setRules(old=>reset?rr.items:mergePages(rr.items,old,x=>x.version.id));setJobs(old=>reset?tasks:mergeJobPages(tasks,old));
    if(reset){setSourceCursor(ss.page.next_cursor);setRuleCursor(rr.page.next_cursor);setJobCursor(jj.page.next_cursor);}
  };
  const chooseSource=async(id:string)=>{
    const sequence=++selection.current;setConfirmed(false);setSourceId(id);setSource(null);setIdentity([]);
    if(!id)return;
    const [value,mapping]=await Promise.all([localRequest<{snapshot:TagSource}>(base+'/datasets/'+id+'?purpose=analytics',session.token),localRequest<{mapping_version:Version;identity_fields:string[]}>('/local/workspaces/'+workspace+'/datasets/'+id+'/identity?purpose=analytics',session.token)]);
    if(!live.current||sequence!==selection.current)return;
    if(value.snapshot.kind!=='standardized'||value.snapshot.base_kind!=='consumer'||value.snapshot.state==='quarantined'||mapping.mapping_version.sha256!==value.snapshot.mapping_version.sha256)throw new Error('此版本不是可用的标准化消费者来源，请返回资料区核对。');
    setSource(value.snapshot);setIdentity(mapping.identity_fields);
  };
  const fetchRule=async(id:string,replace:boolean)=>{
    const sequence=++ruleSequence.current;const value=await localRequest<SavedTagRule>(local+'/rules/'+id+'?purpose=analytics',session.token);
    if(!live.current||sequence!==ruleSequence.current)return;
    if(replace){setUndo({draft:structuredClone(draft),saved,ruleId});setDraft(draftFromTagRule(value));}
    setSaved(value);setRuleId(id);setConfirmed(false);
  };
  const readResult=async(id:string,ref?:Version)=>{
    const sequence=++resultSequence.current;const [data,records]=await Promise.all([localRequest<{snapshot:Snapshot}>(base+'/datasets/'+id+'?purpose=analytics',session.token),localRequest<Page<DataRecord>>(base+'/datasets/'+id+'/records?purpose=analytics&limit=20',session.token)]);
    if(data.snapshot.kind!=='tagged_consumer'||ref&&JSON.stringify(data.snapshot.version)!==JSON.stringify(ref))throw new Error('固定标签版本不匹配，请刷新任务。');
    const quality=await localRequest<TagQuality>(base+'/artifacts/'+data.snapshot.quality_artifact.version.id+'/content',session.token);
    if(!live.current||sequence!==resultSequence.current)return;
    setResult({snapshot:data.snapshot,quality,records:records.items,cursor:records.page.next_cursor,page:1});setResultId(id);tagLocation(workspace,id);setRejectedLimit(20);
  };
  useEffect(()=>{live.current=true;setError('');setConfirmed(false);void refresh(true).catch(e=>{if(live.current)setError(e.message);});
    if(initial.sourceId)void chooseSource(initial.sourceId).catch(e=>{if(live.current)setError(e.message);});
    if(initial.ruleId)void fetchRule(initial.ruleId,false).catch(e=>{if(live.current)setError(e.message);});
    if(initial.resultId)void readResult(initial.resultId).catch(e=>{if(live.current)setError(e.message);});
    const timer=setInterval(()=>{if(!document.hidden)void refresh().catch(e=>{if(live.current)setStatus('本地状态暂未刷新：'+e.message);});},1800);
    return()=>{live.current=false;selection.current++;resultSequence.current++;ruleSequence.current++;clearInterval(timer);onBusy(false);};
  },[session.token]);
  // Respond to an explicit URL change without treating internal result selection as a new navigation.
  useEffect(()=>{if(routeDataset&&routeDataset!==resultId)void readResult(routeDataset).catch(e=>{if(live.current)setError(e.message);});},[routeDataset]);
  useEffect(()=>{if(result){resultHeading.current?.focus({preventScroll:true});resultHeading.current?.scrollIntoView({block:'start'});}},[result?.snapshot.version.id,result?.page]);
  const edit=(value:TagRuleDraft)=>{setDraft(value);setConfirmed(false);setUndo(null);};
  const wait=async(job:Job)=>{
    for(let attempt=0;attempt<240;attempt++){
      if(!live.current)throw new Error('视图已切换，任务保留在后台。');
      const value=await localRequest<Job>(base+'/jobs/'+job.id,session.token);
      if(live.current){setJobs(old=>mergeJobPages([value],old));setStatus(names[value.state]||value.state);}
      if(value.state==='succeeded')return localRequest<{snapshot?:Snapshot;data?:{dataset_version?:Version;tag_snapshot?:Version}}>(base+'/jobs/'+job.id+'/result',session.token);
      if(['failed','cancelled'].includes(value.state))throw new Error(value.problems[0]?.detail||'任务已停止，原输入保留。');
      await new Promise(resolve=>setTimeout(resolve,500));
    }throw new Error('任务仍在后台，稍后从任务记录查看。');
  };
  const loadSample=async()=>{
    setStatus('保存虚构样本资料');
    const headers=consumerTagCsv.split('\n')[0].split(',');const labels:Record<string,string>={consumer_id:'消费者标识',sample_record_count:'样本记录数',explicit_paid_status_count:'明确为全额付款的样本记录数',payment_status_unknown_count:'支付状态待核对的记录数',explicit_refund_count:'明确有退款的样本记录数',refund_amount_unknown_count:'退款金额未知的记录数',first_sample_order_at:'首笔样本订单时间',last_sample_order_at:'末笔样本订单时间',language:'语言',origin:'来源标记',evaluation_only:'仅评测',parent_source_sha256:'父订单文件摘要'};const fields=headers.map(h=>({source_field:h,target:{id:h,label:labels[h]||h,type:h==='consumer_id'?'identifier':'text',required:false}}));
    const mapping=await command<{definition:{version:Version}}>(base+'/business-policies',session.token,{name:'既有虚构订单派生消费者 / 映射',purpose:'analytics',definition:{kind:'field_mapping',dataset_kind:'consumer',fields,identity_fields:['consumer_id']}});
    const bytes=new TextEncoder().encode(consumerTagCsv);const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(v=>v.toString(16).padStart(2,'0')).join('');
    const form=new FormData();form.append('purpose','source_data');form.append('file',new Blob([bytes],{type:'text/csv'}),'consumer-facts.csv');
    const artifact=await localRequest<{version:Version}>(base+'/artifacts',session.token,{method:'POST',headers:{'Idempotency-Key':hash},body:form});
    const raw=await wait(await command<Job>(base+'/datasets',session.token,{name:'60条虚构订单中的20个消费者事实',dataset_kind:'consumer',source:{mode:'artifact',artifact_version:artifact.version},mapping_version:mapping.definition.version,purpose:'analytics',maximum_records:500}));
    if(!raw.snapshot)throw new Error('消费者原始版本尚未返回。');
    const rule=await command<{definition:{version:Version}}>(base+'/business-policies',session.token,{name:'样本计数和时间 / 明确类型转换',purpose:'analytics',definition:{kind:'standardization',duplicate_keys:['consumer_id'],duplicate_mode:'merge_exact',transformations:headers.filter(h=>h.endsWith('_count')||h.endsWith('_at')).map(h=>({field_id:h,operation:h.endsWith('_at')?'parse_timestamp':'parse_decimal'})),imputations:[],unresolved_missing:'retain_unknown'}});
    const result=await wait(await command<Job>(base+'/datasets:standardize',session.token,{source_versions:[raw.snapshot.version],rule_version:rule.definition.version,calculation_mode:'evaluation',purpose:'analytics'}));
    if(!result.data?.dataset_version)throw new Error('标准化版本尚未返回。');
    await refresh(true);await chooseSource(result.data.dataset_version.id);setStatus('20个虚构消费者事实已保存并标准化；原始订单与旧资料保留。');
  };
  const sampleRules=()=>{
    if(!source)return;
    const byLabel=(name:string)=>source.fields.find(f=>f.id===name||f.label===name)?.id;
    const paid=byLabel('explicit_paid_status_count'),unknown=byLabel('payment_status_unknown_count'),language=byLabel('language');
    if(!paid||!unknown||!language)throw new Error('先保存本页20个消费者的虚构事实样本，再载入对应规则；没有猜测当前字段。');
    const make=(key:string,label:string,field:string,valueText:string,operator:'eq'|'gte')=>{const t=newTagDraft(key,field);t.label=label;t.groups[0].conditions[0]={field,operator,valueText,negated:false};return t;};
    setUndo({draft:structuredClone(draft),saved,ruleId});setDraft({name:'样本付款状态与语言核对',tags:[make('sample-paid-2','样本中至少2条全额付款记录',paid,'2','gte'),make('payment-unknown','有支付状态待核对',unknown,'1','gte'),make('english','语言为英语',language,'en','eq')]});setConfirmed(false);
  };
  const save=async()=>{setAttempted(true);if(!source)throw new Error('先选择标准化消费者来源。');const definition=tagDefinition(draft,source.fields);const value=await command<{definition:SavedTagRule}>(base+'/business-policies',session.token,{name:draft.name,purpose:'analytics',definition});if(!live.current)return;setAttempted(false);setSaved(value.definition);setRuleId(value.definition.version.id);setConfirmed(false);setUndo(null);await refresh(true);setStatus('规则固定版本已保存，核对来源后可计算。');};
  const calculate=async()=>{if(!source||!saved||dirty||!confirmed)throw new Error('先保存当前规则，并核对本地测试资料。');const value=await wait(await command<Job>(base+'/profiles/tags:calculate',session.token,{profile_input_versions:[source.version],tag_rule_version:saved.version,calculation_mode:'evaluation',purpose:'analytics'}));if(!value.data?.tag_snapshot)throw new Error('标签固定版本尚未返回，请查看任务。');await readResult(value.data.tag_snapshot.id,value.data.tag_snapshot);if(live.current){setConfirmed(false);setStatus('标签已计算，未知及来源问题保留。');}await refresh();};
  const control=async(job:Job,action:'cancel'|'retry')=>{if(controlling)return;setControlling(job.id);setError('');try{const fresh=await localRequest<Job>(base+'/jobs/'+job.id,session.token);await command(base+'/jobs/'+job.id+':'+action,session.token,{expected_revision:fresh.revision});await refresh();}catch(e){if(live.current)setError((e as Error).message);}finally{if(live.current)setControlling('');}};
  const more=async(kind:'sources'|'rules'|'jobs')=>{const cursor=kind==='sources'?sourceCursor:kind==='rules'?ruleCursor:jobCursor;if(!cursor)return;const value=await localRequest<Page<Summary|RuleSummary|Job>>(local+'/'+kind+'?'+(kind==='jobs'?'':'purpose=analytics&')+'limit=20&cursor='+encodeURIComponent(cursor),session.token);if(!live.current)return;if(kind==='sources'){setSources(old=>mergePages(old,value.items as Summary[],v=>v.version.id));setSourceCursor(value.page.next_cursor);}else if(kind==='rules'){setRules(old=>mergePages(old,value.items as RuleSummary[],v=>v.version.id));setRuleCursor(value.page.next_cursor);}else{setJobs(old=>mergeJobPages(old,value.items as Job[]));setJobCursor(value.page.next_cursor);}};
  const pageResult=async(cursor:string|null)=>{if(!result||!cursor)return;const id=result.snapshot.version.id;const sequence=resultSequence.current;const page=await localRequest<Page<DataRecord>>(base+'/datasets/'+id+'/records?purpose=analytics&limit=20&cursor='+encodeURIComponent(cursor),session.token);if(!live.current||sequence!==resultSequence.current)return;setResult({...result,records:page.items,cursor:page.page.next_cursor,page:result.page+1});};
  return <>
    {error&&<div className="inline-notice" role="alert"><h2 ref={errorHeading} tabIndex={-1}>本次操作尚未完成</h2><p>{error}</p><a href="#local-tag-rules" onClick={e=>{e.preventDefault();rulesHeading.current?.focus();rulesHeading.current?.scrollIntoView({block:'start'});}}>返回规则与输入核对</a></div>}
    {status&&<p role="status" className="local-tag-status">{status}</p>}
    <section className="local-tag-source"><div className="section-heading"><h2>选择标准化消费者资料</h2><a href={imported ? '#/ads/integration?' + new URLSearchParams({workspace,result:imported}) : '#/data/connections?run=local'}>{imported ? '返回整合结果' : '返回资料登记'}</a></div>
      <label className="form-field">消费者固定版本<select value={sourceId} disabled={busy} onChange={e=>void perform(()=>chooseSource(e.target.value))}><option value="">选择已保存的消费者版本</option>{source&&!sources.some(s=>s.version.id===source.version.id)&&<option value={source.version.id}>{source.name}</option>}{sources.map(s=><option key={s.version.id} value={s.version.id}>{s.name} · {s.accepted_count.value}条 · {s.version.sha256.slice(0,8)}</option>)}</select></label>
      {sourceCursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('sources'))}>加载更早消费者资料</button>}
      {source?<div className="local-tag-source-detail"><strong>{source.name}</strong><p>已接收{source.accepted_count.value}条 · 来源保留核对{source.rejected_count.value}条 · 共同唯一键：{identity.map(id=>source.fields.find(f=>f.id===id)?.label||id).join('、')}</p><p>固定版本{source.version.sha256.slice(0,16)}。计数和时间按来源明确含义使用，标签不授予广告用途许可。</p></div>:<p>这里仅列标准化后的消费者版本。已有CSV先在资料区明确字段类型和唯一键。</p>}
      <details className="local-tag-sample"><summary>使用已有虚构订单派生的20个消费者样本</summary><p>复用60条虚构订单，统计样本记录、明确PAID状态和未知状态；未知语言保持空白。这些计数不表示终身购买或真实客户特征。</p><button className="button secondary" disabled={busy} onClick={()=>void perform(loadSample)}>保存虚构样本并标准化</button></details>
    </section>
    <section id="local-tag-rules" className="local-tag-rules"><div className="section-heading"><h2 ref={rulesHeading} tabIndex={-1}>标签规则</h2><span>{dirty?'草稿尚未保存':'当前草稿对应已保存版本'}</span></div>
      <div className="local-tag-rule-history"><label className="form-field">读取已保存规则<select disabled={busy} value={ruleId} onChange={e=>{if(e.target.value)void perform(()=>fetchRule(e.target.value,true));}}><option value="">选择固定规则版本</option>{saved&&!rules.some(r=>r.version.id===saved.version.id)&&<option value={saved.version.id}>{saved.name}</option>}{rules.map(r=><option key={r.version.id} value={r.version.id}>{r.name} · {r.tag_count}标签 · {r.version.sha256.slice(0,8)}</option>)}</select></label>{ruleCursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('rules'))}>加载更早规则</button>}<button className="button quiet" disabled={busy||!source} onClick={()=>void perform(async()=>sampleRules())}>载入样例规则</button></div>
      {undo&&<p className="local-tag-undo">先前规则草稿已暂存。<button className="button quiet" disabled={busy} onClick={()=>{setDraft(undo.draft);setSaved(undo.saved);setRuleId(undo.ruleId);setUndo(null);setConfirmed(false);}}>撤回规则载入</button></p>}
      <p>缺失字段值保留未知；取反也不会把未知改成命中。比较不会隐式修整标识、转换金额或猜测时区。</p>
      <LocalTagRuleEditor draft={draft} fields={source?.fields||[]} disabled={busy||!source} showErrors={attempted} onChange={edit}/>
      <div className="local-tag-actions"><button className="button secondary" disabled={busy||!source||!dirty} onClick={()=>void perform(save)}>保存规则固定版本</button>{saved&&dirty&&<button className="button quiet" disabled={busy} onClick={()=>{setUndo({draft:structuredClone(draft),saved,ruleId});setDraft(draftFromTagRule(saved));setConfirmed(false);}}>恢复这份已保存规则</button>}</div>
      {saved&&!dirty&&<p>规则版本{saved.version.sha256.slice(0,16)}已固定。</p>}
      <label className="local-tag-check"><input type="checkbox" checked={confirmed} disabled={busy||!source||dirty} onChange={e=>setConfirmed(e.target.checked)}/>已核对所选消费者版本和规则，仅使用允许本地保存的测试资料。</label>
      <button className="button primary" disabled={busy||!source||dirty||!confirmed} onClick={()=>void perform(calculate)}>{busy?'正在处理…':'计算并保存消费者标签'}</button>
      <p className="local-tag-draft">{storedOk?'当前空间草稿和固定结果选择已保留；确认不随刷新恢复。':'浏览器暂未保存草稿，当前内容仍保留；固定规则和结果可从历史恢复。'}</p>
    </section>
    {result&&<section className="local-tag-results"><h2 ref={resultHeading} tabIndex={-1}>固定消费者标签结果</h2><p>{result.snapshot.name} · {result.snapshot.version.sha256.slice(0,16)} · 第{result.page}页</p><p>处理{result.quality.processed}个消费者，其中{result.quality.unknown}个有未知标签；合并完全重复{result.quality.duplicates_ignored}条，身份问题保留核对{result.quality.rejected_record_count}条。</p><p>输入和规则固定于本次结果；阅读历史不替换当前规则草稿。按固定字段条件计算，仅用于本地分析试算。</p>
      <details className="local-tag-versions"><summary>查看版本依据</summary><p>规则 {result.quality.rule_version.sha256}</p>{result.quality.input_versions.map(v=><p key={v.id}>消费者输入 {v.sha256}</p>)}<p>规则执行版本 {result.quality.algorithm}</p></details>
      {result.quality.input_snapshots.some(s=>s.state==='partial')&&<p className="field-error">上游来源有部分结果或保留核对记录；本次结果不表示完整消费者覆盖。</p>}
      {!result.records.length&&<p>没有可计算的消费者身份。查看来源和身份核对记录后，修正资料并创建新版本。</p>}
      {result.records.map(record=>{const row=result.quality.rows.find(r=>r.record_id===record.record_id);return row&&<details className="local-tag-consumer" key={record.record_id}><summary><strong>{row.identity.join(' / ')}</strong><span>{row.tags.map(t=>t.label+'：'+tagTruth(t.value)).join('；')}</span></summary><p>来源{row.sources.length}份 · {row.sources.map(s=>s.source_version.sha256.slice(0,8)+' / '+s.source_position).join('；')}</p>{row.tags.map(t=><div className="local-tag-evidence" key={t.key}><h3>{t.label} · {tagTruth(t.value)}</h3><p>组间：{t.combine==='and'?'全部满足':'任一满足'}</p>{t.groups.map((g,gi)=><div key={gi}><strong>条件组{gi+1} · {g.combine==='and'?'全部':'任一'} · {tagTruth(g.value)}</strong>{g.conditions.map((c,ci)=><p key={ci}>{result.snapshot.fields.find(f=>f.id===c.condition.field)?.label||c.condition.field}：观察值{c.observed.state==='known'?tagValueText(c.observed.value):'未知'}；{tagOperatorName(c.condition.operator,c.observed.type)} {tagValueText(c.condition.value)}{c.condition.negated?'，取反':''} → {tagTruth(c.value)}。{c.reason}</p>)}</div>)}</div>)}</details>;})}
      <div className="local-tag-actions">{result.page>1&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>readResult(result.snapshot.version.id))}>返回第一页</button>}{result.cursor&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>pageResult(result.cursor))}>下一页消费者</button>}</div>
      {result.quality.rejected.length>0&&<details className="local-tag-rejected"><summary>身份核对记录（{result.quality.rejected_record_count}条来源）</summary>{result.quality.rejected.slice(0,rejectedLimit).map((r,i)=><div key={i}><strong>{r.identity?.join(' / ')||'身份缺失'}</strong><p>{r.reason}</p>{r.sources.map((s,j)=><p key={j}>{s.source_version.sha256.slice(0,12)} / {s.source_position}</p>)}</div>)}{result.quality.rejected.length>rejectedLimit&&<button className="button secondary" onClick={()=>setRejectedLimit(v=>v+20)}>继续查看身份记录</button>}</details>}
    </section>}
    <section className="local-tag-jobs"><h2>标签后台任务</h2>{jobs.length?jobs.map(job=><div className="local-tag-job" key={job.id}><div><strong>{new Date(job.created_at).toLocaleString()} · {job.id.slice(0,8)}</strong>{job.retry_of&&<p>关联重试 {job.retry_of.slice(0,8)}</p>}{job.problems.map((p,i)=><p className="field-error" key={i}>{p.detail}</p>)}</div><Status tone={job.state==='failed'?'attention':'neutral'}>{names[job.state]||job.state}</Status>{['queued','running'].includes(job.state)&&<button className="button secondary" disabled={!!controlling} onClick={()=>void control(job,'cancel')}>停止任务</button>}{['failed','cancelled'].includes(job.state)&&<button className="button secondary" disabled={busy||!!controlling} onClick={()=>void control(job,'retry')}>按原输入重试</button>}{job.state==='succeeded'&&<button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const value=await localRequest<{data:{tag_snapshot:Version}}>(base+'/jobs/'+job.id+'/result',session.token);await readResult(value.data.tag_snapshot.id,value.data.tag_snapshot);})}>查看固定标签</button>}</div>):<p>尚无标签任务，先核对来源并保存规则。</p>}{jobCursor&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>more('jobs'))}>加载更早标签任务</button>}</section>
  </>;
}
