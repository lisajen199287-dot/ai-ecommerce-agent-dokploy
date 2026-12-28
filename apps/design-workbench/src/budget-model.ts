import { timestamp } from './interaction-model.ts';
import type { BudgetState, BudgetQuery, BudgetConstraint } from './budget-state';
export type BudgetUnit={id:string;name:string;accountId:string;currency:string;budgetKind:'planning_share'|'campaign_budget';currentMinor:number|null;spendMinor:number|null;conversions:number|null;revenueMinor:number|null;enabled:boolean|null;planningAllowed:boolean|null};
export type BudgetInput={id:string;version:number;namespace:string;origin:'fictional_fixture';accountId:string;currency:string;start:string;end:string;asOf:string;units:BudgetUnit[]};
export type BudgetSourceRow={key:string;unit:BudgetUnit;variants:BudgetUnit[];errors:string[]};
export type BudgetAllocation={id:string;unit:BudgetUnit;beforeMinor:number;afterMinor:number;minMinor:number;maxMinor:number;status:'adjustable'|'held';reason:string;score:{numerator:number;denominator:number}|null};
export type BudgetSnapshot={id:string;version:number;at:string;input:BudgetInput;query:BudgetQuery;constraints:Record<string,BudgetConstraint>;contextKey:string;allocations:BudgetAllocation[];totalMinor:number;beforeMinor:number;duplicatesIgnored:number;algorithm:'demo-bounded-performance-share-v1'};
export type BudgetJob={id:string;at:string;status:'succeeded'|'failed';input:BudgetInput;query:BudgetQuery;constraints:Record<string,BudgetConstraint>;contextKey:string;attempts:{at:string;status:'succeeded'|'failed';reason:string}[];snapshotId:string|null};
export type PreparedBudget={id:string;snapshotId:string;contextKey:string;reviewedAt:string;totalMinor:number;allocations:BudgetAllocation[]};
export type BudgetPlan={id:string;name:string;at:string;snapshot:BudgetSnapshot;review:PreparedBudget;transport:'local_only';channelStatus:'not_submitted'};
export type BidRule={name:string;currency:string;objective:'cpa'|'roas';targetCPA:string;conversionValue:string;targetROAS:string;maxCPM:string};
export type BidPolicy={id:string;version:number;at:string|null;rule:BidRule};
export type BidRequest={id:string;impressionId:string;instance:string;origin:'fictional_replay';receivedAt:string;currency:string;floorMicros:number|null;tmaxMs:number|null;pCTRppm:number|null;pCVRppm:number|null;advertisingAllowed:boolean|null;remainingMinor:number|null};
export type BidRecord={id:string;key:string;observedAt:string;request:BidRequest;policy:BidPolicy;scenarioElapsedMs:number;status:'candidate'|'no_bid'|'invalid'|'timeout';reason:string;bidMicros:number|null;estimatedReserveMinor:number|null;simulatedResponseAt:string|null;transport:'local_replay';auctionResult:'not_connected';actualCost:null};
const isId=(value:unknown)=>typeof value==='string'&&value.trim().length>0&&value===value.trim()&&value.length<=100;
const cmp=(a:string,b:string)=>a<b?-1:a>b?1:0;
const boundedInteger=(value:unknown,max=1e12)=>typeof value==='number'&&Number.isSafeInteger(value)&&value>=0&&value<=max;
export function parseBudgetMoney(value:string):number|null {if(!/^(0|[1-9]\d*)(\.\d{1,2})?$/.test(value))return null;const [whole,fraction='']=value.split('.'),minor=Number(whole)*100+Number(fraction.padEnd(2,'0'));return boundedInteger(minor,1e10)?minor:null;}
export const budgetInputKey=(input:BudgetInput)=>JSON.stringify(input);
export const budgetContextKey=(input:BudgetInput,query:BudgetQuery,constraints:Record<string,BudgetConstraint>)=>JSON.stringify({input,query,constraints});
const unitKey=(u:BudgetUnit)=>JSON.stringify([u.accountId,u.id]);
const unitFact=(u:BudgetUnit)=>JSON.stringify([u.id,u.name,u.accountId,u.currency,u.budgetKind,u.currentMinor,u.spendMinor,u.conversions,u.revenueMinor,u.enabled,u.planningAllowed]);
function metadataError(input:BudgetInput,at:string):string|null{
 const start=timestamp(input.start),end=timestamp(input.end),asOf=timestamp(input.asOf),now=timestamp(at);
 if(input.origin!=='fictional_fixture'||input.namespace!=='demo-budget'||!isId(input.id)||!isId(input.accountId)||!Number.isInteger(input.version)||input.version<1||!['USD','EUR','CNY'].includes(input.currency)||start===null||end===null||asOf===null||now===null||start>=end||end>asOf||asOf>now||now-asOf>86400000)return '来源、账户、币种或时间范围待核实；当前虚构依据最多有效24小时。';
 if(input.units.length>200)return '本地建议最多200条来源记录，不截断或只计算部分。';
 return null;
}
export function inspectBudgetInput(input:BudgetInput){
 const groups=new Map<string,BudgetUnit[]>();let duplicatesIgnored=0;
 input.units.forEach((u,index)=>{const key=isId(u.accountId)&&isId(u.id)?unitKey(u):`invalid-${index}`;groups.set(key,[...(groups.get(key)||[]),u]);});
 const rows:BudgetSourceRow[]=[];
 for(const [key,records] of groups){const unique=new Map(records.map(u=>[unitFact(u),u])),variants=[...unique.values()],unit=structuredClone(variants[0]),errors:string[]=[];duplicatesIgnored+=records.length-unique.size;
  if(variants.length>1)errors.push('同账户/广告组来源冲突，整组隔离；不能挑一份金额。');
  if(!isId(unit.id)||!isId(unit.accountId)||!isId(unit.name))errors.push('来源标识或名称无效。');
  if(unit.accountId!==input.accountId||unit.currency!==input.currency)errors.push('账户或币种不属于当前分配范围，不跨账户或换汇。');
  if(unit.budgetKind!=='planning_share')errors.push('来源是渠道预算资源，不能重复当作每个广告组的规划份额。');
  if(!boundedInteger(unit.currentMinor,1e10))errors.push('当前规划份额未知或无效，无法核验整批总额。');
  for(const field of ['spendMinor','conversions','revenueMinor'] as const)if(unit[field]!==null&&!boundedInteger(unit[field],field==='conversions'?1e9:1e12))errors.push('表现数据含无效负值、小数或超范围值。');
  rows.push({key,unit,variants:variants.length>1?structuredClone(variants):[],errors});
 }
 return {rows:rows.sort((a,b)=>cmp(a.unit.id,b.unit.id)),duplicatesIgnored,errors:rows.flatMap(r=>r.errors.map(e=>`${r.unit.id}：${e}`)).concat(rows.length?[]:['当前来源没有广告组，不能形成预算分配。'])};
}
export function validateBudgetQuery(query:BudgetQuery):Record<string,string>{
 const errors:Record<string,string>={};if(parseBudgetMoney(query.total)===null)errors.total='总额需为非负两位小数金额，最多100000000.00。';
 if(!['USD','EUR','CNY'].includes(query.currency))errors.currency='选择支持的单一币种。';
 if(!['conversions','value'].includes(query.objective))errors.objective='选择转化份额或购买金额目标。';
 if(!/^\d+$/.test(query.minConversions)||Number(query.minConversions)<1||Number(query.minConversions)>10000)errors.minConversions='样本下限需为1–10000次转化整数。';
 if(typeof query.limitChange!=='boolean')errors.limitChange='明确是否启用单组相对变动限制。';
 if(query.limitChange&&(!/^\d+$/.test(query.maxChangePercent)||Number(query.maxChangePercent)<0||Number(query.maxChangePercent)>100))errors.maxChangePercent='最大变动幅度需为0–100整数百分比。';return errors;
}
export function validateBudgetConstraints(input:BudgetInput,constraints:Record<string,BudgetConstraint>):Record<string,string>{
 const errors:Record<string,string>={};for(const row of inspectBudgetInput(input).rows){const c=constraints[row.unit.id];if(!c){errors[row.unit.id]='补齐这组的最小/最大规划份额。';continue;}const min=parseBudgetMoney(c.min),max=parseBudgetMoney(c.max);if(min===null||max===null||min>max)errors[row.unit.id]='上下限需为非负两位小数金额，最小值不大于最大值。';}return errors;
}
export function confirmBudgetInput(state:BudgetState,input:BudgetInput,ack:boolean,at:string):{state:BudgetState;error:string|null}{
 const error=state.access!=='allowed'||!ack||input.version!==state.inputVersion||state.inputVersion!==state.latestInputVersion?'先核对当前可见的最新虚构来源、账户、规划份额与用途。':metadataError(input,at);return error?{state,error}:{state:{...state,confirmedInputKey:budgetInputKey(input)},error:null};
}
function actionError(state:BudgetState,input:BudgetInput,at:string):string|null{
 if(state.access!=='allowed')return '来源未连接或当前不允许查看，不能计算或保存。';
 if(state.inputVersion!==state.latestInputVersion||input.version!==state.inputVersion||state.confirmedInputKey!==budgetInputKey(input))return '来源已变化或尚未核对；历史输入不能恢复当前依据。';
 return metadataError(input,at)||Object.values(validateBudgetQuery(state.query)).join(' ')||Object.values(validateBudgetConstraints(input,state.constraints)).join(' ')||null;
}
type Fraction={n:bigint;d:bigint};
const gcd=(a:bigint,b:bigint):bigint=>b===0n?a:gcd(b,a%b);
function add(a:Fraction,b:Fraction):Fraction{const g=gcd(a.d,b.d),n=a.n*(b.d/g)+b.n*(a.d/g),d=(a.d/g)*b.d,r=gcd(n,d);return{n:n/r,d:d/r};}
function distribute(rows:BudgetAllocation[],remaining:number){
 let active=rows.filter(r=>r.status==='adjustable'&&r.maxMinor>r.afterMinor);
 let rest=BigInt(remaining);
 while(rest>0n&&active.length){
  const sum=active.reduce((s,r)=>add(s,{n:BigInt(r.score!.numerator),d:BigInt(r.score!.denominator)}),{n:0n,d:1n});
  const parts=active.map(r=>{const n=rest*BigInt(r.score!.numerator)*sum.d,d=BigInt(r.score!.denominator)*sum.n;return{r,n,d,capacity:BigInt(r.maxMinor-r.afterMinor)};});
  const capped=parts.filter(p=>p.n>=p.capacity*p.d);
  if(capped.length){for(const p of capped){p.r.afterMinor+=Number(p.capacity);rest-=p.capacity;}active=active.filter(r=>!capped.some(p=>p.r===r));continue;}
  let used=0n;for(const p of parts){const floor=p.n/p.d;p.r.afterMinor+=Number(floor);used+=floor;}
  const order=[...parts].sort((a,b)=>{const left=(a.n%a.d)*b.d,right=(b.n%b.d)*a.d;return left>right?-1:left<right?1:cmp(a.r.id,b.r.id);});
  const cents=Number(rest-used);for(let index=0;index<cents;index++)order[index].r.afterMinor++;
  rest=0n;
 }
 return Number(rest);
}
export function calculateBudget(input:BudgetInput,query:BudgetQuery,constraints:Record<string,BudgetConstraint>,id:string,version:number,at:string):{snapshot:BudgetSnapshot|null;error:string|null}{
 const source=inspectBudgetInput(input),error=metadataError(input,at)||Object.values(validateBudgetQuery(query)).join(' ')||Object.values(validateBudgetConstraints(input,constraints)).join(' ')||source.errors.join(' ');if(error)return{snapshot:null,error};
 if(query.currency!==input.currency)return{snapshot:null,error:'总额币种必须与来源一致，不跨币种合计或自动换汇。'};
 const allocations:BudgetAllocation[]=[];const shift=query.limitChange?BigInt(Number(query.maxChangePercent)):0n;
 for(const row of source.rows){const u=row.unit,c=constraints[u.id],before=u.currentMinor!,userMin=parseBudgetMoney(c.min)!,userMax=parseBudgetMoney(c.max)!;
  let reason='历史表现达到当前样本下限，按明确比例分配剩余额。';
  if(c.locked)reason='人工锁定，保持原规划份额。';else if(u.enabled!==true)reason='广告组暂停或启停未知，保持原份额，不自动启用。';else if(u.planningAllowed!==true)reason='规划用途许可为否或未知，保持原份额。';else if(u.spendMinor===null||u.conversions===null||query.objective==='value'&&u.revenueMinor===null)reason='表现缺失，保持原份额，不补0。';else if(u.spendMinor===0)reason='花费为0，效率分母未知，保持原份额。';else if(u.conversions<Number(query.minConversions))reason='转化次数低于本地样本下限，保持原份额。';else if(query.objective==='value'&&u.revenueMinor===0)reason='已知购买金额为0，当前规则不扩配，保持原份额。';
  const adjustable=reason.startsWith('历史表现'),minShift=query.limitChange?Number((BigInt(before)*(100n-shift)+99n)/100n):0,maxShift=query.limitChange?Number(BigInt(before)*(100n+shift)/100n):1e10;
  const min=Math.max(userMin,minShift),max=Math.min(userMax,maxShift);
  if(min>max||!adjustable&&(before<min||before>max))return{snapshot:null,error:`${u.id}：上下限、变动幅度或固定原份额互相冲突；请核对约束。`};
  const fixed=adjustable?null:before;allocations.push({id:u.id,unit:structuredClone(u),beforeMinor:before,afterMinor:fixed??min,minMinor:fixed??min,maxMinor:fixed??max,status:adjustable?'adjustable':'held',reason,score:adjustable?{numerator:query.objective==='value'?u.revenueMinor!:u.conversions!,denominator:u.spendMinor!}:null});
 }
 const total=parseBudgetMoney(query.total)!,min=allocations.reduce((s,r)=>s+r.minMinor,0),max=allocations.reduce((s,r)=>s+r.maxMinor,0);
 if(total<min||total>max)return{snapshot:null,error:`总额不可行；当前固定份额、上下限和变动幅度共同允许${(min/100).toFixed(2)}–${(max/100).toFixed(2)} ${query.currency}。`};
 const unallocated=distribute(allocations,total-min);if(unallocated!==0||allocations.reduce((s,r)=>s+r.afterMinor,0)!==total)return{snapshot:null,error:'当前权重无法满足总额，未保留部分建议。'};
 return{snapshot:{id,version,at,input:structuredClone(input),query:structuredClone(query),constraints:structuredClone(constraints),contextKey:budgetContextKey(input,query,constraints),allocations,totalMinor:total,beforeMinor:allocations.reduce((s,r)=>s+r.beforeMinor,0),duplicatesIgnored:source.duplicatesIgnored,algorithm:'demo-bounded-performance-share-v1'},error:null};
}
export function budgetSnapshotCurrent(state:BudgetState,input:BudgetInput,snapshot:BudgetSnapshot,at:string):boolean{return !actionError(state,input,at)&&snapshot.contextKey===budgetContextKey(input,state.query,state.constraints);}
export function runBudget(state:BudgetState,input:BudgetInput,id:string,at:string,outcome:'succeeded'|'failed'):{state:BudgetState;error:string|null}{
 const error=actionError(state,input,at);if(error)return{state,error};if(!isId(id)||state.jobs.some(j=>j.id===id)||state.jobs.length>=30)return{state,error:'处理编号重复/无效或已保留30条记录；未新增或清除历史。'};
 const result=outcome==='succeeded'?calculateBudget(input,state.query,state.constraints,id,Math.max(0,...state.snapshots.map(s=>s.version))+1,at):{snapshot:null,error:null};if(result.error)return{state,error:result.error};
 const job:BudgetJob={id,at,status:outcome,input:structuredClone(input),query:structuredClone(state.query),constraints:structuredClone(state.constraints),contextKey:budgetContextKey(input,state.query,state.constraints),attempts:[{at,status:outcome,reason:outcome==='failed'?'本地失败场景，未生成新建议。':'本地规则计算完成，未改动渠道预算。'}],snapshotId:result.snapshot?.id||null};
 return{state:{...state,jobs:[...state.jobs,job],selectedJobId:id,snapshots:result.snapshot?[...state.snapshots,result.snapshot]:state.snapshots,selectedSnapshotId:result.snapshot?.id||state.selectedSnapshotId},error:null};
}
export function retryBudget(state:BudgetState,input:BudgetInput,id:string,at:string,outcome:'succeeded'|'failed'):{state:BudgetState;error:string|null}{
 const error=actionError(state,input,at);if(error)return{state,error};const job=state.jobs.find(j=>j.id===id);
 if(!job||job.status!=='failed'||state.jobs.at(-1)?.id!==id||job.contextKey!==budgetContextKey(input,state.query,state.constraints)||timestamp(at)!<timestamp(job.at)!)return{state,error:'只重试同源、同参数的最新失败；改变依据或时间倒退需建立新处理。'};
 const result=outcome==='succeeded'?calculateBudget(job.input,job.query,job.constraints,id,Math.max(0,...state.snapshots.map(s=>s.version))+1,at):{snapshot:null,error:null};if(result.error)return{state,error:result.error};
 const changed:BudgetJob={...job,at,status:outcome,attempts:[...job.attempts,{at,status:outcome,reason:outcome==='failed'?'原输入本地重试仍失败，没有新输出。':'按原输入/约束完成本地重试，原失败保留。'}],snapshotId:result.snapshot?.id||null};
 return{state:{...state,jobs:state.jobs.map(j=>j.id===id?changed:j),snapshots:result.snapshot?[...state.snapshots,result.snapshot]:state.snapshots,selectedSnapshotId:result.snapshot?.id||state.selectedSnapshotId},error:null};
}
export function prepareBudgetPlan(state:BudgetState,input:BudgetInput,snapshot:BudgetSnapshot,id:string,at:string):{prepared:PreparedBudget|null;error:string|null}{
 if(!budgetSnapshotCurrent(state,input,snapshot,at)||!state.snapshots.some(s=>s.id===snapshot.id&&JSON.stringify(s)===JSON.stringify(snapshot)))return{prepared:null,error:'只能核对当前有效的已保留建议；来源、总额或约束变化后重新计算。'};
 if(state.plans.length>=20||!isId(id))return{prepared:null,error:'本地最多保留20份核对方案，或核对编号无效。'};
 return{prepared:{id,snapshotId:snapshot.id,contextKey:snapshot.contextKey,reviewedAt:at,totalMinor:snapshot.totalMinor,allocations:structuredClone(snapshot.allocations)},error:null};
}
export function saveBudgetPlan(state:BudgetState,input:BudgetInput,prepared:PreparedBudget,name:string,ack:boolean,at:string):{state:BudgetState;error:string|null}{
 const snapshot=state.snapshots.find(s=>s.id===prepared.snapshotId);if(!snapshot||!ack||!name.trim()||name.trim().length>80||state.plans.some(p=>p.id===prepared.id)||timestamp(at)===null||timestamp(prepared.reviewedAt)===null||timestamp(at)!<timestamp(prepared.reviewedAt)!)return{state,error:'核对原账户、总额与每行差异，填写1–80字名称；不可重复提交或倒退观察时间。'};
 const canonical=prepareBudgetPlan(state,input,snapshot,prepared.id,prepared.reviewedAt);if(canonical.error||JSON.stringify(canonical.prepared)!==JSON.stringify(prepared)||!budgetSnapshotCurrent(state,input,snapshot,at))return{state,error:'核对期间依据或载荷已变化，整份方案未保存；重新计算并核对。'};
 return{state:{...state,plans:[...state.plans,{id:prepared.id,name:name.trim(),at,snapshot:structuredClone(snapshot),review:structuredClone(prepared),transport:'local_only',channelStatus:'not_submitted'}]},error:null};
}
export function validateBidRule(rule:BidRule):Record<string,string>{
 const errors:Record<string,string>={};if(!rule.name.trim()||rule.name.trim().length>60)errors.name='规则名称需为1–60字。';if(!['USD','EUR','CNY'].includes(rule.currency))errors.currency='选择支持币种。';if(!['cpa','roas'].includes(rule.objective))errors.objective='选择CPA或ROAS业务目标。';
 for(const field of (rule.objective==='cpa'?['targetCPA','maxCPM']:['conversionValue','targetROAS','maxCPM']) as ('targetCPA'|'conversionValue'|'targetROAS'|'maxCPM')[]){const value=parseBudgetMoney(rule[field]);if(value===null||value<=0||(field==='maxCPM'&&value>1e8)||(field==='targetROAS'&&value>100000))errors[field]=field==='targetROAS'?'目标ROAS为0.01–1000.00倍。':'填写正数金额，CPM上限不超过1000000.00。';}return errors;
}
export function saveBidPolicy(state:BudgetState,id:string,at:string):{state:BudgetState;error:string|null}{
 const selected=state.bidPolicies.find(p=>p.id===state.selectedBidPolicyId),draft=state.bidDrafts[state.selectedBidPolicyId];const errors=draft?validateBidRule(draft):{name:'规则草稿不存在。'};
 if(state.access!=='allowed'||!selected||Object.keys(errors).length||!isId(id)||state.bidPolicies.some(p=>p.id===id)||state.bidPolicies.length>=20||timestamp(at)===null)return{state,error:Object.values(errors).join(' ')||'当前不可保存，编号重复或已保留20个规则版本。'};
 if(state.bidPolicies.some(p=>p.at&&(timestamp(p.at)===null||timestamp(at)!<timestamp(p.at)!)))return{state,error:'规则观察时刻不能早于已保存版本；原规则保留。'};
 const policy:BidPolicy={id,version:Math.max(...state.bidPolicies.map(p=>p.version))+1,rule:structuredClone(draft),at};return{state:{...state,bidPolicies:[...state.bidPolicies,policy],selectedBidPolicyId:id,bidDrafts:{...state.bidDrafts,[id]:structuredClone(draft)}},error:null};
}
const bidKey=(r:BidRequest)=>JSON.stringify([r.instance,r.id,r.impressionId]);
const bidFact=(r:BidRequest)=>JSON.stringify([r.id,r.impressionId,r.instance,r.origin,r.receivedAt,r.currency,r.floorMicros,r.tmaxMs,r.pCTRppm,r.pCVRppm,r.advertisingAllowed,r.remainingMinor]);
export function evaluateBidReplay(request:BidRequest,policy:BidPolicy,elapsedMs:number,id:string,at:string):BidRecord{
 const record:BidRecord={id,key:bidKey(request),observedAt:at,request:structuredClone(request),policy:structuredClone(policy),scenarioElapsedMs:elapsedMs,status:'invalid',reason:'',bidMicros:null,estimatedReserveMinor:null,simulatedResponseAt:null,transport:'local_replay',auctionResult:'not_connected',actualCost:null};
 const received=timestamp(request.receivedAt),observed=timestamp(at),rule=policy.rule;
 if(request.origin!=='fictional_replay'||!isId(request.id)||!isId(request.impressionId)||!isId(request.instance)||received===null||observed===null||received>observed||!Number.isInteger(elapsedMs)||elapsedMs<0||elapsedMs>10000||!boundedInteger(request.floorMicros)||!boundedInteger(request.tmaxMs,10000)||request.tmaxMs===0||!boundedInteger(request.remainingMinor,1e10)||Object.keys(validateBidRule(rule)).length){record.reason='请求来源、截止、底价、余额、模拟经过时间或规则待核实，没有候选报价。';return record;}
 record.simulatedResponseAt=new Date(received+elapsedMs).toISOString();
 if(elapsedMs>=request.tmaxMs!){record.status='timeout';record.reason='本地重放经过时间达到请求截止，不返回候选；过期请求不能重试补发。';return record;}
 if(request.advertisingAllowed!==true){record.status='no_bid';record.reason='广告用途许可为否或未知，本地不出价。';return record;}
 if(request.currency!==rule.currency){record.status='no_bid';record.reason='请求与规则币种不同，不自动换汇报价。';return record;}
 if(!boundedInteger(request.pCTRppm,1000000)||!boundedInteger(request.pCVRppm,1000000)){record.reason='假设CTR/CVR缺失或无效；没有已接入模型，不补概率。';return record;}
 const probability=BigInt(request.pCTRppm!)*BigInt(request.pCVRppm!);
 let quote=rule.objective==='cpa'?BigInt(parseBudgetMoney(rule.targetCPA)!)*10000n*1000n*probability/1000000000000n:BigInt(parseBudgetMoney(rule.conversionValue)!)*10000n*1000n*probability*100n/(1000000000000n*BigInt(parseBudgetMoney(rule.targetROAS)!));
 const cap=BigInt(parseBudgetMoney(rule.maxCPM)!)*10000n;if(quote>cap)quote=cap;
 if(quote<=0n||quote<BigInt(request.floorMicros!)){record.status='no_bid';record.reason='受业务目标和CPM上限约束的候选低于底价或为0，本地不出价。';return record;}
 const reserve=Number((quote+9999999n)/10000000n);
 if(reserve>request.remainingMinor!){record.status='no_bid';record.reason='拟占用上限超过请求中的可用额度；未扣减或预留真实预算。';return record;}
 record.status='candidate';record.reason='仅本地候选，未发送竞价响应；参拍、赢价及实际费用未知。';record.bidMicros=Number(quote);record.estimatedReserveMinor=reserve;return record;
}
export function recordBidReplay(state:BudgetState,request:BidRequest,id:string,at:string,ack:boolean):{state:BudgetState;error:string|null;reused:boolean}{
 const policy=state.bidPolicies.find(p=>p.id===state.selectedBidPolicyId),draft=state.bidDrafts[state.selectedBidPolicyId],elapsed=Number(state.bidElapsedMs),existing=state.bidRecords.find(r=>r.key===bidKey(request));
 if(timestamp(at)===null)return{state,error:'记录观察时刻无效，没有新增本地请求记录。',reused:false};
 if(state.access!=='allowed'||!policy||policy.id!==state.bidPolicies.at(-1)?.id||JSON.stringify(policy.rule)!==JSON.stringify(draft)||!ack||!/^\d+$/.test(state.bidElapsedMs))return{state,error:'先核对当前已保存规则与虚构请求；未保存修改或历史规则不能新建重放。',reused:false};
 if(existing){if(bidFact(existing.request)!==bidFact(request)||JSON.stringify(existing.policy)!==JSON.stringify(policy)||existing.scenarioElapsedMs!==elapsed)return{state,error:'同一请求已保留原处理；改变载荷、规则或模拟时间不能改价重放，请审阅原记录。',reused:false};return{state:{...state,selectedBidRecordId:existing.id},error:null,reused:true};}
 if(state.bidRecords.length>=100||!isId(id)||state.bidRecords.some(r=>r.id===id))return{state,error:'已保留100条请求或处理编号无效；不清除幂等历史。',reused:false};
 const record=evaluateBidReplay(request,policy,elapsed,id,at);return{state:{...state,bidRecords:[...state.bidRecords,record],selectedBidRecordId:id},error:null,reused:false};
}
