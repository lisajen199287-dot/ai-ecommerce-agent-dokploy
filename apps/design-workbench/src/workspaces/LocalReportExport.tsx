import {useEffect,useRef,useState} from 'react';
import {command,localRequest,mergePages,type Version,type Page,type Job} from '../local-api';
type Artifact={version:Version;media_type:string;byte_length:number};
type ExportRecord={version:Version;report_version:Version;pages:number;created_at:string;result:{data:{report_version:Version;artifacts:Artifact[]}}};
type Saved={job:string;pending:{key:string;report_version:Version}|null};
function restore(key:string,report:Version):Saved{try{const raw=localStorage.getItem(key);if(!raw||raw.length>4000)return {job:'',pending:null};const d=JSON.parse(raw);if(typeof d.job!=='string'||d.job!==''&&!/^[a-f0-9-]{36}$/.test(d.job)||d.pending!==null&&(!d.pending||typeof d.pending.key!=='string'||JSON.stringify(d.pending.report_version)!==JSON.stringify(report)))return {job:'',pending:null};return d;}catch{return {job:'',pending:null};}}
function message(e:unknown){return e instanceof TypeError?'连接中断，原提交键已保存；请回读原导出回执。':e instanceof Error?e.message:'导出未完成，原报告已保留。';}
export function LocalReportExport({workspace,token,report}:{workspace:string;token:string;report:Version}){
 const root='/local/workspaces/'+workspace,base='/v1/workspaces/'+workspace,key='aiec-report-export:'+workspace+':'+report.id,alive=useRef(true),urls=useRef<string[]>([]);
 const [saved,setSaved]=useState<Saved>(()=>restore(key,report)),[job,setJob]=useState<Job|null>(null),[ready,setReady]=useState(false),[reason,setReason]=useState('读取导出能力…'),[checked,setChecked]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const [items,setItems]=useState<ExportRecord[]>([]),[cursor,setCursor]=useState<string|null>(null),[files,setFiles]=useState<Artifact[]>([]),[links,setLinks]=useState<Record<string,string>>({});
 const resetLinks=()=>{urls.current.forEach(URL.revokeObjectURL);urls.current=[];setLinks({});};
 const active=!!job&&['queued','running'].includes(job.state);
 const persist=(next:Saved)=>{try{localStorage.setItem(key,JSON.stringify(next));}catch{throw new Error('本机存储空间不足，请保留任务编号并回读已有记录。');}setSaved(next);};
 const perform=async(action:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError('');try{await action();}catch(e){if(alive.current){setError(message(e));if((e as {status?:number}).status===403){setFiles([]);setLinks({});urls.current.forEach(URL.revokeObjectURL);urls.current=[];}}}finally{if(alive.current)setBusy(false);}};
 const history=async(more=false)=>{const p=await localRequest<Page<ExportRecord>>(root+'/report-exports?limit=20'+(more&&cursor?'&cursor='+encodeURIComponent(cursor):''),token);if(alive.current){setItems(old=>more?mergePages(old,p.items,x=>x.version.id):p.items);setCursor(p.page.next_cursor);}};
 const refresh=async()=>{const r=await localRequest<{enabled:boolean;reason:string|null}>(root+'/report-exports/renderer',token);if(alive.current){setReady(r.enabled);setReason(r.reason||'');}await history();};
 useEffect(()=>{alive.current=true;void perform(refresh);return()=>{alive.current=false;urls.current.forEach(URL.revokeObjectURL);urls.current=[];};},[]);
 useEffect(()=>{if(!saved.job)return;let pending=false;const poll=()=>{if(pending||!alive.current)return;pending=true;void localRequest<Job&{output_version:Version|null}>(base+'/jobs/'+saved.job,token).then(async j=>{
   if(!alive.current)return;setJob(j);if(!['queued','running'].includes(j.state)){clearInterval(timer);if(j.state==='succeeded'){const r=await localRequest<{data:{report_version:Version;artifacts:Artifact[]}}>(base+'/jobs/'+j.id+'/result',token);if(JSON.stringify(r.data.report_version)!==JSON.stringify(report))throw new Error('导出结果未绑定当前固定报告。');if(alive.current)setFiles(r.data.artifacts);await history();}else if(j.problems.length)setError(j.problems.map(p=>p.detail).join('；'));}
 }).catch(e=>{if(alive.current){setError(message(e));if(e.status===403)setFiles([]);}}).finally(()=>{pending=false;});};const timer=setInterval(poll,1500);poll();return()=>clearInterval(timer);},[saved.job]);
 const submit=async(replay=false)=>{
   let pending=saved.pending;
   if(!replay){if(!checked||!ready||pending)throw new Error('先确认当前固定报告，或回读已有提交。');pending={key:crypto.randomUUID(),report_version:report};persist({...saved,pending});}
   if(!pending)throw new Error('没有待回读导出。');let j:Job;
   try{j=await command<Job>(base+'/report-exports',token,{report_version:pending.report_version,formats:['pdf','markdown']},'POST',pending.key);}
   catch(e){if([400,403,404,409,413,422,503].includes((e as {status?:number}).status||0))persist({...saved,pending:null});throw e;}
   persist({job:j.id,pending:null});setJob(j);setChecked(false);setFiles([]);resetLinks();
 };
 const prepare=async(a:Artifact)=>{
   const r=await fetch('./__aiec'+base+'/artifacts/'+a.version.id+'/content',{headers:{'X-AIEC-Local':'1',Authorization:'Bearer '+token}});
   if(!r.ok){const problem=await r.json();throw Object.assign(new Error(problem.detail||'文件读取失败，请核对来源权限。'),{status:r.status});}
   const bytes=await r.arrayBuffer(),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(v=>v.toString(16).padStart(2,'0')).join('');
   if(bytes.byteLength!==a.byte_length||hash!==a.version.sha256)throw new Error('文件长度或摘要与固定导出不同，未准备保存。');
   if(!alive.current)return;const url=URL.createObjectURL(new Blob([bytes],{type:a.media_type}));urls.current.push(url);setLinks(old=>({...old,[a.version.id]:url}));
 };
 const current=items.filter(x=>x.report_version.id===report.id);
 return <section className="nr-export" aria-label="导出固定报告"><h3>导出这份报告</h3><p>PDF使用固定图像版式；Markdown保留可编辑文字、数值表和内嵌SVG。两份文件来自同一报告版本。</p>{!ready&&<p>{reason}</p>}{error&&<p role="alert" className="nr-error">{error}</p>}<label className="nr-confirm"><input type="checkbox" checked={checked} disabled={busy||active||!ready} onChange={e=>setChecked(e.target.checked)}/>按当前固定报告生成PDF及Markdown</label><div className="nd-toolbar"><button className="button" disabled={busy||active||!ready||!checked||!!saved.pending} onClick={()=>void perform(()=>submit())}>生成两种导出文件</button>{saved.pending&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>submit(true))}>回读原导出回执</button>}<button className="button secondary" disabled={busy||active} onClick={()=>void perform(refresh)}>刷新导出记录</button></div>{job&&<p role="status">导出任务{job.id} · {job.state}</p>}{active&&<button className="button secondary" disabled={busy} onClick={()=>void perform(async()=>{await command(base+'/jobs/'+job!.id+':cancel',token,{expected_revision:job!.revision});})}>停止本次导出</button>}{job&&['failed','cancelled'].includes(job.state)&&<button className="button secondary" disabled={busy} onClick={()=>void perform(async()=>{const j=await command<Job>(base+'/jobs/'+job.id+':retry',token,{expected_revision:job.revision});persist({job:j.id,pending:null});setJob(j);setChecked(false);})}>显式重试固定报告导出</button>}
 <div className="nr-export-files">{files.map(a=>{const pdf=a.media_type==='application/pdf',label=pdf?'PDF':'Markdown';return <article key={a.version.id}><strong>{label}</strong><p>{a.byte_length.toLocaleString()}字节 · {a.version.sha256}</p>{links[a.version.id]?<a className="button secondary" href={links[a.version.id]} download={'report-'+report.id+(pdf?'.pdf':'.md')}>保存{label}</a>:<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>prepare(a))}>准备{label}文件</button>}</article>;})}</div>
 <details><summary>当前报告导出历史（已加载{current.length}组）</summary><div className="nd-library">{current.map(x=><button className="button secondary" disabled={busy||active} key={x.version.id} onClick={()=>{setFiles(x.result.data.artifacts);resetLinks();setChecked(false);}}>{x.created_at} · {x.pages}页 · {x.version.id.slice(0,8)}</button>)}</div>{cursor&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>history(true))}>加载更早导出记录</button>}</details></section>;
}
