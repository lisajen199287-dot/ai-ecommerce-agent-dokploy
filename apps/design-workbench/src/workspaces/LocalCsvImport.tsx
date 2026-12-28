import {useEffect,useRef,useState,type RefObject} from 'react';
import {Upload,Undo2} from 'lucide-react';
import {parseCsv} from '../data-preparation';
import {localDatasetSamples} from '../local-dataset-samples';
import {editCsvDraft,initialFields,rawKindLabels,restoreCsvDraft,setCsvKind,type CsvImportDraft,type RawKind} from '../local-datasets';
import '../local-csv-import.css';

function stored(key:string){try{return sessionStorage.getItem(key);}catch{return null;}}
export function LocalCsvImport({workspace,disabled,onRegister,editorRef,kinds,draftNamespace='source'}:{workspace:string;disabled:boolean;kinds?:RawKind[];draftNamespace?:string;editorRef?:RefObject<HTMLTextAreaElement|null>;onRegister:(value:CsvImportDraft)=>Promise<boolean>}){
  const storage='aiec-local-'+draftNamespace+'-draft:'+workspace;
  const [draft,setDraft]=useState(()=>{const d=restoreCsvDraft(stored(storage));return kinds&&!kinds.includes(d.kind)?setCsvKind(d,kinds[0]):d;});
  const [confirmed,setConfirmed]=useState(false),[undo,setUndo]=useState<CsvImportDraft|null>(null);
  const [saved,setSaved]=useState(true),[error,setError]=useState(''),[sample,setSample]=useState('');
  const [reading,setReading]=useState(false),live=useRef(true),fileSequence=useRef(0);
  const [showAll,setShowAll]=useState(false);
  const blocked=disabled||reading;
  const [legacy]=useState(()=>stored('aiec-local-source-draft'));
  const file=useRef<HTMLInputElement>(null),errorHeading=useRef<HTMLHeadingElement>(null);
  const parsed=draft.text?parseCsv(draft.text):null,headers=parsed?.document?.headers||[];
  const candidates=initialFields(draft.kind,headers).identifierFields;
  const visibleHeaders=showAll||!candidates.length?headers:headers.filter(h=>candidates.includes(h)||draft.identifierFields.includes(h));
  const samples=localDatasetSamples.filter(s=>s.kind===draft.kind);
  const selected=samples.find(s=>s.key===sample)||samples[0];
  useEffect(()=>{live.current=true;return()=>{live.current=false;++fileSequence.current;};},[]);
  useEffect(()=>{try{sessionStorage.setItem(storage,JSON.stringify(draft));setSaved(true);}catch{setSaved(false);}},[draft,storage]);
  useEffect(()=>{if(error)errorHeading.current?.focus({preventScroll:true});},[error]);
  const change=(value:CsvImportDraft)=>{setDraft(value);setConfirmed(false);setUndo(null);setError('');};
  const replace=(value:CsvImportDraft)=>{setUndo(draft.text?draft:null);setDraft(value);setConfirmed(false);setError('');};
  const register=async()=>{if(await onRegister(draft)){setConfirmed(false);setUndo(null);}};
  return <section className="local-import local-csv-import" aria-label="资料类型与CSV登记">
    <div className="section-heading"><h2>登记一份CSV资料</h2><span>先选择资料类型，再核对字段与唯一键</span></div>
    {error&&<div className="inline-notice" role="alert"><h3 tabIndex={-1} ref={errorHeading}>文件尚未载入</h3><p>{error}</p></div>}
    <div className="local-csv-settings"><label className="form-field">资料类型<select value={draft.kind} disabled={blocked} onChange={e=>{change(setCsvKind(draft,e.target.value as RawKind));setSample('');}}>{Object.entries(rawKindLabels).filter(([key])=>!kinds||kinds.includes(key as RawKind)).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label><label className="form-field">来源名称<input maxLength={180} value={draft.name} disabled={blocked} onChange={e=>change({...draft,name:e.target.value})}/></label></div>
    <p>逗号分隔、UTF-8，最多1MB、500条。原文与长标识先保留；标准化时再明确选择金额、时间或缺失值的处理规则。</p>
    {samples.length>0&&<div className="local-csv-samples"><label className="form-field">可载入的测试样例<select value={selected?.key||''} disabled={blocked} onChange={e=>setSample(e.target.value)}>{samples.map(s=><option key={s.key} value={s.key}>{s.title}</option>)}</select></label><button className="button quiet" disabled={blocked} onClick={()=>{if(selected)replace(editCsvDraft({...draft,kind:selected.kind},selected.csv,selected.filename,true));}}>载入所选样例</button></div>}
    {undo&&<div className="local-csv-undo" role="status"><span>已替换编辑区，原草稿暂存。</span><button className="button quiet" disabled={blocked} onClick={()=>{setDraft(undo);setUndo(null);setConfirmed(false);}}><Undo2 size={16} aria-hidden="true"/>撤回替换</button></div>}
    {legacy&&!kinds&&!draft.text&&<div className="local-csv-legacy"><p>有一份旧版草稿未绑定经营空间，可载入到当前编辑区后重新核对。</p><button className="button secondary" disabled={blocked} onClick={()=>replace(restoreCsvDraft(legacy))}>载入旧版草稿</button></div>}
    <label className="form-field">CSV内容<textarea ref={editorRef} rows={6} value={draft.text} disabled={blocked} aria-invalid={!!parsed?.error} aria-describedby={parsed?.error?'local-csv-error':undefined} onChange={e=>change(editCsvDraft(draft,e.target.value))} placeholder="粘贴测试CSV，或载入样例"/></label>
    <input hidden ref={file} type="file" accept=".csv,text/csv" onChange={e=>{const source=e.target.files?.[0];if(source){const sequence=++fileSequence.current;setReading(true);void(async()=>{try{if(source.size>1024*1024)throw new Error('本地文件最多1MB。');const value=new TextDecoder('utf-8',{fatal:true}).decode(await source.arrayBuffer());if(live.current&&sequence===fileSequence.current)replace(editCsvDraft(draft,value,source.name.slice(0,180),true));}catch(failure){if(live.current&&sequence===fileSequence.current)setError(failure instanceof Error?failure.message:'请检查UTF-8编码的CSV文件。');}finally{if(live.current&&sequence===fileSequence.current)setReading(false);}})();}e.target.value='';}}/>
    {reading&&<p role="status">正在读取本机文件，现有草稿保留。</p>}<button className="button secondary" disabled={blocked} onClick={()=>file.current?.click()}><Upload size={16} aria-hidden="true"/>选择本机CSV</button>
    {parsed?.error&&<p className="field-error" role="alert" id="local-csv-error">{parsed.error}</p>}
    {!!headers.length&&<fieldset className="local-csv-fields"><legend>区分标识字段与共同唯一键</legend><p>消费者、商品等关联标识可原样保存；只有共同唯一键参与去重。标识字段不自动转换或填补。</p><p>当前显示{visibleHeaders.length}列，共{headers.length}列；全部列都会保存。共同唯一键已选{draft.identity.length}列（最多20列）。</p>{(visibleHeaders.length<headers.length||showAll)&&<button className="button quiet" disabled={blocked} onClick={()=>setShowAll(v=>!v)}>{showAll?"仅看标识候选":"展开全部列"}</button>}<div className="local-csv-field-heading"><span>文件列</span><span>原样标识</span><span>共同唯一键</span></div>{visibleHeaders.map(h=><div key={h} className="local-csv-field-row"><strong>{h}</strong><label><input type="checkbox" checked={draft.identifierFields.includes(h)} disabled={blocked} aria-label={'原样保留标识 '+h} onChange={e=>change({...draft,identifierFields:e.target.checked?[...draft.identifierFields,h]:draft.identifierFields.filter(v=>v!==h),identity:e.target.checked?draft.identity:draft.identity.filter(v=>v!==h)})}/><span className="local-csv-mobile-label">原样标识</span></label><label><input type="checkbox" checked={draft.identity.includes(h)} disabled={blocked||!draft.identifierFields.includes(h)} aria-label={'参与共同唯一键 '+h} onChange={e=>change({...draft,identity:e.target.checked?[...draft.identity,h]:draft.identity.filter(v=>v!==h)})}/><span className="local-csv-mobile-label">共同唯一键</span></label></div>)}</fieldset>}
    <label className="local-confirm"><input type="checkbox" checked={confirmed} disabled={blocked} onChange={e=>setConfirmed(e.target.checked)}/>此文件是允许本地保存的测试资料，不含真实客户个人信息；已核对{rawKindLabels[draft.kind]}及共同唯一键。</label>
    <button className="button primary" disabled={blocked||!confirmed||!draft.identity.length||draft.identity.length>20||!parsed?.document||!draft.name.trim()} onClick={()=>void register()}>{blocked?'正在处理…':'登记来源并保存原始版本'}</button>
    <p className="local-csv-draft-state">{saved?'当前经营空间的编辑草稿已保留；确认不会随刷新恢复。':'草稿尚未在此浏览器保存，当前内容仍保留；登记后可从已保存数据读取。'}</p>
  </section>;
}
