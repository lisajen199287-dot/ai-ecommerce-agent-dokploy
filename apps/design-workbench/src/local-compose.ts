import {fixedVersionKey,type Version} from './local-api.ts';
import type {CopyRead,CopyJob} from './local-copy.ts';
import type {Artifact} from './local-images.ts';
import type {TemplateDetail} from './local-templates.ts';
import {verifyAutomaticReview,type ReviewRecord} from './local-copy-review.ts';
export type ComposeSetup={enabled:boolean;renderer_version:Version;warning:string};
export type ComposeImage={artifact:Artifact;name:string;kind:string;dimensions:{width:number;height:number};review_required:boolean};
export type ComposeImageDetail={artifact:Artifact;dimensions:{width:number;height:number};alpha_min:number;alpha_max:number;has_transparency:boolean};
export type ComposeDraft={scope:string;imageId:string;templateId:string;copyId:string;reviewId:string;jobId:string;resultId:string};
export type ComposePayload={subject_image:Artifact;template_version:Version;copy_version:Version;review_version:Version;dimensions:{width:number;height:number};calculation_mode:'evaluation';purpose:'analytics';confirmed_public_or_fictional:true};
export type CreativeRead={version:Version;payload:ComposePayload&{render_profile_version:Version};image:Artifact;dimensions:{width:number;height:number};created_at:string;review_required:true;quality_state:'unknown';provenance:{gaps:string[]};applicability:{state:string;explanation:string};placements:{kind:string;field?:string;lines?:{text:string}[]}[]};
export type ComposeJob=CopyJob;
export const freshCompose=(scope:string):ComposeDraft=>({scope,imageId:'',templateId:'',copyId:'',reviewId:'',jobId:'',resultId:''});
export function compositionReviews(copy:CopyRead,manual:ReviewRecord[],automatic:ReviewRecord|null):ReviewRecord[]{
 if(!automatic)return manual;
 verifyAutomaticReview(copy,automatic);
 return [automatic,...manual.filter(r=>r.version.id!==automatic.version.id)];
}
export const compositionReviewPath=(copy:CopyRead,id:string)=>copy.automatic_review?.id===id?'automatic-reviews':'reviews';
export function restoreCompose(raw:string|null,scope:string):ComposeDraft{
 const empty=freshCompose(scope);if(!raw)return empty;
 try{if(raw.length>5000)return empty;const v=JSON.parse(raw);if(!v||v.scope!==scope)return empty;for(const key of ['imageId','templateId','copyId','reviewId','jobId','resultId'] as const)if(typeof v[key]!=='string'||v[key]!==''&&!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(v[key]))return empty;const restored={...empty};for(const key of ['imageId','templateId','copyId','reviewId','jobId','resultId'] as const)restored[key]=v[key];return restored;}catch{return empty;}
}
export function composeProblem(setup:ComposeSetup|null,image:ComposeImageDetail|null,template:TemplateDetail|null,copy:CopyRead|null,review:ReviewRecord|null):string{
 if(!setup?.enabled)return '排版环境尚未就绪；可以先准备输入或查看历史素材。';
 if(!image)return '选择并读取一张透明图片。';if(!image.has_transparency)return '图片仍不透明，请先处理背景或选择透明图片。';
 if(!template)return '选择一份已保存模板。';if(template.head.archived||fixedVersionKey(template.head.current_version)!==fixedVersionKey(template.template.version))return '此模板已归档或存在新修订，请明确选择当前版本。';
 if(!copy)return '选择一份已保存文案。';if(!review)return '选择这份文案的词库检查记录。';
 if(fixedVersionKey(review.result.data.review.content_version)!==fixedVersionKey(copy.copy.version)||review.applicability.state!=='fixed_inputs_unchanged')return '检查对应其他版本或已过期，请另存文案后重新检查。';
 if(review.result.data.review.findings.some(f=>f.severity==='blocking'))return '文案仍命中阻断词条，请修订并重新检查。';return '';
}
export const composeJobName=(state:string)=>({queued:'等待合成',running:'正在合成',succeeded:'固定素材已保存',failed:'合成失败',cancelled:'已停止'} as Record<string,string>)[state]||'状态待核对';
export const activeComposeJob=(job:ComposeJob|null)=>!!job&&['queued','running'].includes(job.state);
