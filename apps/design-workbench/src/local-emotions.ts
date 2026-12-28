import type {Version} from './local-api';
import {contentId,contentVersion} from './local-content-recommendations.ts';
export type EmotionKind='detection'|'trajectory';
export type EmotionDraft={context:Version|null;detectionPolicy:Version|null;trajectoryPolicy:Version|null;emotionVersions:Version[];confirmDetection:boolean;confirmTrajectory:boolean};
export type EmotionPending={operation:string;key:string;payload:Record<string,unknown>};
export type EmotionPolicy={version:Version;policy_id:string;policy_kind:EmotionKind;definition:{name:string;active:boolean;confirmed_local_processing:boolean};engine:unknown};
export type EmotionPolicyDraft={id:string;expected:Version|null;name:string;active:boolean;confirmed:boolean};
const object=(v:unknown):v is Record<string,unknown>=>!!v&&typeof v==='object'&&!Array.isArray(v);
const keys=(v:Record<string,unknown>,names:string[])=>Object.keys(v).sort().join(',')===[...names].sort().join(',');
const versions=(v:unknown)=>Array.isArray(v)&&v.length<=100&&v.every(contentVersion)&&new Set(v.map(x=>x.id)).size===v.length;
export function newEmotionDraft():EmotionDraft{return {context:null,detectionPolicy:null,trajectoryPolicy:null,emotionVersions:[],confirmDetection:false,confirmTrajectory:false};}
export function restoreEmotionDraft(raw:string|null):EmotionDraft|null{try{if(!raw||raw.length>60000)return null;const v=JSON.parse(raw);if(!object(v)||!keys(v,['context','detectionPolicy','trajectoryPolicy','emotionVersions','confirmDetection','confirmTrajectory'])||!['context','detectionPolicy','trajectoryPolicy'].every(k=>v[k]===null||contentVersion(v[k]))||!versions(v.emotionVersions)||!['confirmDetection','confirmTrajectory'].every(k=>typeof v[k]==='boolean'))return null;return {...v,confirmDetection:false,confirmTrajectory:false} as EmotionDraft;}catch{return null;}}
export function newEmotionPolicy(kind:EmotionKind):EmotionPolicyDraft{return {id:crypto.randomUUID(),expected:null,name:kind==='detection'?'原话情绪候选':'情绪轨迹与策略提示',active:true,confirmed:false};}
export function restoreEmotionPolicy(raw:string|null):EmotionPolicyDraft|null{try{if(!raw||raw.length>12000)return null;const v=JSON.parse(raw);if(!object(v)||!keys(v,['id','expected','name','active','confirmed'])||!contentId(v.id)||v.expected!==null&&!contentVersion(v.expected)||typeof v.name!=='string'||v.name.length>200||typeof v.active!=='boolean'||typeof v.confirmed!=='boolean')return null;return {...v,confirmed:false} as EmotionPolicyDraft;}catch{return null;}}
export function emotionPolicyPayload(d:EmotionPolicyDraft){if(!d.confirmed||!d.name.trim()||d.name.length>200)throw new Error('请核对策略名称、启停和本机处理范围。');return {expected_version:d.expected,name:d.name,active:d.active,confirmed_local_processing:true};}
export function emotionPayload(d:EmotionDraft,model:Version|null){if(!d.context||!d.detectionPolicy||!model||!d.confirmDetection)throw new Error('请选择当前原话、启用的情绪策略并核对本机分析用途。');return {conversation_version:d.context,model_version:model,evaluation_policy_version:d.detectionPolicy,calculation_mode:'evaluation',purpose:'analytics'};}
export function trajectoryPayload(d:EmotionDraft){if(!d.context||!d.trajectoryPolicy||!d.emotionVersions.length||!versions(d.emotionVersions)||!d.confirmTrajectory)throw new Error('请选择当前原话、真实情绪结果与轨迹策略，并核对完整消息范围。');return {conversation_version:d.context,emotion_versions:d.emotionVersions,policy_version:d.trajectoryPolicy,calculation_mode:'evaluation',purpose:'analytics'};}
export function restoreEmotionPending(raw:string|null):EmotionPending|null{try{if(!raw||raw.length>60000)return null;const v=JSON.parse(raw);if(!object(v)||!keys(v,['operation','key','payload'])||!contentId(v.key)||!object(v.payload))return null;const p=v.payload;
 if(v.operation==='detectEmotion'){if(!keys(p,['conversation_version','model_version','evaluation_policy_version','calculation_mode','purpose'])||!['conversation_version','model_version','evaluation_policy_version'].every(k=>contentVersion(p[k]))||p.calculation_mode!=='evaluation'||p.purpose!=='analytics')return null;}
 else if(v.operation==='trackEmotionChange'){if(!keys(p,['conversation_version','emotion_versions','policy_version','calculation_mode','purpose'])||!contentVersion(p.conversation_version)||!contentVersion(p.policy_version)||!versions(p.emotion_versions)||!(p.emotion_versions as unknown[]).length||p.calculation_mode!=='evaluation'||p.purpose!=='analytics')return null;}
 else if(typeof v.operation==='string'&&v.operation.startsWith('saveEmotionPolicy:')){const a=v.operation.split(':');if(a.length!==3||!['detection','trajectory'].includes(a[1])||!contentId(a[2])||!keys(p,['expected_version','name','active','confirmed_local_processing'])||p.expected_version!==null&&!contentVersion(p.expected_version)||typeof p.name!=='string'||!p.name.trim()||p.name.length>200||typeof p.active!=='boolean'||p.confirmed_local_processing!==true)return null;}
 else if(typeof v.operation==='string'&&/^(cancelJob|retryJob):/.test(v.operation)){if(v.operation.split(':').length!==2||!contentId(v.operation.split(':')[1])||!keys(p,['expected_revision'])||!Number.isSafeInteger(p.expected_revision)||Number(p.expected_revision)<1)return null;}else return null;
 return v as EmotionPending;}catch{return null;}}
