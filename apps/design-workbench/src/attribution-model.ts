import { clickCredits } from './attribution-credit.ts';
import { timestamp } from './interaction-model.ts';
import type { AttributionMethod, AttributionQuery, AttributionState } from './attribution-state';
export type AttributionChannel='google_ads'|'meta_ads'|'email'|'organic'|'direct';
export type AttributionTouch={id:string;instance:string;personId:string|null;at:string|null;channel:AttributionChannel|null;campaignId:string|null;analysisConsent:boolean|null};
export type AttributionConversion={id:string;orderId:string|null;instance:string;personId:string|null;at:string|null;amountMinor:number|null;currency:string|null;kind:'purchase'|'draft_order'|'refund';confirmed:boolean|null;analysisConsent:boolean|null};
export type AttributionInput={id:string;version:number;namespace:string;asOf:string;origin:'fictional_fixture';touches:AttributionTouch[];conversions:AttributionConversion[]};
export type AttributionRowStatus='attributed'|'unattributed'|'path_unknown'|'no_permission'|'invalid'|'conflict'|'outside_window'|'currency_excluded'|'not_purchase'|'unconfirmed'|'unknown';
export type AttributionPathItem={touch:AttributionTouch;key:string;status:'eligible'|'outside_lookback'|'after_conversion'|'unknown_time'|'unknown_channel'|'no_permission'|'conflict';reason:string;variants:AttributionTouch[]};
export type AttributionRow={key:string;conversion:AttributionConversion;aliases:string[];variants:AttributionConversion[];status:AttributionRowStatus;included:boolean;reason:string;path:AttributionPathItem[]};
export type AttributionCredit={touchKey:string;channel:AttributionChannel;weight:number;amountMinor:number};
export type AttributionAllocation={key:string;credits:AttributionCredit[];unattributedCount:number;unattributedMinor:number};
export type AttributionChannelResult={channel:AttributionChannel;count:number;amountMinor:number;conversionKeys:string[]};
export type AttributionModelResult={method:AttributionMethod;conserves:boolean;allocations:AttributionAllocation[];channels:AttributionChannelResult[];attributedCount:number;attributedMinor:number;unattributedCount:number;unattributedMinor:number};
export type AttributionSnapshot={id:string;version:number;at:string;inputKey:string;contextKey:string;input:AttributionInput;query:AttributionQuery;rows:AttributionRow[];models:[AttributionModelResult,AttributionModelResult];baseCount:number;baseMinor:number;duplicatesIgnored:{touches:number;conversions:number};algorithm:'demo-attribution-click-rules-v1'};
export type AttributionJob={id:string;at:string;contextKey:string;status:'succeeded'|'failed';input:AttributionInput;query:AttributionQuery;attempts:{at:string;status:'succeeded'|'failed';reason:string}[];snapshotId:string|null};
export const attributionMethodNames:Record<AttributionMethod,string>={first:'首次点击',last:'末次点击',last_nondirect:'末次非直接点击',linear:'线性分配',any_channel:'每渠道全额 · 非加总',data_driven:'数据驱动 · 未接入'};
export const attributionChannelNames:Record<AttributionChannel,string>={google_ads:'Google Ads',meta_ads:'Meta Ads',email:'邮件',organic:'自然流量',direct:'直接访问'};
export const attributionStatusNames:Record<AttributionRowStatus,string>={attributed:'路径可归因',unattributed:'无窗口内点击',path_unknown:'路径待核实',no_permission:'用途许可不足',invalid:'来源无效',conflict:'订单来源冲突',outside_window:'统计窗口外',currency_excluded:'其他币种',not_purchase:'草稿或退款',unconfirmed:'购买尚未确认',unknown:'购买输入待核实'};
const channels=Object.keys(attributionChannelNames) as AttributionChannel[];
const validId=(value:unknown)=>typeof value==='string'&&value.trim().length>0&&value.length<=100;
const cmp=(a:string,b:string)=>a<b?-1:a>b?1:0;
const touchKey=(t:AttributionTouch)=>JSON.stringify([t.instance,t.id]);
const conversionKey=(c:AttributionConversion)=>JSON.stringify([c.instance,c.orderId?'order':'conversion',c.orderId||c.id]);
const touchFact=(t:AttributionTouch)=>JSON.stringify([t.instance,t.id,t.personId,t.at,t.channel,t.campaignId,t.analysisConsent]);
const conversionFact=(c:AttributionConversion)=>JSON.stringify([conversionKey(c),c.personId,c.at,c.amountMinor,c.currency,c.kind,c.confirmed,c.analysisConsent]);
export const attributionInputKey=(input:AttributionInput)=>JSON.stringify(input);
export const attributionContextKey=(input:AttributionInput,query:AttributionQuery)=>JSON.stringify({input,query});
export function validateAttributionQuery(query:AttributionQuery):Record<string,string>{
 const errors:Record<string,string>={},start=timestamp(query.start),end=timestamp(query.end);
 if(start===null)errors.start='开始时刻需为有效日期并带时区。';
 if(end===null||start!==null&&(end<=start||end-start>366*86400000))errors.end='结束时刻需带时区、晚于开始，窗口最多366天。';
 if(!['USD','EUR','CNY'].includes(query.currency))errors.currency='选择单一支持币种，不自动换汇。';
 if(!/^\d+$/.test(query.lookbackDays)||Number(query.lookbackDays)<1||Number(query.lookbackDays)>90)errors.lookbackDays='回看天数为1–90整数，每天按经过24小时。';
 if(!['UTC','Asia/Shanghai','America/New_York'].includes(query.timezone))errors.timezone='选择可用展示时区。';
 if(!Object.hasOwn(attributionMethodNames,query.modelA)||!Object.hasOwn(attributionMethodNames,query.modelB))errors.models='选择支持的归因模型。';
 else if(query.modelA==='data_driven'||query.modelB==='data_driven')errors.models='数据驱动模型和账户数据未接入，不能生成示例归因权重。';
 else if(query.modelA===query.modelB)errors.models='选择两个不同模型，比较同一购买基数。';
 return errors;
}
function inputError(input:AttributionInput,at:string):string|null{
 const now=timestamp(at),asOf=timestamp(input.asOf);
 if(input.origin!=='fictional_fixture'||input.namespace!=='demo-consumers'||!validId(input.id)||!Number.isInteger(input.version)||input.version<1||now===null||asOf===null||asOf>now)return '来源、身份范围或数据截至无效；只能核对当前虚构资料。';
 if(input.touches.length>1000||input.conversions.length>500)return '本地比较最多1000条点击和500条购买记录；不截断输入。';
 return null;
}
function actionError(state:AttributionState,input:AttributionInput,at:string):string|null{
 if(state.access!=='allowed')return '当前来源未连接或不允许查看，不能读取或计算购买路径。';
 if(state.inputVersion!==state.latestInputVersion||input.version!==state.inputVersion||state.confirmedInputKey!==attributionInputKey(input))return '先核对最新虚构来源、身份范围和用途；历史输入不能恢复当前依据。';
 const invalid=inputError(input,at);if(invalid)return invalid;
 return Object.values(validateAttributionQuery(state.query)).join(' ')||null;
}
export function confirmAttributionInput(state:AttributionState,input:AttributionInput,ack:boolean,at:string):{state:AttributionState;error:string|null}{
 const error=state.access!=='allowed'||!ack||state.inputVersion!==state.latestInputVersion||input.version!==state.inputVersion?'先核对当前可见的最新虚构来源、身份范围、截至与分析用途。':inputError(input,at);
 return error?{state,error}:{state:{...state,confirmedInputKey:attributionInputKey(input)},error:null};
}
type TouchGroup={key:string;touch:AttributionTouch;variants:AttributionTouch[];conflict:boolean};
function touchGroups(input:AttributionInput){
 const groups=new Map<string,AttributionTouch[]>();let duplicates=0;
 input.touches.forEach((t,index)=>{const key=validId(t.id)&&validId(t.instance)?touchKey(t):`invalid-touch-${index}`;groups.set(key,[...(groups.get(key)||[]),t]);});
 const result:TouchGroup[]=[];
 for(const [key,records] of groups){const unique=new Map(records.map(t=>[touchFact(t),t]));duplicates+=records.length-unique.size;const variants=[...unique.values()];result.push({key,touch:variants[0],variants,conflict:variants.length>1||!validId(variants[0].id)||!validId(variants[0].instance)});}
 return {groups:result,duplicates};
}
function pathFor(conversion:AttributionConversion,query:AttributionQuery,groups:TouchGroup[]):AttributionPathItem[]{
 const end=timestamp(conversion.at)!,start=end-Number(query.lookbackDays)*86400000;
 const path:AttributionPathItem[]=[];
 for(const group of groups){
  const matching=group.variants.filter(t=>t.instance===conversion.instance&&t.personId===conversion.personId);if(!matching.length)continue;
  const touch=matching[0],time=timestamp(touch.at);let status:AttributionPathItem['status'],reason:string;
  const mayAffect=matching.some(t=>{const at=timestamp(t.at);return at===null||at>=start&&at<=end;});
  if(group.conflict&&mayAffect){status='conflict';reason='相同点击ID来源冲突或无效，整组隔离，不能移除后重新分配。';}
  else if(time===null){status='unknown_time';reason='同身份点击缺少有效绝对时刻，不能推测是否位于回看窗口。';}
  else if(time<start){status='outside_lookback';reason='早于购买时刻减去经过回看天数。';}
  else if(time>end){status='after_conversion';reason='晚于该笔购买，不作为其归因依据。';}
  else if(!channels.includes(touch.channel as AttributionChannel)){status='unknown_channel';reason='窗口内点击渠道未知，不能把剩余点击当完整路径。';}
  else if(touch.analysisConsent!==true){status='no_permission';reason='窗口内点击分析用途许可为否或未知，不作无损移除。';}
  else{status='eligible';reason='同计量实例、同消费者、窗口内且用途许可满足。';}
  path.push({touch:structuredClone(touch),key:group.key,status,reason,variants:group.conflict?structuredClone(group.variants):[]});
 }
 return path.sort((a,b)=>(timestamp(a.touch.at)??Infinity)-(timestamp(b.touch.at)??Infinity)||cmp(a.key,b.key));
}
function buildRows(input:AttributionInput,query:AttributionQuery,touches:TouchGroup[]){
 const groups=new Map<string,AttributionConversion[]>();let duplicates=0;
 const sourceGroups=new Map<string,AttributionConversion[]>();
 for(const c of input.conversions){const key=JSON.stringify([c.instance,c.id]);sourceGroups.set(key,[...(sourceGroups.get(key)||[]),c]);}
 const sourceConflicts=new Map([...sourceGroups].filter(([,records])=>new Set(records.map(conversionFact)).size>1));
 input.conversions.forEach((c,index)=>{const key=validId(c.id)&&validId(c.instance)?conversionKey(c):`invalid-conversion-${index}`;groups.set(key,[...(groups.get(key)||[]),c]);});
 const rows:AttributionRow[]=[];
 for(const [key,records] of groups){
  const unique=new Map(records.map(c=>[conversionFact(c),c]));duplicates+=records.length-unique.size;
  const related=records.flatMap(c=>sourceConflicts.get(JSON.stringify([c.instance,c.id]))||[]);
  const variants=[...new Map([...unique.values(),...related].map(c=>[conversionFact(c),c])).values()],c=[...unique.values()][0],at=timestamp(c.at);
  const row:AttributionRow={key,conversion:structuredClone(c),aliases:[...new Set(records.map(item=>item.id))],variants:variants.length>1?structuredClone(variants):[],status:'invalid',included:false,reason:'',path:[]};
  if(variants.length>1){row.status='conflict';row.reason='同计量实例和订单ID的购买事实冲突，全部版本隔离，不累加金额。';}
  else if(!validId(c.id)||!validId(c.instance)||c.orderId!==null&&!validId(c.orderId)){row.status='invalid';row.reason='购买来源标识无效，不能建立稳定去重身份。';}
  else if(c.kind!=='purchase'){row.status='not_purchase';row.reason='草稿订单和退款记录不计确认购买；此处未实现净销售或退款回冲。';}
  else if(c.confirmed!==true){row.status='unconfirmed';row.reason='来源尚未明确确认购买，不按成交收入计算。';}
  else if(c.analysisConsent!==true){row.status='no_permission';row.reason='购买数据分析用途许可为否或未知，不纳入可分析基数。';}
  else if(at===null||at>timestamp(input.asOf)!||c.amountMinor===null||!Number.isSafeInteger(c.amountMinor)||c.amountMinor<0||c.amountMinor>1e10||!['USD','EUR','CNY'].includes(c.currency||'')){row.status='unknown';row.reason='购买时刻、数据截至、币种或最小单位金额待核实；缺失不当0。';}
  else if(at<timestamp(query.start)!||at>=timestamp(query.end)!){row.status='outside_window';row.reason='购买时刻在所选绝对统计窗口外（含开始、不含结束）。';}
  else if(c.currency!==query.currency){row.status='currency_excluded';row.reason='购买属于其他币种；不换汇或跨币种汇总。';}
  else{
   row.included=true;
   if(!validId(c.personId)){row.status='path_unknown';row.reason='购买已知但消费者身份未知，不跨设备或计量实例拼接；整笔进入未归因。';}
   else{
    row.path=pathFor(c,query,touches);
    if(row.path.some(t=>!['eligible','outside_lookback','after_conversion'].includes(t.status))){row.status='path_unknown';row.reason='相关点击存在未知、来源冲突或用途问题；保留整笔未归因，不给剩余点击补权。';}
    else if(!row.path.some(t=>t.status==='eligible')){row.status='unattributed';row.reason='没有已知合格的窗口内点击；不能自动归为直接访问。';}
    else{row.status='attributed';row.reason='购买及已知路径满足当前核对口径；模型仅分配贡献，不证明增量因果效果。';}
   }
  }
  rows.push(row);
 }
 return{rows:rows.sort((a,b)=>(timestamp(a.conversion.at)??Infinity)-(timestamp(b.conversion.at)??Infinity)||cmp(a.key,b.key)),duplicates};
}
function allocate(row:AttributionRow,method:AttributionMethod):AttributionAllocation{
 if(row.status!=='attributed')return{key:row.key,credits:[],unattributedCount:row.included?1:0,unattributedMinor:row.included?row.conversion.amountMinor!:0};
 let items=row.path.filter(p=>p.status==='eligible');
 if(method==='last_nondirect'&&items.some(p=>p.touch.channel!=='direct'))items=items.filter(p=>p.touch.channel!=='direct');
 if(method==='any_channel')items=items.filter((item,index)=>items.findIndex(other=>other.touch.channel===item.touch.channel)===index);
 if(method==='data_driven')throw new Error('数据驱动模型尚未接入。');
 const rule=method==='last_nondirect'?'last':method;
 const credits=clickCredits(items,row.conversion.amountMinor!,rule,p=>timestamp(p.touch.at))
  .map(({click,weight,amountMinor})=>({touchKey:click.key,channel:click.touch.channel!,weight,amountMinor}));
 return{key:row.key,credits,unattributedCount:0,unattributedMinor:0};
}
function modelResult(rows:AttributionRow[],method:AttributionMethod):AttributionModelResult{
 const allocations=rows.map(row=>allocate(row,method));
 const resultChannels=channels.map(channel=>{const credits=allocations.flatMap(a=>a.credits.filter(c=>c.channel===channel));return{channel,count:credits.reduce((s,c)=>s+c.weight,0),amountMinor:credits.reduce((s,c)=>s+c.amountMinor,0),conversionKeys:allocations.filter(a=>a.credits.some(c=>c.channel===channel)).map(a=>a.key)};});
 return{method,conserves:method!=='any_channel',allocations,channels:resultChannels,attributedCount:resultChannels.reduce((s,c)=>s+c.count,0),attributedMinor:resultChannels.reduce((s,c)=>s+c.amountMinor,0),unattributedCount:allocations.reduce((s,a)=>s+a.unattributedCount,0),unattributedMinor:allocations.reduce((s,a)=>s+a.unattributedMinor,0)};
}
export function calculateAttribution(input:AttributionInput,query:AttributionQuery,id:string,version:number,at:string):{snapshot:AttributionSnapshot|null;error:string|null}{
 const error=inputError(input,at)||Object.values(validateAttributionQuery(query)).join(' ');if(error)return{snapshot:null,error};
 const touches=touchGroups(input),conversions=buildRows(input,query,touches.groups),rows=conversions.rows;
 const snapshot:AttributionSnapshot={id,version,at,inputKey:attributionInputKey(input),contextKey:attributionContextKey(input,query),input:structuredClone(input),query:structuredClone(query),rows,models:[modelResult(rows,query.modelA),modelResult(rows,query.modelB)],baseCount:rows.filter(row=>row.included).length,baseMinor:rows.reduce((s,row)=>s+(row.included?row.conversion.amountMinor!:0),0),duplicatesIgnored:{touches:touches.duplicates,conversions:conversions.duplicates},algorithm:'demo-attribution-click-rules-v1'};
 return{snapshot,error:null};
}
export function attributionSnapshotCurrent(state:AttributionState,input:AttributionInput,snapshot:AttributionSnapshot):boolean{return state.access==='allowed'&&state.inputVersion===state.latestInputVersion&&state.confirmedInputKey===attributionInputKey(input)&&snapshot.contextKey===attributionContextKey(input,state.query);}
export function runAttribution(state:AttributionState,input:AttributionInput,id:string,at:string,outcome:'succeeded'|'failed'):{state:AttributionState;error:string|null}{
 const error=actionError(state,input,at);if(error)return{state,error};if(!validId(id)||state.jobs.some(j=>j.id===id))return{state,error:'处理编号重复或无效，没有新增处理记录。'};
 if(state.jobs.length>=30)return{state,error:'已保留30条处理记录，请在确认归档规则后继续；本地不自动删除历史。'};
 const result=outcome==='succeeded'?calculateAttribution(input,state.query,id,Math.max(0,...state.snapshots.map(s=>s.version))+1,at):{snapshot:null,error:null};if(result.error)return{state,error:result.error};
 const job:AttributionJob={id,at,contextKey:attributionContextKey(input,state.query),status:outcome,input:structuredClone(input),query:structuredClone(state.query),attempts:[{at,status:outcome,reason:outcome==='failed'?'本地失败场景；没有新计算输出，原输入保留。':'本地规则计算完成，未调用渠道模型。'}],snapshotId:result.snapshot?.id||null};
 return{state:{...state,jobs:[...state.jobs,job],selectedJobId:job.id,snapshots:result.snapshot?[...state.snapshots,result.snapshot]:state.snapshots,selectedSnapshotId:result.snapshot?.id||state.selectedSnapshotId,page:1},error:null};
}
export function retryAttribution(state:AttributionState,input:AttributionInput,id:string,at:string,outcome:'succeeded'|'failed'):{state:AttributionState;error:string|null}{
 const error=actionError(state,input,at);if(error)return{state,error};const job=state.jobs.find(j=>j.id===id),last=state.jobs.at(-1);
 if(!job||job.status!=='failed'||last?.id!==id||job.contextKey!==attributionContextKey(input,state.query)||timestamp(at)!<timestamp(job.at)!)return{state,error:'只可重试同一最新失败；输入、参数变化或观察时间倒退时请建立新处理。'};
 const result=outcome==='succeeded'?calculateAttribution(job.input,job.query,job.id,Math.max(0,...state.snapshots.map(s=>s.version))+1,at):{snapshot:null,error:null};if(result.error)return{state,error:result.error};
 const changed={...job,status:outcome,at,attempts:[...job.attempts,{at,status:outcome,reason:outcome==='failed'?'原输入本地重试仍失败，未产生新输出。':'按原输入和参数完成本地重试，历史失败保留。'}],snapshotId:result.snapshot?.id||null};
 return{state:{...state,jobs:state.jobs.map(j=>j.id===id?changed:j),snapshots:result.snapshot?[...state.snapshots,result.snapshot]:state.snapshots,selectedSnapshotId:result.snapshot?.id||state.selectedSnapshotId,page:1},error:null};
}
