import type {Version,Snapshot,DataRecord,Job} from './local-api.ts';
import type {Artifact} from './local-images.ts';
import {sameDefinition} from './local-versioned.ts';

export const conceptFields=['platform','post_id','published_at','market','text'] as const;
export type ConceptField=typeof conceptFields[number];
export const conceptFieldLabels:Record<ConceptField,string>={platform:'平台',post_id:'原帖标识',published_at:'发布时间',market:'市场',text:'UGC原文'};
export type ConceptWindow={start:string;end:string;time_zone:string;market:string};
export type ConceptBaseline={kind:'concept_baseline';terms:string[];fields:Record<ConceptField,string>;minimum_documents:number;comparison:'nfkc_casefold_literal';baseline_window:ConceptWindow;minimum_share_ratio:string};
export type ConceptRule={definition:{version:Version;name:string;definition:ConceptBaseline};head:{policy_id:string;latest_definition_version:Version}};
export type ConceptRuleSummary={policy_id:string;name:string;latest_definition_version:Version};
export type ConceptForm={name:string;terms:string;fields:Record<ConceptField,string>;minimum:string;ratio:string;baselineStart:string;baselineEnd:string;currentStart:string;currentEnd:string;zone:string;market:string};
export type ConceptDraft={scope:string;form:ConceptForm;sourceId:string;ruleId:string;jobId:string;resultId:string};
export type ConceptSetup={model_version:Version;enabled:boolean;model_name:string;limits:{posts:number;post_characters:number;text_bytes:number;chunks:number;model_batch_items:number};gaps:string[]};
export type ConceptSource={version:Version;snapshot:Snapshot;records:DataRecord[]};
export type ConceptSourceRow=Pick<Snapshot,'version'|'name'|'fields'|'accepted_count'|'state'>;
export type ConceptPayload={ugc_snapshot:Version;baseline_dictionary:Version;model_version:Version;window:ConceptWindow;calculation_mode:'evaluation';purpose:'analytics';confirmed_public_or_fictional:true};
export type ConceptJob=Job&{output_version:Version|null;input_versions:Version[]};
export type ConceptOccurrence={record_id:string;platform:string;post_id:string;published_at:string;window_role:string;quote:string;position:{start:number;end:number;offset_unit:string}};
export type ConceptCandidate={label:string;normalized:string;document_frequency:number;occurrence_count:number;baseline_documents:number;baseline_occurrence_count:number;current_total:number;baseline_total:number;share_ratio:string|null;disposition:string;novelty:string;occurrences:ConceptOccurrence[];baseline_occurrences:ConceptOccurrence[]};
export type ConceptResult={version:Version;created_at:string;payload:ConceptPayload;analysis:{state:string;candidates:ConceptCandidate[];accepted:ConceptCandidate[];counts:{in_window_posts:number;baseline_posts:number;ignored_records:number;model_candidates:number;unique_candidates:number;qualified_concepts:number}};artifact:Artifact;corpus:Artifact;applicability:{state:string};quality_state:string;review_required:boolean};
export const conceptStates:Record<string,string>={known:'词库已知',first_in_sample:'样本首次出现',rising_share:'文档占比上升',observed:'未达增长阈值',insufficient_baseline:'基准样本不足',insufficient_documents:'未达原帖下限',baseline:'词库已知',accepted:'待复核候选',no_data:'本期没有样本',model_empty:'模型未提取短语',no_qualified_candidates:'没有符合规则的候选',observed_candidates:'已保存待复核候选'};
export const conceptJobName=(state:string)=>({queued:'等待处理',running:'模型正在处理',succeeded:'已保存',failed:'处理失败',cancelled:'已停止'}[state]||'状态待核对');
export const activeConceptJob=(job:ConceptJob|null)=>!!job&&['queued','running'].includes(job.state);
export function freshConcept(scope:string):ConceptDraft{return {scope,sourceId:'',ruleId:'',jobId:'',resultId:'',form:{name:'UGC概念研究',terms:'',fields:Object.fromEntries(conceptFields.map(k=>[k,''])) as Record<ConceptField,string>,minimum:'2',ratio:'2.0',baselineStart:'',baselineEnd:'',currentStart:'',currentEnd:'',zone:'UTC',market:''}};}
export function restoreConcept(raw:string|null,scope:string):ConceptDraft{
 const empty=freshConcept(scope);try{if(!raw||raw.length>300000)return empty;const v=JSON.parse(raw);if(v?.scope!==scope||!v.form)return empty;const text=(x:unknown,fallback:string,max=1000)=>typeof x==='string'&&x.length<=max?x:fallback;
 return {...empty,...Object.fromEntries(['sourceId','ruleId','jobId','resultId'].map(k=>[k,text(v[k],'',200)])),form:{...Object.fromEntries(Object.entries(empty.form).filter(([k])=>k!=='fields').map(([k,x])=>[k,text(v.form[k],x as string,k==='terms'?250000:1000)])),fields:Object.fromEntries(conceptFields.map(k=>[k,text(v.form.fields?.[k],'',100)]))} as ConceptForm};}catch{return empty;}
}
export const conceptWindow=(f:ConceptForm):ConceptWindow=>({start:f.currentStart,end:f.currentEnd,time_zone:f.zone,market:f.market});
export function conceptDefinition(f:ConceptForm):ConceptBaseline{return {kind:'concept_baseline',terms:f.terms.split('\n').map(t=>t.trim()).filter(Boolean),fields:f.fields,minimum_documents:Number(f.minimum),comparison:'nfkc_casefold_literal',baseline_window:{start:f.baselineStart,end:f.baselineEnd,time_zone:f.zone,market:f.market},minimum_share_ratio:f.ratio};}
export const conceptRuleCurrent=(r:ConceptRule|null)=>!!r&&sameDefinition(r.definition.version,r.head.latest_definition_version);
export const conceptDirty=(f:ConceptForm,r:ConceptRule|null)=>!r||f.name!==r.definition.name||!sameDefinition(conceptDefinition(f),r.definition.definition);
export function formFromConceptRule(f:ConceptForm,r:ConceptRule):ConceptForm{const d=r.definition.definition;if(d.kind!=='concept_baseline')throw new Error('所选版本不是概念基准词库。');return {...f,name:r.definition.name,terms:d.terms.join('\n'),fields:{...d.fields},minimum:String(d.minimum_documents),ratio:d.minimum_share_ratio,baselineStart:d.baseline_window.start,baselineEnd:d.baseline_window.end,zone:d.baseline_window.time_zone,market:d.baseline_window.market};}
export function conceptSourceFields(source:ConceptSource){return Object.fromEntries(conceptFields.map(k=>[k,source.snapshot.fields.find(f=>f.label.toLowerCase()===k)?.id||''])) as Record<ConceptField,string>;}

