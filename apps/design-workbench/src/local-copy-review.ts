import type {Version} from './local-api';
import type {CopyRead} from './local-copy';
import {sameDefinition} from './local-versioned.ts';
export type DictionaryEntry={term:string;language:string;level:'blocked'|'caution';case_sensitive:boolean;reason:string};
export type DictionaryDefinition={kind:'review_dictionary';entries:DictionaryEntry[]};
export type DictionaryRead={definition:{version:Version;name:string;definition:DictionaryDefinition};head:{policy_id:string;latest_definition_version:Version}};
export type DictionarySummary={policy_id:string;name:string;latest_definition_version:Version};
export type DictionaryDraft={policyId:string;expected:Version|null;name:string;definition:DictionaryDefinition};
export type ReviewFinding={code:string;message:string;severity:string;evidence:{field:string;position:{start:number;end:number;offset_unit:'utf16_code_unit'}}[]};
export type ReviewResult={requirement_id:'REQ-017';operation_id:'reviewCopy';data:{review:{content_version:Version;dictionary_version:Version;findings:ReviewFinding[];checked_at:string;scope:'dictionary_check_not_platform_approval'};provenance:{gaps:string[]}}};
export type ReviewRecord={version:Version;result:ReviewResult;applicability:{state:string;copy_has_later_edits:boolean;dictionary_has_later_version:boolean;explanation:string};review_required:true;quality_state:'unknown'};
export type ReviewView={record:ReviewRecord;copy:CopyRead;dictionary:DictionaryRead};
export function automaticReviewForSelection(copy:CopyRead|null,record:ReviewRecord|null):ReviewRecord|null{
 return copy?.automatic_review&&record&&sameDefinition(copy.automatic_review,record.version)&&sameDefinition(copy.copy.version,record.result.data.review.content_version)?record:null;
}
export function verifyAutomaticReview(copy:CopyRead,record:ReviewRecord):ReviewRecord{
 if(automaticReviewForSelection(copy,record)!==record)throw new Error('自动检查与已保存文案版本不符，请刷新后核对。');
 return record;
}
export const blankEntry=():DictionaryEntry=>({term:'',language:'en',level:'caution',case_sensitive:false,reason:''});
export const starterDictionary=():DictionaryDraft=>({policyId:'',expected:null,name:'虚构商品风险词库',definition:{kind:'review_dictionary',entries:[{term:'guaranteed delivery',language:'en',level:'blocked',case_sensitive:false,reason:'虚构测试规则：需核对送达承诺的适用条件和依据。'}]}});
export const dictionaryChanged=(draft:DictionaryDraft,saved:DictionaryRead)=>draft.name!==saved.definition.name||!sameDefinition(draft.definition,saved.definition.definition)||!sameDefinition(draft.expected,saved.definition.version);
export function dictionaryProblem(d:DictionaryDraft):string{
 if(!d.name.trim()||Array.from(d.name).length>200)return '词库名称需为1至200字符。';
 if(!d.definition.entries.length||d.definition.entries.length>5000)return '词库需含1至5000个词条。';
 const seen=new Set<string>();
 for(const [i,e] of d.definition.entries.entries()){
  if(!e.term.trim()||Array.from(e.term).length>200||!e.reason.trim()||Array.from(e.reason).length>1000||!/^([a-zA-Z]{2,8}(-[a-zA-Z0-9]{1,8})*|\*)$/.test(e.language)||e.language.length>30||[e.term,e.reason,e.language].some(v=>v.includes('\0')))return `第${i+1}项：请核对词条、语言和风险提示的内容及长度。`;
  const key=JSON.stringify([e.language.toLowerCase(),e.case_sensitive,e.case_sensitive?e.term:e.term.toLowerCase()]);if(seen.has(key))return `第${i+1}项与前面的词条重复。`;seen.add(key);
 }
 return '';
}
export function reviewSegments(text:string,findings:ReviewFinding[],field:string):{text:string;hit:boolean}[]{
 const ranges=findings.flatMap(f=>f.evidence.filter(e=>e.field===field).map(e=>e.position)).sort((a,b)=>a.start-b.start||a.end-b.end);const merged:{start:number;end:number}[]=[];
 for(const r of ranges){if(!Number.isInteger(r.start)||!Number.isInteger(r.end)||r.start<0||r.end<=r.start||r.end>text.length)throw new Error('检查位置与固定文案不符，请重新读取检查记录。');const last=merged.at(-1);if(last&&r.start<=last.end)last.end=Math.max(last.end,r.end);else merged.push({start:r.start,end:r.end});}
 const result:{text:string;hit:boolean}[]=[];let offset=0;for(const r of merged){if(r.start>offset)result.push({text:text.slice(offset,r.start),hit:false});result.push({text:text.slice(r.start,r.end),hit:true});offset=r.end;}if(offset<text.length)result.push({text:text.slice(offset),hit:false});return result;
}
