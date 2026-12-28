import type {Version} from './local-api';
export type EntityKind='brand'|'product'|'variant';
export const entityKinds:Record<EntityKind,string>={brand:'品牌',product:'商品',variant:'规格'};
export type ReferenceEntry={id:string;kind:EntityKind;canonical_name:string;aliases:string[]};
export type ReferenceCatalog={catalog_id:string;name:string;entries:ReferenceEntry[];active:boolean;version:Version;created_at:string};
export type ReferenceRow={id:string;kind:EntityKind;name:string;aliases:string};
export type CatalogDraft={id:string;name:string;rows:ReferenceRow[];active:boolean;expected:Version|null};
export type CatalogPending={path:string;body:string;key:string};
export type ReferenceMatch={entry_id:string;kind:EntityKind;canonical_name:string;alias:string;position:{start:number;end:number;offset_unit:'utf16_code_unit'}};
export type ReferencePreview={catalog_version:Version;matches:ReferenceMatch[];ambiguous:{reason:string;candidates:ReferenceMatch[]}[];identity_or_business_claim_verified:false};
const uuid=(v:unknown):v is string=>typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
const version=(v:unknown):v is Version=>!!v&&typeof v==='object'&&uuid((v as Version).id)&&Number.isSafeInteger((v as Version).revision)&&(v as Version).revision>0&&/^[a-f0-9]{64}$/.test((v as Version).sha256);
export function newCatalog(id:string,rowId:string):CatalogDraft{return {id,name:'',rows:[{id:rowId,kind:'brand',name:'',aliases:''}],active:true,expected:null};}
export function catalogDraft(value:ReferenceCatalog):CatalogDraft{return {id:value.catalog_id,name:value.name,active:value.active,expected:value.version,rows:value.entries.map(e=>({id:e.id,kind:e.kind,name:e.canonical_name,aliases:e.aliases.join('\n')}))};}
export function restoreCatalogDraft(raw:string|null):CatalogDraft|null{
 try{
  if(!raw||raw.length>2200000)return null;
  const v=JSON.parse(raw) as CatalogDraft;
  return v&&uuid(v.id)&&typeof v.name==='string'&&v.name.length<=200&&typeof v.active==='boolean'&&(v.expected===null||version(v.expected))&&Array.isArray(v.rows)&&v.rows.length>=1&&v.rows.length<=500&&new Set(v.rows.map(r=>r.id)).size===v.rows.length&&v.rows.every(r=>uuid(r.id)&&Object.hasOwn(entityKinds,r.kind)&&typeof r.name==='string'&&r.name.length<=1000&&typeof r.aliases==='string'&&r.aliases.length<=20020)?v:null;
 }catch{return null;}
}
export function catalogPayload(draft:CatalogDraft,confirmed:boolean){
 if(!confirmed)throw new Error('请先确认词表内容及可用于当前本机分析的范围。');
 if(!draft.name.trim())throw new Error('请填写词表名称。');
 const entries=draft.rows.map((r,i)=>{
  if(!r.name.trim())throw new Error('第'+(i+1)+'条需要规范名称。');
  const aliases=r.aliases===''?[r.name]:r.aliases.split('\n').filter(a=>a!=='');
  if(!aliases.length||aliases.length>20||new Set(aliases).size!==aliases.length)throw new Error('第'+(i+1)+'条需1至20个不重复别名，一行一个。');
  if(aliases.some(a=>!a.trim()||a.length>1000||/[\u0000-\u001f]/u.test(a)))throw new Error('第'+(i+1)+'条包含过长或不可读别名。');
  return {id:r.id,kind:r.kind,canonical_name:r.name,aliases};
 });
 if(entries.reduce((n,e)=>n+e.aliases.length,0)>5000)throw new Error('整份词表最多5000个别名。');
 const value={name:draft.name,entries,active:draft.active,expected_version:draft.expected,confirmed_reference_content:true};
 if(new TextEncoder().encode(JSON.stringify(value)).length>1048576)throw new Error('词表超过1MiB，请拆成较小词表。');
 return value;
}
export function restoreCatalogPending(raw:string|null,workspace:string):CatalogPending|null{
 try{
  if(!raw||raw.length>2200000)return null;
  const p=JSON.parse(raw) as CatalogPending,prefix='/local/workspaces/'+workspace+'/support/entities/catalogs/';
  if(!p||typeof p.path!=='string'||!p.path.startsWith(prefix)||!uuid(p.path.slice(prefix.length))||!uuid(p.key)||typeof p.body!=='string'||p.body.length>1048576)return null;
  const body=JSON.parse(p.body);
  if(!body||!Array.isArray(body.entries)||body.confirmed_reference_content!==true)return null;
  return p;
 }catch{return null;}
}
