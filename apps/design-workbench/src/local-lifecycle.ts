import type {Version} from './local-api';
import type {SupportView} from './local-support';
export type LifecycleCommand='start'|'update_topic'|'resolve'|'close'|'reopen';
export const phaseNames:Record<string,string>={new:'开始',active:'进行中',closing:'待结束',closed:'已结束'};
export const commandNames:Record<LifecycleCommand,string>={start:'开始处理',update_topic:'记录主题或意图复核',resolve:'标记待结束',close:'确认结束',reopen:'重新打开'};
export const intentNames:Record<string,string>={unknown:'待核对',query:'查询',consultation:'咨询',purchase:'购买',complaint:'投诉',suggestion:'建议'};
export type StateSetup={rule_version:Version;can_review:boolean;model_classification_verified:false;definition:{allowed:Record<LifecycleCommand,{from_states:string[];to_state:string}>};meaning:string};
export type IntentState={labels:string[];source:string;model_version:Version|null;classification_version:Version|null;trigger_message_ids:string[];current:boolean};
export type StateTransition={version:Version;conversation_id:string;conversation_version:Version;previous_conversation_version:Version|null;command:string;previous_lifecycle:string|null;next_lifecycle:string;previous_topic:string|null;next_topic:string;previous_intent:IntentState|null;next_intent:IntentState|null;source:string;actor_id:string;recorded_at:string;source_occurred_at:{state:string;value:string|null};reason:string;rule_version:Version;trigger_message_ids:string[]};
export type TransitionResult={data:{conversation:SupportView['conversation'];previous_version:Version;transition:StateTransition}};
export type ServiceState={context_version:Version;latest_transition:Version|null;lifecycle:string;ownership:string;assistant_frozen:boolean;topic:string;intent_state:IntentState|null;can_prepare_manual_reply:boolean;automatic_reply_allowed:false;model_classification_verified:false;legacy_history_unverified:boolean;meaning:string};
export function allowedStateCommands(setup:StateSetup,phase:string):LifecycleCommand[]{return (Object.keys(commandNames) as LifecycleCommand[]).filter(k=>setup.definition.allowed[k].from_states.includes(phase));}
export function statePayload(view:SupportView,setup:StateSetup,command:LifecycleCommand,topic:string,labels:string[],includeIntent:boolean,reason:string){
 const bad=(s:string):never=>{throw Object.assign(new Error(s),{status:422});};
 if(!allowedStateCommands(setup,view.conversation.lifecycle).includes(command))bad('选择当前阶段可用的操作。');
 if(!reason.trim()||[...reason].length>2000)bad('填写1至2000字符的实际复核原因。');
 const message=[...view.conversation.messages].reverse().find(m=>m.sender==='consumer'&&m.visibility==='public');if(!message)bad('当前会话没有可核对的顾客公开原话。');
 const changing=['start','update_topic','reopen'].includes(command);
 if(changing&&(!topic.trim()||[...topic].length>2000))bad('填写1至2000字符的人工复核主题。');
 if(includeIntent&&changing&&(!labels.length||labels.some(x=>!Object.hasOwn(intentNames,x))||new Set(labels).size!==labels.length||labels.includes('unknown')&&labels.length!==1))bad('选择有效人工意图；待核对不能与已复核意图同时选择。');
 if(command==='update_topic'&&!includeIntent&&topic===view.conversation.topic)bad('请修改主题或选择本次要复核的意图。');
 return {expected_version:view.conversation.version,command,trigger_message_ids:[message!.id],rule_version:setup.rule_version,reason,...(changing?{topic,...(includeIntent?{intent_update:{mode:'operator_review',labels}}:{})}:{})};
}
export type StateControlDraft={action:LifecycleCommand;topic:string;labels:string[];reviewIntent:boolean;reason:string;basis:Version};
export function restoreStateControl(raw:string|null,view:SupportView,setup:StateSetup|undefined|null):StateControlDraft{
 const allowed=setup?allowedStateCommands(setup,view.conversation.lifecycle):[];const fallback:StateControlDraft={action:allowed[0]||'update_topic',topic:view.conversation.topic,labels:view.conversation.intent_state?.labels||['unknown'],reviewIntent:false,reason:'',basis:view.conversation.version};
 try{const v=JSON.parse(raw||'null');if(!v||!Array.isArray(v.labels)||!v.labels.length||v.labels.length>6||new Set(v.labels).size!==v.labels.length||v.labels.some((x:unknown)=>typeof x!=='string'||!Object.hasOwn(intentNames,x))||v.labels.includes('unknown')&&v.labels.length!==1||typeof v.topic!=='string'||[...v.topic].length>2000||typeof v.reason!=='string'||[...v.reason].length>2000)return fallback;
 return {action:allowed.includes(v.action)?v.action:fallback.action,topic:v.topic,labels:v.labels,reviewIntent:v.reviewIntent===true,reason:v.reason,basis:v.basis&&typeof v.basis.id==='string'&&typeof v.basis.revision==='number'&&typeof v.basis.sha256==='string'?v.basis:fallback.basis};}catch{return fallback;}
}
