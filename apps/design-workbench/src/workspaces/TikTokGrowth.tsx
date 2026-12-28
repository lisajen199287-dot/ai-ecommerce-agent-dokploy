import {useMemo,useState} from 'react';
import {ArrowRight,Download,ExternalLink,UsersRound} from 'lucide-react';
import type {CsvDocument} from '../data-preparation';
import {checkFile,csvText,planSteps,tkMinimum,tkScale,tkTypes,type Plan,type TkType} from '../growth-model';
import {localTime} from '../member-model';
import {downloadFile} from '../growth-service';
import {Steps,CsvPicker,Field} from './GrowthFields';

const help='https://ads.tiktok.com/resources/help/article/';
const template={Email:'example@example.com',Phone:'+12025550123',MAID:'e3df456a-56f8-4ef0-a59f-899c78d5f2e2'};
function load(key:string):Plan[]{
  try{
    const records=JSON.parse(localStorage.getItem(key)||'[]');
    return Array.isArray(records)?records.filter(p=>p&&['id','source','region','name','placement','created','os','reach','audience'].every(k=>typeof p[k]==='string')&&Object.hasOwn(tkScale,p.scale)):[];
  }catch{return [];}
}
export default function TikTokGrowth({space,history,start}:{space:string;history:boolean;start:string}){
  const key='aiec-tk-lookalike:v1:'+space;
  const [records,update]=useState(()=>load(key)),[plan,open]=useState<Plan>(),[stage,step]=useState(0);
  const [upload,toggle]=useState(false),[file,choose]=useState<CsvDocument>(),[filename,label]=useState(''),[column,map]=useState(-1);
  const [kind,identify]=useState<TkType>('Email'),[allowed,confirm]=useState(false),[source,setSource]=useState(''),[downloaded,mark]=useState(false);
  const [region,setRegion]=useState(''),[scale,size]=useState<Plan['scale']>('BALANCED'),[os,system]=useState('不限系统'),[includeSource,include]=useState(false);
  const [name,rename]=useState(''),[error,warn]=useState(''),[notice,report]=useState('');
  const check=useMemo(()=>file&&column>=0?checkFile(file,column,kind):undefined,[file,column,kind]);
  const canDownload=check&&check.values.length>=tkMinimum&&allowed;
  const canNext=source.trim()&&(!upload||canDownload&&downloaded);
  function resetFile(){
    choose(undefined);label('');map(-1);confirm(false);mark(false);
  }
  function change(n:number){
    step(n);report('');warn('');document.querySelector('.growth')?.scrollIntoView({block:'start'});
  }
  function persist(p:Plan){
    try{
      const next=[p,...load(key).filter(v=>v.id!==p.id)];
      localStorage.setItem(key,JSON.stringify(next));
      update(next);open(p);return true;
    }catch{warn('浏览器无法保存记录，请检查本地存储空间或权限。');return false;}
  }
  function create(){
    if(!canNext||!name.trim()||!region.trim())return;
    const p:Plan={id:plan?.id||crypto.randomUUID(),created:new Date().toISOString(),name:name.trim(),region:region.trim(),source:source.trim(),scale,os,placement:'TikTok',includeSource,
      fileCount:upload?check!.values.length:null,audience:'',reach:''};
    if(persist(p)){resetFile();change(2);}
  }
  function restart(){
    resetFile();toggle(false);setSource('');rename('');setRegion('');size('BALANCED');system('不限系统');include(false);open(undefined);change(0);
  }
  return <>
    {!history&&<Steps step={stage} tk/>}
    {error&&<div role="alert" className="mp-error">{error}</div>}
    {history&&!plan?<div className="mp-panel">
      <div className="mp-between"><h2>TikTok 创建记录</h2><a className="button primary" href={start}>新建扩展</a></div>
      <p>仅保存在当前浏览器和经营空间。平台结果由你手动登记。</p>
      {!records.length&&<p>还没有创建清单，可用已有受众或客户文件开始。</p>}
      {records.map(p=><div className="mp-between ga-row" key={p.id}><div><strong>{p.name}</strong><p>{p.region} · {localTime(p.created)} · {p.audience?'已登记受众 ID':'待去平台创建'}</p></div>
        <button className="button secondary" onClick={()=>{open(p);change(2);}}>查看清单</button></div>)}
    </div>:stage===0?<div className="mp-panel ga-stack">
      <div><h2><UsersRound size={19}/>用哪批客户在 TikTok 找新客？</h2>
        <p>在这里准备名单，生成操作清单。去 TikTok 广告后台确认后，平台才会在可投放人群中寻找相似用户。</p></div>
      <div className="ga-options" role="group" aria-label="TikTok 种子来源">
        <button aria-pressed={!upload} onClick={()=>{if(upload){toggle(false);setSource('');resetFile();}}}>已有 TikTok 受众</button>
        <button aria-pressed={upload} onClick={()=>{if(!upload){toggle(true);setSource('');}}}>准备客户文件</button>
      </div>
      {!upload?<div><Field label="TikTok 自定义受众名称或 ID"><input value={source} onChange={e=>setSource(e.target.value)} maxLength={100} placeholder="例如，近 90 天已付款客户"/></Field>
        <p>在广告后台「工具 → 受众管理器」找到可用的自定义受众，复制名称或 ID。这里不会查询你的广告账户。</p></div>
      :<>
        <div className="mp-between"><Field label="用什么识别客户"><select value={kind} onChange={e=>{identify(e.target.value as TkType);mark(false);confirm(false);
          map(file?.headers.findIndex(h=>h.toLowerCase()===e.target.value.toLowerCase())??-1);}}>
          <option value="Email">邮箱 Email</option><option value="Phone">手机号 Phone</option><option value="MAID">移动广告 ID（MAID）</option></select></Field>
          <button className="text-button" onClick={()=>downloadFile('TikTok-'+kind+'-模板.csv',csvText([[kind],[template[kind]]]))}>下载模板 CSV</button></div>
        <div><CsvPicker tk name={filename} onClear={resetFile} onFile={(document,name)=>{
          choose(document);label(name);map(document.headers.findIndex(h=>h.toLowerCase()===kind.toLowerCase()));
        }}/>
        <p>UTF-8 CSV，最多 10 MB、10 万条。至少准备 1,000 条有效标识，店内会员 ID 不能直接用于 TikTok。{kind==='Phone'?'手机号需带 + 和国家代码。':''} <a href={help+'how-to-create-a-custom-audience-with-a-customer-file?lang=en'} target="_blank" rel="noreferrer">文件规范</a></p></div>
        {file&&<Field label={'文件中哪一列是 '+kind+'？'}><select value={column} onChange={e=>{map(+e.target.value);mark(false);confirm(false);}}>
          <option value="-1">请选择</option>{file.headers.map((h,i)=><option value={i} key={i}>{h}</option>)}</select></Field>}
        {check&&<div className="ga-recap"><strong>有效 {check.values.length.toLocaleString('zh-CN')} 条</strong>　重复 {check.duplicates} 条 · 格式有误 {check.bad.length} 条
          {!!check.bad.length&&<p>请核对第 {check.bad.slice(0,6).join('、')} 行{check.bad.length>6?'等':''}，错误行不会导出。</p>}
          {check.values.length<tkMinimum?<p>还差 {tkMinimum-check.values.length} 条，请补充名单或改用已有受众。</p>:<p>仅导出去重后的 {kind} 列。可用人数以 TikTok 匹配结果为准。</p>}
        </div>}
        {check&&check.values.length>=tkMinimum&&<>
          <label className="ga-check"><input type="checkbox" checked={allowed} onChange={e=>confirm(e.target.checked)}/>我确认这些客户标识已获授权用于 TikTok 广告匹配。</label>
          <div className="mp-between"><button className="button secondary" disabled={!canDownload} onClick={()=>{
            downloadFile('TikTok-'+kind+'.csv',csvText([[kind],...check.values.map(v=>[v])]));mark(true);
          }}><Download size={16}/>{downloaded?'重新下载客户文件':'下载客户文件'}</button>
          <small>文件包含原始客户标识，请妥善保管，直接上传至广告后台。</small></div>
          <Field label="给这批客户起个名字"><input value={source} maxLength={100} onChange={e=>setSource(e.target.value)} placeholder="例如，近 90 天复购客户"/></Field>
        </>}
      </>}
      <div className="ga-footer mp-between"><small>{upload?'文件只在本页处理，切换页面后需重新选择。':'只需受众名称或 ID，无需下载客户名单。'}</small>
        <button className="button primary" disabled={!canNext} onClick={()=>change(1)}>设置投放范围<ArrowRight size={16}/></button></div>
    </div>:stage===1?<form className="mp-panel ga-stack ga-settings" onSubmit={e=>{e.preventDefault();create();}}>
      <div><h2>想在哪个市场找新客？</h2><p>种子为「{source}」，投放版位为 TikTok。请按广告账户实际可选范围填写。</p></div>
      <div className="ga-grid">
        <Field label="投放国家或地区"><input maxLength={100} value={region} onChange={e=>setRegion(e.target.value)} placeholder="例如，美国" required/></Field>
        <Field label="设备系统"><select value={os} onChange={e=>system(e.target.value)}>{['不限系统','Android','iOS'].map(s=><option key={s}>{s}</option>)}</select></Field></div>
      <div className="ga-grid"><Field label="相似受众规模"><select value={scale} onChange={e=>size(e.target.value as Plan['scale'])}>
        {Object.entries(tkScale).map(([k,v])=><option value={k} key={k}>{v}</option>)}</select></Field>

      <Field label="是否包含原来的客户"><select value={includeSource?'yes':'no'} onChange={e=>include(e.target.value==='yes')}>
        <option value="no">排除种子，优先找新客</option><option value="yes">同时覆盖种子和相似用户</option></select></Field></div>
      <p>规模越小，特征越接近老客。规模越大，可覆盖的人越多。</p>
      <Field label="相似受众名称"><input maxLength={100} value={name} placeholder="例如，美国复购客相似人群" onChange={e=>rename(e.target.value)} required/></Field>
      <div className="ga-footer mp-between"><button type="button" className="text-button" onClick={()=>change(0)}>返回选择种子</button>
        <button className="button primary" disabled={!region.trim()||!name.trim()}>生成操作清单<ArrowRight size={16}/></button></div>
    </form>:plan&&<div className="mp-panel ga-stack">
      <div className="mp-between"><div><h2>{plan.name}</h2><p>{plan.audience?'已手动登记，未连接平台核验。':'已在本机保存清单，尚未提交至 TikTok。'}</p></div>
        <a className="button primary" href="https://ads.tiktok.com/i18n/dashboard/" target="_blank" rel="noreferrer">打开 TikTok 广告后台<ExternalLink size={15}/></a></div>
      <ol className="ga-guide">{planSteps(plan).map((s,i)=><li key={i}>{s}</li>)}</ol>
      <div className="mp-between"><button className="text-button" onClick={()=>downloadFile('TikTok-受众创建清单.txt',planSteps(plan).map((s,i)=>(i+1)+'. '+s).join('\n'),'text/plain;charset=utf-8')}><Download size={16}/>下载操作清单</button>
        <a className="text-button" href={help+'create-lookalike-audience?lang=en'} target="_blank" rel="noreferrer">官方操作说明</a></div>
      <div className="ga-recap">平台生成的相似受众在广告组里选用。本页只记录受众 ID 和预计覆盖人数，无法下载平台用户名单。</div>
      <form className="ga-stack" onSubmit={e=>{e.preventDefault();
        const data=new FormData(e.currentTarget),audience=String(data.get('id')||'').trim(),reach=String(data.get('reach')||'').trim();
        if(audience&&persist({...plan,audience,reach}))report('已保存到当前浏览器的创建记录。');
      }}>
        <div className="ga-grid"><Field label="平台生成的受众 ID"><input name="id" placeholder="创建成功后再填" defaultValue={plan.audience} pattern="[0-9]+" title="填写数字受众 ID" maxLength={40} required/></Field>
          <Field label="预计覆盖人数（选填）"><input name="reach" placeholder="以 TikTok 后台为准" defaultValue={plan.reach} type="number" min="0" step="1"/></Field></div>
        <div className="ga-footer mp-between"><button className="button secondary">保存平台结果</button>
          {history?<button className="text-button" type="button" onClick={()=>{open(undefined);change(0);}}>返回创建记录</button>:<button className="text-button" type="button" onClick={restart}>新建扩展</button>}</div>
        {notice&&<p role="status">{notice}</p>}
      </form>
    </div>}
  </>;
}
