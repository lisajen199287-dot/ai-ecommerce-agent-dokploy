import {useEffect,useRef,useState} from 'react';
import {PageHeader,Modal} from '../components/Shared';
import {command,localRequest,mergePages,type Session,type Page} from '../local-api';
import {sameDefinition,pendingSubmission,restorePendingSubmission} from '../local-versioned';
import {verifiedArtifactBytes,type Artifact} from '../local-images';
import {draftFromTemplate,rawLayout,readTemplateLayout,restoreTemplateDraft,templateLayoutErrors,templateTags,templateSearch,templateLabels,type TemplateLayout,type TemplateLayer,type TemplateDraft,type TemplateDetail,type TemplateRow,type TemplateStarter,type TemplateRecord} from '../local-templates';
import './local-templates.css';

const stored=(key:string)=>{try{return sessionStorage.getItem(key);}catch{return null;}};
const persist=(key:string,value:unknown)=>{try{sessionStorage.setItem(key,JSON.stringify(value));return true;}catch{return false;}};
const route=()=>new URLSearchParams(location.hash.split('?')[1]||'');
const navigate=(workspace:string,id='')=>{const p=new URLSearchParams({run:'templates',workspace});if(id)p.set('template',id);history.replaceState(null,'','#/ads/creative?'+p);};

