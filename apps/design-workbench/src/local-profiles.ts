import type {Version,Field,Job} from './local-api.ts';
export type ProfileSchedule={frequency:'manual'|'hourly'|'daily'|'weekly';time_zone:string;local_time?:string;weekdays?:number[]};
export type ProfileDefinition={kind:'profile';consumer_namespace:string;event_namespace:string;tag_fields:Field[];tag_identity_fields:string[];behavior_fields:Field[];behavior_identity_fields:string[];behavior_consumer_fields:string[];event_type_field:string;event_time_field:string;event_category_field:string|null;window:{start:string;end:string};data_as_of:string;coverage:{state:'complete'|'partial'|'unavailable';start:string|null;end:string|null}};
export type ProfileInput={tag_versions:Version[];behavior_versions:Version[];profile_rule_version:Version;tag_knowledge_version?:Version;schedule:ProfileSchedule;calculation_mode:'evaluation';purpose:'analytics'};
export type ProfileRule={name:string;version:Version;definition:ProfileDefinition};
export type ProfilePlan={id:string;generation:number;state_revision:number;control_version:Version;enabled:boolean;status:string;next_due_at:string|null;active_job_id:string|null;last_job_id:string|null;latest_profile:Version|null;payload:ProfileInput;last_error:{problem:{detail:string}}|null};
export type ProfileQuality={algorithm:string;processed_at:string;behavior_data_as_of:string|null;window:{start:string;end:string}|null;coverage:ProfileDefinition['coverage']|{state:'unavailable';start:null;end:null};updated_count:number;failed_count:number;duplicates_ignored:number;duplicate_events_ignored:number;profile_rule_version:Version;input_versions:Version[];rows:{record_id:string;identity:string[];complete:boolean;observed_count:number|null;matched_tags:string[];unknown_tags:string[];issues:{reason:string}[];type_issues:{reason:string}[];events:{at:string;type:string|null;category:string|null;sources:{source_version:Version;source_position:string}[]}[]}[];failed_consumers:{identity:string[]|null;reason:string}[];source_issues:{reason:string}[];unmatched_events:unknown[];excluded_events:unknown[]};
export type ProfileDraft={name:string;consumerNamespace:string;eventNamespace:string;joinFields:string[];typeField:string;timeField:string;categoryField:string;start:string;end:string;asOf:string;coverage:'complete'|'partial'|'unavailable';coverageStart:string;coverageEnd:string;frequency:ProfileSchedule['frequency'];timeZone:string;localTime:string;weekdays:number[]};
export const newProfileDraft=():ProfileDraft=>({name:'本地消费者事实画像',consumerNamespace:'',eventNamespace:'',joinFields:[],typeField:'',timeField:'',categoryField:'',start:'',end:'',asOf:'',coverage:'partial',coverageStart:'',coverageEnd:'',frequency:'manual',timeZone:'Asia/Shanghai',localTime:'09:00',weekdays:[1]});
export function profileDefinition(draft:ProfileDraft,tags:Field[],tagKeys:string[],behaviors:Field[],eventKeys:string[]):ProfileDefinition{
  if(!draft.name.trim()||Array.from(draft.name).length>180)throw new Error('填写1至180字符的画像规则名称。');
  if(!tags.length||!behaviors.length)throw new Error('先选择标签和标准化行为来源。');
  if(!draft.consumerNamespace.trim()||!draft.eventNamespace.trim())throw new Error('明确消费者和事件标识的命名空间。');
  if(!tagKeys.length||draft.joinFields.length!==tagKeys.length||draft.joinFields.some(k=>!behaviors.some(f=>f.id===k&&f.type==='identifier')))throw new Error('按消费者共同唯一键顺序，逐项选择行为中的消费者标识。');
  if(!behaviors.some(f=>f.id===draft.typeField&&f.type==='text')||!behaviors.some(f=>f.id===draft.timeField&&f.type==='timestamp'))throw new Error('选择文字事件类型和已标准化的事件时间。');
  for(const value of [draft.start,draft.end,draft.asOf,...(draft.coverage==='unavailable'?[]:[draft.coverageStart,draft.coverageEnd])])if(!/^\d{4}-\d\d-\d\dT.+(?:Z|[+-]\d\d:\d\d)$/.test(value)||!Number.isFinite(Date.parse(value)))throw new Error('时间需含时区偏移，例如2026-10-30T00:00:00Z；精确范围由服务复核。');
  return {kind:'profile',consumer_namespace:draft.consumerNamespace,event_namespace:draft.eventNamespace,tag_fields:tags,tag_identity_fields:tagKeys,behavior_fields:behaviors,behavior_identity_fields:eventKeys,behavior_consumer_fields:draft.joinFields,event_type_field:draft.typeField,event_time_field:draft.timeField,event_category_field:draft.categoryField||null,window:{start:draft.start,end:draft.end},data_as_of:draft.asOf,coverage:{state:draft.coverage,start:draft.coverage==='unavailable'?null:draft.coverageStart,end:draft.coverage==='unavailable'?null:draft.coverageEnd}};
}
export function profileSchedule(draft:ProfileDraft):ProfileSchedule{
  if(!draft.timeZone.trim())throw new Error('填写计划的IANA时区。');
  const value:ProfileSchedule={frequency:draft.frequency,time_zone:draft.timeZone};
  if(draft.frequency!=='manual'){if(!/^\d\d:\d\d$/.test(draft.localTime))throw new Error('填写HH:MM运行时刻。');value.local_time=draft.localTime;}
  if(draft.frequency==='weekly'){if(!draft.weekdays.length)throw new Error('每周至少选择一天。');value.weekdays=[...draft.weekdays].sort();}
  return value;
}
export function mergeProfilePlans(previous:ProfilePlan[],next:ProfilePlan[]):ProfilePlan[]{return next.map(p=>{const old=previous.find(v=>v.id===p.id);return old&&old.state_revision>p.state_revision?old:p;});}
export type ProfileHistory={controls:{action:string;generation:number;at:string;version:Version}[];occurrences:{job_id:string;slot:string;attempt:number;bootstrap:boolean;skipped_slots:number;job:Job}[]};
export function draftFromProfileRule(draft:ProfileDraft,rule:ProfileRule):ProfileDraft{const d=rule.definition;return {...draft,name:rule.name,consumerNamespace:d.consumer_namespace,eventNamespace:d.event_namespace,joinFields:d.behavior_consumer_fields,typeField:d.event_type_field,timeField:d.event_time_field,categoryField:d.event_category_field||'',start:d.window.start,end:d.window.end,asOf:d.data_as_of,coverage:d.coverage.state,coverageStart:d.coverage.start||'',coverageEnd:d.coverage.end||''};}
export function restoreProfileDraft(raw:string|null):{draft:ProfileDraft;tags:string[];behaviors:string[];ruleId:string;resultId:string}{
  const empty={draft:newProfileDraft(),tags:[],behaviors:[],ruleId:'',resultId:''};
  try{const v=JSON.parse(raw||'null');if(!v||!v.draft)return empty;const d=v.draft,base=newProfileDraft();for(const key of Object.keys(base) as (keyof ProfileDraft)[]){if(Array.isArray(base[key]))continue;if(typeof d[key]!==typeof base[key]||String(d[key]).length>500)return empty;}
    if(!['manual','hourly','daily','weekly'].includes(d.frequency)||!['complete','partial','unavailable'].includes(d.coverage)||!Array.isArray(d.joinFields)||d.joinFields.length>20||d.joinFields.some((s:unknown)=>typeof s!=='string')||!Array.isArray(d.weekdays)||d.weekdays.some((s:unknown)=>typeof s!=='number'||!Number.isInteger(s)||s<1||s>7))return empty;
    const ids=(a:unknown)=>Array.isArray(a)&&a.length<=100&&a.every(x=>typeof x==='string'&&x.length<=200)?a:[];
    return {draft:Object.fromEntries(Object.keys(base).map(k=>[k,d[k]])) as ProfileDraft,tags:ids(v.tags),behaviors:ids(v.behaviors),ruleId:typeof v.ruleId==='string'?v.ruleId:'',resultId:typeof v.resultId==='string'?v.resultId:''};
  }catch{return empty;}
}
export {restorePendingSubmission as restoreProfileSubmission,pendingSubmission as profileSubmission,type PendingSubmission as ProfileSubmission} from './local-versioned.ts';
