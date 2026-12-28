import type {IntentState,StateSetup} from './local-lifecycle';
import type {Page,Version} from './local-api';
export type SupportSetup={history_available?:boolean;state_tracking?:StateSetup|null;evaluation_only:true;fixture_adapter:null|{adapter_id:string;bindings:{connection_id:string;account_id:string;workspace_id:string}[]};zendesk_vendor_verified:false;meaning:string};
export type SupportMessage={id:string;external:{external_id:string};sender:string;visibility:string;text:string;occurred_at:string;received_at:string;source:{version:Version;origin:string}};
export type SupportSummary={conversation_id:string;connection_id:string;version:Version;message_count:number;created_at:string;topic:string};
export type SupportDraft={version:Version;context_version:Version;body:string;state:string;reason:string;sent:false;model_generated:false};
export type SupportEntity={type:string;value:string;message_id:string;start:number;end:number;offset_unit:string;ownership:string;ambiguous_reference:boolean};
export type SupportView={evaluation_only:true;conversation:{version:Version;lifecycle:'new'|'active'|'closing'|'closed';ownership:string;assistant_frozen:boolean;intent_state:IntentState|null;latest_transition:Version|null;workspace_id:string;connection_id:string;messages:SupportMessage[];topic:string;provenance:{gaps:string[]}};context:{version:Version;conversation_id:string;message_count:number;observations:{entities:SupportEntity[];topic:null|{value:string;message_id:string};reference_resolution:string}}};
export type SupportPage<T>=Page<T>&{unavailable_history:boolean};
export type SupportReceipt={state:'received'|'rejected'|'unknown';public_status:number|null;detail:string;result:null|{data:{conversation:SupportView['conversation'];accepted:number;duplicates:number}}};
export const sameSupportVersion=(a?:Version|null,b?:Version|null)=>!!a&&!!b&&a.id===b.id&&a.revision===b.revision&&a.sha256===b.sha256;
export function sourceQuote(messages:SupportMessage[],e:SupportEntity):SupportMessage|null {
 const m=messages.find(m=>m.id===e.message_id);if(!m||m.visibility!=='public'||e.offset_unit!=='unicode_codepoint'||!Number.isInteger(e.start)||!Number.isInteger(e.end)||e.start<0||e.end<=e.start)return null;
 return [...m.text].slice(e.start,e.end).join('')===e.value?m:null;
}
export function supportFixture(workspace:string,conversation:string,setup:SupportSetup,version:Version|null,text:string,sender:string,visibility:string,messageId:string,occurredAt:string){
 const binding=setup.fixture_adapter?.bindings.find(b=>b.workspace_id===workspace);if(!binding)throw new Error('本机测试适配器未配置。');
 if(!text.trim()||[...text].length>50000||!messageId.trim()||messageId.length>400)throw new Error('填写1至50000字符的虚构原话和消息编号。');
 return {conversation_id:conversation,confirmed:true,ingestion:{connection_id:binding.connection_id,expected_version:version,messages:[{external:{platform:'http',account_id:binding.account_id,resource_type:'message',external_id:messageId},external_actor_id:'fictional-consumer-1',sender,visibility,text,attachments:[],occurred_at:occurredAt,source_event_id:'fixture-event-'+messageId}]}};
}
