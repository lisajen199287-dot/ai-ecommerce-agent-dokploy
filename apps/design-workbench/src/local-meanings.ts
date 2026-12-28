import type {Version} from './local-api';
import {contentId,contentVersion} from './local-content-recommendations.ts';
export type MeaningDraft={context:Version|null;intent:Version|null;entity:Version|null;confirmed:boolean};
export type MeaningPending={operation:string;key:string;payload:Record<string,unknown>};
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const keys=(v:Record<string,unknown>,names:string[])=>Object.keys(v).sort().join(',')===[...names].sort().join(',');
export function newMeaningDraft():MeaningDraft{return {context:null,intent:null,entity:null,confirmed:false};}
export function restoreMeaningDraft(raw:string|null):MeaningDraft|null{try{if(!raw||raw.length>12000)return null;const v=JSON.parse(raw);if(!object(v)||!keys(v,['context','intent','entity','confirmed'])||!['context','intent','entity'].every(k=>v[k]===null||contentVersion(v[k]))||typeof v.confirmed!=='boolean')return null;return {...v,confirmed:false} as MeaningDraft;}catch{return null;}}
export function restoreMeaningPending(raw:string|null):MeaningPending|null{try{if(!raw||raw.length>18000)return null;const v=JSON.parse(raw);if(!object(v)||!keys(v,['operation','key','payload'])||!contentId(v.key)||!object(v.payload))return null;const p=v.payload;
 if(v.operation==='resolveConversationMeaning'){if(!keys(p,['conversation_version','intent_version','entity_version','model_version','calculation_mode','purpose'])||!['conversation_version','intent_version','entity_version','model_version'].every(k=>contentVersion(p[k]))||p.calculation_mode!=='evaluation'||p.purpose!=='analytics')return null;}
 else if(typeof v.operation==='string'&&/^(cancelJob|retryJob):/.test(v.operation)){if(v.operation.split(':').length!==2||!contentId(v.operation.split(':')[1])||!keys(p,['expected_revision'])||!Number.isSafeInteger(p.expected_revision)||Number(p.expected_revision)<1)return null;}else return null;
 return v as MeaningPending;}catch{return null;}}
export function meaningPayload(d:MeaningDraft,model:Version|null){if(!d.context||!d.intent||!d.entity||!model||!d.confirmed)throw new Error('请选择同一原话的上下文、真实意图及实体结果，并核对本机分析用途。');return {conversation_version:d.context,intent_version:d.intent,entity_version:d.entity,model_version:model,calculation_mode:'evaluation',purpose:'analytics'};}
export function meaningCommandPath(w:string,op:string){if(!contentId(w))throw new Error('经营空间无效。');if(op==='resolveConversationMeaning')return '/v1/workspaces/'+w+'/conversations/meaning:resolve';const a=op.split(':');if(a.length!==2||!contentId(a[1])||!['cancelJob','retryJob'].includes(a[0]))throw new Error('语义操作无效。');return '/v1/workspaces/'+w+'/jobs/'+a[1]+(a[0]==='cancelJob'?':cancel':':retry');}
