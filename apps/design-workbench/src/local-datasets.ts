import {parseCsv} from './data-preparation.ts';

export const rawKindLabels={consumer:'消费者资料',product:'商品与规格',order:'订单与明细',ad_performance:'广告表现',click:'点击记录',conversion:'转化记录',ugc:'消费者内容',competitor_review:'竞品评论',competitor_ad:'竞品广告',creator_collaboration:'达人合作',traffic:'流量记录',supply_chain_news:'供应链资讯',behavior:'行为记录',feedback:'消费者反馈',case_study:'案例资料',source_document:'原始文档与客服资料'} as const;
export type RawKind=keyof typeof rawKindLabels;
export type CsvImportDraft={kind:RawKind;text:string;name:string;identifierFields:string[];identity:string[]};
const primary:Record<RawKind,string[][]>={consumer:[['consumer_id'],['user_id'],['id']],product:[['product_id','variant_id'],['variant_id'],['sku_id'],['product_id'],['id']],order:[['order_item_id'],['order_id','line_id'],['order_id'],['id']],ad_performance:[['report_id'],['spend_id'],['exposure_id'],['campaign_id','date'],['id']],click:[['click_id'],['event_id'],['id']],conversion:[['conversion_id'],['event_id'],['id']],ugc:[['ugc_id'],['content_id'],['post_id'],['id']],competitor_review:[['review_id'],['id']],competitor_ad:[['ad_id'],['id']],creator_collaboration:[['collaboration_id'],['id']],traffic:[['record_id'],['event_id'],['id']],supply_chain_news:[['news_id'],['document_id'],['id']],behavior:[['event_id'],['record_id'],['id']],feedback:[['feedback_id'],['id']],case_study:[['case_id'],['document_id'],['id']],source_document:[['ticket_id'],['chat_id'],['service_session_id'],['document_id'],['record_id'],['id']]};
export function initialFields(kind:RawKind,headers:string[]){
  const find=(name:string)=>headers.find(h=>h.toLowerCase()===name);
  const keys=primary[kind].find(candidate=>candidate.every(name=>find(name)))||[];
  const context=['platform','source_site_id','store_id','shop_id','account_id','instance_id'].flatMap(name=>find(name)?[find(name)!]:[]);
  const identity=keys.length?[...new Set([...context,...keys.map(name=>find(name)!)])]:[];
  const identifierFields=[...new Set([...headers.filter(h=>/(^id$|_id$|^sku$|^store$|^variant$|^account$)/i.test(h)),...identity])];
  return {identifierFields,identity};
}
export function restoreCsvDraft(raw:string|null):CsvImportDraft {
  const empty:CsvImportDraft={kind:'product',text:'',name:'test-data.csv',identifierFields:[],identity:[]};
  try{
    const value=JSON.parse(raw||'null');if(!value||typeof value!=='object')return empty;
    const kind:RawKind=Object.hasOwn(rawKindLabels,value.kind)?value.kind:'product';
    const text=typeof value.text==='string'?value.text:'';const headers=parseCsv(text).document?.headers||[];
    const fields=initialFields(kind,headers);
    const select=(input:unknown,fallback:string[])=>Array.isArray(input)?[...new Set(input.filter((v):v is string=>typeof v==='string'&&headers.includes(v)))]:fallback;
    const identity=select(value.identity,fields.identity),identifiers=select(value.identifierFields,fields.identifierFields);
    return {kind,text,name:typeof value.name==='string'?value.name:'test-data.csv',identity,identifierFields:[...new Set([...identifiers,...identity])]};
  }catch{return empty;}
}
export function editCsvDraft(previous:CsvImportDraft,text:string,name=previous.name,resetFields=false):CsvImportDraft {
  const headers=parseCsv(text).document?.headers||[];const old=parseCsv(previous.text).document?.headers||[];
  const same=!resetFields&&headers.length===old.length&&headers.every((h,i)=>h===old[i]);
  return {...previous,text,name,...(same?{}:initialFields(previous.kind,headers))};
}
export function setCsvKind(previous:CsvImportDraft,kind:RawKind):CsvImportDraft {
  const headers=parseCsv(previous.text).document?.headers||[];const fields=initialFields(kind,headers);
  return {...previous,kind,identity:fields.identity,identifierFields:[...new Set([...previous.identifierFields,...fields.identifierFields])]};
}
export function csvMapping(value:CsvImportDraft){
  const parsed=parseCsv(value.text);if(!parsed.document)throw new Error(parsed.error||'请先填写有效的CSV。');
  const headers=parsed.document.headers;
  if(!value.identity.length||value.identity.length>20||value.identity.some(h=>!headers.includes(h)||!value.identifierFields.includes(h)))throw new Error('共同唯一键需要1至20列，且须来自已选择的标识字段。');
  return {kind:'field_mapping',dataset_kind:value.kind,fields:headers.map((h,index)=>({source_field:h,target:{id:'field_'+index,label:h,type:value.identifierFields.includes(h)?'identifier':'text',required:false}})),identity_fields:headers.flatMap((h,index)=>value.identity.includes(h)?['field_'+index]:[])};
}
