import type {Version} from './local-api.ts';
import type {TextArtifact,TextJob,SellingPoint} from './local-selling-points.ts';
export type CopySource={version:Version;product_title:string;input_product_version:Version;point_count:number;created_at:string};
export type CopyInput={selling_points:{version:Version;input_product_version:Version;selling_points:SellingPoint[]};product:{title:string;version:Version}};
export type CopySetup={enabled:boolean;model_version:Version;model_name:string;maximum_combinations:number;warning:string};
export type SavedCopy={version:Version;product_version:Version;language:string;style:string;headline:string;body:string;cta?:string;provenance:{as_of:string;gaps:string[]}};
export type CopyRead={copy:SavedCopy;collection_version:Version;selling_points_version:Version;parent_version:Version|null;creation:string;review_required:boolean;quality_state:string;automatic_review?:Version};
export type CopySet={version:Version;selling_points_version:Version;model_version:Version;copies:SavedCopy[];review_required:boolean;quality_state:string};
export type CopyAttempt={job_id:string;state:string;requested_pairs:{language:string;style:string}[];responses:{pair:{language:string;style:string};raw_response:TextArtifact;received_at:string}[];previous_runs:{state:string;responses:unknown[]}[]};
export type CopyJob=TextJob;
export function copyChoices(text:string){const items=text.split(/[\n,，]/).map(v=>v.trim()).filter(Boolean);return{items,valid:items.length>=1&&items.length<=10&&new Set(items).size===items.length&&!items.some(v=>v.includes('\0'))};}
export function copyEditLimits(headline:string,body:string){return {headline:Array.from(headline).length,body:Array.from(body).length,valid:!!headline.trim()&&Array.from(headline).length<=1000&&Array.from(body).length<=4000&&!headline.includes('\0')&&!body.includes('\0')};}
export function copyActionLimits(cta:string){return {characters:Array.from(cta).length,valid:Array.from(cta).length<=300&&!cta.includes('\0')};}
export const copyTextChanged=(saved:Pick<SavedCopy,'headline'|'body'|'cta'>,edit:{headline:string;body:string;cta:string})=>saved.headline!==edit.headline||saved.body!==edit.body||(saved.cta||'')!==edit.cta;
export const copyJobName=(state:string)=>({queued:'等待生成',running:'正在生成',succeeded:'备选版本已保存',failed:'生成失败',cancelled:'已停止'} as Record<string,string>)[state]||'状态待核对';
export const activeCopyJob=(job:CopyJob|null)=>!!job&&['queued','running'].includes(job.state);
