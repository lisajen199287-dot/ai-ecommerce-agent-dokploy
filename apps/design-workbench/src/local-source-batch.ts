import type {Quality,Summary,Version} from './local-api';
export type SourceChoice=Summary&{input_bytes?:number;state?:string};
const validVersion=(v:Version)=>v&&/^[a-f0-9-]{36}$/.test(v.id)&&v.revision===1&&/^[a-f0-9]{64}$/.test(v.sha256);

export function restoreSourceChoices(raw:string|null):SourceChoice[]|null{
  if(raw===null)return [];
  try{if(raw.length>100000)return null;const data=JSON.parse(raw);if(!Array.isArray(data)||data.length>99)return null;const ids=new Set<string>();const result:SourceChoice[]=[];
    for(const s of data){if(!s||!validVersion(s.version)||ids.has(s.version.id)||typeof s.name!=='string'||s.name.length>200||typeof s.kind!=='string'||s.kind.length>40||!Number.isSafeInteger(s.accepted_count?.value)||s.accepted_count.value<0)return null;ids.add(s.version.id);result.push({version:{id:s.version.id,revision:1,sha256:s.version.sha256},name:s.name,kind:s.kind,accepted_count:{value:s.accepted_count.value}});}return result;
  }catch{return null;}
}

export function sourceVersions(anchor:Version,additional:SourceChoice[]):Version[]{
  const versions=[anchor,...additional.map(s=>s.version)];
  if(versions.length>100||versions.some(v=>!validVersion(v))||new Set(versions.map(v=>v.id)).size!==versions.length)throw new Error('请选择1至100个不同的固定来源版本，不能重复当前来源。');
  return versions.map(v=>({...v}));
}

export function sourceRecordLabel(id:string,quality:Quality|null):string{
  const row=quality?.rows.find(r=>r.record_id===id);const sources=quality?.source_snapshots;
  if(row?.source_version&&row.source_record_id&&sources&&sources.length>1){const i=sources.findIndex(s=>s.version.id===row.source_version!.id);if(i>=0)return '来源'+(i+1)+' / 原记录'+row.source_record_id;}
  return '源记录'+id;
}
