import type {Page,Version} from './local-api';
import type {SupportView} from './local-support';

export type HistorySetup={retention_policy_ref:Version;access_policy_ref:Version;connections:{id:string;account_id:string}[];evaluation_only:true;maximum_archives:number;meaning:string};
export type HistoryConversation=SupportView['conversation']&{consumer_id:string};
export type HistoryRead={archive:{version:Version;context_version:Version;conversation_id:string;consumer_id:string;connection_id:string;archived_at:string};conversation:HistoryConversation;analysis:{message_count:number;sender_counts:Record<string,number>;internal_messages:number;semantic_analysis:false;consumer_identity_verified:false};evaluation_only:true};
export type HistorySearch={requirement_id:'REQ-059';operation_id:'searchConversationHistory';data:Page<HistoryConversation>};
export type HistoryArchived={requirement_id:'REQ-042';operation_id:'archiveConversation';data:{archive_version:Version}};
export type HistoryDraft={connection:string;start:string;end:string;timezone:string;keyword:string;limit:number};
export const historyDraft=():HistoryDraft=>({connection:'',start:new Date(Date.now()-7*86400000).toISOString(),end:new Date(Date.now()+86400000).toISOString(),timezone:'UTC',keyword:'',limit:10});
export function historySearchInput(draft:HistoryDraft,setup:HistorySetup,cursor:string|null=null){
  if(!setup.connections.some(c=>c.id===draft.connection))throw new Error('先选择当前可访问的本机会话来源。');
  if(!Number.isFinite(Date.parse(draft.start))||!Number.isFinite(Date.parse(draft.end))||Date.parse(draft.end)<=Date.parse(draft.start))throw new Error('填写带时区的开始和结束时刻，结束需晚于开始。');
  if(!/(Z|[+-]\d{2}:\d{2})$/.test(draft.start)||!/(Z|[+-]\d{2}:\d{2})$/.test(draft.end))throw new Error('开始和结束时刻需带时区。');
  if(draft.keyword.length>1000||/[\u0000-\u001f]/u.test(draft.keyword))throw new Error('关键词最多1000字符，不能包含控制字符。');
  if(![10,20,50].includes(draft.limit))throw new Error('选择支持的每页条数。');
  return {connection_ids:[draft.connection],window:{start:draft.start,end:draft.end,time_zone:draft.timezone,market:'local-fictional'},keywords:draft.keyword||null,page:{limit:draft.limit,cursor},retention_policy_ref:setup.retention_policy_ref};
}
