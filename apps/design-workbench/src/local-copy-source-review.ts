import type {Version} from './local-api.ts';
import type {Artifact} from './local-images.ts';
import type {SavedCopy} from './local-copy.ts';
export type ReviewUnit={id:string;field:'headline'|'body'|'cta';quote:string;position:{start:number;end:number;offset_unit:'utf16_code_unit'}};
export type SourceEvidence={point_index:number;quote:string;position:{start:number;end:number;offset_unit:'utf16_code_unit'}};
export type SourceEntry={unit_id:string;disposition:'supported'|'rhetoric'|'unsupported'|'unknown';evidence:SourceEvidence[];note:string};
export type SourceReviewForm={copy_version:Version;selling_points_version:Version;expected_review_version:Version|null;entries:SourceEntry[];language_assessment:'matches_request'|'needs_changes'|'unknown';style_assessment:'matches_request'|'needs_changes'|'unknown';limitations_checked:boolean};
export type CopySourceReview={version:Version;copy_version:Version;selling_points_version:Version;product_version:Version;entries:(Omit<SourceEntry,'unit_id'>&{unit:ReviewUnit})[];language_assessment:SourceReviewForm['language_assessment'];style_assessment:SourceReviewForm['style_assessment'];limitations_checked:boolean;state:'changes_required'|'reviewed_for_local_draft';blockers:{unit_id?:string;field?:string;reason:string}[];reviewed_by:string;reviewed_at:string;previous_review_version:Version|null;artifact:Artifact;facts_verified:false;advertising_approved:false;automatic_factuality_passed:false;warning:string};
export type SourceReviewContext={copy:SavedCopy;selling_points_version:Version;product_version:Version;source:{selling_points:{category:string;claim:string;verification:unknown}[]};product:{title:string};units:ReviewUnit[];review_version:Version|null;current_review:CopySourceReview|null;warning:string};
export type ReviewedCopyDraft={copy:SavedCopy;review_version:Version;selling_points_version:Version;advertising_approved:false;warning:string};
const same=(a:Version,b:Version)=>a?.id===b?.id&&a?.revision===b?.revision&&a?.sha256===b?.sha256;
export function sourceReviewForm(ctx:SourceReviewContext):SourceReviewForm{
 const r=ctx.current_review;
 return {copy_version:ctx.copy.version,selling_points_version:ctx.selling_points_version,expected_review_version:ctx.review_version,entries:ctx.units.map(u=>{const e=r?.entries.find(e=>e.unit.id===u.id);return e?{unit_id:u.id,disposition:e.disposition,evidence:e.evidence,note:e.note}:{unit_id:u.id,disposition:'unknown',evidence:[],note:''};}),language_assessment:r?.language_assessment||'unknown',style_assessment:r?.style_assessment||'unknown',limitations_checked:r?.limitations_checked||false};
}
export function restoreSourceReviewForm(raw:string|null,ctx:SourceReviewContext):SourceReviewForm{
 const fresh=sourceReviewForm(ctx);if(!raw)return fresh;
 try{const x=JSON.parse(raw) as SourceReviewForm;
  if(!same(x.copy_version,ctx.copy.version)||!same(x.selling_points_version,ctx.selling_points_version)||!Array.isArray(x.entries)||x.entries.length!==ctx.units.length||new Set(x.entries.map(e=>e.unit_id)).size!==ctx.units.length||x.entries.some(e=>!ctx.units.some(u=>u.id===e.unit_id)||!['supported','rhetoric','unsupported','unknown'].includes(e.disposition)||typeof e.note!=='string'||!Array.isArray(e.evidence)||e.evidence.some(v=>!Number.isInteger(v.point_index)||typeof v.quote!=='string'||!v.position||v.position.offset_unit!=='utf16_code_unit'||!Number.isInteger(v.position.start)||!Number.isInteger(v.position.end)))||!['matches_request','needs_changes','unknown'].includes(x.language_assessment)||!['matches_request','needs_changes','unknown'].includes(x.style_assessment)||typeof x.limitations_checked!=='boolean')return fresh;
  return x;
 }catch{return fresh;}
}
export function sourceReviewProblem(ctx:SourceReviewContext,form:SourceReviewForm):{index:number;message:string}|null{
 if(!same(form.copy_version,ctx.copy.version)||!same(form.selling_points_version,ctx.selling_points_version))return {index:0,message:'审核草稿与当前固定文案或卖点不同，请重新载入。'};
 for(let i=0;i<ctx.units.length;i++){
  const e=form.entries.find(e=>e.unit_id===ctx.units[i].id);
  if(!e)return {index:i,message:'句段 '+(i+1)+' 缺少审核记录。'};
  if(e.disposition!=='unknown'&&!e.note.trim())return {index:i,message:'句段 '+(i+1)+' 已作判定，请填写核对理由。'};
  if(e.disposition==='supported'&&!e.evidence.length)return {index:i,message:'句段 '+(i+1)+' 需要选择至少一条原卖点。'};
 }
 return null;
}
export function fullPointEvidence(ctx:SourceReviewContext,index:number):SourceEvidence{
 const text=ctx.source.selling_points[index]?.claim;if(text===undefined)throw new Error('固定来源卖点不存在。');return {point_index:index,quote:text,position:{start:0,end:text.length,offset_unit:'utf16_code_unit'}};
}
