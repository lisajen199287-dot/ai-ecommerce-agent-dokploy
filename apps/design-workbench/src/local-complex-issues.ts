import type {Version} from './local-api.ts';
export type ComplexDraft={context:string;meaning:string;emotion:string;history:string;policy:string;job:string;name:string};
export const emptyComplexDraft=():ComplexDraft=>({context:'',meaning:'',emotion:'',history:'',policy:'',job:'',name:'复杂问题核对策略'});
export function restoreComplexDraft(raw:string|null):ComplexDraft{
  const blank=emptyComplexDraft();try{if(!raw||raw.length>4000)return blank;const v=JSON.parse(raw);if(!v||typeof v!=='object')return blank;for(const key of ['context','meaning','emotion','history','policy','job'] as const)if(typeof v[key]==='string'&&/^[a-f0-9-]{36}$/.test(v[key]))blank[key]=v[key];if(typeof v.name==='string'&&v.name.trim()&&v.name.length<=200)blank.name=v.name;return blank;}catch{return blank;}
}
export const sameComplexVersion=(a:Version,b:Version)=>a.id===b.id&&a.revision===b.revision&&a.sha256===b.sha256;
export type ComplexPolicy={version:Version;policy_id:string;definition:{active:boolean;conversation_version:Version;meaning_version:Version;emotion_version:Version;history_snapshot:Version|null;name:string}};
export function complexPolicyMatches(p:ComplexPolicy,c:Version,m:Version,e:Version,h:Version|null):boolean{return p.definition.active&&sameComplexVersion(p.definition.conversation_version,c)&&sameComplexVersion(p.definition.meaning_version,m)&&sameComplexVersion(p.definition.emotion_version,e)&&(h?!!p.definition.history_snapshot&&sameComplexVersion(p.definition.history_snapshot,h):p.definition.history_snapshot===null);}
export function complexDetectionInput(p:ComplexPolicy){if(!p.definition.active)throw new Error('策略已暂停，请核对当前固定版本。');return {conversation_version:p.definition.conversation_version,meaning_version:p.definition.meaning_version,emotion_version:p.definition.emotion_version,policy_version:p.version,calculation_mode:'evaluation',purpose:'analytics'};}
export const complexLabels:Record<string,string>={suggest_handoff:'建议转人工',review_handoff:'需要核对转接',no_trigger_observed:'当前范围未观察到触发',review_existing_human_or_closed_case:'核对已有人工处理或关闭状态'};