export function LocalTemplateRuntime(){
  const [session,setSession]=useState<Session|null>(()=>{try{return JSON.parse(stored('aiec-local-session')||'null');}catch{return null;}});
  const [workspace,setWorkspace]=useState(()=>{const id=route().get('workspace')||stored('aiec-local-workspace');return session?.workspaces.find(w=>w.id===id)?.id||session?.workspaces[0]?.id||'';});
  const [busy,setBusy]=useState(false),[error,setError]=useState('');
  const requested=route().get('workspace');
  useEffect(()=>{if(requested&&session?.workspaces.some(w=>w.id===requested))setWorkspace(requested);},[requested,session?.token]);
  useEffect(()=>{if(session&&workspace){persist('aiec-local-session',session);try{sessionStorage.setItem('aiec-local-workspace',workspace);}catch{}}},[session,workspace]);
  const connect=async()=>{setBusy(true);setError('');try{const s=await localRequest<Session>('/local/session','',{method:'POST'});setSession(s);setWorkspace(s.workspaces.find(w=>w.id===workspace)?.id||s.workspaces[0].id);}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  return <div className="local-template-runtime"><PageHeader title="创意模板库" description="把商品图和文字的位置存成版式，按尺寸与风格找到可复用的版本。" action={<button className="button secondary" disabled={busy} onClick={()=>void connect()}>{session?'重新连接':'连接本地运行'}</button>}/>{error&&<p role="alert">{error}</p>}{!session?<div className="empty-state"><h2>连接本机模板库</h2><p>模板及编辑版本保存在本机，供后续图文合成引用。</p></div>:<><label className="form-field template-space">经营空间<select value={workspace} disabled={busy} onChange={e=>{navigate(e.target.value);setWorkspace(e.target.value);}}>{session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}</select></label>{requested&&!session.workspaces.some(w=>w.id===requested)&&<p role="alert">指定经营空间不可访问，未读取链接中的模板。</p>}{workspace&&<TemplateWorkspace key={workspace+session.token.slice(-8)} workspace={workspace} session={session} routeId={requested===workspace?route().get('template')||'':''} onBusy={setBusy}/>}</>}</div>;
}

function TemplateProof({layout,label}:{layout:TemplateLayout|null;label:string}){
  if(!layout||templateLayoutErrors(layout).length)return <div className="template-proof-empty">修正排版检查中的问题后显示凭样。</div>;
  const c=layout.canvas;
  return <svg className="template-proof" viewBox={`0 0 ${c.width} ${c.height}`} role="img" aria-label={label} style={{aspectRatio:`${c.width}/${c.height}`}}>
    <rect width={c.width} height={c.height} fill={c.background}/>
    {layout.layers.map(l=><g key={l.id}>{l.kind==='subject'?<><rect x={l.x} y={l.y} width={l.width} height={l.height} fill="#E2ECE9" stroke="#52676B" strokeWidth={Math.max(1,c.width/700)} strokeDasharray={`${c.width/90} ${c.width/150}`}/><text x={l.x+l.width/2} y={l.y+l.height/2} fill="#163F46" textAnchor="middle" dominantBaseline="middle" fontSize={Math.min(l.width/7,l.height/4,40)}>商品图位置</text></>:<><rect x={l.x} y={l.y} width={l.width} height={l.height} fill="none" stroke={l.color} strokeOpacity="0.5" strokeWidth={Math.max(1,c.width/1000)}/><text x={l.x+(l.align==='center'?l.width/2:l.align==='right'?l.width:0)} y={l.y+l.font_size!*1.05} fill={l.color} fontSize={Math.min(l.font_size!,l.width/5)} textAnchor={l.align==='center'?'middle':l.align==='right'?'end':'start'}>{templateLabels[l.role!]}</text></>}</g>)}
  </svg>;
}

function TemplateWorkspace({workspace,session,routeId,onBusy}:{workspace:string;session:Session;routeId:string;onBusy:(value:boolean)=>void}){
  const key='aiec-local-templates:'+workspace,local='/local/workspaces/'+workspace+'/templates',base='/v1/workspaces/'+workspace;
  const [restored]=useState(()=>{try{return JSON.parse(stored(key)||'null')||{};}catch{return {};}});
  const [draft,setDraft]=useState<TemplateDraft|null>(()=>restoreTemplateDraft(JSON.stringify(restored.draft||null)));
  const [baseline,setBaseline]=useState<TemplateDraft|null>(()=>restoreTemplateDraft(JSON.stringify(restored.baseline||null))),[inspected,setInspected]=useState<TemplateDetail|null>(null),[mode,setMode]=useState<'draft'|'saved'>('draft');
  const [starters,setStarters]=useState<TemplateStarter[]>([]),[rows,setRows]=useState<TemplateRow[]>([]),[cursor,setCursor]=useState<string|null>(null);
  const [history,setHistory]=useState<TemplateRecord[]>([]),[historyCursor,setHistoryCursor]=useState<string|null>(null);
  const [width,setWidth]=useState(typeof restored.width==='string'?restored.width:''),[height,setHeight]=useState(typeof restored.height==='string'?restored.height:''),[style,setStyle]=useState(typeof restored.style==='string'?restored.style:'');
  const [archived,setArchived]=useState(restored.archived===true),[applied,setApplied]=useState(()=>typeof restored.applied==='string'&&restored.applied.length<=1000?restored.applied:templateSearch(typeof restored.width==='string'?restored.width:'',typeof restored.height==='string'?restored.height:'',typeof restored.style==='string'?restored.style:'',restored.archived===true));
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[status,setStatus]=useState(''),[savedLocally,setSavedLocally]=useState(true),[replacement,setReplacement]=useState<{draft:TemplateDraft;baseline:TemplateDraft|null}|null>(null);
  const [uploadText,setUploadText]=useState('');const alertRef=useRef<HTMLHeadingElement>(null),draftRef=useRef(draft),pending=useRef(restorePendingSubmission(stored(key+':pending'))),seq=useRef(0);
  const layout=draft?readTemplateLayout(draft.raw):null,issues=templateLayoutErrors(layout),tags=templateTags(draft?.tags||''),dirty=!!draft&&!sameDefinition(draft,baseline),inspectedRef=useRef(inspected);draftRef.current=draft;inspectedRef.current=inspected;
  useEffect(()=>{onBusy(busy);return()=>onBusy(false);},[busy]);
  useEffect(()=>{setSavedLocally(persist(key,{draft,baseline,width,height,style,archived,applied,selected:inspected?.template_id||restored.selected||''}));},[draft,baseline,width,height,style,archived,applied,inspected?.template_id]);
  useEffect(()=>{if(error)alertRef.current?.focus();},[error]);
  const perform=async(action:()=>Promise<void>)=>{if(busy)return;setBusy(true);setError('');setStatus('');try{await action();}catch(e){setError((e as Error).message);}finally{setBusy(false);}};
  const refresh=async(query=applied,tail:string|null=null)=>{
    const p=await localRequest<Page<TemplateRow>>(local+'?'+query+(tail?'&cursor='+encodeURIComponent(tail):''),session.token);
    setRows(old=>tail?mergePages(old,p.items,x=>x.head.id):p.items);setCursor(p.page.next_cursor);
  };
  const inspect=async(identifier:string,fixed=false)=>{
    const request=++seq.current;
    const value=await localRequest<TemplateDetail>(local+(fixed?'/versions/':'/')+encodeURIComponent(identifier),session.token);
    const p=await localRequest<Page<TemplateRecord>>(local+'/'+value.template_id+'/history?limit=20',session.token);
    if(request!==seq.current)return;
    setInspected(value);setHistory(p.items);setHistoryCursor(p.page.next_cursor);setMode('saved');navigate(workspace,value.template_id);
  };
  useEffect(()=>{
    let live=true;const generation=seq.current;
    void (async()=>{try{const s=await localRequest<{starters:TemplateStarter[]}>(local+'/setup',session.token);if(!live)return;setStarters(s.starters);if(!draftRef.current){const initial={id:crypto.randomUUID(),expected:null,name:s.starters[0].name,tags:s.starters[0].style_tags.join('，'),raw:rawLayout(s.starters[0].layout)};setDraft(initial);setBaseline(initial);}await refresh();const id=routeId||restored.selected;if(id&&live&&seq.current===generation)await inspect(id);}catch(e){if(live)setError((e as Error).message);}})();
    return()=>{live=false;seq.current++;};
  },[workspace,session.token]);
  useEffect(()=>{if(routeId&&routeId!==inspectedRef.current?.template_id&&starters.length)void perform(()=>inspect(routeId));},[routeId]);
  const edit=(changes:Partial<TemplateDraft>)=>{setDraft(v=>v?{...v,...changes}:v);setUploadText('');setMode('draft');};
  const updateLayout=(change:(v:TemplateLayout)=>void)=>{if(!layout)return;const next=structuredClone(layout);change(next);edit({raw:rawLayout(next)});};
  const replace=(next:TemplateDraft,base:TemplateDraft|null)=>{if(dirty)setReplacement({draft:next,baseline:base});else{setDraft(next);setBaseline(base);setMode('draft');}};
  const newDraft=()=>{const s=starters[0];if(s)replace({id:crypto.randomUUID(),expected:null,name:'未命名模板',tags:s.style_tags.join('，'),raw:rawLayout(s.layout)},null);};
  const upload=async(content:Blob):Promise<Artifact>=>{
    if(content.size>65536)throw new Error('模板文件超过64KiB，当前草稿和版本已保留。');
    const bytes=await content.arrayBuffer();const sha=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))).map(v=>v.toString(16).padStart(2,'0')).join('');
    const form=new FormData();form.set('purpose','template');form.set('file',content,'layout.json');
    return localRequest<Artifact>(base+'/artifacts',session.token,{method:'POST',headers:{'Idempotency-Key':'template-'+sha},body:form});
  };
  const importFile=async(file:File)=>{
    const artifact=await upload(file);const content=await verifiedArtifactBytes(workspace,session.token,artifact);const raw=new TextDecoder().decode(content),v=readTemplateLayout(raw);
    if(!v||templateLayoutErrors(v).length)throw new Error('当前页面不能显示此模板格式，原草稿保留。');
    if(draftRef.current)replace({...draftRef.current,raw:rawLayout(v)},baseline);
    setStatus('文件已校验；载入草稿后仍需保存模板版本。');
  };
  const save=async()=>{
    if(!draft||issues.length||!layout)return;const snapshot=structuredClone(draft),artifact=await upload(new Blob([snapshot.raw],{type:'application/json'}));
    const payload={name:snapshot.name.trim(),style_tags:templateTags(snapshot.tags),dimensions:{width:layout.canvas.width,height:layout.canvas.height},layout_artifact:artifact,expected_version:snapshot.expected,calculation_mode:'evaluation',purpose:'analytics'};
    const path=base+'/templates/'+snapshot.id+'/versions';pending.current=pendingSubmission(pending.current,JSON.stringify({path,payload}),crypto.randomUUID());persist(key+':pending',pending.current);
    const result=await command<{data:{template:TemplateDetail['template']}}>(path,session.token,payload,'PUT',pending.current.key);
    pending.current=null;persist(key+':pending',null);
    const next={...snapshot,expected:result.data.template.version,name:result.data.template.name,tags:result.data.template.style_tags.join('，')};setDraft(next);setBaseline(next);
    await refresh();await inspect(snapshot.id);setMode('draft');setStatus('模板版本已保存。继续编辑会建立下一版本，当前历史保留。');
  };
  const archive=async()=>{if(!inspected)return;const h=inspected.head;await command(local+'/'+h.id+':archive',session.token,{expected_revision:h.revision,archived:!h.archived});await refresh();await inspect(h.id);setStatus(h.archived?'模板已恢复到使用中。':'模板已归档，历史和当前草稿保留，可随时恢复。');};
  const download=async()=>{if(!inspected)return;const a=inspected.template.layout_artifact,bytes=await verifiedArtifactBytes(workspace,session.token,a);const href=URL.createObjectURL(new Blob([bytes],{type:'application/json'}));const link=document.createElement('a');link.href=href;link.download='aiec-template-'+a.version.sha256.slice(0,12)+'.json';link.click();setTimeout(()=>URL.revokeObjectURL(href),15000);setStatus('固定JSON已核对摘要并交给浏览器下载。');};
  const shown=mode==='saved'?inspected?.layout||null:layout,shownName=mode==='saved'?inspected?.template.name:draft?.name;
  const selectedOutside=!!inspected&&!rows.some(r=>r.head.id===inspected.template_id);
  return <>
    {error&&<section className="template-error" role="alert"><h2 tabIndex={-1} ref={alertRef}>操作未完成，输入已保留</h2><p>{error}</p>{inspected&&<button className="button secondary" disabled={busy} onClick={()=>void perform(()=>inspect(inspected.template_id))}>读取最新固定版本</button>}</section>}
    {status&&<p className="template-status" role="status">{status}</p>}
    <div className="template-toolbar"><p>本机模板 · {dirty?'草稿有未保存修改':'本地草稿无修改'} · {savedLocally?'输入随刷新保留':'浏览器未保存草稿，请先保存版本'}</p><button className="button secondary" disabled={busy||!starters.length} onClick={newDraft}>新建模板</button><button className="button secondary" disabled={busy||!draft} onClick={()=>{if(draft){setDraft({...draft,id:crypto.randomUUID(),expected:null,name:(draft.name.slice(0,95)+' 副本').trim()});setBaseline(null);setMode('draft');setStatus('已建立新模板草稿，原模板与版本保留；保存后加入模板库。');}}}>复制草稿为新模板</button><button className="button primary" disabled={busy||!draft?.name.trim()||!!issues.length||tags.length>30||tags.some(t=>t.length>80)} onClick={()=>void perform(save)}>{busy?'正在处理…':'保存模板版本'}</button></div>
    <div className="template-workbench">
      <aside className="template-library"><h2>模板库</h2><form className="template-filters" onSubmit={e=>{e.preventDefault();const query=templateSearch(width,height,style,archived);void perform(async()=>{await refresh(query);setApplied(query);});}}>
        <div className="template-two"><label className="form-field">宽度 px<input type="number" min="1" max="10000" value={width} onChange={e=>setWidth(e.target.value)}/></label><label className="form-field">高度 px<input type="number" min="1" max="10000" value={height} onChange={e=>setHeight(e.target.value)}/></label></div>
        <label className="form-field">风格标签<input value={style} maxLength={80} placeholder="例如：简洁" onChange={e=>setStyle(e.target.value)}/></label><label className="form-field">范围<select value={String(archived)} onChange={e=>setArchived(e.target.value==='true')}><option value="false">使用中</option><option value="true">已归档</option></select></label><button className="button secondary" disabled={busy}>检索模板</button><button className="button quiet" type="button" disabled={busy} onClick={()=>void perform(async()=>{setWidth('');setHeight('');setStyle('');setArchived(false);const q=templateSearch('','','',false);await refresh(q);setApplied(q);})}>清除筛选</button>
      </form><p className="template-note">列表保留上次检索时的版本，检索可更新。</p>{templateSearch(width,height,style,archived)!==applied&&<p className="template-note">筛选条件尚未应用，请点击“检索模板”。</p>}
      {selectedOutside&&<p className="template-note">当前查看的模板不在此页结果中，草稿与选择均保留。</p>}
      <div className="template-list">{rows.map(r=><button className="template-row" key={r.head.id} disabled={busy} aria-pressed={inspected?.template_id===r.head.id} onClick={()=>void perform(()=>inspect(r.head.id))}><strong>{r.template.name}</strong><span>{r.template.dimensions.width} × {r.template.dimensions.height} · 第{r.head.sequence}版</span><small>{r.template.style_tags.join(' / ')||'未设置风格'}{r.head.archived?' · 已归档':''}</small></button>)}{!rows.length&&<p>没有符合条件的模板。可清除筛选，或新建并保存模板。</p>}</div>{cursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(()=>refresh(applied,cursor))}>加载更多模板</button>}
      </aside>
      <section className="template-canvas"><div className="section-heading"><h2>排版凭样</h2><span>{shown?`${shown.canvas.width} × ${shown.canvas.height} px`:'尚无有效画布'}</span></div><div role="group" aria-label="模板查看范围" className="template-view"><button className="button secondary" aria-pressed={mode==='draft'} onClick={()=>setMode('draft')}>编辑草稿</button><button className="button secondary" disabled={!inspected} aria-pressed={mode==='saved'} onClick={()=>setMode('saved')}>查看固定版本</button></div><p>{mode==='saved'?'固定版本：':'当前草稿：'}<strong>{shownName||'尚未选择'}</strong>{mode==='saved'&&inspected?' · 第'+inspected.sequence+'版':''}</p><div className="template-mat"><TemplateProof layout={shown} label={(shownName||'模板')+'的图文位置示意'}/></div><p className="template-note">图中内容是位置示意。占位文字按区域缩放方便核对位置，框内字号以右侧属性为准；真实文案是否溢出需在图文合成时检查。</p>
      {inspected&&<section className="template-fixed"><h3>固定版本与维护</h3><p>{inspected.template.name} · 第{inspected.sequence}版 · {inspected.head.archived?'已归档':'使用中'}{inspected.head.current_version.id!==inspected.template.version.id?' · 当前正查看旧版':''}</p><p>{inspected.template.version.sha256.slice(0,16)} · {new Date(inspected.saved_at).toLocaleString()}</p><div className="template-actions"><button className="button secondary" disabled={busy||inspected.head.archived} onClick={()=>replace(draftFromTemplate(inspected),draftFromTemplate(inspected))}>载入此版到编辑草稿</button><button className="button quiet" disabled={busy} onClick={()=>void perform(download)}>下载固定JSON</button><button className="button quiet" disabled={busy} onClick={()=>void perform(archive)}>{inspected.head.archived?'恢复模板':'归档模板'}</button></div><p>从旧版载入时，以当前保存版本为基点建立下一版；保存仍会校验并发修改。</p><details><summary>版本历史（读取不覆盖草稿）</summary>{history.map(r=><button className="template-row" key={r.template.version.id} aria-pressed={inspected.template.version.id===r.template.version.id} disabled={busy} onClick={()=>void perform(()=>inspect(r.template.version.id,true))}><strong>第{r.sequence}版 · {r.template.name}</strong><span>{new Date(r.saved_at).toLocaleString()} · {r.template.version.sha256.slice(0,12)}</span></button>)}{historyCursor&&<button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{const id=inspected.template_id,p=await localRequest<Page<TemplateRecord>>(local+'/'+id+'/history?limit=20&cursor='+encodeURIComponent(historyCursor),session.token);setHistory(old=>mergePages(old,p.items,r=>r.template.version.id));setHistoryCursor(p.page.next_cursor);})}>加载更早版本</button>}</details></section>}
      </section>
      <aside className="template-inspector"><h2>编辑属性</h2>{draft&&<><p>{draft.expected?'维护已有模板':'新模板，尚未保存'}{mode==='saved'?'；右侧仍是当前编辑草稿。':''}</p><label className="form-field">模板名称<input maxLength={100} value={draft.name} disabled={busy} onChange={e=>edit({name:e.target.value})}/></label><label className="form-field">风格标签<input value={draft.tags} maxLength={2500} disabled={busy} onChange={e=>edit({tags:e.target.value})}/><small>多个标签用逗号分开，最多30个。</small></label><label className="form-field">起始版式<select value="" disabled={busy} onChange={e=>{const s=starters[Number(e.target.value)];if(s)edit({raw:rawLayout(s.layout)});}}><option value="">选择后替换草稿版式</option>{starters.map((s,i)=><option key={s.name} value={i}>{s.name} · {s.layout.canvas.width}×{s.layout.canvas.height}</option>)}</select></label>
      {layout&&<><div className="template-two">{(['width','height'] as const).map(k=><label className="form-field" key={k}>{k==='width'?'画布宽度':'画布高度'}<input type="number" min={64} max={4096} value={layout.canvas[k]} disabled={busy} onChange={e=>updateLayout(v=>{v.canvas[k]=Number(e.target.value);})}/></label>)}</div><label className="form-field">画布底色<input type="color" value={layout.canvas.background} disabled={busy} onChange={e=>updateLayout(v=>{v.canvas.background=e.target.value;})}/></label><h3>图文位置</h3>{layout.layers.map((l,i)=><details key={l.id} className="template-layer"><summary>{l.kind==='subject'?'商品图':templateLabels[l.role!]} · {l.width}×{l.height}</summary><div className="template-two">{(['x','y','width','height'] as const).map(k=><label className="form-field" key={k}>{({x:'横向位置',y:'纵向位置',width:'区域宽度',height:'区域高度'})[k]}<input type="number" value={l[k]} disabled={busy} onChange={e=>updateLayout(v=>{v.layers[i][k]=Number(e.target.value);})}/></label>)}</div>{l.kind==='text'&&<><label className="form-field">字号 px<input type="number" value={l.font_size} min={8} max={400} disabled={busy} onChange={e=>updateLayout(v=>{v.layers[i].font_size=Number(e.target.value);})}/></label><label className="form-field">文字颜色<input type="color" value={l.color} disabled={busy} onChange={e=>updateLayout(v=>{v.layers[i].color=e.target.value;})}/></label><label className="form-field">对齐<select value={l.align} disabled={busy} onChange={e=>updateLayout(v=>{v.layers[i].align=e.target.value as TemplateLayer['align'];})}><option value="left">左对齐</option><option value="center">居中</option><option value="right">右对齐</option></select></label></>}</details>)}</>}
      <section className="template-checks"><h3>排版检查</h3>{issues.length?<ul>{issues.map(v=><li key={v}>{v}</li>)}</ul>:<p>画布、颜色和位置均可保存。真实文案及商品图仍需单独核对。</p>}{tags.length>30||tags.some(t=>t.length>80)?<p>标签最多30个，每个最多80字。</p>:null}</section>
      <details><summary>上传或编辑JSON布局</summary><label className="form-field">模板JSON文件<input type="file" accept="application/json,.json" disabled={busy} onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void perform(()=>importFile(file));}}/></label><p>最多64KiB，只支持本格式的画布和图文位置。</p><label className="form-field">布局JSON<textarea rows={12} value={draft.raw} disabled={busy} spellCheck={false} onChange={e=>edit({raw:e.target.value})}/></label><button className="button quiet" disabled={busy} onClick={()=>void perform(async()=>{await upload(new Blob([draft.raw],{type:'application/json'}));setUploadText('JSON已通过服务端校验，尚未保存模板版本。');})}>校验当前JSON</button>{uploadText&&<p role="status">{uploadText}</p>}</details><p className="template-note">仅保存本机测试模板。本页不生成文案、不合成或发布广告。</p></>}</aside>
    </div>
    {replacement&&<Modal title="载入内容到编辑草稿" onClose={()=>setReplacement(null)}><div className="modal-body"><p>这会替换当前未保存的草稿。已保存模板版本和历史保留。</p><p>载入：{replacement.draft.name}</p></div><footer className="modal-footer"><button className="button secondary" onClick={()=>setReplacement(null)}>继续编辑原草稿</button><button className="button primary" onClick={()=>{setDraft(replacement.draft);setBaseline(replacement.baseline);setMode('draft');setReplacement(null);}}>确认载入草稿</button></footer></Modal>}
  </>;
}
