import type {Version,Field} from './local-api.ts';
import {conditionDefinition,newConditions,restoreConditions,draftFromConditions,type ConditionSetDraft,type RuleSet,type Condition} from './local-conditions.ts';
import {sameDefinition} from './local-versioned.ts';
export const supportsObservedProfile=(algorithm:unknown):boolean=>algorithm==='member-profile-v1'||algorithm==='typed-observed-profile-v1'||algorithm==='typed-observed-profile-v2';
export type AudienceRuleDraft={name:string;conditions:ConditionSetDraft};
export type AudienceDefinition={audience_id:string;version:Version;sequence:number;name:string;rules:RuleSet;profile_version:Version;fields:Field[];identity_fields:string[];consumer_namespace:string;calculation_mode:'evaluation';purpose:'analytics'};
export type AudienceDefinitionRead={definition:AudienceDefinition;head_version:Version;current:boolean;profile_name:string};
export type AudienceDefinitionSummary=Pick<AudienceDefinition,'audience_id'|'version'|'sequence'|'name'|'profile_version'>;
export type AudienceQuality={algorithm:string;audience_version:Version;profile_version:Version;consumer_namespace:string;identity_fields:string[];profile_name:string;profile_state:string;profile_processed_at:string;behavior_data_as_of:string|null;behavior_window:{start:string;end:string}|null;processed_at:string;input_count:number;matched:number;unknown:number;unmatched:number;duplicates_ignored:number;rejected_record_count:number;rejected:{identity:string[]|null;record_ids:string[];reason:string}[];advertising_check:{state:string;reason:string};rows:{identity:string[];record_id:string;source_record_ids:string[];value:boolean|null;disposition:'matched'|'unknown'|'unmatched';combine:'and'|'or';groups:{combine:'and'|'or';value:boolean|null;conditions:{condition:Condition;observed:{state:string;value:unknown;type:string;reason?:string};value:boolean|null;reason:string}[]}[]}[]};
export type AudiencePreview={preview_snapshot:Version;matched:{state:string;value:number|null};unknown:{state:string;value:number|null};eligible:{state:string;value:number|null;reason?:string};consent_excluded:{state:string;value:number|null;reason?:string}};
export const newAudienceDraft=():AudienceRuleDraft=>({name:'本地分析人群',conditions:newConditions()});
export function audienceRules(draft:AudienceRuleDraft,fields:Field[]):RuleSet{if(!draft.name.trim()||Array.from(draft.name).length>100)throw new Error('填写1至100字符的人群名称。');return conditionDefinition(draft.conditions,fields);}
export const draftFromAudience=(value:AudienceDefinition):AudienceRuleDraft=>({name:value.name,conditions:draftFromConditions(value.rules)});
export function audienceDraftCurrent(draft:AudienceRuleDraft,profile:Version|null,saved:AudienceDefinitionRead|null):boolean{if(!saved?.current||!profile)return false;try{return draft.name===saved.definition.name&&sameDefinition(profile,saved.definition.profile_version)&&sameDefinition(audienceRules(draft,saved.definition.fields),saved.definition.rules);}catch{return false;}}
export function restoreAudienceDraft(raw:string|null):{draft:AudienceRuleDraft;profileId:string;audienceId:string;savedId:string;resultId:string}{
  const empty={draft:newAudienceDraft(),profileId:'',audienceId:'',savedId:'',resultId:''};
  try{const v=JSON.parse(raw||'null'),conditions=restoreConditions(v?.draft?.conditions);if(!v||!conditions||typeof v.draft.name!=='string'||Array.from(v.draft.name).length>100)return empty;
    const text=(v:unknown)=>typeof v==='string'&&v.length<=200?v:'';return {draft:{name:v.draft.name,conditions},profileId:text(v.profileId),audienceId:text(v.audienceId),savedId:text(v.savedId),resultId:text(v.resultId)};
  }catch{return empty;}
}
