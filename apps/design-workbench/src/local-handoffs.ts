import type {Version} from './local-api';
export type HandoffDraft={decision:string;reason:string;record:string;recipient:boolean;note:string;controlReason:string};
export const emptyHandoffDraft=():HandoffDraft=>({decision:'',reason:'',record:'',recipient:false,note:'',controlReason:''});
export function restoreHandoffDraft(raw:string|null):HandoffDraft{const d=emptyHandoffDraft();try{const v=JSON.parse(raw||'null');if(v&&typeof v==='object'){for(const k of ['decision','reason','record','note','controlReason'] as const)if(typeof v[k]==='string'&&v[k].length<=10000)d[k]=v[k];if(typeof v.recipient==='boolean')d.recipient=v.recipient;}}catch{}return d;}
export type HandoffDecision={version:Version;conversation_id:string;payload:{conversation_version:Version};applicability:string;analysis:{decision:string;latest_quote:string;reasons:string[]}};
export function handoffRequestInput(d:HandoffDraft,v:HandoffDecision,actor:string){if(v.applicability!=='current'||v.analysis.decision!=='now'||!d.reason.trim())throw new Error('先核对当前现在转接的判断和实际原因。');return {expected_conversation_version:v.payload.conversation_version,decision_version:v.version,recipient_ref:d.recipient?actor:null,reason:d.reason};}
export const handoffStates:Record<string,string>={requested:'请求已记录，等待本机人工确认',failed:'接续已拒绝，机器人保持冻结',human_owned:'本机人工已确认接续',submitting:'接续提交中',reconciling:'结果待核对'};
