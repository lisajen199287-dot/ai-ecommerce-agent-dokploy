import type {Version} from './local-api';
import type {Artifact} from './local-images';
import {historySearchInput,type HistoryDraft,type HistorySetup} from './local-support-history.ts';
import type {ContextAnalysisView,ContextMention} from './local-context-analysis';

export type HistoryAnalysisInput=Omit<ReturnType<typeof historySearchInput>,'page'>;
export type HistoryCounts={matched_archives:number;selected_conversations:number;analyzed_conversations:number;unknown_conversations:number};
export type HistoryEvidence={archive_version:Version;context_version:Version;conversation_id:string;connection_id:string;consumer_id:string;mentions?:(ContextMention|{message_id:string;quote:string;label:string})[]};
export type CorpusSemantic=ContextAnalysisView&{public_turns:{message_id:string;role:string;text:string;source_version:Version}[]};
export type HistoryFacet={label?:string;kind?:string;text?:string;left?:{kind:string;text:string};right?:{kind:string;text:string};conversation_count:number;analyzed_denominator:number;evidence:HistoryEvidence[]};
export type HistoryAnalysis={version:Version;created_at:string;query:HistoryAnalysisInput;analysis:{counts:HistoryCounts;scope:string;unknown_meaning:string;conversations:(HistoryEvidence&{semantic:CorpusSemantic})[];topics:HistoryFacet[];entities:HistoryFacet[];cooccurrences:HistoryFacet[];superseded_archives:Version[]};artifact:Artifact;warning:string;verified_facts:false;evaluation_only:true};
export type HistoryAnalysisSummary=Pick<HistoryAnalysis,'version'|'created_at'|'query'>&{counts:HistoryCounts};
export type HistoryAnalysisPending={key:string;payload:HistoryAnalysisInput};
export function historyAnalysisInput(draft:HistoryDraft,setup:HistorySetup):HistoryAnalysisInput{
 const {page:_,...query}=historySearchInput(draft,setup);return query;
}
export function parseHistoryPending(raw:string|null):HistoryAnalysisPending|null{
 if(!raw)return null;
 try{const x=JSON.parse(raw),p=x.payload;
  if(typeof x.key!=='string'||!x.key||x.key.length>200||!p||!Array.isArray(p.connection_ids)||!p.connection_ids.length||p.connection_ids.some((id:unknown)=>typeof id!=='string')||!p.window||typeof p.window.start!=='string'||typeof p.window.end!=='string'||typeof p.window.time_zone!=='string'||typeof p.window.market!=='string'||!(p.keywords===null||typeof p.keywords==='string')||!p.retention_policy_ref||typeof p.retention_policy_ref.id!=='string'||typeof p.retention_policy_ref.sha256!=='string'||!Number.isInteger(p.retention_policy_ref.revision))return null;
  return x;
 }catch{return null;}
}
export function historyEvidenceTurn(report:HistoryAnalysis,evidence:HistoryEvidence,mention:ContextMention|{message_id:string;quote:string;label:string}){
 const conversation=report.analysis.conversations.find(c=>c.context_version.id===evidence.context_version.id&&c.context_version.sha256===evidence.context_version.sha256&&c.connection_id===evidence.connection_id&&c.conversation_id===evidence.conversation_id);
 const m=conversation?.semantic.public_turns.find(m=>m.message_id===mention.message_id);
 if('quote' in mention)return m&&m.text===mention.quote?m:null;
 const p=mention.position;
 if(!m||p.offset_unit!=='utf16_code_unit'||!Number.isInteger(p.start)||!Number.isInteger(p.end)||p.start<0||p.end<=p.start||p.end>m.text.length||m.text.slice(p.start,p.end)!==mention.text)return null;
 const boundary=(n:number)=>n===0||n===m.text.length||!(m.text.charCodeAt(n)>=0xdc00&&m.text.charCodeAt(n)<=0xdfff);
 return boundary(p.start)&&boundary(p.end)?m:null;
}
