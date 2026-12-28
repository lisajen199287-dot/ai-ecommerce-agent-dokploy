import {parseCsv} from './data-preparation.ts';
import type {Job,Version} from './local-api';
export const potentialRoles={trend:'趋势搜索量',competition:'竞品商品数',supply:'供应链交期'} as const;
export type PotentialRole=keyof typeof potentialRoles;
export const potentialColumns=['record_id','segment','label','category','market','time_zone','window_start','window_end','observed_at','coverage','unit','value','previous_value','previous_start','previous_end'] as const;
export type PotentialWindow={start:string;end:string;market:string;time_zone:string};
export type PotentialProductDefinition={title:string;sku:string;category:string;segment:string;currency:string;window:PotentialWindow;cost_scenario_version:Version;cost_scenario_index:number};
export type PotentialPolicyDefinition={name:string;weights:Record<PotentialRole|'cost',number>;listing_cap:string;lead_days_cap:string;margin_target_percent:string;maximum_age_seconds:number;active:boolean};
export type PotentialVersion<T>={logical_id:string;version:Version;definition:T;created_at:string};
export type PotentialProduct=PotentialVersion<PotentialProductDefinition>;
export type PotentialPolicy=PotentialVersion<PotentialPolicyDefinition>;
export type PotentialSource={version:Version;role:PotentialRole;dataset_version:Version;name:string;records:number};
export type PotentialCost={version:Version;name:string;scenarios:{name:string;input:{price:{amount:string;currency:string}};result:{data:{profit:{amount:string;currency:string}}}}[]};
export type PotentialJob=Job&{output_version:Version|null};
export type PotentialDimension={dimension:PotentialRole|'cost';weight:number;score:number|null;score_exact:{numerator:string;denominator:string}|null;contribution:number|null;formula:string;observations:unknown;excluded:unknown[];reasons:string[]};
export type PotentialResult={version:Version;payload:{product_version:Version;scoring_policy_version:Version;_analysis_as_of:string};analysis:{product:PotentialProductDefinition;score:number|null;score_exact:{numerator:string;denominator:string}|null;dimensions:PotentialDimension[];gaps:string[]};artifact:{version:Version};applicability:string;warning:string;created_at:string};
export type PotentialPending={kind:'import'|'product'|'policy'|'score'|'control';path:string;body:string;key:string};
const uuid=(v:unknown)=>typeof v==='string'&&/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(v);
export function restorePotentialPending(raw:string|null,w:string):PotentialPending|null{
 try{
  if(!raw||raw.length>4600000)return null;const p=JSON.parse(raw) as PotentialPending;
  if(!p||!uuid(p.key)||typeof p.body!=='string'||p.body.length>2200000||typeof p.path!=='string')return null;
  const base='/v1/workspaces/'+w,local='/local/workspaces/'+w+'/product-potential';
  const valid=p.kind==='import'?p.path===base+'/datasets':p.kind==='score'?p.path===base+'/product-potential:score':p.kind==='product'||p.kind==='policy'?p.path.startsWith(local+(p.kind==='product'?'/products/':'/policies/'))&&uuid(p.path.split('/').at(-1)):p.kind==='control'?new RegExp('^'+base+'/jobs/[0-9a-f-]{36}:(cancel|retry)$','i').test(p.path):false;
  if(!valid)return null;const body=JSON.parse(p.body);return body&&typeof body==='object'&&!Array.isArray(body)?p:null;
 }catch{return null;}
}
export function potentialCsvDefinition(text:string){
 const v=parseCsv(text);if(!v.document)throw new Error(v.error||'请使用UTF-8逗号CSV。');
 if(v.document.headers.length!==potentialColumns.length||potentialColumns.some(k=>!v.document!.headers.includes(k))||v.document.rawHeaders.some((k,i)=>k!==v.document!.headers[i]))throw new Error('请使用明确15列表头，未重命名或猜测来源列。');
 if(!v.document.records.length||v.document.records.length>500)throw new Error('每份CSV需为1至500条原始观测，未截断。');
 const offset=v.document.headers.indexOf('record_id'),ids=v.document.records.map(r=>r.cells[offset]);
 if(ids.some(v=>!v||Array.from(v).length>256)||new Set(ids).size!==ids.length)throw new Error('record_id需为不重复的明确行编号，至多256字符。');
 return {kind:'field_mapping',dataset_kind:'source_document',identity_fields:['record_id'],fields:v.document.headers.map(k=>({source_field:k,target:{id:k,label:k,type:k==='record_id'||k==='segment'?'identifier':'text',required:false}}))};
}
export function potentialPolicyPayload(v:PotentialPolicyDefinition,expected:Version|null,confirmed:boolean){
 if(!confirmed||!v.name.trim())throw new Error('请填写名称并确认本机评分假设。');
 if(Object.values(v.weights).some(n=>!Number.isInteger(n)||n<1||n>100)||Object.values(v.weights).reduce((a,b)=>a+b,0)!==100)throw new Error('四维权重须为正整数且合计100。');
 if(!/^[1-9][0-9]{0,29}$/.test(v.listing_cap))throw new Error('商品数上界需为至多30位正整数字符串。');
 const decimal=(v:string)=>/^(?:0|[1-9][0-9]{0,29})(?:\.[0-9]{1,6})?$/.test(v);
 if(!decimal(v.lead_days_cap)||+v.lead_days_cap<=0||+v.lead_days_cap>730||!decimal(v.margin_target_percent)||+v.margin_target_percent<=0||+v.margin_target_percent>100)throw new Error('交期上界需大于0至730天，目标利润率需大于0至100%。');
 if(!Number.isSafeInteger(v.maximum_age_seconds)||v.maximum_age_seconds<1||v.maximum_age_seconds>2592000)throw new Error('观测有效期需为1秒至30天。');
 return {...v,expected_version:expected,confirmed_assumptions:true};
}
export function potentialSample(role:PotentialRole,v:{category:string;segment:string;window:PotentialWindow}){
 const q=(s:string)=>'"'+s.replaceAll('"','""')+'"',end=Date.parse(v.window.start),duration=Date.parse(v.window.end)-end;
 if(!Number.isFinite(end)||!Number.isFinite(duration)||duration<=0)throw new Error('请先填写有效的新品统计窗口。');
 const row=[role+'-0001',v.segment||'FICTIONAL-A','明确虚构细分',v.category||'fictional-outdoor',v.window.market,v.window.time_zone,v.window.start,v.window.end,new Date().toISOString(),'complete',role==='trend'?'searches':role==='competition'?'listings':'days',role==='trend'?'150':role==='competition'?'20':'7',role==='trend'?'100':'',role==='trend'?new Date(end-duration).toISOString():'',role==='trend'?v.window.start:''];
 return potentialColumns.join(',')+'\n'+row.map(q).join(',')+'\n';
}
export function potentialReason(code:string){
 const role=code.split(':')[0],key=code.includes(':')?code.split(':')[1]:code;
 const names:Record<string,string>={missing_product_observation:'没有该新品细分的同范围观测',duplicate_whole_window_observations:'存在同窗口重复观测，未相加',incompatible_unit:'计量单位不可比',coverage_not_complete:'来源覆盖未声明完整',stale_future_or_early_observation:'观测已过期、来自未来或早于统计窗结束',invalid_observation_time:'观测时点不明确',invalid_window:'统计窗口不明确',noncomparable_previous_window:'前期窗口不连续或长度不同',zero_previous_baseline:'前期为0，无法计算增长率',missing_or_invalid_values:'值缺失或格式无效',zero_price_margin_undefined:'售价为0，利润率无定义',outside_product_scope:'不在新品品类、细分、市场或时区',different_window:'统计窗口不同'};
 return (code.includes(':')?(role==='cost'?'利润':potentialRoles[role as PotentialRole]||role)+'：':'')+(names[key]||key);
}
