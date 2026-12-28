import {parseCsv,type CsvDocument} from './data-preparation.ts';
import {commonLookFields,type LookSource,type FeatureInput,type LookReport} from './local-lookalike.ts';
import {isAmount,type Member} from './member-model.ts';

export const tkLimits={bytes:10*1024*1024,records:100000,columns:40};
export const tkMinimum=1000;
export const tkTypes=['Email','Phone','MAID'] as const;
export type TkType=typeof tkTypes[number];
export const tkScale={NARROW:'较小 · 更相似',BALANCED:'均衡',BROAD:'较大 · 覆盖更广'};
export type Plan={
  id:string;created:string;name:string;source:string;fileCount:number|null;region:string;
  scale:keyof typeof tkScale;os:string;placement:string;includeSource:boolean;audience:string;reach:string;
};
export function readCsv(text:string,tk=false){
  const parsed=parseCsv(text,',',tk?tkLimits:undefined);
  if(!parsed.document)throw new Error(parsed.error||'请检查 CSV 内容。');
  if(!parsed.document.records.length)throw new Error('文件只有表头，请添加用户后重新选择。');
  return parsed.document;
}
function validEmail(value:string){
  const [user,host,...rest]=value.split('@');
  if(!host||rest.length||value.length>254||user.length>64||!user||/^[=+.\-]|[.]$|[.][.]|[\s,;<>:"\\]/.test(user))return false;
  const parts=host.split('.');
  return parts.length>=2&&parts.every(s=>/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(s))&&!/^\d+$/.test(parts.at(-1)!);
}
export function checkFile(doc:CsvDocument,column:number,kind:TkType){
  const valid=new Set<string>(),bad:number[]=[];
  let duplicates=0;
  for(const r of doc.records){
    let value=r.cells[column]?.trim()||'';
    if(kind==='Phone')value=value.replace(/[ ()-]/g,'');
    else value=value.toLowerCase();
    const ok=kind==='Email'?validEmail(value)
      :kind==='Phone'?/^\+[1-9]\d{6,14}$/.test(value)
      :/^[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}$/.test(value)&&!/^0{8}-(?:0{4}-){3}0{12}$/.test(value);
    if(!ok)bad.push(r.startLine);
    else if(valid.has(value))duplicates++;
    else valid.add(value);
  }
  return {values:[...valid],duplicates,bad};
}
export function csvText(rows:string[][],spreadsheet=false){
  return rows.map(row=>row.map(cell=>{
    const value=spreadsheet&&/^(?:\s*[=+@-]|[\t\r\n]|0\d+$|\d{15,}$)/.test(cell)?"'"+cell:cell;
    return /[",\n\r]/.test(value)?'"'+value.replaceAll('"','""')+'"':value;
  }).join(',')).join('\r\n')+'\r\n';
}
export const identity=(person:Member,keys:string[])=>keys.map(k=>person.values[k]?.trim()||'');
export const keyOf=(values:string[])=>JSON.stringify(values);
export function matchSeeds(input:string[][],keys:string[],people:Member[]){
  const known=new Map<string,number>();
  for(const p of people){
    const key=keyOf(identity(p,keys));
    known.set(key,(known.get(key)||0)+1);
  }
  const seen=new Set<string>(),matched:string[][]=[],missing:string[][]=[];
  let duplicates=0,invalid=0;
  for(const values of input){
    const items=values.map(value=>value.trim()),key=keyOf(items);
    if(items.length!==keys.length||items.some(v=>!v||/[\n\r\0]/.test(v))){invalid++;continue;}
    if(seen.has(key)){duplicates++;continue;}
    seen.add(key);
    if(known.get(key)===1)matched.push(items);
    else missing.push(items);
  }
  return {matched,missing,duplicates,invalid};
}
export function sameUsers(a:LookSource,b:Pick<LookSource,'identity_fields'|'consumer_namespace'>){
  return a.consumer_namespace===b.consumer_namespace&&keyOf(a.identity_fields)===keyOf(b.identity_fields);
}
export function compatible(a:LookSource,b:LookSource){
  return sameUsers(a,b)&&a.mapping_version.sha256===b.mapping_version.sha256&&a.mapping_version.id===b.mapping_version.id&&a.mapping_version.revision===b.mapping_version.revision;
}
export type Choice=FeatureInput&{label:string;hint:string;enabled:boolean};
export function compareChoices(a:LookSource,b:LookSource,people:Member[]):Choice[]{
  const currency=a.fields.find(f=>/^(币种|货币|currency|currency_code)$/i.test(f.label));
  const units=new Set(people.map(p=>currency?p.values[currency.id]:null));
  const result:Choice[]=[];
  for(const field of commonLookFields(a,b)){
    const {id,label,type}=field;
    if(id===currency?.id||type==='timestamp'||/(邮箱|手机|电话|地址|姓名|证件|身份证|编号|用户标识|email|phone|(^|[_ ])id$|device.?id|maid)/i.test(label))continue;
    const number=type==='decimal'||type==='integer';
    const amount=isAmount(field)||/消费|金额|客单价|总额|spend|amount|revenue/i.test(label);
    if(amount&&currency&&(units.size!==1||[...units].some(v=>!v)))continue;
    let low=null,high=null;
    if(number){
      const values=people.map(p=>p.values[id]).filter(Boolean).map(Number).filter(Number.isFinite);
      if(!values.length||new Set(values).size===1)continue;
      low=String(Math.min(0,...values));high=String(Math.max(...values));
      if(/[eE]/.test(low+high))continue;
    }else if(!id.startsWith('tag:')&&new Set(people.map(p=>p.values[id]).filter(v=>v!=null)).size<2)continue;
    const preferred=amount||/会员等级|复购次数|购买次数|订单数|tier|order_count/i.test(label);
    result.push({field_id:id,label,enabled:preferred&&!id.startsWith('tag:'),weight:amount?'4':'1',range_min:low,range_max:high,
      hint:number?'数值越接近越相似，参考范围 '+low+' ~ '+high:type==='string_list'?'共同项越多越相似':id.startsWith('tag:')?'比较是否都有这个标签':'取值相同得分'});
  }
  if(!result.some(item=>item.enabled)&&result.length)result[0].enabled=true;
  return result.sort((a,b)=>Number(b.enabled)-Number(a.enabled)||Number(b.weight)-Number(a.weight));
}
export function selectedRows(report:LookReport){
  return report.rows.filter(row=>row.disposition==='selected').sort((a,b)=>(a.rank??0)-(b.rank??0));
}
export function planSteps(plan:Plan){
  return [
    ...(plan.fileCount===null?[]:['创建自定义受众，选择「客户文件」，上传已下载的 '+plan.fileCount+' 条标识。命名为「'+plan.source+'」，等 TikTok 匹配完成。']),
    '在受众管理器中选择「创建受众 → 相似受众」，来源选「'+plan.source+'」。',
    [plan.region,plan.placement,plan.os,tkScale[plan.scale],plan.includeSource?'包含种子用户':'排除种子用户'].join(' · ')+'。',
    '名称填写「'+plan.name+'」。确认创建后，回到受众管理器查看处理状态和可用人数。'
  ];
}
