import type {Field,Version,Snapshot} from './local-api.ts';
import {sameDefinition} from './local-versioned.ts';
import {conditionDefinition,restoreConditions,draftFromConditions,type ConditionOperator,type Condition,type ConditionDraft,type RuleSet} from './local-conditions.ts';
export {operators as tagOperators,operatorName as tagOperatorName,valueText as tagValueText} from './local-conditions.ts';
export type TagOperator=ConditionOperator;
export type TagCondition=Condition;
export type TagDefinition={kind:'tagging';tags:{key:string;label:string;conditions:RuleSet}[];unknown_behavior:'retain_unknown'};
export type TagConditionDraft=ConditionDraft;
export type TagDraft={key:string;label:string;combine:'and'|'or';groups:{combine:'and'|'or';conditions:TagConditionDraft[]}[]};
export type TagRuleDraft={name:string;tags:TagDraft[]};
export type SavedTagRule={version:Version;name:string;definition:TagDefinition};
export type TagSource=Snapshot&{state:string;rejected_count:{value:number};input_count:{value:number}};
export type TagQuality={
  algorithm:string;input_versions:Version[];rule_version:Version;input_record_count:number;processed:number;unknown:number;duplicates_ignored:number;rejected_record_count:number;
  input_snapshots:{name:string;state:string;rejected_count:{value:number}}[];
  rejected:{reason:string;identity?:string[];sources:{source_version:Version;record_id:string;source_position:string}[]}[];
  rows:{record_id:string;identity:string[];sources:{source_version:Version;record_id:string;source_position:string}[];tags:{key:string;label:string;value:boolean|null;combine:'and'|'or';groups:{combine:'and'|'or';value:boolean|null;conditions:{condition:TagCondition;observed:{state:string;value:unknown;type:string;reason?:string};value:boolean|null;reason:string}[]}[]}[]}[];
};
export const tagTruth=(value:boolean|null)=>value===null?'未知':value?'命中':'未命中';
export function newTagDraft(key:string,field=''):TagDraft{return {key,label:'',combine:'and',groups:[{combine:'and',conditions:[{field,operator:'eq',valueText:'',negated:false}]}]};}
const characters=(value:string)=>Array.from(value).length;
export function tagDefinition(draft:TagRuleDraft,fields:Field[]):TagDefinition{
  if(!draft.name.trim()||characters(draft.name)>180)throw new Error('填写1至180字符的规则版本名称。');
  if(!draft.tags.length||draft.tags.length>100||new Set(draft.tags.map(t=>t.key)).size!==draft.tags.length)throw new Error('保留1至100个不同标识的标签。');
  return {kind:'tagging',unknown_behavior:'retain_unknown',tags:draft.tags.map((tag,index)=>{
    if(!tag.key||characters(tag.key)>100)throw new Error('标签标识需要1至100字符。');
    if(!tag.label.trim()||characters(tag.label)>200)throw new Error(`标签${index+1}需要1至200字符的名称。`);
    return {key:tag.key,label:tag.label,conditions:conditionDefinition(tag,fields)};
  })};
}
export function draftFromTagRule(rule:SavedTagRule):TagRuleDraft{return {name:rule.name,tags:rule.definition.tags.map(t=>({key:t.key,label:t.label,...draftFromConditions(t.conditions)}))};}
export function restoreTagDraft(raw:string|null):{sourceId:string;ruleId:string;resultId:string;draft:TagRuleDraft}{
  const empty={sourceId:'',ruleId:'',resultId:'',draft:{name:'本地测试标签规则',tags:[newTagDraft('tag-1')]}};
  try{
    const v=JSON.parse(raw||'null');if(!v||typeof v!=='object')return empty;
    const text=(s:unknown,max=200)=>typeof s==='string'&&characters(s)<=max?s:'';
    const draft=v.draft;
    if(!draft||typeof draft.name!=='string'||characters(draft.name)>180||!Array.isArray(draft.tags)||draft.tags.length>100)return empty;
    const tags:TagDraft[]=draft.tags.map((t:TagDraft)=>{
      const conditions=restoreConditions(t);if(!t||!text(t.key,100)||typeof t.label!=='string'||characters(t.label)>200||!conditions)throw new Error('Invalid saved tag');
      return {key:t.key,label:t.label,...conditions};
    });
    return {sourceId:text(v.sourceId),ruleId:text(v.ruleId),resultId:text(v.resultId),draft:{name:draft.name,tags}};
  }catch{return empty;}
}
export const sameTagDefinition=(a:TagDefinition,b:TagDefinition)=>sameDefinition(a,b);
