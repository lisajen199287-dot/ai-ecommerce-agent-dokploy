import {useEffect,useRef,useState} from 'react';
import {ArrowRight,Download,ImagePlus,Layers,LoaderCircle,Sparkles} from 'lucide-react';
import {PageHeader} from '../components/Shared';
import {connect,type Context} from '../integration-service';
import {catalog,checkDesign,reviewAd,generateAd,generateVisual,getCutout,readAsset,removeBackground,type AdCopy,type Cutout,type Design,type SavedDesign} from '../creative-service';
import {previewTemplate,presets,sizeOf,visualPlan} from '../creative-layout';
import {CreativeTemplates,DesignButton,useBlob} from './CreativeTemplates';
import '../member.css';
import '../guided-creative.css';

function fromSession(key:string):AdCopy|undefined {
  try {
    const data=JSON.parse(sessionStorage.getItem(key)||'null');
    if (typeof data?.text==='string' && typeof data.title==='string' && Array.isArray(data.risks)) return data;
  } catch { sessionStorage.removeItem(key); }
}

function Studio({ctx,openLibrary}:{ctx:Context;openLibrary:boolean}) {
  const scope=ctx.workspace;
  const copyKey='aiec-art-copy:'+scope,cutKey='aiec-art-cut:'+scope,designKey='aiec-art-design:'+scope;
  const [library,manage]=useState(openLibrary);
  const [locked,lock]=useState(false);
  const [saved,update]=useState<SavedDesign[]>([]);
  const [selected,select]=useState(()=>sessionStorage.getItem(designKey)||presets[0].id);
  const [cutout,setCutout]=useState<Cutout>();
  const [copy,setCopy]=useState<AdCopy|undefined>(()=>fromSession(copyKey));
  const [edited,markEdited]=useState(false);
  const [details,describe]=useState(copy?.prompt || '');
  const submitting=useRef(false);
  const [style,choose]=useState(copy?.style || '场景种草');
  const [error,warn]=useState('');
  const [loading,load]=useState(true);
  const [cutting,cut]=useState(false);
  const [generating,setGenerating]=useState(false);
  const [preview,show]=useState<Blob>();
  const [result,finish]=useState<Blob>();
  const [previewError,fail]=useState('');
  const upload=useRef<HTMLInputElement>(null);
  const life=useRef<AbortController>(new AbortController());
  const design=saved.find(d=>d.id===selected) || presets.find(d=>d.id===selected) || presets[0];
  const list=presets.includes(design)?presets:[design,...presets.slice(0,2)];
  const original=useBlob(cutout?.original),png=useBlob(cutout?.png);
  const previewUrl=useBlob(preview),resultUrl=useBlob(result);
  const busy=generating || cutting || loading || locked;
  useEffect(()=>{
    const task=life.current=new AbortController();
    const previous=sessionStorage.getItem(cutKey);
    (async()=>{
      try {
        const items=await catalog(ctx);
        if (task.signal.aborted) return;
        update(items);
        if (previous) {
          try {
            const image=await getCutout(ctx,previous);
            if (!task.signal.aborted) setCutout(image);
          } catch {
            if (!task.signal.aborted) { sessionStorage.removeItem(cutKey);warn('上次的商品图已失效，请重新上传。'); }
          }
        }
      } catch (e) { if (!task.signal.aborted) warn((e as Error).message); }
      finally { if (!task.signal.aborted) load(false); }
    })();
    return ()=>task.abort();
  },[ctx,cutKey]);
  useEffect(()=>{
    if (result || library || loading || generating) return;
    let active=true;
    fail('');show(undefined);
    (async()=>{
      const bg=design.background?await readAsset(ctx,design.background):undefined;
      if (!active) return;
      const image=await previewTemplate(design,bg,cutout?.png,copy);
      if (active) show(image);
    })().catch(e=>{if(active) fail(e.message);});
    return ()=>{active=false;};
  },[ctx,design,cutout,copy,result,library,loading,generating]);
  function pick(d:Design) {
    sessionStorage.setItem(designKey,d.id);
    select(d.id);manage(false);warn('');finish(undefined);
  }
  function changeCopy(next?:AdCopy) {
    if (next) sessionStorage.setItem(copyKey,JSON.stringify(next));
    else sessionStorage.removeItem(copyKey);
    setCopy(next);markEdited(false);finish(undefined);warn('');
  }
  async function uploadProduct(file:File) {
    if (busy) return;
    cut(true);warn('');finish(undefined);
    const {signal}=life.current;
    try {
      const value=await removeBackground(ctx,file,signal);
      if (signal.aborted) return;
      if (cutout && value.id!==cutout.id && copy && !copy.picked) { changeCopy();describe(''); }
      sessionStorage.setItem(cutKey,value.id);
      setCutout(value);
    } catch (e) { if (!signal.aborted) warn((e as Error).message+(cutout?' 已保留原商品图。':'')); }
    finally { if (!signal.aborted) cut(false); }
  }
  async function compose() {
    if (busy || submitting.current) return;
    if (copy && !copy.text.trim()) {warn('请补充文案内容，或点击修改提示词。');return;}
    if (!copy && !details.trim()) {warn('请输入提示词，例如「日常通勤卖点图」。');return;}
    const {signal}=life.current;
    submitting.current=true;
    warn('');finish(undefined);setGenerating(true);
    try {
      await checkDesign(ctx,design);
      signal.throwIfAborted();
      let words=copy;
      if (!words) {
        words=await generateAd(ctx,details.trim(),style,signal);
        signal.throwIfAborted();
        changeCopy(words);
      } else if (edited) {
        const risks=await reviewAd(ctx,words.text,signal);
        signal.throwIfAborted();
        words={...words,risks};
        changeCopy(words);
      }
      if (words.picked) { words={...words,picked:false};changeCopy(words); }
      const request=visualPlan(design,cutout?.id || '',words);
      const poster=await generateVisual(ctx,request,signal);
      signal.throwIfAborted();
      finish(poster);fail('');
    } catch (e) { if (!signal.aborted) warn((e as Error).message); }
    finally { submitting.current=false; if (!signal.aborted) setGenerating(false); }
  }
  return <>
    <PageHeader title={library?'创意模板库':'AI 图文创意生成'}
      description={library?'上传和维护不同尺寸、风格的模板，选好后返回制图。':'用一句话描述想要的画面。上传商品图后，AI 会参考商品外观设计场景和排版。'}
      action={ctx.session.workspaces.length>1?<select aria-label="经营空间" value={scope} disabled={busy}
        onChange={e=>{location.hash='#/ads/creative?workspace='+encodeURIComponent(e.target.value)+(library?'&run=templates':'');}}>
        {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}
      </select>:undefined}/>
    {loading?<p className="mp-quiet" role="status">正在打开制图工具…</p>:library?
      <CreativeTemplates ctx={ctx} items={saved} selected={design.id} update={items=>{
        update(items);if (!presets.includes(design) && !items.some(d=>d.id===design.id)) {
          select(presets[0].id);sessionStorage.removeItem(designKey);finish(undefined);
        }
      }} pick={pick} back={()=>manage(false)} busy={busy} lock={lock}/>:
      <div className="art-columns">
        <section className="mp-panel art-steps">
          <section>
            <div className="mp-between">
              <h2><b>1</b>商品智能抠图<small>选填</small></h2>
              {cutout && <div className="mp-inline">
                <button className="text-button" disabled={busy} onClick={()=>upload.current?.click()}>更换商品图</button>
                <button className="text-button" disabled={busy} onClick={()=>{
                  sessionStorage.removeItem(cutKey);setCutout(undefined);finish(undefined);warn('');
                }}>移除</button>
              </div>}
            </div>
            <input hidden type="file" ref={upload} accept="image/png,image/jpeg,image/webp" onChange={e=>{
              const f=e.target.files?.[0];e.target.value='';if (f) void uploadProduct(f);
            }}/>
            {cutting?<div className="art-upload" role="status"><LoaderCircle className="art-spin" size={20}/>正在识别商品，去除背景…</div>:
              cutout?<div className="art-pair">
                <img src={original} alt="商品原图"/><ArrowRight size={16}/>
                <img className="art-checker" src={png} alt="透明底商品图"/>
                <a className="text-button" href={png} download="商品透明底图.png"><Download size={15}/>下载透明图</a>
              </div>:<button className="art-upload" disabled={busy} onClick={()=>upload.current?.click()}>
                <ImagePlus size={22}/>上传商品图<span>JPG、PNG、WebP · 12 MB 以内</span>
              </button>}
            {!cutting && <p>{cutout?'棋盘格表示透明背景。':'上传即确认这张公开或示例图片可保存并用于抠图。'}</p>}
          </section>
          <section>
            <div className="mp-between">
              <h2><b>2</b>选择模板</h2>
              <button className="text-button" disabled={busy} onClick={()=>manage(true)}><Layers size={15}/>模板库</button>
            </div>
            <div className="art-options">{list.map(d=><DesignButton key={d.id} ctx={ctx} design={d} selected={d.id===design.id}
              pick={()=>pick(d)} disabled={generating}/>)}</div>
          </section>
          <section>
            <div className="mp-between">
              <h2><b>3</b>{copy?'AI 文案':'创意提示词'}{copy && <small>{copy.style}</small>}</h2>
              {copy?<button className="text-button" disabled={busy} onClick={()=>{describe(copy.prompt || details);changeCopy();}}>修改提示词</button>:
              <select aria-label="文案风格" disabled={generating} value={style} onChange={e=>choose(e.target.value)}>
                {['场景种草','理性说明','促销吼叫'].map(s=><option key={s}>{s}</option>)}
              </select>}
            </div>
            {copy?<div className="art-copy">
              <textarea aria-label="修改 AI 文案" rows={2} maxLength={2000} disabled={busy} value={copy.text} onChange={e=>{
                setCopy({...copy,text:e.target.value,risks:[]});markEdited(true);finish(undefined);warn('');
              }}/>
              {!!copy.risks.length && <p role="alert">请核实风险用词「{copy.risks.map(r=>r.term).join('、')}」</p>}
            </div>:<textarea aria-label="创意提示词" rows={2} maxLength={12000} value={details} disabled={generating}
              onChange={e=>{warn('');describe(e.target.value);}} placeholder="想做什么样的图？例如「日常通勤卖点图」「周末出游，清新自然风」。"/>}
            <p>{copy?'请核对文案。':'输入创意，AI 自动写文案。'}{!busy && <a href={'#/ads/copywriting?workspace='+encodeURIComponent(scope)}>
              {copy?'换一条 AI 文案':'去 AI 文案生成选文案'}</a>}</p>
          </section>
          <p className="art-consent">生成时会将文案{cutout?'、抠图后的商品图':''}{design.background?'、模板底图':''}和提示词发送到云端，并消耗额度。</p>
          {error && <div className="mp-error" role="alert">{error}</div>}
          <button className="button primary art-submit" disabled={busy} onClick={compose}>
            {generating?<><LoaderCircle className="art-spin" size={17}/>正在生成</>:<><Sparkles size={16}/>{result?'重新生成':'一键合成'}</>}
          </button>
        </section>
        <section className="mp-panel art-output">
          <div className="mp-between">
            <h2>{generating?'图片预览':result?'AI 生图完成':error?'未生成图片':'模板示意'}</h2>
            <span>{sizeOf(design)} px</span>
          </div>
          <div className="art-board">
            {generating?<p className="mp-inline" role="status"><LoaderCircle size={22} className="art-spin"/>正在生成</p>
              :result?resultUrl && <img src={resultUrl} alt="生成的广告图"/>
              :previewError?<p>{previewError}</p>
              :previewUrl?<img src={previewUrl} alt="排版参考，尚未生成广告图"/>:<p>正在加载模板…</p>}
          </div>
          <div className="mp-between" role="status">
            {result?<><p>PNG · {sizeOf(design)} px</p>
              {resultUrl && <a className="button primary" href={resultUrl} download={'AI 商品广告图-'+sizeOf(design)+'.png'}>
                <Download size={16}/>下载图片</a>}</>
              :<p>{generating?'请保持页面打开。':error?'上图仅为模板示意。请检查左侧提示。':'上图仅供参考，点击「一键合成」生成广告图。'}</p>}
          </div>
        </section>
      </div>}
  </>;
}

export default function GuidedCreative({params}:{params:URLSearchParams}) {
  const [ctx,set]=useState<Context>();
  const [error,warn]=useState('');
  const [attempt,retry]=useState(0);
  const workspace=params.get('workspace')||'';
  useEffect(()=>{
    let active=true;
    warn('');
    connect(workspace||sessionStorage.getItem('aiec-local-workspace')||'').then(c=>{
      if (!active) return;
      if (workspace && c.workspace!==workspace) throw new Error('当前经营空间不可用，请重新进入。');
      sessionStorage.setItem('aiec-local-workspace',c.workspace);set(c);
    }).catch(e=>{if(active) warn(e.message);});
    return ()=>{active=false;};
  },[workspace,attempt]);
  return <section className="mp art">
    {ctx?<Studio ctx={ctx} openLibrary={params.get('run')==='templates'}/>:error?
      <div className="mp-error" role="alert">{error} <button className="text-button" onClick={()=>retry(x=>x+1)}>重新连接</button></div>:
      <p role="status">正在打开 AI 图文创意生成…</p>}
  </section>;
}
