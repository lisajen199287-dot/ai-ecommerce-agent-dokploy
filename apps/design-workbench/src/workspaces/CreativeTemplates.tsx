import {useEffect,useRef,useState} from 'react';
import {ArrowLeft,Check,Upload} from 'lucide-react';
import type {Context} from '../integration-service';
import {readTemplateLayout,templateLayoutErrors,templateTags} from '../local-templates';
import {arrange,previewTemplate,placements,presets,sizeOf,type Placement} from '../creative-layout';
import {archiveDesign,catalog,readAsset,saveDesign,uploadImage,type Design,type SavedDesign} from '../creative-service';

export function useBlob(blob?:Blob) {
  const [url,set]=useState('');
  useEffect(()=>{
    if (!blob) { set(''); return; }
    const value=URL.createObjectURL(blob);
    set(value);
    return ()=>URL.revokeObjectURL(value);
  },[blob]);
  return url;
}

export function Sample({ctx,design,mini=false}:{ctx:Context;design:Design;mini?:boolean}) {
  const [blob,show]=useState<Blob>();
  const [failed,fail]=useState(false);
  const src=useBlob(blob);
  useEffect(()=>{
    let active=true;
    fail(false);
    show(undefined);
    const file=mini && design.preview || design.background;
    (async()=>{
      const bg=file?await readAsset(ctx,file):undefined;
      if (active) {
        const rendered=await previewTemplate(design,bg,undefined,undefined,mini);
        if (active) show(rendered);
      }
    })().catch(()=>{if (active) fail(true);});
    return ()=>{active=false;};
  },[ctx,design,mini]);
  return failed?<span>无法预览</span>:src?<img src={src} alt=""/>:null;
}

export function DesignButton({ctx,design,selected,pick,disabled}:{ctx:Context;design:Design;selected:boolean;pick:()=>void;disabled:boolean}) {
  return <button className="art-choice" aria-pressed={selected} onClick={pick} disabled={disabled}>
    <span><Sample design={design} ctx={ctx} mini/>{selected && <i><Check size={12} strokeWidth={3}/></i>}</span>
    <strong>{design.name}</strong><small>{sizeOf(design)}</small>
  </button>;
}

type Props={ctx:Context;selected:string;items:SavedDesign[];update:(items:SavedDesign[])=>void;
  back:()=>void;pick:(design:Design)=>void;lock:(value:boolean)=>void;busy:boolean};

function Editor({ctx,old,cancel,onSaved,busy,lock}:{ctx:Context;old?:SavedDesign;cancel:()=>void;
  onSaved:(d:SavedDesign)=>void;busy:boolean;lock:(v:boolean)=>void}) {
  const [draft,set]=useState<Design|undefined>(old);
  const [name,rename]=useState(old?.name||'');
  const [tags,style]=useState(old?.tags.join('，')||'');
  const [error,warn]=useState('');
  const file=useRef<HTMLInputElement>(null);
  const [position,move]=useState<Placement|''>('');
  const ink=draft?.layout.layers.find(l=>l.role==='headline')?.color||'#1e293b';

  async function load(f:File) {
    lock(true);warn('');
    try {
      let item:Design;
      let next:Placement|''='';
      if (/\.json$/i.test(f.name)) {
        if (f.size>65536) throw new Error('排版文件最大为 64 KB。');
        const layout=readTemplateLayout(await f.text());
        if (!layout) throw new Error('无法读取排版文件，请使用项目模板 JSON 或上传图片。');
        item={id:'',name,tags:[],layout};
      } else {
        const source=await uploadImage(ctx,f);
        const {width,height}=source.dimensions;
        next=width/height>1.24?'left':'above';
        const layout=arrange(width,height,next,ink);
        item={id:'',name,tags:[],background:source.artifact,preview:source.preview,layout};
      }
      const issue=templateLayoutErrors(item.layout)[0];
      if (issue) throw new Error(issue);
      if (!name) rename(f.name.replace(/\.[^.]+$/,'').slice(0,100));
      set(item);move(next);
    } catch (e) {warn((e as Error).message);}
    finally {lock(false);}
  }
  async function submit() {
    if (!draft || !name.trim() || !templateTags(tags).length) { warn('请上传模板并填写名称和风格。');return; }
    warn('');lock(true);
    try {onSaved(await saveDesign(ctx,{...draft,name,tags:templateTags(tags)},old));}
    catch(e) {warn((e as Error).message);}
    finally {lock(false);}
  }
  return <section className="mp-panel">
    <div className="mp-between"><h2>{old?'编辑模板':'上传模板'}</h2>
      <button className="text-button" onClick={cancel} disabled={busy}>取消</button></div>
    <div className="art-columns art-editor">
      <div className="mp-form">
        <div>
          <input type="file" hidden ref={file} accept="image/jpeg,image/png,image/webp,.json" onChange={e=>{
            const f=e.target.files?.[0];e.target.value='';if (f) void load(f);
          }}/>
          <button className="button secondary" disabled={busy} onClick={()=>file.current?.click()}><Upload size={15}/>{draft?'更换模板文件':'选择模板文件'}</button>
          <p>上传留有商品和文字位置的 PNG、JPG、WebP 底图，或已有的模板 JSON。图片按原尺寸保存，每边 64 至 4096 像素。</p>
        </div>
        <label>模板名称<input value={name} maxLength={100} disabled={busy} onChange={e=>rename(e.target.value)} placeholder="例如 夏日上新方图"/></label>
        <label>风格<input value={tags} maxLength={120} disabled={busy} onChange={e=>style(e.target.value)} placeholder="例如 清新、简约，多个风格用逗号隔开"/></label>
        {draft && <div className="mp-inline">
          <label>图文排版<select disabled={busy} value={position} onChange={e=>{
            const p=e.target.value as Placement, {width,height,background}=draft.layout.canvas;
            set({...draft,layout:arrange(width,height,p,ink,background)});move(p);
          }}>
            {!position && <option value="">沿用原排版</option>}
            {Object.entries(placements).map(([k,v])=><option key={k} value={k}>{v}</option>)}
          </select></label>
          <label>文字颜色<input type="color" value={ink} disabled={busy} onChange={e=>{
            const layers=draft.layout.layers.map(l=>l.kind==='text'?{...l,color:e.target.value}:l);
            set({...draft,layout:{...draft.layout,layers}});
          }}/></label>
        </div>}
        {error && <div className="mp-error" role="alert">{error}</div>}
        <button className="button primary" disabled={busy} onClick={submit}>{busy?'处理中…':'保存并使用'}</button>
      </div>
      <div className="art-board">{draft?<><Sample ctx={ctx} design={draft}/><small>{sizeOf(draft)} px</small></>:<p>上传后可预览图文排版</p>}</div>
    </div>
  </section>;
}

