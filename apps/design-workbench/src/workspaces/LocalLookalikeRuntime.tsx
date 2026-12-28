import {useEffect,useRef,useState} from 'react';
import {PageHeader} from '../components/Shared';
import {command,localRequest,mergePages,mergeJobPages,refreshLoadedJobs,type Session,type Page,type Job} from '../local-api';
import {verifiedArtifactBytes,type Artifact} from '../local-images';
import {restorePendingSubmission,definitionSubmission,sameDefinition,type PendingSubmission} from '../local-versioned';
import {type SeedBase,type SeedCollection,type SeedSummary} from '../local-seeds';
import {freshLookDraft,restoreLookDraft,commonLookFields,lookFeaturePayload,lookInputKey,lookProblems,featureType,lookScore,lookValue,lookDisposition,type LookDraft,type LookSource,type LookFeature,type LookAlgorithm,type LookSetup,type LookJob,type LookAttempt,type LookReport,type LookResult,type LookSummary} from '../local-lookalike';
import '../local-tagging.css';
import './local-seeds.css';
import './local-lookalike.css';

const stored=(key:string)=>{try{return sessionStorage.getItem(key);}catch{return null;}};
const remember=(key:string,value:unknown)=>{try{sessionStorage.setItem(key,JSON.stringify(value));return true;}catch{return false;}};
const params=()=>new URLSearchParams(window.location.hash.split('?')[1]||'');
const short=(s:string)=>s.slice(0,12);
const status=(s:string)=>({queued:'等待比较',running:'正在比较',succeeded:'扩展包已保存',failed:'本次扩展失败',cancelled:'已停止，未发布扩展包'} as Record<string,string>)[s]||'状态待核对';
const invalid=(s:string)=>Object.assign(new Error(s),{status:422});
function cachedSession():Session|null{try{const s=JSON.parse(stored('aiec-local-session')||'null');return s&&typeof s.token==='string'&&Array.isArray(s.workspaces)&&s.workspaces.every((w:{id:string;name:string})=>typeof w.id==='string'&&typeof w.name==='string')?s:null;}catch{return null;}}
function route(workspace:string,job=''){const query=new URLSearchParams({panel:'advanced',run:'expand',workspace});if(job)query.set('job',job);history.replaceState(null,'','#/ads/lookalike?'+query);}

