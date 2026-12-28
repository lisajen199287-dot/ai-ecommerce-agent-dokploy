import type {Version,Job} from './local-api.ts';
export type TextArtifact={version:Version;media_type:string;byte_length:number};
export type TextPosition={start:number;end:number;offset_unit:'utf16_code_unit'};
export type SellingPoint={category:string;claim:string;verification:string;evidence:{source:{version:Version};field:string;position:TextPosition}[]};
export type ProductRead={product:{version:Version;product_id:string;title:string;identity:Record<string,string>;source_version:Version;source_record_id:string;details_artifact:TextArtifact|null;source_url:string|null;selling_points_version:Version|null;selling_points:SellingPoint[]};head:{product_id:string;latest_version:Version;revision:number}};
export type TextSetup={enabled:boolean;model_version:Version;model_name:string;gaps:string[]};
export type TextJob=Job&{input_versions:Version[];output_version:Version|null};
export type SellingOutput={version:Version;input_product_version:Version;model_version:Version;details_artifact:TextArtifact;selling_points:SellingPoint[];raw_response:TextArtifact;created_at:string};
export const textJobName=(state:string)=>({queued:'等待处理',running:'正在提取',succeeded:'已写入商品',failed:'处理失败',cancelled:'已停止'} as Record<string,string>)[state]||'状态待核对';
export const sameTextVersion=(a:Version,b:Version)=>a.id===b.id&&a.revision===b.revision&&a.sha256===b.sha256;
export const productIsCurrent=(p:ProductRead)=>sameTextVersion(p.product.version,p.head.latest_version);
export function detailLimits(text:string){const characters=Array.from(text).length,bytes=new TextEncoder().encode(text).byteLength;return {characters,bytes,exceeded:characters>12000||bytes>65536,valid:!!text.trim()&&!text.includes('\0')&&characters<=12000&&bytes<=65536};}
export function sourceQuote(text:string,p:TextPosition){
  if(p.offset_unit!=='utf16_code_unit'||!Number.isInteger(p.start)||!Number.isInteger(p.end)||p.start<0||p.end<=p.start||p.end>text.length)throw new Error('证据位置与固定原文不一致。');
  const insidePair=(at:number)=>at>0&&at<text.length&&/[\uD800-\uDBFF]/.test(text[at-1])&&/[\uDC00-\uDFFF]/.test(text[at]);
  if(insidePair(p.start)||insidePair(p.end))throw new Error('证据位置截断了完整字符。');
  return text.slice(p.start,p.end);
}
export async function fixedText(workspace:string,token:string,artifact:TextArtifact){
  if(artifact.media_type!=='text/plain'||artifact.byte_length>65536)throw new Error('详情类型或大小与固定附件不符。');
  const r=await fetch('./__aiec/v1/workspaces/'+workspace+'/artifacts/'+artifact.version.id+'/content',{headers:{'X-AIEC-Local':'1',Authorization:'Bearer '+token}});
  if(!r.ok){const e=await r.json().catch(()=>({}));throw Object.assign(new Error(e.detail||'固定详情暂不可读取。'),{status:r.status});}
  const data=await r.arrayBuffer(),hash=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',data))).map(v=>v.toString(16).padStart(2,'0')).join('');
  if(data.byteLength!==artifact.byte_length||hash!==artifact.version.sha256)throw new Error('固定详情字节或摘要不同。');
  return new TextDecoder('utf-8',{fatal:true,ignoreBOM:true}).decode(data);
}
