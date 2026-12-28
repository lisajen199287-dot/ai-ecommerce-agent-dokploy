import {useEffect,useRef,useState,type ReactNode} from 'react';
import {Check,ChevronRight,FileUp} from 'lucide-react';
import {readCsv} from '../growth-model';
import type {CsvDocument} from '../data-preparation';
const errText=(e:unknown)=>e instanceof Error?e.message:'请检查 CSV 内容。';
export function Steps({step,tk=false}:{step:number;tk?:boolean}){
  return <ol className="ga-steps" aria-label="扩展步骤">{['选择种子人群',tk?'设置投放范围':'设置相似条件',tk?'去 TikTok 创建':'查看并下载'].map((v,i)=>
    <li key={v} aria-current={i===step?'step':undefined} className={i<=step?'active':''}><span>{i<step?<Check size={14}/>:i+1}</span>{v}{i<2&&<ChevronRight size={15}/>}</li>)}</ol>;
}
export function CsvPicker({name,onFile,onClear,tk=false}:{name:string;onFile:(doc:CsvDocument,name:string)=>void;onClear:()=>void;tk?:boolean}){
  const [problem,setProblem]=useState(''),counter=useRef(0);
  useEffect(()=>()=>{counter.current++;},[]);
  async function read(file:File){
    const n=++counter.current;
    onClear();setProblem('');
    try{
      if(file.size>(tk?10:1)*1024*1024)throw new Error('请使用不超过 '+(tk?10:1)+' MB 的 CSV。');
      const bytes=await file.arrayBuffer();
      if(n!==counter.current)return;
      let text;
      try{text=new TextDecoder('utf-8',{fatal:true}).decode(bytes);}catch{throw new Error('无法读取，请将文件另存为 CSV UTF-8。');}
      onFile(readCsv(text,tk),file.name);
    }catch(e){if(n===counter.current)setProblem(errText(e));}
  }
  return <div><label className="ga-upload"><FileUp size={19}/>{name||'选择 CSV 文件'}<input type="file" accept=".csv,text/csv" aria-label="选择 CSV 文件" onChange={e=>{
    const file=e.target.files?.[0];if(file)void read(file);e.target.value='';
  }}/></label>{problem&&<div className="mp-error" role="alert">{problem}</div>}</div>;
}
export function Field({label,children}:{label:string;children:ReactNode}){
  return <label className="ga-field"><span>{label}</span>{children}</label>;
}

