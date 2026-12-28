import { useEffect, useRef, useState } from 'react';
import { ArrowRight, Check, CloudUpload, Database, Download, FileSpreadsheet, History, LoaderCircle, Plug, Sparkles } from 'lucide-react';
import { Modal, PageHeader } from '../components/Shared';
import { connect, integrationService, type CustomerResult, type Context, type HistoryItem } from '../integration-service';
import { memberExample, prepareFiles, type FilePart } from '../integration-model';
import type { ApiSource } from '../local-api-source';
import { IntegrationConnector, download, type Connector } from './IntegrationConnector';
import { IntegrationRules, type Selection } from './IntegrationRules';
import { IntegrationResults } from './IntegrationResults';
import '../integration.css';

const methods = [
  {id:'csv', name:'CSV 文件', desc:'导入一份或多份会员表', icon:FileSpreadsheet},
  {id:'mysql', name:'MySQL', desc:'读取自有商城用户表', icon:Database},
  {id:'api', name:'API 接口', desc:'接入第三方平台用户', icon:Plug},
] as const;
const batchTime = new Intl.DateTimeFormat('zh-CN',{year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false});
const titles = ['选择数据源','确认清洗规则','查看结果'];
type Method = 'csv' | Connector;

function rememberedSpace() {
  try { return sessionStorage.getItem('aiec-local-workspace') || ''; } catch { return ''; }
}

