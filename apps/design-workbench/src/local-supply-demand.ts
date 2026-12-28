import {parseCsv} from './data-preparation.ts';
import {dateValue} from './strict-time.ts';
import type {Job,Version} from './local-api';
export const supplyDemandFields={segment:'细分市场编号',label:'细分市场名称',category:'品类',market:'市场',time_zone:'经营时区',window_start:'统计窗开始',window_end:'统计窗结束',observed_at:'来源观测时点',count:'完整窗口计数',unit:'计数单位',coverage:'覆盖范围'} as const;
export type SupplyField=keyof typeof supplyDemandFields;
export type SupplyMapping=Record<SupplyField,string>;
export type SupplyAlgorithmDefinition={name:string;category:string;demand_fields:SupplyMapping;supply_fields:SupplyMapping;minimum_searches:string;maximum_listings:string;maximum_age_seconds:number;active:boolean};
export type SupplyAlgorithm={algorithm_id:string;version:Version;definition:SupplyAlgorithmDefinition;engine:{method:string};created_at:string};
export type SupplySource={version:Version;name:string;fields:{id:string;label:string;type:string}[];state:string;records:number;origin:string;role?:'demand'|'supply'};
export type ForecastContext={version:Version;report:{window:SupplyWindow};category:string|null;source_name:string|null;unit_conversion_applied:false};
export type SupplyWindow={start:string;end:string;market:string;time_zone:string};
export type SupplyObservation={count:string|null;record_ids:string[];observed_at:string|null;reason:string|null;unit?:string;coverage?:string};
export type SupplyRow={subject_id:string;segment:string;label:string;demand:SupplyObservation|null;supply:SupplyObservation|null;score:number|null;score_exact:{numerator:string;denominator:string}|null;qualifies:boolean;state:string;reasons:string[]};
export type SupplyResult={version:Version;payload:{_analysis_as_of:string;window:SupplyWindow;demand_snapshot:Version;supply_snapshot:Version;algorithm_version:Version;forecast_version:Version};analysis:{rows:SupplyRow[];excluded:{demand:{record_id:string;segment:string;reason:string}[];supply:{record_id:string;segment:string;reason:string}[]};formula:string};artifact:{version:Version};created_at:string;warning:string;applicability:string};
export type SupplyJob=Job&{input_versions:Version[];output_version:Version|null};
export type SupplyPending={kind:'import'|'algorithm'|'analysis'|'control';path:string;body:string;key:string};
const uuid=(v:unknown)=>typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
export function restoreSupplyPending(raw:string|null,w:string):SupplyPending|null{
 try{
  if(!raw||raw.length>4600000)return null;const p=JSON.parse(raw) as SupplyPending;
  if(!p||!uuid(p.key)||typeof p.body!=='string'||p.body.length>2200000||typeof p.path!=='string')return null;
  const native='/v1/workspaces/'+w,local='/local/workspaces/'+w+'/supply-demand';
  const pathOK=p.kind==='import'?p.path===native+'/datasets':p.kind==='analysis'?p.path===native+'/supply-demand:analyze':p.kind==='algorithm'?p.path.startsWith(local+'/algorithms/')&&uuid(p.path.slice((local+'/algorithms/').length)):p.kind==='control'?new RegExp('^'+native+'/jobs/[0-9a-f-]{36}:(cancel|retry)$','i').test(p.path):false;
  if(!pathOK)return null;JSON.parse(p.body);return p;
 }catch{return null;}
}
export function supplyMapping(source:SupplySource|undefined):SupplyMapping{
 return Object.fromEntries(Object.keys(supplyDemandFields).map(k=>[k,source?.fields.find(f=>f.id===k)?.id||source?.fields.find(f=>f.label===k)?.id||''])) as SupplyMapping;
}
function validInstant(v:string){const m=/^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:\d{2})$/i.exec(v);return !!m&&+m[1].slice(0,4)>0&&dateValue(m[1])!==null&&+m[2]<=23&&+m[3]<=59&&+m[4]<=59&&m[5]!=='-00:00'&&(m[5].toUpperCase()==='Z'||+m[5].slice(1,3)<=23&&+m[5].slice(4)<=59);}
export function supplyCsvDefinition(text:string){
 const parsed=parseCsv(text);if(!parsed.document)throw new Error(parsed.error||'请使用UTF-8逗号CSV。');
 const headers=['record_id',...Object.keys(supplyDemandFields)];
 if(parsed.document.headers.length!==headers.length||headers.some(k=>!parsed.document!.headers.includes(k)))throw new Error('本入口使用record_id及11个明确语义列，请按示例表头准备。');
 if(!parsed.document.records.length)throw new Error('CSV尚无观测记录。');
 if(parsed.document.rawHeaders.some((v,i)=>v!==parsed.document!.headers[i]))throw new Error('本入口需使用示例列名，未改写含空格的表头。');
 for(const r of parsed.document.records){const at=(k:string)=>r.cells[parsed.document!.headers.indexOf(k)];if(at('count')!==''&&!/^(?:0|[1-9][0-9]{0,29})$/.test(at('count')))throw new Error('第'+r.number+'行计数需为空或明确非负整数，原文未改写。');for(const k of ['window_start','window_end','observed_at'])if(at(k)!==''&&!validInstant(at(k)))throw new Error('第'+r.number+'行'+k+'需为空或有效绝对时刻，原文未改写。');}
 const idIndex=parsed.document.headers.indexOf('record_id'),ids=parsed.document.records.map(r=>r.cells[idIndex]);
 if(ids.some(v=>!v||Array.from(v).length>256)||new Set(ids).size!==ids.length)throw new Error('record_id需为不重复的非空原始行编号，最多256字符。');
 return {kind:'field_mapping',dataset_kind:'source_document',identity_fields:['record_id'],fields:parsed.document.headers.map(k=>({source_field:k,target:{id:k,label:k,type:k==='record_id'||k==='segment'?'identifier':'text',required:false}}))};
}
export function supplyAlgorithmPayload(v:SupplyAlgorithmDefinition,expected:Version|null,confirmed:boolean){
 if(!confirmed)throw new Error('请先核对字段含义、阈值及试算假设。');
 if(!v.name.trim()||!v.category.trim())throw new Error('请填写算法名称与明确品类。');
 for(const [label,map] of [['需求',v.demand_fields],['供给',v.supply_fields]] as const){
  if(Object.values(map).some(f=>!f)||new Set(Object.values(map)).size!==Object.keys(supplyDemandFields).length)throw new Error(label+'的11个语义字段需明确且不重复。');
 }
 if(!/^[1-9][0-9]{0,29}$/.test(v.minimum_searches)||!/^[1-9][0-9]{0,29}$/.test(v.maximum_listings))throw new Error('需求和低竞争阈值需为大于0、最多30位的整数。');
 if(!Number.isSafeInteger(v.maximum_age_seconds)||v.maximum_age_seconds<1||v.maximum_age_seconds>2592000)throw new Error('观测有效期需为1秒至30天。');
 return {...v,expected_version:expected,confirmed_assumptions:true};
}
export function supplySample(kind:'demand'|'supply',window:SupplyWindow,category:string){
 const quote=(v:string)=>'"'+v.replaceAll('"','""')+'"';
 const unit=kind==='demand'?'searches':'listings',at=new Date().toISOString();
 const rows=[['FICTIONAL-A','明确虚构：轻量桌',kind==='demand'?'2000':'20'],['FICTIONAL-B','明确虚构：旅行杯',kind==='demand'?'100':'200'],['FICTIONAL-C','明确虚构：防水袋',kind==='demand'?'1000':'0']];
 return [['record_id',...Object.keys(supplyDemandFields)].join(','),...rows.map(([id,label,count],i)=>[kind+'-'+i,id,label,category,window.market,window.time_zone,window.start,window.end,at,count,unit,'complete'].map(quote).join(','))].join('\n')+'\n';
}
export function supplyReason(code:string):string{
 const prefix=code.startsWith('demand:')?'需求：':code.startsWith('supply:')?'供给：':'';const key=code.replace(/^(demand|supply):/,'');
 const names:Record<string,string>={missing_demand_segment:'缺少需求观测',missing_supply_segment:'缺少供给观测',duplicate_whole_window_segment_records:'同窗口重复汇总，未自动相加',unknown_or_invalid_count:'计数缺失或无效，未补零',unknown_or_incompatible_unit:'单位未知或不可比',coverage_not_declared_complete:'来源覆盖未声明完整',unknown_or_invalid_segment_label:'细分名称不明确',observation_before_window_end_future_or_expired:'观测早于窗口结束、来自未来或已超有效期',unknown_or_invalid_observation_time:'观测时点不明确',unknown_or_invalid_statistical_window:'统计窗口不明确',different_statistical_window_not_summed:'统计窗口不同，未合并',outside_declared_category_market_or_timezone:'不在所选品类、市场或时区范围',segment_label_conflict:'相同编号对应名称冲突',below_minimum_searches:'未达到高需求阈值',above_maximum_listings:'超过低竞争阈值',cell_type_mismatch:'单元格类型与来源声明不符',unknown_or_invalid_segment:'细分市场编号不明确'};
 return prefix+(names[key]||key);
}
