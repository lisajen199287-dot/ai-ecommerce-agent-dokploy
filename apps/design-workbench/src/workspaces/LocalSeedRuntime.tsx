import {useEffect,useRef,useState} from 'react';
import {PageHeader} from '../components/Shared';
import {command,localRequest,mergePages,mergeJobPages,refreshLoadedJobs,type Session,type Page,type Job} from '../local-api';
import {verifiedArtifactBytes,type Artifact} from '../local-images';
import {restorePendingSubmission,pendingSubmission,sameDefinition,type PendingSubmission} from '../local-versioned';
import {freshSeedDraft,restoreSeedDraft,seedMappingDefinition,seedTextError,seedSample,seedInputKey,seedInputProblems,seedPending,seedJobName,seedRowReason,type SeedDraft,type SeedBase,type SeedMapping,type SeedSetup,type SeedJob,type SeedAttempt,type SeedReport,type SeedCollection,type SeedSummary} from '../local-seeds';
import '../local-tagging.css';
import './local-seeds.css';

const stored=(key:string)=>{try{return sessionStorage.getItem(key);}catch{return null;}};
const params=()=>new URLSearchParams(window.location.hash.split('?')[1]||'');
const remember=(key:string,value:unknown)=>{try{sessionStorage.setItem(key,JSON.stringify(value));return true;}catch{return false;}};
const short=(value:string)=>value.slice(0,12);
const invalid=(message:string)=>Object.assign(new Error(message),{status:422});
function cachedSession():Session|null{
  try{const s=JSON.parse(stored('aiec-local-session')||'null');return s&&typeof s.token==='string'&&Array.isArray(s.workspaces)&&s.workspaces.every((w:{id:string;name:string})=>typeof w.id==='string'&&typeof w.name==='string')?s:null;}catch{return null;}
}
function route(workspace:string,job=''){
  const query=new URLSearchParams({panel:'advanced',run:'local',workspace});if(job)query.set('job',job);
  history.replaceState(null,'','#/ads/lookalike?'+query);
}
export function LocalSeedRuntime(){
  const [session,setSession]=useState<Session|null>(cachedSession);
  const [workspace,setWorkspace]=useState(()=>{const wanted=params().get('workspace')||stored('aiec-local-workspace');return session?.workspaces.find(w=>w.id===wanted)?.id||session?.workspaces[0]?.id||'';});
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const requested=params().get('workspace');
  useEffect(()=>{if(requested&&session?.workspaces.some(w=>w.id===requested))setWorkspace(requested);},[requested,session?.token]);
  useEffect(()=>{if(session&&workspace){remember('aiec-local-session',session);try{sessionStorage.setItem('aiec-local-workspace',workspace);}catch{}}},[session,workspace]);
  const connect=async()=>{setBusy(true);setError('');try{const next=await localRequest<Session>('/local/session','',{method:'POST'});setSession(next);setWorkspace(next.workspaces.find(w=>w.id===workspace)?.id||next.workspaces[0].id);}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  return <div className="local-tag-runtime local-seed-runtime">
    <PageHeader title="种子人群上传" description="上传标识、核对解析，再存入指定知识库，供后续相似人群分析使用。" action={<button className="button secondary" disabled={busy} onClick={()=>void connect()}>{session?'重新连接':'连接本地运行'}</button>}/>
    {error&&<p role="alert">{error}</p>}
    {!session?<div className="empty-state"><h2>连接本机测试空间</h2><p>使用允许在本机分析的公开或虚构资料。种子标识可解析，不代表真实高价值、已成交或已获广告许可。</p></div>:<>
      <label className="form-field local-tag-space">经营空间<select value={workspace} disabled={busy} onChange={e=>{route(e.target.value);setWorkspace(e.target.value);}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
      {requested&&!session.workspaces.some(w=>w.id===requested)&&<p role="alert">指定空间不可访问，未载入该链接的资料。</p>}
      {workspace&&<SeedWorkspace key={workspace+':'+session.token} workspace={workspace} session={session} onBusy={setBusy}/>}
    </>}
  </div>;
}

function SeedWorkspace({workspace,session,onBusy}:{workspace:string;session:Session;onBusy:(busy:boolean)=>void}){
  const storage='aiec-local-seeds:'+workspace,base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace+'/seeds';
  const [draft,setDraft]=useState<SeedDraft>(()=>{const d=restoreSeedDraft(stored(storage));const job=params().get('workspace')===workspace?params().get('job'):null;if(job&&/^[a-f0-9-]{36}$/.test(job))d.jobId=job;return d;});
  const [setup,setSetup]=useState<SeedSetup|null>(null),[bases,setBases]=useState<SeedBase[]>([]),[baseCursor,setBaseCursor]=useState<string|null>(null),[kb,setKB]=useState<SeedBase|null>(null);
  const [mappings,setMappings]=useState<SeedMapping[]>([]),[mappingCursor,setMappingCursor]=useState<string|null>(null),[mapping,setMapping]=useState<SeedMapping|null>(null);
  const [jobs,setJobs]=useState<Job[]>([]),[jobCursor,setJobCursor]=useState<string|null>(null),[job,setJob]=useState<SeedJob|null>(null);
  const [attempt,setAttempt]=useState<SeedAttempt|null>(null),[report,setReport]=useState<SeedReport|null>(null),[collection,setCollection]=useState<SeedCollection|null>(null),[imports,setImports]=useState<SeedSummary[]>([]),[importCursor,setImportCursor]=useState<string|null>(null);
  const [ready,setReady]=useState(false),[blocked,setBlocked]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[saved,setSaved]=useState(true);
  const [confirmation,setConfirmation]=useState(''),[attempted,setAttempted]=useState(false),[rowFilter,setRowFilter]=useState('all'),[rowPage,setRowPage]=useState(1);
  const [file,setFile]=useState<File|null>(null),[baseTried,setBaseTried]=useState(false),[mapTried,setMapTried]=useState(false);
  const polling=useRef<Promise<void>|null>(null);
  const alive=useRef(true),working=useRef(false),draftRef=useRef(draft),jobsRef=useRef(jobs),jobRef=useRef(job),pending=useRef<PendingSubmission|null>(restorePendingSubmission(stored(storage+':submission'))),uploadPending=useRef<PendingSubmission|null>(restorePendingSubmission(stored(storage+':upload')));
  const kbRef=useRef(kb);kbRef.current=kb;
  const errorHeading=useRef<HTMLHeadingElement>(null),detailHeading=useRef<HTMLHeadingElement>(null);
  draftRef.current=draft;jobsRef.current=jobs;jobRef.current=job;
  const key=seedInputKey(draft.artifact,kb,mapping,setup),problems=attempted?seedInputProblems(draft.artifact,kb,mapping,setup,confirmation):{};
  let mappingProblem='';try{seedMappingDefinition(draft.columns);}catch(e){mappingProblem=(e as Error).message;}
  useEffect(()=>{if(error)errorHeading.current?.focus();},[error]);
  useEffect(()=>{const bytes=new TextEncoder().encode(draft.text).byteLength;if(bytes>1048576||/[\0\uD800-\uDFFF]/u.test(draft.text)){setSaved(false);return;}setSaved(remember(storage,draft));},[draft,storage]);
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;onBusy(false);};},[onBusy]);
  const edit=(patch:Partial<SeedDraft>)=>{const value={...draftRef.current,...patch};draftRef.current=value;setDraft(value);if(['artifact','kbId','mappingId'].some(k=>k in patch))setConfirmation('');setError('');};
  const failure=(e:unknown,protect=true)=>{
    const issue=e as Error&{status?:number};setError(issue.message||'本次操作未完成。');setConfirmation('');
    if(protect){
      setReport(null);setCollection(null);setAttempt(null);setJob(null);jobRef.current=null;
      const cleared={...draftRef.current,jobId:'',seedId:''};draftRef.current=cleared;setDraft(cleared);route(workspace);
      if(!issue.status||[401,403,404,409].includes(issue.status)){setReady(false);setBlocked(true);setJobs([]);setBases([]);setMappings([]);setKB(null);setMapping(null);}
    }
  };
  const perform=async(action:()=>Promise<void>,protect=true)=>{
    if(working.current)return;working.current=true;setBusy(true);onBusy(true);setError('');
    try{if(polling.current)await polling.current;if(alive.current)await action();}catch(e){if(alive.current)failure(e,protect);}finally{working.current=false;if(alive.current){setBusy(false);onBusy(false);}}
  };
  const readMapping=async(id:string)=>{const v=await localRequest<{definition:SeedMapping}>('/local/workspaces/'+workspace+'/business-policy-versions/'+encodeURIComponent(id)+'?purpose=analytics',session.token);if(v.definition.definition.kind!=='field_mapping'||v.definition.definition.dataset_kind!=='consumer')throw new Error('请选择消费者资料的字段映射。');return v.definition;};
  const mappingPage=async(cursor:string|null=null)=>{
    const p=await localRequest<Page<{latest_definition_version:{id:string}}>>(base+'/business-policies?purpose=analytics&kind=field_mapping&limit=20'+(cursor?'&cursor='+encodeURIComponent(cursor):''),session.token);
    const values=await Promise.all(p.items.map(async item=>{const v=await localRequest<{definition:SeedMapping}>('/local/workspaces/'+workspace+'/business-policy-versions/'+item.latest_definition_version.id+'?purpose=analytics',session.token);return v.definition;}));
    return {items:values.filter(v=>v.definition.dataset_kind==='consumer'),cursor:p.page.next_cursor};
  };
  const loadImports=async(current:SeedBase,cursor:string|null=null)=>{
    const p=await localRequest<Page<SeedSummary>&{unavailable_history:boolean}>(local+'/knowledge-bases/'+current.version.id+'/imports?limit=20'+(cursor?'&cursor='+encodeURIComponent(cursor):''),session.token);
    if(alive.current){setImports(old=>cursor?mergePages(old,p.items,x=>x.version.id):p.items);setImportCursor(p.page.next_cursor);if(p.unavailable_history)setNotice('部分历史种子依据当前不可读取，未展示其内容；已保存记录没有删除。');}
  };
  const loadDetail=async(current:SeedJob,focus=false)=>{
    let nextAttempt:SeedAttempt|null=null;
    try{nextAttempt=await localRequest<SeedAttempt>(local+'/attempts/'+current.id,session.token);}catch(e){if((e as {status?:number}).status!==404)throw e;}
    let nextReport:SeedReport|null=null,nextCollection:SeedCollection|null=null;
    if(nextAttempt?.report){const bytes=await verifiedArtifactBytes(workspace,session.token,nextAttempt.report);nextReport=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));}
    if(current.state==='succeeded'){
      const result=await localRequest<{data:{seed_version:{id:string}}}>(base+'/jobs/'+current.id+'/result',session.token);
      nextCollection=await localRequest<SeedCollection>(local+'/versions/'+result.data.seed_version.id,session.token);
    }
    if(!alive.current)return;
    setJob(current);jobRef.current=current;setAttempt(nextAttempt);setReport(nextReport);setCollection(nextCollection);setRowPage(1);setRowFilter('all');
    edit({jobId:current.id,seedId:nextCollection?.version.id||''});route(workspace,current.id);
    if(focus)requestAnimationFrame(()=>detailHeading.current?.focus());
  };
  const refreshJobs=async()=>{
    const p=await localRequest<Page<Job>>(local+'/jobs?limit=20',session.token);
    const merged=await refreshLoadedJobs(local+'/jobs',session.token,jobsRef.current,p.items);
    if(!alive.current)return;setJobs(merged);setJobCursor(p.page.next_cursor);
    if(jobRef.current){
      const selected=await localRequest<SeedJob>(base+'/jobs/'+jobRef.current.id,session.token);
      if(selected.revision!==jobRef.current?.revision){await loadDetail(selected);if(kbRef.current&&selected.state==='succeeded')await loadImports(kbRef.current);}
    }
  };
  const refresh=async()=>{
    setConfirmation('');
    const [s,b,m,j]=await Promise.all([localRequest<SeedSetup>(local+'/setup',session.token),localRequest<Page<SeedBase>>(local+'/knowledge-bases?limit=20',session.token),mappingPage(),localRequest<Page<Job>>(local+'/jobs?limit=20',session.token)]);
    const d=draftRef.current;
    let selectedBase=b.items.find(v=>v.version.id===d.kbId)||null,selectedMap=m.items.find(v=>v.version.id===d.mappingId)||null;
    if(d.kbId&&!selectedBase)selectedBase=await localRequest<SeedBase>(local+'/knowledge-bases/'+encodeURIComponent(d.kbId),session.token);
    if(d.mappingId&&!selectedMap)selectedMap=await readMapping(d.mappingId);
    if(d.artifact){const actual=await localRequest<Artifact>(base+'/artifacts/'+d.artifact.version.id,session.token);if(!sameDefinition(actual,d.artifact))throw Object.assign(new Error('先前附件的固定记录已改变，请清空当前选择后重新上传。'),{status:409});}
    if(!alive.current)return;
    setSetup(s);setBases(selectedBase?mergePages(b.items,[selectedBase],x=>x.version.id):b.items);setBaseCursor(b.page.next_cursor);setKB(selectedBase);setMappings(selectedMap?mergePages(m.items,[selectedMap],x=>x.version.id):m.items);setMappingCursor(m.cursor);setMapping(selectedMap);setJobs(j.items);setJobCursor(j.page.next_cursor);setReady(true);setBlocked(false);
    if(selectedBase)await loadImports(selectedBase);
    if(d.jobId)await loadDetail(await localRequest<SeedJob>(base+'/jobs/'+encodeURIComponent(d.jobId),session.token));
  };
  useEffect(()=>{void perform(refresh);},[]);
  const hasActive=jobs.some(j=>['queued','running'].includes(j.state));
  useEffect(()=>{
    if((!hasActive&&!job)||!ready)return;
    const timer=setInterval(()=>{
      if(working.current||polling.current)return;
      const request=refreshJobs();polling.current=request;
      void request.catch(e=>{if(alive.current)failure(e);}).finally(()=>{if(polling.current===request)polling.current=null;});
    },2000);
    return()=>clearInterval(timer);
  },[hasActive,ready,job?.id]);
  const chooseBase=async(id:string)=>{
    edit({kbId:id});setKB(null);setImports([]);setImportCursor(null);if(!id)return;
    const value=bases.find(b=>b.version.id===id)||await localRequest<SeedBase>(local+'/knowledge-bases/'+id,session.token);
    if(alive.current){setKB(value);await loadImports(value);}
  };
  const chooseMapping=async(id:string)=>{edit({mappingId:id});setMapping(null);if(id){const value=mappings.find(m=>m.version.id===id)||await readMapping(id);if(alive.current)setMapping(value);}};
  const createMapping=async()=>{
    setMapTried(true);const definition=seedMappingDefinition(draftRef.current.columns);
    const value=await command<{definition:SeedMapping}>(base+'/business-policies',session.token,{name:(draftRef.current.name||'种子')+' / 标识映射',purpose:'analytics',definition});
    if(!alive.current)return;setMappings(old=>mergePages([value.definition],old,x=>x.version.id));setMapping(value.definition);edit({mappingId:value.definition.version.id});setMapTried(false);setNotice('字段映射版本已保存，请核对目标知识库。');
  };
  const createBase=async()=>{
    setBaseTried(true);const d=draftRef.current;if(!mapping||!d.name.trim()||!d.namespace.trim())throw new Error('先选择映射，并填写知识库名称和消费者标识空间。');
    const value=await command<SeedBase>(local+'/knowledge-bases',session.token,{name:d.name,consumer_namespace:d.namespace,identity_fields:mapping.definition.identity_fields,usage_policy_ref:setup!.usage_policy_ref});
    if(!alive.current)return;setBases(old=>mergePages([value],old,x=>x.version.id));setKB(value);edit({kbId:value.version.id});setImports([]);setImportCursor(null);setBaseTried(false);setNotice('种子知识库已建立；当前尚未导入种子。');
  };
  const upload=async()=>{
    const d=draftRef.current;let bytes:Uint8Array<ArrayBuffer>,filename:string;
    if(d.method==='file'){if(!file)throw invalid('先选择UTF-8 CSV文件；浏览器不会在刷新后重新选择本机文件。');if(file.size>1048576)throw invalid('CSV超过1MiB，未截断上传。');bytes=new Uint8Array(await file.arrayBuffer());filename=file.name;}
    else{const issue=seedTextError(d.text);if(issue)throw invalid(issue);bytes=new TextEncoder().encode(d.text);filename='seed-identifiers.csv';}
    const hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(v=>v.toString(16).padStart(2,'0')).join('');
    const submit=pendingSubmission(uploadPending.current,hash,crypto.randomUUID());uploadPending.current=submit;remember(storage+':upload',submit);
    const form=new FormData();form.append('purpose','seed');form.append('file',new Blob([bytes],{type:'text/csv'}),filename);
    const artifact=await localRequest<Artifact>(base+'/artifacts',session.token,{method:'POST',headers:{'Idempotency-Key':submit.key},body:form});
    if(artifact.version.sha256!==hash||artifact.byte_length!==bytes.byteLength)throw new Error('上传回执与完整文件字节不同，未采用该附件。');
    if(!alive.current)return;uploadPending.current=null;remember(storage+':upload',null);edit({artifact,filename});setNotice('完整CSV已保存在当前空间，请核对知识库与映射后导入。');
  };
  const submit=async()=>{
    setAttempted(true);if(Object.keys(seedInputProblems(draft.artifact,kb,mapping,setup,confirmation)).length)throw invalid('先补齐并核对当前导入信息。');
    const payload={file:draft.artifact,knowledge_base_version:kb!.version,mapping_version:mapping!.version,usage_policy_ref:setup!.usage_policy_ref,processing_version:setup!.processing_version,calculation_mode:'evaluation',purpose:'analytics'};
    const request=seedPending(pending.current,payload,crypto.randomUUID());pending.current=request;remember(storage+':submission',request);
    const value=await command<SeedJob>(base+'/seed-imports',session.token,payload,'POST',request.key);
    if(!alive.current)return;pending.current=null;remember(storage+':submission',null);setAttempted(false);setJobs(old=>mergeJobPages([value],old));setJob(value);jobRef.current=value;setAttempt(null);setReport(null);setCollection(null);edit({jobId:value.id,seedId:''});route(workspace,value.id);setNotice('导入任务已提交，后台将核对完整文件；此时尚未保存种子集合。');
  };
  const control=async(current:Job,action:'cancel'|'retry')=>{
    const value=await command<SeedJob|{observed_state:string}>(base+'/jobs/'+current.id+':'+action,session.token,{expected_revision:current.revision});
    if(!alive.current)return;
    if(action==='retry'&&'id' in value){setJobs(old=>mergeJobPages([value],old));setJob(value);jobRef.current=value;edit({jobId:value.id,seedId:''});setReport(null);setCollection(null);setAttempt(null);route(workspace,value.id);}
    await refreshJobs();setNotice(action==='cancel'?'停止请求已记录，请以后台最终状态为准。':'已创建新的重试任务，原失败记录保留。');
  };
  const download=async(artifact:Artifact,name:string)=>{
    const bytes=await verifiedArtifactBytes(workspace,session.token,artifact);if(!alive.current)return;
    const url=URL.createObjectURL(new Blob([bytes],{type:artifact.media_type}));const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);setNotice('已核对附件字节及摘要，并请求浏览器下载。');
  };
  const clearDraft=()=>{const next=freshSeedDraft();draftRef.current=next;setDraft(next);setFile(null);setKB(null);setMapping(null);setJob(null);jobRef.current=null;setReport(null);setCollection(null);setAttempt(null);setImports([]);setConfirmation('');pending.current=null;uploadPending.current=null;remember(storage+':submission',null);remember(storage+':upload',null);route(workspace);void perform(refresh);};
  const focusField=(id:string)=>{document.getElementById(id)?.focus();document.getElementById(id)?.scrollIntoView({block:'center'});};
  const filtered=report?report.rows.filter(r=>rowFilter==='all'||r.disposition===rowFilter):[],pageRows=filtered.slice((rowPage-1)*20,rowPage*20);
  return <>
    {error&&<div className="inline-notice seed-error" role="alert"><h2 tabIndex={-1} ref={errorHeading}>本次操作尚未完成</h2><p>{error}</p>{Object.keys(problems).length>0&&<ul>{Object.entries(problems).map(([name,message])=><li key={name}><a href={'#seed-'+name} onClick={e=>{e.preventDefault();focusField('seed-'+name);}}>{message}</a></li>)}</ul>}</div>}
    {notice&&<p role="status">{notice}</p>}
    {!ready?<section className="empty-state"><h2>{blocked?'当前资料已隐藏':'读取当前空间配置'}</h2><p>{blocked?'当前身份或来源不可访问。恢复许可后重新核对，或清空此浏览器的选择后准备其他允许的资料。':'核对用途依据、知识库与字段映射后再显示当前资料。'}</p><div className="local-tag-actions"><button className="button secondary" disabled={busy} onClick={()=>void perform(refresh)}>重新核对</button><button className="button quiet" disabled={busy} onClick={clearDraft}>清空浏览器选择并重新准备</button></div></section>:<>
      <div className="seed-layout" id="seed-editor">
        <section className="seed-panel">
          <div className="section-heading"><h2>1. 知识库与标识映射</h2><span>固定输入版本</span></div>
          <label className="form-field" htmlFor="seed-mapping">消费者字段映射<select id="seed-mapping" disabled={busy} value={draft.mappingId} aria-invalid={!!problems.mapping||undefined} aria-describedby={problems.mapping?'seed-mapping-error':undefined} onChange={e=>{const id=e.target.value;void perform(()=>chooseMapping(id));}}><option value="">选择消费者标识映射</option>{mappings.map(m=><option key={m.version.id} value={m.version.id}>{m.name} · {short(m.version.sha256)}</option>)}</select>{problems.mapping&&<span className="field-error" id="seed-mapping-error">{problems.mapping}</span>}</label>
          {mappingCursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const p=await mappingPage(mappingCursor);if(alive.current){setMappings(old=>mergePages(old,p.items,x=>x.version.id));setMappingCursor(p.cursor);}})}>加载更早映射</button>}
          {mapping&&<p className="seed-basis">身份字段按顺序：{mapping.definition.identity_fields.join(' / ')}。只采用这些身份列，其他列保留在原文件中。</p>}
          <details className="seed-config" open={!mappings.length||mapTried||undefined}><summary>新建可复用的标识映射</summary><p>填写CSV列名与对应身份字段。标识保持文字，不转换为数字。</p>{draft.columns.map((c,i)=><div className="seed-column" key={i}><label className="form-field">来源列{i+1}<input value={c.source} disabled={busy} maxLength={200} aria-invalid={mapTried&&!!mappingProblem||undefined} aria-describedby={mapTried&&mappingProblem?'seed-column-error':undefined} onChange={e=>edit({columns:draft.columns.map((v,j)=>j===i?{...v,source:e.target.value}:v)})}/></label><label className="form-field">身份字段{i+1}<input value={c.target} disabled={busy} maxLength={100} aria-invalid={mapTried&&!!mappingProblem||undefined} aria-describedby={mapTried&&mappingProblem?'seed-column-error':undefined} onChange={e=>edit({columns:draft.columns.map((v,j)=>j===i?{...v,target:e.target.value}:v)})}/></label>{draft.columns.length>1&&<button className="button quiet" disabled={busy} onClick={()=>edit({columns:draft.columns.filter((_,j)=>j!==i)})}>移除第{i+1}列</button>}</div>)}{mapTried&&mappingProblem&&<p className="field-error" id="seed-column-error">{mappingProblem}</p>}<div className="local-tag-actions"><button className="button secondary" disabled={busy||draft.columns.length>=40} onClick={()=>edit({columns:[...draft.columns,{source:'',target:''}]})}>增加身份列</button><button className="button secondary" disabled={busy} onClick={()=>void perform(createMapping,false)}>保存字段映射版本</button></div></details>
          <label className="form-field" htmlFor="seed-kb">目标种子知识库<select id="seed-kb" disabled={busy} value={draft.kbId} aria-invalid={!!problems.kb||undefined} aria-describedby={problems.kb?'seed-kb-error':undefined} onChange={e=>{const id=e.target.value;void perform(()=>chooseBase(id));}}><option value="">选择固定知识库</option>{bases.map(b=><option key={b.version.id} value={b.version.id}>{b.name} · {b.consumer_namespace}</option>)}</select>{problems.kb&&<span className="field-error" id="seed-kb-error">{problems.kb}</span>}</label>
          {baseCursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const p=await localRequest<Page<SeedBase>>(local+'/knowledge-bases?limit=20&cursor='+encodeURIComponent(baseCursor),session.token);if(alive.current){setBases(old=>mergePages(old,p.items,x=>x.version.id));setBaseCursor(p.page.next_cursor);}})}>加载更早知识库</button>}
          {kb&&<div className="seed-basis"><strong>{kb.name}</strong><p>标识空间 {kb.consumer_namespace}；身份字段 {kb.identity_fields.join(' / ')}。</p><p>固定版本 {short(kb.version.sha256)}。标识空间用于区分不同来源中的同名标识，不确认真实消费者身份。</p></div>}
          <details className="seed-config" open={!bases.length||baseTried||undefined}><summary>新建种子知识库</summary><label className="form-field">知识库名称<input value={draft.name} disabled={busy} maxLength={100} aria-invalid={baseTried&&!draft.name.trim()||undefined} aria-describedby={baseTried&&!draft.name.trim()?'seed-name-error':undefined} onChange={e=>edit({name:e.target.value})}/>{baseTried&&!draft.name.trim()&&<span className="field-error" id="seed-name-error">填写知识库名称。</span>}</label><label className="form-field">消费者标识空间<input value={draft.namespace} disabled={busy} maxLength={100} aria-invalid={baseTried&&!draft.namespace.trim()||undefined} aria-describedby="seed-namespace-help" onChange={e=>edit({namespace:e.target.value})}/><span id="seed-namespace-help">{baseTried&&!draft.namespace.trim()?'填写标识所属的来源范围。':'例如 fictional-customers；后续比较须使用同一标识空间。'}</span></label><p>知识库身份字段采用当前选中的消费者映射，保存后保持固定。</p><button className="button secondary" disabled={busy} onClick={()=>void perform(createBase,false)}>建立并选择此知识库</button></details>
        </section>
        <section className="seed-panel">
          <div className="section-heading"><h2>2. 上传并提交</h2><span>UTF-8 CSV · 最多1MiB / 500条</span></div>
          <p>仅使用已获允许在本机分析的公开或虚构资料。上传文件会保存在当前测试空间，原始字节和解析记录可追溯。</p>
          <div className="local-tag-actions" role="group" aria-label="种子CSV输入方式">{(['file','paste'] as const).map(method=><button className="button secondary" key={method} disabled={busy} aria-pressed={draft.method===method} onClick={()=>{edit({method,artifact:null,filename:''});setFile(null);}}>{method==='file'?'选择CSV文件':'粘贴CSV文字'}</button>)}</div>
          {draft.method==='file'?<label className="form-field" htmlFor="seed-file">种子CSV文件<input id="seed-file" type="file" accept=".csv,text/csv" disabled={busy} aria-invalid={!!problems.file||undefined} aria-describedby={problems.file?'seed-file-error seed-file-help':'seed-file-help'} onChange={e=>{const next=e.target.files?.[0]||null;setFile(next);edit({artifact:null,filename:next?.name||''});}}/><span id="seed-file-help">未上传的文件选择不随刷新保留；已上传版本可继续核对。</span></label>:<label className="form-field" htmlFor="seed-file">种子CSV文字<textarea id="seed-file" rows={8} value={draft.text} disabled={busy} spellCheck={false} aria-invalid={!!problems.file||undefined} aria-describedby={problems.file?'seed-file-error seed-csv-help':'seed-csv-help'} onChange={e=>edit({text:e.target.value,artifact:null,filename:''})}/><span id="seed-csv-help">首行为表头；复合身份列按所选映射和知识库的顺序处理。原始标识和两端空白会记入账本。</span></label>}
          {problems.file&&<p className="field-error" id="seed-file-error">{problems.file}</p>}
          <div className="local-tag-actions"><button className="button secondary" disabled={busy} onClick={()=>void perform(upload)}>上传当前CSV</button><button className="button quiet" disabled={busy} onClick={()=>{edit({method:'paste',text:seedSample,filename:'',artifact:null,columns:freshSeedDraft().columns,mappingId:'',kbId:''});setMapping(null);setKB(null);setFile(null);setNotice('已载入虚构标识样例，请保存对应映射、选择知识库并上传。');}}>载入虚构CSV</button></div>
          {draft.artifact&&<div className="seed-basis"><strong>{draft.filename||'已上传CSV'}</strong><p>{draft.artifact.byte_length}字节 · {short(draft.artifact.version.sha256)}。文件来源仍待核验，未提升为真实业务或广告许可。</p><button className="button quiet" disabled={busy} onClick={()=>void perform(()=>download(draft.artifact!,draft.filename||'seed-input.csv'))}>核对并下载原CSV</button></div>}
          <label className="local-tag-check" htmlFor="seed-confirmation"><input id="seed-confirmation" type="checkbox" checked={!!key&&confirmation===key} disabled={busy||!key} aria-invalid={!!problems.confirmation||undefined} aria-describedby={problems.confirmation?'seed-confirmation-error':'seed-purpose-help'} onChange={e=>setConfirmation(e.target.checked?key:'')}/>已核对当前文件、知识库、标识空间、字段映射及允许本机分析的用途。</label>
          {problems.confirmation&&<p className="field-error" id="seed-confirmation-error">{problems.confirmation}</p>}
          <p id="seed-purpose-help">有效条数仅表示技术解析结果。高价值、成交及广告用途均未核验；相似扩展尚待后续能力接入。</p>
          {pending.current&&<p className="field-error">前次提交回执尚未取得。可用相同输入获取同一回执，或在任务记录中核对，避免重复新建。</p>}
          <button className="button primary" disabled={busy} onClick={()=>void perform(submit)}>{busy?'正在处理…':'解析并存入指定知识库'}</button>
          <p className="seed-note">{saved?'当前空间草稿与选择已保留，执行确认不会随刷新恢复。':'当前输入未能保存到浏览器草稿，本页输入仍保留；后台版本不受影响。'}</p>
        </section>
      </div>
      <section className="seed-panel">
        <div className="section-heading"><h2 tabIndex={-1} ref={detailHeading}>选中任务的固定记录</h2><button className="button secondary" disabled={busy} onClick={()=>void perform(refreshJobs)}>刷新任务状态</button></div>
        {!job?<p>提交导入或打开历史任务后，可核对处理状态、逐行账本和保存的种子版本。</p>:<>
          <p><strong>{seedJobName(job.state)}</strong> · 任务 {short(job.id)}。{job.cancel_requested?'已收到停止请求。':''}</p>
          {job.problems.map((p,i)=><p className="field-error" key={i}>{p.detail}</p>)}
          {['queued','running'].includes(job.state)&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>control(job,'cancel'))}>请求停止此任务</button>}
          {['failed','cancelled'].includes(job.state)&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>control(job,'retry'))}>以原输入创建重试任务</button>}
          {collection&&<div className="seed-basis"><strong>种子版本 {short(collection.version.sha256)}</strong><p>已保存{collection.valid}个技术有效标识；标识空间 {collection.consumer_namespace}，目标知识库 {short(collection.knowledge_base_version.sha256)}。</p><p>此为该任务固定输入的历史版本，当前编辑区变化不会改写它。广告准入：待核验。</p><button className="button quiet" disabled={busy} onClick={()=>void perform(()=>download(collection.file,'seed-original-'+short(collection.version.id)+'.csv'))}>下载该版本原始文件</button></div>}
          {!report?<p>{attempt?'尚无完整解析账本；原文件及任务仍保留。':'任务尚未开始或没有形成处理账本。'}</p>:<>
            <div className="seed-metrics"><div><span>输入记录</span><strong>{report.input_count}</strong></div><div><span>技术有效</span><strong>{report.valid}</strong></div><div><span>重复</span><strong>{report.duplicates}</strong></div><div><span>错误</span><strong>{report.rejected}</strong></div></div>
            {job.state!=='succeeded'&&<p className="field-error">这些是本次处理记录，未保存为可用种子集合；请结合失败原因核对。</p>}
            <div className="local-tag-actions" role="group" aria-label="解析账本范围">{(['all','valid','duplicate','rejected'] as const).map(value=><button className="button secondary" disabled={busy} key={value} aria-pressed={rowFilter===value} onClick={()=>{setRowFilter(value);setRowPage(1);}}>{{all:'全部记录',valid:'技术有效',duplicate:'重复记录',rejected:'错误记录'}[value]}</button>)}</div>
            <p>第{rowPage}页，每页最多20条；当前范围{filtered.length}条。</p>
            {!pageRows.length&&<p>当前范围没有记录。</p>}
            <div className="seed-ledger">{pageRows.map(row=><details key={row.number}><summary><strong>记录{row.number}</strong><span>{{valid:'技术有效',duplicate:'重复',rejected:'错误'}[row.disposition]} · {seedRowReason(row.reason)}</span></summary><p>原文件物理行{row.line_start}{row.line_end!==row.line_start?'—'+row.line_end:''}；原始文件保留完整内容。</p>{report.identity_fields.map((field,i)=><div className="seed-identity" key={field}><span>{field}</span><code>{JSON.stringify(row.raw_identity[i]??null)}</code><span>解析后：{row.identity?JSON.stringify(row.identity[i]):'未采用'}</span></div>)}{row.duplicate_of!==null&&<p>与记录{row.duplicate_of}的完整身份元组相同，未重复计入。</p>}</details>)}</div>
            <div className="local-tag-actions"><button className="button secondary" disabled={busy||rowPage===1} onClick={()=>setRowPage(p=>p-1)}>上一页记录</button><button className="button secondary" disabled={busy||rowPage*20>=filtered.length} onClick={()=>setRowPage(p=>p+1)}>下一页记录</button>{attempt?.report&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>download(attempt.report!,'seed-validation-'+short(job.id)+'.json'))}>下载固定解析账本</button>}</div>
          </>}
        </>}
      </section>
      <div className="seed-layout seed-history">
        <section className="seed-panel"><div className="section-heading"><h2>导入任务</h2><button className="button quiet" disabled={busy} onClick={()=>void perform(refreshJobs)}>刷新</button></div>{!jobs.length&&<p>当前空间尚无种子导入任务。</p>}{jobs.map(j=><article key={j.id}><strong>{seedJobName(j.state)}</strong><p>{j.created_at} · {short(j.id)}{j.retry_of?' · 重试任务':''}</p><button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>loadDetail(await localRequest<SeedJob>(base+'/jobs/'+j.id,session.token),true))}>核对此任务</button></article>)}{jobCursor&&<button className="button secondary" disabled={busy} onClick={()=>void perform(async()=>{const p=await localRequest<Page<Job>>(local+'/jobs?limit=20&cursor='+encodeURIComponent(jobCursor),session.token);if(alive.current){setJobs(old=>mergeJobPages(old,p.items));setJobCursor(p.page.next_cursor);}})}>加载更早任务</button>}</section>
        <section className="seed-panel"><div className="section-heading"><h2>所选知识库的种子版本</h2>{kb&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>loadImports(kb))}>刷新</button>}</div>{!kb?<p>先选择目标知识库，再查看其固定种子集合。</p>:!imports.length?<p>{kb.name} 尚无成功导入的种子集合。</p>:imports.map(s=><article key={s.version.id}><strong>{s.valid}个技术有效标识</strong><p>{s.created_at} · {short(s.version.sha256)}</p><p>重复{s.duplicates}条，错误{s.rejected}条；广告用途仍待核验。</p><button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const v=await localRequest<SeedCollection>(local+'/versions/'+s.version.id,session.token);const actual=await localRequest<SeedJob>(base+'/jobs/'+v.job_id,session.token);if(actual.output_version?.id!==v.version.id)throw new Error('种子版本与原任务的固定结果不一致，未显示该内容。');await loadDetail(actual,true);})}>查看固定种子版本</button></article>)}{kb&&importCursor&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>loadImports(kb,importCursor))}>加载更早种子版本</button>}</section>
      </div>
    </>}
  </>;
}