// Compare all fractional digits. Date.parse is used only for integral seconds.
export function conceptWindowProblem(f:ConceptForm):string{
 const parts=[f.baselineStart,f.baselineEnd,f.currentStart,f.currentEnd].map(value=>{const m=/^(\d{4}-\d{2}-\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,100}))?(Z|[+-]\d{2}:\d{2})$/.exec(value);if(!m||m[6]==='-00:00'||Number(m[2])>23||Number(m[3])>59||Number(m[4])>59)return null;const day=new Date(m[1]+'T00:00:00Z');if(!Number.isFinite(day.valueOf())||day.toISOString().slice(0,10)!==m[1])return null;if(m[6]!=='Z'&&(Number(m[6].slice(1,3))>23||Number(m[6].slice(4))>59))return null;const ms=Date.parse(m[1]+'T'+m[2]+':'+m[3]+':'+m[4]+m[6]);return Number.isFinite(ms)?{seconds:BigInt(ms/1000),fraction:m[5]||''}:null;});
 if(parts.some(v=>v===null))return '四个起止时间需使用带明确偏移的RFC3339，例如2026-10-16T00:00:00Z。';
 const precision=Math.max(...parts.map(v=>v!.fraction.length)),scale=10n**BigInt(precision),[a,b,c,d]=parts.map(v=>v!.seconds*scale+BigInt(v!.fraction.padEnd(precision,'0')||'0'));
 if(b<=a||d<=c||b>c||b-a!==d-c||b-a>366n*86400n*scale)return '两个窗口须等长且有序，基准结束不晚于本期开始，每窗最多366天。';
 try{new Intl.DateTimeFormat('en',{timeZone:f.zone});}catch{return '请填写有效的IANA时区，例如UTC或Asia/Shanghai。';}return f.market.trim()?'':'请明确两个窗口共同的市场。';
}
export function conceptProblem(f:ConceptForm,s:ConceptSource|null):string{
 if(!s)return '先选择一份固定UGC资料。';if(s.snapshot.state!=='ready')return '来源含拒绝或隔离记录，请先核对资料。';
 if(conceptFields.some(k=>!s.snapshot.fields.some(v=>v.id===f.fields[k]))||new Set(Object.values(f.fields)).size!==5)return '请分别绑定平台、原帖标识、发布时间、市场和原文字段。';
 if(!f.name.trim()||Array.from(f.name).length>180)return '词库名称需要1至180字符。';
 if(!/^[1-9]\d*$/.test(f.minimum)||Number(f.minimum)>500)return '最少原帖数需要1至500的整数。';
 if(!/^(0|[1-9]\d*)(\.\d{1,6})?$/.test(f.ratio)||f.ratio.length>40||Number(f.ratio)<=1)return '占比增长阈值需要大于1的十进制数，最多6位小数。';
 const terms=conceptDefinition(f).terms;if(terms.length>2000||terms.some(t=>Array.from(t).length<2||Array.from(t).length>60||/[\x00-\x1f]/.test(t)))return '词库最多2000行，每行2至60字符。';
 return conceptWindowProblem(f);
}
export function conceptExcerpt(corpus:string,position:ConceptOccurrence['position'],quote:string,radius=160){
 const {start,end}=position;if(position.offset_unit!=='utf16_code_unit'||!Number.isSafeInteger(start)||!Number.isSafeInteger(end)||start<0||end<=start||end>corpus.length||corpus.slice(start,end)!==quote)throw new Error('原文位置或字面证据不匹配，未显示高亮。');
 const segments=new Intl.Segmenter(undefined,{granularity:'grapheme'}).segment(corpus);
 if(segments.containing(start)?.index!==start||end<corpus.length&&segments.containing(end)?.index!==end)throw new Error('原文位置切开了完整字素，未显示高亮。');
 const lineStart=corpus.lastIndexOf('\n',start-1)+1,nextLine=corpus.indexOf('\n',end),lineEnd=nextLine<0?corpus.length:nextLine;
 const left=Math.max(lineStart,start-radius),right=Math.min(lineEnd,end+radius),l=segments.containing(left),r=segments.containing(right);
 const a=l?(l.index===left?left:l.index+l.segment.length):0,z=r?(r.index===right?right:r.index+r.segment.length):corpus.length;
 return {before:corpus.slice(a,start),quote,after:corpus.slice(end,z),omittedBefore:a>lineStart,omittedAfter:z<lineEnd};
}
