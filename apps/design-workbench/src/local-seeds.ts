import type {Job, Version} from './local-api.ts';
import type {Artifact} from './local-images.ts';
import {sameDefinition,definitionSubmission,type PendingSubmission} from './local-versioned.ts';

export type SeedSetup={usage_policy_ref:Version;processing_version:Version;maximum_bytes:number;maximum_rows:number;evaluation_only:true};
export type SeedBase={version:Version;name:string;consumer_namespace:string;identity_fields:string[];usage_policy_ref:Version;created_at:string;evaluation_only:true};
export type SeedMapping={version:Version;name:string;definition:{kind:'field_mapping';dataset_kind:string;identity_fields:string[];fields:{source_field:string;target:{id:string;label:string;type:string;required:boolean}}[]}};
export type SeedRow={number:number;line_start:number;line_end:number;raw_identity:string[];identity:string[]|null;disposition:'valid'|'duplicate'|'rejected';reason:string;duplicate_of:number|null};
export type SeedReport={input_count:number;valid:number;duplicates:number;rejected:number;identities:string[][];identity_fields:string[];rows:SeedRow[];input_versions:Version[]};
export type SeedCollection={version:Version;job_id:string;knowledge_base_version:Version;consumer_namespace:string;identity_fields:string[];file:Artifact;mapping_version:Version;processing_version:Version;validation_artifact:Artifact;identities:string[][];valid:number;duplicates:number;rejected:number;created_at:string;evaluation_only:true;advertising_eligibility:'unverified'};
export type SeedSummary=Pick<SeedCollection,'version'|'knowledge_base_version'|'consumer_namespace'|'valid'|'duplicates'|'rejected'|'created_at'>;
export type SeedJob=Job&{output_version:Version|null;input_versions:Version[]};
export type SeedAttempt={state:string;report:Artifact|null;previous_runs:unknown[]};
export type SeedColumn={source:string;target:string};
export type SeedDraft={kbId:string;mappingId:string;name:string;namespace:string;columns:SeedColumn[];method:'paste'|'file';text:string;artifact:Artifact|null;filename:string;jobId:string;seedId:string};