export function emotionCommandPath(w:string,op:string){if(!contentId(w))throw new Error('经营空间无效。');if(op==='detectEmotion')return '/v1/workspaces/'+w+'/conversations/emotion:detect';if(op==='trackEmotionChange')return '/v1/workspaces/'+w+'/conversations/emotion:track';const a=op.split(':');if(a[0]==='saveEmotionPolicy'&&a.length===3&&['detection','trajectory'].includes(a[1])&&contentId(a[2]))return '/local/workspaces/'+w+'/support/emotions/'+a[1]+'/policies/'+a[2];if(a.length===2&&['cancelJob','retryJob'].includes(a[0])&&contentId(a[1]))return '/v1/workspaces/'+w+'/jobs/'+a[1]+(a[0]==='cancelJob'?':cancel':':retry');throw new Error('情绪操作无效。');}

export function emotionPolicyDirty(editor:EmotionPolicyDraft,policy:EmotionPolicy|null|undefined){return !!policy&&editor.id===policy.policy_id&&(editor.expected?.id!==policy.version.id||editor.expected?.sha256!==policy.version.sha256||editor.expected?.revision!==policy.version.revision||editor.name!==policy.definition.name||editor.active!==policy.definition.active);}

export function sameEmotionVersion(a:Version|null|undefined,b:Version|null|undefined){return !!a&&!!b&&a.id===b.id&&a.revision===b.revision&&a.sha256===b.sha256;}
export function sameEmotionEngine(a:unknown,b:unknown):boolean{
 if(a===b)return true;
 if(Array.isArray(a)||Array.isArray(b))return Array.isArray(a)&&Array.isArray(b)&&a.length===b.length&&a.every((value,index)=>sameEmotionEngine(value,b[index]));
 if(!a||!b||typeof a!=='object'||typeof b!=='object')return false;
 const left=a as Record<string,unknown>,right=b as Record<string,unknown>,keys=Object.keys(left);
 return keys.length===Object.keys(right).length&&keys.every(key=>Object.hasOwn(right,key)&&sameEmotionEngine(left[key],right[key]));
}

export function restoreEmotionStoredId(raw:string|null):string|null{try{if(!raw||raw.length>1000)return null;const v=JSON.parse(raw);return contentId(v)?v:null;}catch{return null;}}
export function restoreEmotionResultChoice(raw:string|null):{kind:EmotionKind;id:string}|null{try{if(!raw||raw.length>2000)return null;const v=JSON.parse(raw);return object(v)&&keys(v,['kind','id'])&&['detection','trajectory'].includes(String(v.kind))&&contentId(v.id)?v as {kind:EmotionKind;id:string}:null;}catch{return null;}}