// Keep only file names and row counts in this tab. No raw customer rows go into Web Storage.
function fileParts(workspace:string, result:CustomerResult, parts?:FilePart[]):FilePart[] {
  const key='aiec-integration-files:'+workspace+':'+result.snapshot.version.id;
  try {
    if(parts && parts.length>1) sessionStorage.setItem(key,JSON.stringify(parts));
    const cached = JSON.parse(sessionStorage.getItem(key) || '[]');
    if(Array.isArray(cached) && cached.every(p=>typeof p?.name==='string' && Number.isInteger(p.count) && p.count>0)
        && cached.reduce((n,p)=>n+p.count,0)===result.quality.input_count) return cached;
  } catch { /* Record numbers still refer to the combined file. */ }
  return parts || [];
}
export default function DataIntegration({requested,requestedSpace,onReport}: {
  requested:string|null; requestedSpace:string|null; onReport:(workspace:string,id:string)=>void;
}) {
  const [ctx, setContext] = useState<Context>();
  const [sources, setSources] = useState<ApiSource[]>([]);
  const [method, setMethod] = useState<Method>('csv');
  const [selection, select] = useState<Selection>();
  const [result, setResult] = useState<CustomerResult>();
  const [parts, setParts] = useState<FilePart[]>([]);
  const [error, fail] = useState('');
  const [busy, setBusy] = useState('');
  const [drag, setDrag] = useState(false);
  const [history, setHistory] = useState<HistoryItem[]>();
  const [cursor, setCursor] = useState<string|null>(null);
  const input = useRef<HTMLInputElement>(null);
  const epoch = useRef(0);
  const step = result ? 2 : selection ? 1 : 0;
  const space = ctx?.session.workspaces.find(w=>w.id===ctx.workspace)?.name || '';
  const scope = (id:number) => {
    if (id !== epoch.current) throw new Error('页面或数据源已切换。');
  };
  async function perform(label:string, run:(id:number)=>Promise<void>) {
    const id=++epoch.current;
    setBusy(label); fail('');
    try { await run(id); }
    catch (e) {
      if (id===epoch.current) {
        if ((e as {status?:number}).status===401) setContext(undefined);
        if (requested && !result) onReport('', '');
        fail(e instanceof TypeError ? '无法连接数据服务，请检查本机服务后重试。' : (e as Error).message);
      }
    } finally { if (id===epoch.current) setBusy(''); }
  }
  const api=(id:number, context=ctx!)=>integrationService(context,()=>scope(id),s=>{if(id===epoch.current)setBusy(s);});
  function initialize(workspace = requestedSpace || rememberedSpace()) {
    void perform('正在连接测试空间',async id=>{
      const context=await connect(workspace);
      scope(id);
      setContext(context);
      try {
        sessionStorage.setItem('aiec-local-session',JSON.stringify(context.session));
        sessionStorage.setItem('aiec-local-workspace',context.workspace);
      } catch { /* The current tab remains usable. */ }
      if (requested && !result) {
        if (requestedSpace !== context.workspace || !/^[0-9a-f-]{36}$/i.test(requested)) {
          throw new Error('这批数据不属于当前空间，请从导入记录重新选择。');
        }
        setBusy('正在恢复上次的清洗结果');
        const restored = await api(id,context).report(requested);
        scope(id);
        setParts(fileParts(context.workspace, restored));
        setResult(restored);
      } else if (method!=='csv') setSources((await api(id,context).sources()).items);
    });
  }
  useEffect(()=>{
    const timer = window.setTimeout(() => initialize(), 0);
    return ()=>{window.clearTimeout(timer);epoch.current++;};
  },[]);
  useEffect(()=>{window.scrollTo({top:0,behavior:'instant'});},[step]);
  useEffect(()=>{if (error) document.getElementById('import-error')?.focus();},[error]);
  function changeMethod(next:Method) {
    fail(''); setMethod(next);
    if (next!=='csv' && ctx) void perform('正在检查已授权连接', async id=>{
      const data=await api(id).sources();
      setSources(data.items);
    });
  }
  function reset() {
    if (requested) onReport('', '');
    setResult(undefined); select(undefined); fail(''); setHistory(undefined);
    if (method!=='csv') changeMethod(method);
  }
  function chooseFiles(files: File[]) {
    if (!files.length || !!busy) return;
    void perform('正在检查文件', async id=>{
      if (files.some(f=>!f.name.toLowerCase().endsWith('.csv'))) throw new Error('请选择 CSV 文件。Excel 工作簿可以先另存为 CSV UTF-8。');
      if (files.reduce((n,f)=>n+f.size,0)>1024*1024) throw new Error('文件总大小超过 1 MB，请分批导入。');
      const inputs=await Promise.all(files.map(async f=>{
        const data=await f.arrayBuffer();
        try { return {name:f.name, text:new TextDecoder('utf-8',{fatal:true}).decode(data)}; }
        catch {throw new Error(f.name+' 编码无法识别。请先另存为 CSV UTF-8。');}
      }));
      scope(id);
      select({kind:'file',file:prepareFiles(inputs)});
    });
  }
  function openHistory(more=false) {
    void perform('正在读取导入记录', async id=>{
      const page = await api(id).history(more && cursor ? cursor : '');
      scope(id);
      setHistory([...(more && history ? history : []),...page.items]);
      setCursor(page.page.next_cursor);
    });
  }
  function showRecord(id:string) {
    setHistory(undefined);
    void perform('正在读取标准化数据',async ticket=>{
      const record=await api(ticket).report(id);
      scope(ticket);
      setParts(fileParts(ctx!.workspace, record));
      setResult(record);select(undefined);onReport(ctx!.workspace,record.snapshot.version.id);
    });
  }
  return <div className="di">
    <PageHeader title="多维数据整合" description="导入各渠道的用户资料，自动去重、统一格式并填补空值，生成可用于用户画像的数据。"
      action={<>
        {ctx && ctx.session.workspaces.length>1 && <select aria-label="数据所在空间" disabled={!!busy || step!==0} value={ctx.workspace}
          onChange={e=>{setSources([]);setContext(undefined);initialize(e.target.value);}}>
          {ctx.session.workspaces.map(w=><option key={w.id} value={w.id}>{w.name}</option>)}
        </select>}
        <button className="button secondary" onClick={()=>openHistory()} disabled={!ctx || !!busy}><History size={16}/>导入记录</button>
      </>}/>
    <div className="di-card">
      <ol className="di-steps" aria-label="导入进度">
        {titles.map((s,i)=><li key={s} aria-current={step===i?'step':undefined} className={i<=step?'is-done':''}>
          <span>{i<step?<Check size={15}/>:i+1}</span>{s}
        </li>)}
      </ol>
      <div className="di-panel">
        {error && <div id="import-error" tabIndex={-1} className="di-error" role="alert">{error} {!ctx && <button className="text-button" disabled={!!busy} onClick={()=>initialize()}>重新连接</button>}</div>}
        {busy && <div role="status" className="di-progress"><span><LoaderCircle size={17}/>{busy}…</span></div>}
        {result && ctx ? <IntegrationResults key={result.snapshot.version.id} result={result} parts={parts} workspace={ctx.workspace} onNew={reset}/> :
         selection ? <IntegrationRules selection={selection} busy={busy || (!ctx?'未连接':'')} space={space} onBack={reset}
          onRun={plan=>void perform('正在读取用户资料',async id=>{
            const data=await api(id).run(plan);
            scope(id);
            setParts(fileParts(ctx!.workspace, data, selection.kind==='file' ? selection.file.parts : undefined));
            setResult(data);onReport(ctx!.workspace,data.snapshot.version.id);
          })}/> :
        <fieldset disabled={!!busy || !ctx} className="di-fieldset">
          <h2>从哪里导入用户数据？</h2>
          <div className="di-methods" role="group" aria-label="数据源类型">
            {methods.map(({id,name,desc,icon:Icon})=><button key={id} className={'di-method '+id} aria-pressed={id===method} onClick={()=>changeMethod(id)}>
              <span className="di-icon"><Icon size={21}/></span><span><strong>{name}</strong><small>{desc}</small></span>
              <span className="di-radio"/>
            </button>)}
          </div>
          {method==='csv'?<>
            <div className={'di-drop'+(drag?' is-drag':'')} onDragOver={e=>{e.preventDefault();setDrag(true);}} onDragLeave={()=>setDrag(false)}
              onDrop={e=>{e.preventDefault();setDrag(false);if(ctx)chooseFiles([...e.dataTransfer.files]);}}>
              <CloudUpload size={34} strokeWidth={1.7}/>
              <h3>拖放 CSV 文件到这里</h3>
              <p>支持 UTF-8 编码，合计不超过 1 MB、500 条。多份文件需使用相同列名。</p>
              <input hidden type="file" aria-label="选择 CSV 文件" multiple accept=".csv,text/csv" ref={input} onChange={e=>{
                chooseFiles([...(e.target.files||[])]);e.target.value='';
              }}/>
              <div className="di-actions">
                <button className="button primary" onClick={()=>input.current?.click()}>选择文件</button>
                <button className="button secondary" onClick={()=>download('\uFEFF'+memberExample.split('\n')[0]+'\r\n','用户数据模板.csv')}><Download size={15}/>下载模板</button>
              </div>
            </div>
            <div className="di-example">
              <Sparkles size={20}/>
              <div><h3>第一次使用？试试示例数据</h3><p>用 6 条虚构会员记录，查看重复用户、城市缺失和币种格式不一致如何处理。</p></div>
              <button className="button secondary" onClick={()=>{fail('');select({kind:'file',file:prepareFiles([{name:'示例会员.csv',text:memberExample}])});}}>
                使用示例数据<ArrowRight size={15}/></button>
            </div>
          </> : <IntegrationConnector key={method} kind={method} sources={sources} refresh={()=>changeMethod(method)} onNext={select} onFile={()=>changeMethod('csv')}/>}
          <p className="di-caption">{space && space+' · '}仅供测试，请使用虚构数据。确认规则后才会提交并保存。</p>
        </fieldset>}
      </div>
    </div>
    {history && <Modal title="导入记录" onClose={()=>setHistory(undefined)}>
      <div className="modal-body di-history">
        <p>「{space}」中已标准化的用户数据</p>
        {!history.length && <p>暂无记录。完成第一次标准化后，可在这里重新查看结果。</p>}
        {history.map(r=><button key={r.version.id} onClick={()=>showRecord(r.version.id)}><span>{r.name}<time dateTime={r.asOf}>{r.asOf && batchTime.format(new Date(r.asOf))}</time></span><small>{r.accepted_count.value} 条可用</small><ArrowRight size={16}/></button>)}
        {cursor && <button disabled={!!busy} onClick={()=>openHistory(true)}>更多记录</button>}
      </div>
    </Modal>}
  </div>;
}
