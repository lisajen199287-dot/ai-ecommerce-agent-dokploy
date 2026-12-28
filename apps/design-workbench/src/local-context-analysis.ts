import type {Version} from './local-api';
import type {SupportMessage} from './local-support';

export type ContextMention={message_id:string;kind:string;text:string;position:{start:number;end:number;offset_unit:string}};
export type ContextAnalysisView={state:'not_analyzed'|'analysis_not_current'|'current_candidates'|'historical_candidates';context_version:Version;transcript_version:Version;view_sha256:string;meaning_version:Version|null;current_context:boolean;current_use_allowed:boolean;entities:ContextMention[];topic_candidates:{label:string;message_id:string;quote:string}[];relations:{kind:string;state?:string;expression?:{text:string};candidates?:{text:string}[]}[];conditions:string[];unresolved_slots:string[];verified_facts:false;automatic_reply_allowed:false;warning:string;excluded_nonpublic_messages:number;source_versions:Record<string,Version>};

export function contextMentionSource(messages:SupportMessage[],entity:ContextMention):SupportMessage|null{
 const m=messages.find(m=>m.id===entity.message_id),p=entity.position;
 if(!m||m.visibility!=='public'||p.offset_unit!=='utf16_code_unit'||!Number.isInteger(p.start)||!Number.isInteger(p.end)||p.start<0||p.end<=p.start||p.end>m.text.length)return null;
 const boundary=(n:number)=>n===0||n===m.text.length||!(m.text.charCodeAt(n)>=0xdc00&&m.text.charCodeAt(n)<=0xdfff);
 return boundary(p.start)&&boundary(p.end)&&m.text.slice(p.start,p.end)===entity.text?m:null;
}