export const seedSample='consumer_id\nSYNTH-0001\n SYNTH-0001 \n900719925474099312345\n""\n';
export const freshSeedDraft=():SeedDraft=>({kbId:'',mappingId:'',name:'经营种子人群',namespace:'fictional-customers',columns:[{source:'consumer_id',target:'consumer_id'}],method:'file',text:'',artifact:null,filename:'',jobId:'',seedId:''});
const validVersion=(v:unknown):v is Version=>!!v&&typeof v==='object'&&/^[a-f0-9-]{36}$/.test((v as Version).id)&&Number.isSafeInteger((v as Version).revision)&&(v as Version).revision>0&&/^[a-f0-9]{64}$/.test((v as Version).sha256);
export function seedTextError(text:string):string{
  if(/\0|[\uD800-\uDFFF]/u.test(text))return '文字包含NUL或无效Unicode，请核对原输入。';
  if(new TextEncoder().encode(text).byteLength>1024*1024)return 'CSV超过1MiB，当前输入保留，未截断上传。';
  if(!text.trim())return '选择CSV文件，或填写要上传的CSV文字。';
  return '';
}
export function seedMappingDefinition(columns:SeedColumn[]){
  const fields=columns.map(c=>({source:c.source.trim(),target:c.target.trim()}));
  if(!fields.length||fields.length>40||fields.some(c=>!c.source||c.source.length>200||!c.target||c.target.length>100||/[\0\r\n]/.test(c.source+c.target))||
    new Set(fields.map(c=>c.source)).size!==fields.length||new Set(fields.map(c=>c.target)).size!==fields.length)
    throw new Error('填写1至40组非空且不重复的来源列和身份字段；保留原始标识，不转换为数字。');
  return {kind:'field_mapping' as const,dataset_kind:'consumer' as const,fields:fields.map(c=>({source_field:c.source,target:{id:c.target,label:c.target,type:'identifier' as const,required:true}})),identity_fields:fields.map(c=>c.target)};
}
export function seedInputKey(file:Artifact|null,kb:SeedBase|null,mapping:SeedMapping|null,setup:SeedSetup|null):string{
  return file&&kb&&mapping&&setup?JSON.stringify([file.version,kb.version,mapping.version,setup.usage_policy_ref,setup.processing_version]):'';
}
export function seedInputProblems(file:Artifact|null,kb:SeedBase|null,mapping:SeedMapping|null,setup:SeedSetup|null,confirmation:string):Record<string,string>{
  const errors:Record<string,string>={};
  if(!file)errors.file='先上传固定的种子CSV文件。';
  if(!kb)errors.kb='选择要存入的种子知识库。';
  if(!mapping)errors.mapping='选择消费者标识字段映射。';
  if(kb&&mapping&&!sameDefinition(kb.identity_fields,mapping.definition.identity_fields))errors.mapping='映射身份字段及顺序与目标知识库不同。';
  if(kb&&setup&&!sameDefinition(kb.usage_policy_ref,setup.usage_policy_ref))errors.kb='目标知识库的用途依据已改变，请重新核对。';
  if(!setup)errors.setup='先读取当前空间的用途及解析配置。';
  if(!confirmation||confirmation!==seedInputKey(file,kb,mapping,setup))errors.confirmation='核对当前文件、知识库、映射和本机分析用途后确认。';
  return errors;
}
export function restoreSeedDraft(raw:string|null):SeedDraft{
  const empty=freshSeedDraft();
  try{
    const v=JSON.parse(raw||'null');if(!v||typeof v!=='object'||Array.isArray(v))return empty;
    const text=typeof v.text==='string'&&!seedTextError(v.text)?v.text:'';
    const str=(name:string,max=100)=>typeof v[name]==='string'&&v[name].length<=max&&!v[name].includes('\0')?v[name]:empty[name as keyof SeedDraft] as string;
    const id=(name:string)=>typeof v[name]==='string'&&/^[a-f0-9-]{36}$/.test(v[name])?v[name]:'';
    const columns=Array.isArray(v.columns)&&v.columns.length>0&&v.columns.length<=40&&v.columns.every((c:SeedColumn)=>c&&typeof c.source==='string'&&typeof c.target==='string'&&c.source.length<=200&&c.target.length<=100)?v.columns.map((c:SeedColumn)=>({source:c.source,target:c.target})):empty.columns;
    const a=v.artifact;const artifact=a&&validVersion(a.version)&&a.media_type==='text/csv'&&a.download_state==='ready'&&Number.isSafeInteger(a.byte_length)&&a.byte_length>=0&&a.byte_length<=1024*1024&&Array.isArray(a.source_versions)&&a.source_versions.length<=100&&a.source_versions.every(validVersion)&&(a.expires_at===null||typeof a.expires_at==='string')?
      {version:a.version,media_type:a.media_type,byte_length:a.byte_length,download_state:a.download_state,expires_at:a.expires_at,source_versions:a.source_versions}:null;
    return {kbId:id('kbId'),mappingId:id('mappingId'),name:str('name'),namespace:str('namespace'),columns,method:v.method==='paste'?'paste':'file',text,artifact,filename:str('filename',200),jobId:id('jobId'),seedId:id('seedId')};
  }catch{return empty;}
}
export const seedJobName=(state:string)=>(({queued:'等待解析',running:'正在解析',succeeded:'种子集合已保存',failed:'本次导入失败',cancelled:'已停止，未保存集合'} as Record<string,string>)[state]||'状态待核对');
export const seedRowReason=(reason:string)=>(({column_count_mismatch:'列数与表头不一致',cell_limit_exceeded:'单元格超过10000字符',missing_identity:'标识缺失',invalid_identity:'标识过长或包含控制字符',duplicate_identity:'重复标识，不重复计入',trimmed_identity:'已修剪标识两端空白',identity_valid:'标识可解析'} as Record<string,string>)[reason]||'处理原因待核对');
export function seedPending(previous:PendingSubmission|null,payload:unknown,newKey:string):PendingSubmission{
  return definitionSubmission(previous,payload,newKey);
}