export function CreativeTemplates({ctx,items,update,pick,back,selected,lock,busy}:Props) {
  const [editor,edit]=useState<SavedDesign|null|undefined>();
  const [archived,show]=useState<SavedDesign[]|null>(null);
  const [error,warn]=useState('');
  async function toggle(item?:SavedDesign) {
    lock(true);warn('');
    try {
      if (item) {
        await archiveDesign(ctx,item);
        update(await catalog(ctx));
      }
      if (!item || archived) show(await catalog(ctx,true));
    } catch (e) {warn((e as Error).message);}
    finally {lock(false);}
  }
  if (editor!==undefined) return <Editor old={editor||undefined} ctx={ctx} busy={busy} lock={lock} cancel={()=>edit(undefined)}
    onSaved={d=>{update([d,...items.filter(x=>x.id!==d.id)]);pick(d);}}/>;
  return <section className="mp-panel">
    <div className="mp-between">
      <button className="text-button" disabled={busy} onClick={back}><ArrowLeft size={16}/>返回制图</button>
      <div className="mp-inline">
        <button className="text-button" disabled={busy} onClick={()=>archived?show(null):void toggle()}>{archived?'查看可用模板':'已停用'}</button>
        <button className="button primary" disabled={busy} onClick={()=>edit(null)}><Upload size={16}/>上传模板</button>
      </div>
    </div>
    {error && <div className="mp-error" role="alert">{error}</div>}
    {archived?.length===0 && <p className="mp-quiet">暂无已停用的模板</p>}
    <div className="art-library">
      {(archived || [...items,...presets]).map(d=>{
        const saved=('version' in d)?d as SavedDesign:undefined;
        return <article key={d.id}>
          <div className="art-board"><Sample ctx={ctx} design={d} mini/></div>
          <strong>{d.name}</strong>
          <p>{sizeOf(d)} px · {d.tags.join('、')}{!saved && ' · 内置'}</p>
          <div className="mp-inline">
            {!archived && <button className="text-button" disabled={busy} onClick={()=>pick(d)}>{d.id===selected?'正在使用':'使用模板'}</button>}
            {saved && !archived && <button className="text-button" disabled={busy} onClick={()=>edit(saved)}>编辑</button>}
            {saved && <button className="text-button" disabled={busy} onClick={()=>toggle(saved)}>{archived?'恢复使用':'停用'}</button>}
          </div>
        </article>;
      })}
    </div>
  </section>;
}