export function LocalLookalikeRuntime(){
 const [session,setSession]=useState<Session|null>(cachedSession);
 const [workspace,setWorkspace]=useState(()=>{const wanted=params().get('workspace')||stored('aiec-local-workspace');return session?.workspaces.find(w=>w.id===wanted)?.id||session?.workspaces[0]?.id||'';});
 const [busy,setBusy]=useState(false),[error,setError]=useState('');const requested=params().get('workspace');
 useEffect(()=>{if(requested&&session?.workspaces.some(w=>w.id===requested))setWorkspace(requested);},[requested,session?.token]);
 useEffect(()=>{if(session&&workspace){remember('aiec-local-session',session);try{sessionStorage.setItem('aiec-local-workspace',workspace);}catch{}}},[session,workspace]);
 const connect=async()=>{setBusy(true);setError('');try{const s=await localRequest<Session>('/local/session','',{method:'POST'});setSession(s);setWorkspace(s.workspaces.find(w=>w.id===workspace)?.id||s.workspaces[0].id);}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
 return <div className="local-tag-runtime local-seed-runtime local-look-runtime">
  <PageHeader title="相似人群扩展" description="从固定种子和画像中比较相似特征，核对候选排除依据，下载本机分析扩展包。" action={<button className="button secondary" disabled={busy} onClick={()=>void connect()}>{session?'重新连接':'连接本地运行'}</button>}/>
  {error&&<p role="alert">{error}</p>}
  {!session?<div className="empty-state"><h2>连接本机测试空间</h2><p>先准备种子知识库和观察画像，再固定比较口径。仅使用已获允许在本机分析的公开或虚构资料。</p></div>:<>
   <label className="form-field local-tag-space">经营空间<select value={workspace} disabled={busy} onChange={e=>{route(e.target.value);setWorkspace(e.target.value);}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>
   {requested&&!session.workspaces.some(w=>w.id===requested)&&<p role="alert">指定空间不可访问，未载入该链接的资料。</p>}
   {workspace&&<LookWorkspace key={workspace+':'+session.token} workspace={workspace} session={session} onBusy={setBusy}/>}
  </>}
 </div>;
}

function LookWorkspace({workspace,session,onBusy}:{workspace:string;session:Session;onBusy:(v:boolean)=>void}){
 const storage='aiec-local-lookalike:'+workspace,base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace+'/lookalikes',seeds='/local/workspaces/'+workspace+'/seeds';
 const [draft,setDraft]=useState<LookDraft>(()=>{const d=restoreLookDraft(stored(storage));const j=params().get('workspace')===workspace?params().get('job'):null;if(j&&/^[a-f0-9-]{36}$/.test(j))d.jobId=j;return d;});
 const [setup,setSetup]=useState<LookSetup|null>(null),[bases,setBases]=useState<SeedBase[]>([]),[kb,setKB]=useState<SeedBase|null>(null),[imports,setImports]=useState<SeedSummary[]>([]),[seed,setSeed]=useState<SeedCollection|null>(null);
 const [sources,setSources]=useState<LookSource[]>([]),[sourceA,setSourceA]=useState<LookSource|null>(null),[sourceB,setSourceB]=useState<LookSource|null>(null);
 const [features,setFeatures]=useState<LookFeature[]>([]),[feature,setFeature]=useState<LookFeature|null>(null),[algorithms,setAlgorithms]=useState<LookAlgorithm[]>([]),[algorithm,setAlgorithm]=useState<LookAlgorithm|null>(null);
 const [results,setResults]=useState<LookSummary[]>([]),[jobs,setJobs]=useState<Job[]>([]),[job,setJob]=useState<LookJob|null>(null),[attempt,setAttempt]=useState<LookAttempt|null>(null),[report,setReport]=useState<LookReport|null>(null),[result,setResult]=useState<LookResult|null>(null);
 const [cursors,setCursors]=useState<Record<string,string|null>>({}),[busy,setBusy]=useState(false),[ready,setReady]=useState(false),[blocked,setBlocked]=useState(false),[error,setError]=useState(''),[notice,setNotice]=useState(''),[saved,setSaved]=useState(true);
 const [blockedReason,setBlockedReason]=useState('');
 const [confirmation,setConfirmation]=useState(''),[attempted,setAttempted]=useState(false),[featureError,setFeatureError]=useState(''),[algorithmError,setAlgorithmError]=useState(''),[filter,setFilter]=useState('all'),[page,setPage]=useState(1);
 const alive=useRef(true),working=useRef(false),polling=useRef<Promise<void>|null>(null),draftRef=useRef(draft),jobRef=useRef(job),jobsRef=useRef(jobs),setupRef=useRef(setup),pending=useRef<PendingSubmission|null>(restorePendingSubmission(stored(storage+':submission')));
 const optionsRef=useRef({bases,imports,sources,features,algorithms,results});optionsRef.current={bases,imports,sources,features,algorithms,results};
 const errorHeading=useRef<HTMLHeadingElement>(null),detailHeading=useRef<HTMLHeadingElement>(null);
 draftRef.current=draft;jobRef.current=job;jobsRef.current=jobs;setupRef.current=setup;
 const fields=commonLookFields(sourceA,sourceB),inputKey=lookInputKey(seed,feature,algorithm,setup,draft.maximumCount,draft.excludeSeed),problems=attempted?lookProblems(seed,feature,algorithm,setup,draft.maximumCount,draft.excludeSeed,confirmation):{};
 useEffect(()=>{if(error)errorHeading.current?.focus();},[error]);
 useEffect(()=>{setSaved(remember(storage,draft));},[draft,storage]);
 useEffect(()=>{alive.current=true;return()=>{alive.current=false;onBusy(false);};},[onBusy]);
 const edit=(patch:Partial<LookDraft>,invalidate=true)=>{const d={...draftRef.current,...patch};draftRef.current=d;setDraft(d);if(invalidate)setConfirmation('');setError('');};
 const hide=()=>{setSetup(null);setKB(null);setSeed(null);setSourceA(null);setSourceB(null);setFeature(null);setAlgorithm(null);setBases([]);setImports([]);setSources([]);setFeatures([]);setAlgorithms([]);setJobs([]);setResults([]);setJob(null);jobRef.current=null;setAttempt(null);setReport(null);setResult(null);setCursors({});setConfirmation('');};
 const failure=(e:unknown)=>{const issue=e as Error&{status?:number};const unavailable=!issue.status||issue.status>=500;setError(!issue.status?'本机服务未连接，输入已保留；恢复服务后重新核对。':issue.message||'本次操作未完成。');setConfirmation('');if(unavailable||[401,403,404,409].includes(issue.status||0)){hide();setReady(false);setBlocked(true);setBlockedReason(unavailable?'等待本机服务恢复；恢复后重新核对即可读取仍允许访问的资料。':'当前身份、来源或固定版本不可访问；恢复许可或清空选择后重新准备。');}};
 const perform=async(action:()=>Promise<void>)=>{if(working.current)return;working.current=true;setBusy(true);onBusy(true);setError('');try{if(polling.current)await polling.current;if(alive.current)await action();}catch(e){if(alive.current)failure(e);}finally{working.current=false;if(alive.current){setBusy(false);onBusy(false);}}};
 const get=<T,>(path:string)=>localRequest<T>(path,session.token);
 const pageOf=<T,>(path:string,cursor:string|null=null)=>get<Page<T>&{unavailable_history?:boolean}>(path+'?limit=20'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
 const markCursor=(key:string,value:string|null)=>setCursors(old=>({...old,[key]:value}));
 const readSeed=async(id:string,baseId:string)=>{const v=await get<SeedCollection>(seeds+'/versions/'+encodeURIComponent(id));if(v.knowledge_base_version.id!==baseId)throw invalid('种子版本不属于当前知识库，请重新选择。');return v;};
 const loadImports=async(b:SeedBase,cursor:string|null=null)=>{const p=await pageOf<SeedSummary>(seeds+'/knowledge-bases/'+b.version.id+'/imports',cursor);if(alive.current){setImports(old=>cursor?mergePages(old,p.items,x=>x.version.id):p.items);markCursor('imports',p.page.next_cursor);}};
 const loadDetail=async(j:LookJob,focus=false)=>{
  let a:LookAttempt|null=null;try{a=await get<LookAttempt>(local+'/attempts/'+j.id);}catch(e){if((e as {status?:number}).status!==404)throw e;}
  let r:LookReport|null=null,v:LookResult|null=null;
  if(a?.report){const bytes=await verifiedArtifactBytes(workspace,session.token,a.report);r=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));}
  if(j.state==='succeeded'){const receipt=await get<{data:{expansion_version:{id:string}}}>(base+'/jobs/'+j.id+'/result');v=await get<LookResult>(local+'/results/'+receipt.data.expansion_version.id);if(v.job_id!==j.id||j.output_version?.id!==v.version.id)throw new Error('扩展版本与原任务的固定结果不同，未采用该内容。');}
  if(!alive.current)return;setJob(j);jobRef.current=j;setAttempt(a);setReport(r);setResult(v);setPage(1);setFilter('all');edit({jobId:j.id},false);route(workspace,j.id);if(focus)requestAnimationFrame(()=>detailHeading.current?.focus());
 };
 const refreshJobs=async()=>{
  const p=await pageOf<Job>(local+'/jobs');const values=await refreshLoadedJobs(local+'/jobs',session.token,jobsRef.current,p.items);
  if(!alive.current)return;setJobs(values);markCursor('jobs',p.page.next_cursor);
  if(jobRef.current){const j=await get<LookJob>(base+'/jobs/'+jobRef.current.id);if(j.revision!==jobRef.current?.revision){await loadDetail(j);const p=await pageOf<LookSummary>(local+'/results');if(alive.current){setResults(p.items);markCursor('results',p.page.next_cursor);}}}
 };
 const refresh=async()=>{
  setConfirmation('');
  const [s,b,p,f,a,r]=await Promise.all([get<LookSetup>(local+'/setup'),pageOf<SeedBase>(seeds+'/knowledge-bases'),pageOf<LookSource>(local+'/sources'),pageOf<LookFeature>(local+'/features'),pageOf<LookAlgorithm>(local+'/algorithms'),pageOf<LookSummary>(local+'/results')]);
  const d=draftRef.current;
  const [selectedBase,sa,sb,ff,aa]=await Promise.all([d.kbId?get<SeedBase>(seeds+'/knowledge-bases/'+d.kbId):null,d.seedProfileId?get<LookSource>(local+'/sources/'+d.seedProfileId):null,d.candidateId?get<LookSource>(local+'/sources/'+d.candidateId):null,d.featureId?get<LookFeature>(local+'/features/'+d.featureId):null,d.algorithmId?get<LookAlgorithm>(local+'/algorithms/'+d.algorithmId):null]);
  const ss=d.seedId&&selectedBase?await readSeed(d.seedId,selectedBase.version.id):null;
  const fixedFeature=ff&&ff.seed_profile_version.id===d.seedProfileId&&ff.candidate_pool.id===d.candidateId?ff:null;if(ff&&!fixedFeature)edit({featureId:''});
  if(!alive.current)return;setSetup(s);setBases(selectedBase?mergePages(b.items,[selectedBase],x=>x.version.id):b.items);setKB(selectedBase);setSources(mergePages(p.items,[sa,sb].filter((v):v is LookSource=>!!v),x=>x.version.id));setSourceA(sa);setSourceB(sb);setSeed(ss);setFeatures(ff?mergePages(f.items,[ff],x=>x.version.id):f.items);setFeature(fixedFeature);setAlgorithms(aa?mergePages(a.items,[aa],x=>x.version.id):a.items);setAlgorithm(aa);setResults(r.items);setCursors({bases:b.page.next_cursor,sources:p.page.next_cursor,features:f.page.next_cursor,algorithms:a.page.next_cursor,results:r.page.next_cursor});setReady(true);setBlocked(false);
  if([p,f,a,r].some(v=>v.unavailable_history))setNotice('部分历史依据当前不可读取，未展示其内容；可选择其他允许的资料。');
  if(selectedBase)await loadImports(selectedBase);else setImports([]);
  await refreshJobs();if(d.jobId)await loadDetail(await get<LookJob>(base+'/jobs/'+encodeURIComponent(d.jobId)));
 };
 useEffect(()=>{void perform(refresh);},[]);
 // Poll current permission and source guards even for a completed task. Avoid
 // downloading a large unchanged ledger or resetting keyboard focus each poll.
 useEffect(()=>{if(!ready)return;const timer=setInterval(()=>{if(working.current||polling.current)return;const request=(async()=>{
   const d=draftRef.current;const s=await get<LookSetup>(local+'/setup');const paths=[d.kbId?seeds+'/knowledge-bases/'+d.kbId:'',d.seedId?seeds+'/versions/'+d.seedId:'',d.seedProfileId?local+'/sources/'+d.seedProfileId:'',d.candidateId?local+'/sources/'+d.candidateId:'',d.featureId?local+'/features/'+d.featureId:'',d.algorithmId?local+'/algorithms/'+d.algorithmId:''];await Promise.all(paths.filter(Boolean).map(path=>get(path)));
   if(!sameDefinition(s,setupRef.current)&&alive.current){setSetup(s);setConfirmation('');}
   const visible=optionsRef.current;
   const current=async<T extends {version:{id:string}},>(items:T[],prefix:string,set:(f:(old:T[])=>T[])=>void)=>{
    const checked=await Promise.all(items.map(async item=>{try{await get(prefix+'/'+item.version.id);return item.version.id;}catch(e){if([403,404,409,422].includes((e as {status?:number}).status||0))return null;throw e;}}));
    const kept=new Set(checked.filter(id=>id!==null));if(alive.current&&kept.size!==items.length){set(old=>old.filter(v=>!items.some(i=>i.version.id===v.version.id)||kept.has(v.version.id)));setNotice('部分历史依据当前不可读取，已隐藏相关选项与版本。');}
   };
   await Promise.all([current(visible.bases,seeds+'/knowledge-bases',setBases),current(visible.imports,seeds+'/versions',setImports),current(visible.sources,local+'/sources',setSources),current(visible.features,local+'/features',setFeatures),current(visible.algorithms,local+'/algorithms',setAlgorithms),current(visible.results,local+'/results',setResults)]);
   await refreshJobs();
  })();polling.current=request;void request.catch(e=>{if(alive.current)failure(e);}).finally(()=>{if(polling.current===request)polling.current=null;});},4000);return()=>clearInterval(timer);},[ready]);
 const chooseBase=async(id:string)=>{edit({kbId:id,seedId:''});setSeed(null);setKB(null);setImports([]);markCursor('imports',null);if(id){const b=await get<SeedBase>(seeds+'/knowledge-bases/'+id);if(alive.current){setKB(b);await loadImports(b);}}};
 const chooseSource=async(side:'seedProfileId'|'candidateId',id:string)=>{edit({[side]:id,featureId:''});setFeature(null);if(side==='seedProfileId')setSourceA(null);else setSourceB(null);if(id){const s=await get<LookSource>(local+'/sources/'+id);if(alive.current){if(side==='seedProfileId')setSourceA(s);else setSourceB(s);}}};
 const chooseFeature=async(id:string)=>{edit({featureId:id});setFeature(null);if(id){const f=await get<LookFeature>(local+'/features/'+id);if(f.seed_profile_version.id!==draftRef.current.seedProfileId||f.candidate_pool.id!==draftRef.current.candidateId)throw invalid('特征版本不属于当前所选的两份画像。');if(alive.current){setFeature(f);edit({featureName:f.name,features:f.features.map(v=>({field_id:v.field_id,weight:v.weight,range_min:v.range_min||'',range_max:v.range_max||''}))});}}};
 const chooseAlgorithm=async(id:string)=>{edit({algorithmId:id});setAlgorithm(null);if(id){const a=await get<LookAlgorithm>(local+'/algorithms/'+id);if(alive.current){setAlgorithm(a);edit({algorithmName:a.name,minimumSimilarity:a.minimum_similarity,minimumCoverage:a.minimum_coverage});}}};
 const editFeature=(patch:Partial<LookDraft>)=>{edit({...patch,featureId:''});setFeature(null);setFeatureError('');};
 const editAlgorithm=(patch:Partial<LookDraft>)=>{edit({...patch,algorithmId:''});setAlgorithm(null);setAlgorithmError('');};
 const saveFeature=async()=>{try{let value;try{value=lookFeaturePayload(draftRef.current,sourceA,sourceB);}catch(e){throw invalid((e as Error).message);}const f=await command<LookFeature>(local+'/features',session.token,value);if(alive.current){setFeature(f);setFeatures(old=>mergePages([f],old,x=>x.version.id));edit({featureId:f.version.id});setFeatureError('');setNotice('特征版本已固定；修改画像、字段、权重或范围后需重新保存。');}}catch(e){setFeatureError((e as Error).message);throw e;}};
 const saveAlgorithm=async()=>{try{const d=draftRef.current;if(!setup||!d.algorithmName.trim())throw invalid('先填写算法版本名称并读取当前环境。');const a=await command<LookAlgorithm>(local+'/algorithms',session.token,{name:d.algorithmName,minimum_similarity:d.minimumSimilarity,minimum_coverage:d.minimumCoverage,processing_version:setup.processing_version});if(alive.current){setAlgorithm(a);setAlgorithms(old=>mergePages([a],old,x=>x.version.id));edit({algorithmId:a.version.id});setAlgorithmError('');setNotice('算法阈值与当前比较实现已固定，未知特征不补零。');}}catch(e){setAlgorithmError((e as Error).message);throw e;}};
 const submit=async()=>{
  setAttempted(true);if(Object.keys(lookProblems(seed,feature,algorithm,setup,draft.maximumCount,draft.excludeSeed,confirmation)).length)throw invalid('先补齐并核对当前相似扩展信息。');
  const payload={seed_version:seed!.version,candidate_pool:feature!.candidate_pool,feature_version:feature!.version,algorithm_version:algorithm!.version,maximum_count:Number(draft.maximumCount),exclude_seed:draft.excludeSeed,usage_policy_ref:setup!.usage_policy_ref,calculation_mode:'evaluation',purpose:'analytics'};
  const request=definitionSubmission(pending.current,payload,crypto.randomUUID());pending.current=request;remember(storage+':submission',request);
  const j=await command<LookJob>(base+'/lookalikes:expand',session.token,payload,'POST',request.key);if(!alive.current)return;pending.current=null;remember(storage+':submission',null);setAttempted(false);setConfirmation('');setJobs(old=>mergeJobPages([j],old));setJob(j);jobRef.current=j;setReport(null);setResult(null);setAttempt(null);edit({jobId:j.id},false);route(workspace,j.id);setNotice('扩展任务已提交，后台将按固定输入比较，完成后才发布扩展包。');
 };
 const control=async(j:Job,action:'cancel'|'retry')=>{const v=await command<LookJob|{observed_state:string}>(base+'/jobs/'+j.id+':'+action,session.token,{expected_revision:j.revision});if(!alive.current)return;if(action==='retry'&&'id'in v){setJobs(old=>mergeJobPages([v],old));setJob(v);jobRef.current=v;setReport(null);setResult(null);setAttempt(null);edit({jobId:v.id},false);route(workspace,v.id);}await refreshJobs();setNotice(action==='cancel'?'停止请求已记录，请以后台最终状态为准。':'已用原固定输入创建重试任务，原失败记录保留。');};
 const download=async(a:Artifact,name:string)=>{const bytes=await verifiedArtifactBytes(workspace,session.token,a);if(!alive.current)return;const url=URL.createObjectURL(new Blob([bytes],{type:a.media_type})),link=document.createElement('a');link.href=url;link.download=name;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);setNotice('已核对附件字节和摘要，并请求浏览器下载。');};
 const clear=()=>{const d=freshLookDraft();draftRef.current=d;setDraft(d);hide();setReady(false);setAttempted(false);setFeatureError('');setAlgorithmError('');pending.current=null;remember(storage+':submission',null);route(workspace);void perform(refresh);};
 const more=async(kind:'bases'|'sources'|'features'|'algorithms'|'results')=>{
  const cursor=cursors[kind];if(!cursor)return;
  const load=async<T extends {version:{id:string}},>(path:string,set:(f:(old:T[])=>T[])=>void)=>{const p=await pageOf<T>(path,cursor);if(alive.current){set(old=>mergePages(old,p.items,x=>x.version.id));markCursor(kind,p.page.next_cursor);}};
  if(kind==='bases')await load(seeds+'/knowledge-bases',setBases);
  if(kind==='sources')await load(local+'/sources',setSources);
  if(kind==='features')await load(local+'/features',setFeatures);
  if(kind==='algorithms')await load(local+'/algorithms',setAlgorithms);
  if(kind==='results')await load(local+'/results',setResults);
 };
 const visibleFeatures=features.filter(f=>f.seed_profile_version.id===draft.seedProfileId&&f.candidate_pool.id===draft.candidateId);
 const filtered=report?.rows.filter(r=>filter==='all'||r.disposition===filter)||[],rows=filtered.slice((page-1)*20,page*20);
 const inline=(key:string)=>problems[key]?<span className="field-error" id={'look-'+key+'-error'}>{problems[key]}</span>:null;
 return <>
  {error&&<div className="inline-notice seed-error" role="alert"><h2 tabIndex={-1} ref={errorHeading}>本次操作未完成</h2><p>{error}</p>{Object.entries(problems).map(([key,text])=><p key={key}><a href={'#look-'+key} onClick={e=>{e.preventDefault();document.getElementById('look-'+key)?.focus();}}>{text}</a></p>)}</div>}
  {notice&&<p role="status">{notice}</p>}
  {!ready?<section className="empty-state"><h2>{blocked?'当前资料已隐藏':'读取当前空间配置'}</h2><p>{blocked?blockedReason:'正在核对当前用途、种子知识库、画像及比较版本。'}</p><div className="local-tag-actions"><button className="button secondary" disabled={busy} onClick={()=>void perform(refresh)}>重新核对</button><button className="button quiet" disabled={busy} onClick={clear}>清空浏览器选择并重新准备</button></div></section>:<>
   <div className="seed-layout">
    <section className="seed-panel"><div className="section-heading"><h2>1. 固定种子与观察画像</h2><button className="button quiet" disabled={busy} onClick={()=>void perform(refresh)}>重新核对输入</button></div>
     <label className="form-field">种子知识库<select value={draft.kbId} disabled={busy} onChange={e=>{const id=e.target.value;void perform(()=>chooseBase(id));}}><option value="">选择知识库</option>{bases.map(b=><option key={b.version.id} value={b.version.id}>{b.name} · {b.consumer_namespace}</option>)}</select></label>
     {cursors.bases&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('bases'))}>加载更早知识库</button>}
     <label className="form-field" htmlFor="look-seed">固定种子集合<select id="look-seed" value={draft.seedId} disabled={busy||!kb} aria-invalid={!!problems.seed||undefined} aria-describedby={problems.seed?'look-seed-error':undefined} onChange={e=>{const id=e.target.value;void perform(async()=>{edit({seedId:id});setSeed(null);if(id&&kb){const v=await readSeed(id,kb.version.id);if(alive.current)setSeed(v);}});}}><option value="">选择已成功导入的版本</option>{imports.map(s=><option key={s.version.id} value={s.version.id}>{s.valid}个技术有效标识 · {short(s.version.sha256)}</option>)}{seed&&!imports.some(v=>v.version.id===seed.version.id)&&<option value={seed.version.id}>{seed.valid}个技术有效标识 · {short(seed.version.sha256)}</option>}</select>{inline('seed')}</label>
     {kb&&cursors.imports&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>loadImports(kb,cursors.imports))}>加载更早种子集合</button>}
     {seed&&<p className="seed-basis">标识空间 {seed.consumer_namespace}；有序身份字段 {seed.identity_fields.join(' / ')}。{seed.valid}个技术有效标识；真实高价值及广告许可待核验。</p>}
     {(['seedProfileId','candidateId'] as const).map(side=><label className="form-field" key={side}>{side==='seedProfileId'?'种子画像版本':'候选画像版本'}<select disabled={busy} value={draft[side]} onChange={e=>{const id=e.target.value;void perform(()=>chooseSource(side,id));}}><option value="">选择已观察的固定画像</option>{sources.map(s=><option key={s.version.id} value={s.version.id}>{s.name} · {short(s.version.sha256)}</option>)}</select></label>)}
     {cursors.sources&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('sources'))}>加载更早画像</button>}
     <p>种子画像与候选画像可分别选择，须共用标识空间、身份字段及映射口径。各最多500条；合计最多8MiB，整次超限会失败。</p>
     {[sourceA,sourceB].map((s,i)=>s&&<details className="seed-config" key={i}><summary>{i?'候选':'种子'}画像依据 · {short(s.version.sha256)}</summary><p>{s.name}；标识空间 {s.consumer_namespace}；映射 {short(s.mapping_version.sha256)}。</p><p>{s.window?'行为观察窗 '+s.window.start+' 至 '+s.window.end:'按用户画像比较'}；资料截至 {s.behavior_data_as_of}。此窗口是画像依据，业务效果窗口仍待确认。</p></details>)}
     {!bases.length&&<p>当前空间暂无种子知识库，可切换“本地种子上传”准备后返回。</p>}{!sources.length&&<p>当前空间暂无可用观察画像，请先通过数据准备、标签及画像链路生成固定版本。</p>}
    </section>
    <section className="seed-panel"><h2>2. 固定特征与比较口径</h2>
     <label className="form-field" htmlFor="look-feature">现有特征版本<select id="look-feature" disabled={busy} value={draft.featureId} aria-invalid={!!problems.feature||undefined} aria-describedby={problems.feature?'look-feature-error':undefined} onChange={e=>{const id=e.target.value;void perform(()=>chooseFeature(id));}}><option value="">保存新版本或选择当前画像对的版本</option>{visibleFeatures.map(f=><option key={f.version.id} value={f.version.id}>{f.name} · {short(f.version.sha256)}</option>)}</select>{inline('feature')}</label>
     {cursors.features&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('features'))}>加载更早特征版本</button>}
     <details className="seed-config" open={!feature||undefined}><summary>编辑并保存特征版本</summary><label className="form-field">特征版本名称<input value={draft.featureName} disabled={busy} maxLength={100} onChange={e=>editFeature({featureName:e.target.value})}/></label>
      {draft.features.map((row,i)=>{const type=fields.find(f=>f.id===row.field_id)?.type;return <fieldset className="look-feature-row" key={i}><legend>特征{i+1}</legend><label className="form-field">观察字段<select disabled={busy} value={row.field_id} aria-invalid={!!featureError||undefined} aria-describedby={featureError?'look-feature-edit-error':undefined} onChange={e=>editFeature({features:draft.features.map((v,j)=>j===i?{...v,field_id:e.target.value,range_min:'',range_max:''}:v)})}><option value="">选择双方同口径的普通字段</option>{fields.map(f=><option key={f.id} value={f.id}>{f.label} · {featureType(f.type)}</option>)}</select></label><label className="form-field">比较权重<input value={row.weight} maxLength={256} disabled={busy} inputMode="decimal" onChange={e=>editFeature({features:draft.features.map((v,j)=>j===i?{...v,weight:e.target.value}:v)})}/></label>{['decimal','integer','timestamp'].includes(type||'')&&<div className="seed-column"><label className="form-field">参考最小值<input value={row.range_min} maxLength={256} disabled={busy} placeholder={type==='timestamp'?'RFC3339含时区，例如2026-01-01T00:00:00Z':'明确的十进制数值'} onChange={e=>editFeature({features:draft.features.map((v,j)=>j===i?{...v,range_min:e.target.value}:v)})}/></label><label className="form-field">参考最大值<input value={row.range_max} maxLength={256} disabled={busy} onChange={e=>editFeature({features:draft.features.map((v,j)=>j===i?{...v,range_max:e.target.value}:v)})}/></label></div>}{draft.features.length>1&&<button className="button quiet" disabled={busy} onClick={()=>editFeature({features:draft.features.filter((_,j)=>j!==i)})}>移除特征{i+1}</button>}</fieldset>;})}
      {featureError&&<p className="field-error" id="look-feature-edit-error">{featureError}</p>}<div className="local-tag-actions"><button className="button secondary" disabled={busy||draft.features.length>=20} onClick={()=>editFeature({features:[...draft.features,{field_id:'',weight:'1',range_min:'',range_max:''}]})}>增加比较特征</button><button className="button secondary" disabled={busy} onClick={()=>void perform(saveFeature)}>保存并选择特征版本</button></div>
     </details>
     <label className="form-field" htmlFor="look-algorithm">现有算法版本<select id="look-algorithm" disabled={busy} value={draft.algorithmId} aria-invalid={!!problems.algorithm||undefined} aria-describedby={problems.algorithm?'look-algorithm-error':undefined} onChange={e=>{const id=e.target.value;void perform(()=>chooseAlgorithm(id));}}><option value="">保存或选择固定阈值版本</option>{algorithms.map(a=><option key={a.version.id} value={a.version.id}>{a.name} · {short(a.version.sha256)}</option>)}</select>{inline('algorithm')}</label>
     {cursors.algorithms&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>more('algorithms'))}>加载更早算法版本</button>}
     <details className="seed-config" open={!algorithm||undefined}><summary>编辑并保存算法版本</summary><label className="form-field">算法版本名称<input value={draft.algorithmName} disabled={busy} maxLength={100} onChange={e=>editAlgorithm({algorithmName:e.target.value})}/></label><div className="seed-column"><label className="form-field">最低相似度（0至1）<input value={draft.minimumSimilarity} maxLength={256} disabled={busy} inputMode="decimal" aria-invalid={!!algorithmError||undefined} aria-describedby={algorithmError?'look-algorithm-edit-error':undefined} onChange={e=>editAlgorithm({minimumSimilarity:e.target.value})}/></label><label className="form-field">最低特征覆盖（大于0且不超过1）<input value={draft.minimumCoverage} maxLength={256} disabled={busy} inputMode="decimal" aria-invalid={!!algorithmError||undefined} aria-describedby={algorithmError?'look-algorithm-edit-error':undefined} onChange={e=>editAlgorithm({minimumCoverage:e.target.value})}/></label></div>{algorithmError&&<p className="field-error" id="look-algorithm-edit-error">{algorithmError}</p>}<button className="button secondary" disabled={busy} onClick={()=>void perform(saveAlgorithm)}>保存并选择算法版本</button></details>
     <details className="seed-config"><summary>比较方法和未知值处理</summary><p>每个候选与可用种子逐一比较，采用满足覆盖要求的最近种子。数值和时间按固定参考范围计算绝对差，类别与布尔值精确比较，集合采用交集与并集的比例。已知特征按权重平均；未知值与空集合保留未知。分数并列时按完整文字身份稳定排序。</p><p>行为派生字段须使用相同观察窗，标签字段须使用同一规则。详细结果保留逐特征值、相似分数及精确分数的分子分母。</p></details>
    </section>
   </div>
   <section className="seed-panel"><h2>3. 核对并提交扩展</h2>
    <label className="form-field" htmlFor="look-maximum">最大结果数<input id="look-maximum" value={draft.maximumCount} disabled={busy} inputMode="numeric" maxLength={7} aria-invalid={!!problems.maximum||undefined} aria-describedby={problems.maximum?'look-maximum-error':undefined} onChange={e=>edit({maximumCount:e.target.value})}/>{inline('maximum')}</label>
    <label className="local-tag-check"><input type="checkbox" checked={draft.excludeSeed} disabled={busy} onChange={e=>edit({excludeSeed:e.target.checked})}/>排除全部合法上传种子，包括没有可用画像的种子</label>{!draft.excludeSeed&&<p className="field-error">当前允许种子进入诊断扩展包；成员将明确标记是否属于种子，不能称为全部新客。</p>}
    <div className="seed-basis"><p>固定种子 {seed?short(seed.version.sha256):'待选择'}；特征 {feature?short(feature.version.sha256):'待保存或选择'}；算法 {algorithm?short(algorithm.version.sha256):'待保存或选择'}。</p>{feature&&algorithm&&<p>最多{draft.maximumCount}个结果；最低相似度{algorithm.minimum_similarity}、最低特征覆盖{algorithm.minimum_coverage}；{draft.excludeSeed?'排除':'保留'}上传种子。</p>}</div>
    <label className="local-tag-check" htmlFor="look-confirmation"><input id="look-confirmation" type="checkbox" checked={!!inputKey&&confirmation===inputKey} disabled={busy||!inputKey} aria-invalid={!!problems.confirmation||undefined} aria-describedby={problems.confirmation?'look-confirmation-error':'look-purpose-help'} onChange={e=>setConfirmation(e.target.checked?inputKey:'')}/>已核对当前种子、画像、特征、算法、排除规则和本机分析用途。</label>{inline('confirmation')}<p id="look-purpose-help">本次仅对明确所选资料进行分析。相似度表示技术比较结果；全局流量覆盖、真实业务效果、渠道匹配及广告使用许可均待核验。</p>
    {pending.current&&<p className="field-error">前次提交回执尚未取得，可用相同输入获取同一回执，或先核对任务记录。</p>}<button className="button primary" disabled={busy} onClick={()=>void perform(submit)}>{busy?'正在处理…':'提交相似人群扩展'}</button><p className="seed-note">{saved?'当前空间草稿与选择已保存；确认不会随刷新恢复。':'浏览器草稿未能保存，当前输入仍保留。'}</p>
   </section>
   <section className="seed-panel"><div className="section-heading"><h2 tabIndex={-1} ref={detailHeading}>选中任务的固定结果</h2><button className="button secondary" disabled={busy} onClick={()=>void perform(refreshJobs)}>刷新扩展任务</button></div>
    {!job?<p>提交扩展或打开历史任务后，可核对逐候选比较账本与下载文件。</p>:<>
     <p><strong>{status(job.state)}</strong> · 任务 {short(job.id)}。{job.cancel_requested?'已收到停止请求。':''}</p>{job.problems.map((p,i)=><p className="field-error" key={i}>{p.detail}</p>)}
     {['queued','running'].includes(job.state)&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>control(job,'cancel'))}>请求停止此扩展</button>}{['failed','cancelled'].includes(job.state)&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>control(job,'retry'))}>以原输入创建扩展重试</button>}
     {result&&<div className="seed-basis"><strong>已保存{result.selected_count}个技术候选 · {short(result.version.sha256)}</strong><p>标识空间 {result.consumer_namespace}；固定种子 {short(result.seed_version.sha256)}、候选画像 {short(result.candidate_pool.sha256)}、特征 {short(result.feature_version.sha256)}、算法 {short(result.algorithm_version.sha256)}。</p><p>这是原任务的固定结果，编辑区变化不会改写它。业务效果和效果观察窗口未知，广告准入待核验。</p><button className="button primary" disabled={busy} onClick={()=>void perform(()=>download(result.artifact,'lookalike-package-'+short(result.version.id)+'.json'))}>核对并下载扩展人群包</button></div>}
     {!report?<p>{attempt?'当前尚无完整比较账本。':'任务尚未开始或未形成比较账本。'}</p>:<>
      <div className="seed-metrics"><div><span>候选输入</span><strong>{report.candidate_input_count}</strong></div><div><span>可用种子</span><strong>{report.usable_seed_count}</strong></div><div><span>进入扩展包</span><strong>{report.selected_count}</strong></div><div><span>依据不足</span><strong>{report.unknown_count}</strong></div></div>
      <p>排除上传种子{report.excluded_seed_count}个，低于阈值{report.below_threshold_count}个；候选重复{report.candidate_duplicates}条、拒绝{report.candidate_rejections.length}组。种子画像缺失或不可用{report.missing_seeds.length}个。</p>{job.state!=='succeeded'&&<p className="field-error">这些是本次处理记录，尚未发布为可用扩展包。</p>}
      {!!(report.missing_seeds.length||report.candidate_rejections.length||report.seed_profile_rejections.length)&&<details className="seed-config"><summary>核对缺失种子与拒绝依据</summary><pre>{JSON.stringify({missing_seeds:report.missing_seeds,candidate_rejections:report.candidate_rejections,seed_profile_rejections:report.seed_profile_rejections},null,2)}</pre></details>}
      <div className="local-tag-actions" role="group" aria-label="相似比较账本范围">{['all','selected','excluded_seed','unknown','below_threshold','rank_limit'].map(value=><button className="button secondary" key={value} disabled={busy} aria-pressed={filter===value} onClick={()=>{setFilter(value);setPage(1);}}>{value==='all'?'全部候选':lookDisposition(value)}</button>)}</div><p>第{page}页，每页最多20个身份；当前范围{filtered.length}个。</p>
      {!rows.length&&<p>当前范围没有候选记录。</p>}<div className="seed-ledger">{rows.map(row=><details key={JSON.stringify(row.identity)}><summary><strong>{JSON.stringify(row.identity)}</strong><span>{lookDisposition(row.disposition)} · 相似度{lookScore(row.similarity)}</span></summary><p>完整文字身份保留前导零与长整数；种子成员：{row.is_seed?'是':'否'}；排名{row.rank??'未知'}；特征覆盖{lookScore(row.feature_coverage)}。</p><p>最近种子 {row.closest_seed?JSON.stringify(row.closest_seed):'未知'}；原始身份 {JSON.stringify(row.raw_identities)}；来源记录 {JSON.stringify(row.record_ids)}。</p>{row.features.map(f=><div className="look-evidence" key={f.field_id}><strong>{f.label} · 权重{f.weight}</strong><p>种子值 {lookValue(f.seed_value)}；候选值 {lookValue(f.candidate_value)}。</p><p>特征相似度{lookScore(f.similarity)}{f.similarity?'；精确值 '+f.similarity.numerator+'/'+f.similarity.denominator:''}。{f.range_min!==null?'参考范围 '+f.range_min+' 至 '+f.range_max+'。':''}</p></div>)}</details>)}</div>
      <div className="local-tag-actions"><button className="button secondary" disabled={busy||page===1} onClick={()=>setPage(p=>p-1)}>上一页候选</button><button className="button secondary" disabled={busy||page*20>=filtered.length} onClick={()=>setPage(p=>p+1)}>下一页候选</button>{attempt?.report&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>download(attempt.report!,'lookalike-ledger-'+short(job.id)+'.json'))}>下载完整比较账本</button>}</div>
     </>}
    </>}
   </section>
   <div className="seed-layout seed-history"><section className="seed-panel"><h2>扩展任务</h2>{!jobs.length&&<p>当前空间尚无相似扩展任务。</p>}{jobs.map(j=><article key={j.id}><strong>{status(j.state)}</strong><p>{j.created_at} · {short(j.id)}{j.retry_of?' · 原输入重试':''}</p><button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>loadDetail(await get<LookJob>(base+'/jobs/'+j.id),true))}>核对此扩展任务</button></article>)}{cursors.jobs&&<button className="button secondary" disabled={busy} onClick={()=>void perform(async()=>{const p=await pageOf<Job>(local+'/jobs',cursors.jobs);if(alive.current){setJobs(old=>mergeJobPages(old,p.items));markCursor('jobs',p.page.next_cursor);}})}>加载更早扩展任务</button>}</section>
    <section className="seed-panel"><h2>已保存扩展版本</h2>{!results.length&&<p>当前空间暂无可读取扩展版本。</p>}{results.map(v=><article key={v.version.id}><strong>{v.selected_count}个技术候选</strong><p>{v.created_at} · {short(v.version.sha256)}</p><button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const r=await get<LookResult>(local+'/results/'+v.version.id);const j=await get<LookJob>(base+'/jobs/'+r.job_id);if(j.output_version?.id!==r.version.id)throw new Error('扩展版本与原任务不一致。');await loadDetail(j,true);})}>查看固定扩展版本</button></article>)}{cursors.results&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>more('results'))}>加载更早扩展版本</button>}</section>
   </div>
  </>}
 </>;
}
