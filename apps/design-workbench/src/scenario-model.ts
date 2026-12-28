import { timestamp } from './interaction-model.ts';
import { combineTruth, evaluateRule, type Truth, type AudienceSource, type SampleProfile } from './audience-model.ts';
import type { ScenarioState } from './scenario-state.ts';
export type ScenarioDraft={name:string;reason:string;start:string;end:string;timezone:string;weekdays:number[];dailyMode:'all_day'|'window';dailyStart:string;dailyEnd:string;country:string;context:'product_view'|'cart_abandoned'|'offer_question';productId:string;tag:string;channel:'local'|'google_ads'|'shopify'|'zendesk';cooldownMinutes:string;maxAgeMinutes:string;headline:string;body:string};
export type ScenarioPolicy={id:string;version:number;rule:ScenarioDraft;at:string|null};
export type ScenarioEvent={instance:string;id:string;personId:string;at:string|null;country:string|null;context:ScenarioDraft['context']|null;productId:string|null};
export type ScenarioInput={id:string;version:1|2;namespace:string;asOf:string;origin:'fictional_fixture';events:ScenarioEvent[]};
export type ScenarioGate={value:Truth;reason:string};
export type ScenarioRow={key:string;event:ScenarioEvent;profile:SampleProfile|null;status:'eligible'|'excluded'|'unknown'|'invalid'|'no_consent'|'already_confirmed'|'receipt_unknown'|'prior_failed'|'cooldown'|'batch_duplicate';gates:Record<'time'|'space'|'context'|'profile'|'consent',ScenarioGate>;localTime:string;reasons:string[];eventVariants:ScenarioEvent[];profileVariants:SampleProfile[]};
export type ScenarioPreview={id:string;version:number;at:string;contextKey:string;inputKey:string;policy:ScenarioPolicy;input:ScenarioInput;profiles:AudienceSource;rows:ScenarioRow[];duplicatesIgnored:number;algorithm:'demo-scenario-gates-v1'};
export type ReceiptState='confirmed'|'failed'|'unknown'|'cancelled';
export type ScenarioReceipt={id:string;preparedId:string;key:string;scenarioId:string;personId:string;transport:'local_simulation';status:ReceiptState;confirmedAt:string|null;inputKey:string;frozen:{policy:ScenarioPolicy;input:ScenarioInput;profiles:AudienceSource;row:ScenarioRow};attempts:{id:string;at:string;outcome:'confirmed'|'failed'|'unknown';reason:string}[];queries:{id:string;at:string;outcome:ReceiptState;reason:string}[]};
export type PreparedScenario={id:string;previewId:string;contextKey:string;reviewedAt:string;targets:ScenarioRow[];headline:string;body:string;channel:ScenarioDraft['channel']};
export const scenarioInputKey=(input:ScenarioInput)=>JSON.stringify(input);
export const scenarioSourcesKey=(input:ScenarioInput,profiles:AudienceSource)=>JSON.stringify({input,profiles});
const profileAsOfValid=(profiles:AudienceSource,at:string)=>!profiles.provenance||(timestamp(profiles.provenance.asOf)!==null&&timestamp(profiles.provenance.asOf)!<=timestamp(at)!);
export function scenarioCapability(channel:ScenarioDraft['channel']) {
  return ({local:{allowed:true,label:'仅本地预演',reason:'生成自有虚构回执，不调用渠道或发送广告。'},google_ads:{allowed:false,label:'连接及场景适配未就绪',reason:'Google Ads原开户流程保留；当前没有该逐对象场景的分发适配，投放排期不等于单次推送回执。'},shopify:{allowed:false,label:'当前店铺连接不承担广告分发',reason:'本项目Shopify连接用于店铺数据；该场景尚无广告推送适配。'},zendesk:{allowed:false,label:'当前客服连接不承担广告分发',reason:'现有客服读取/演示范围不授予场景广告分发权限，尚无本场景适配。'}})[channel];
}
const timezones=['UTC','Asia/Shanghai','America/New_York'];
const clock=(text:string)=>/^([01]\d|2[0-3]):[0-5]\d$/.test(text)?Number(text.slice(0,2))*60+Number(text.slice(3)):null;
export function validateScenarioRule(rule:ScenarioDraft){
  const errors:Record<string,string>={},start=timestamp(rule.start),end=timestamp(rule.end);
  if(!rule.name.trim()||rule.name.length>60)errors.name='填写1–60字符场景名称。';
  if(!rule.reason.trim()||rule.reason.length>300)errors.reason='填写1–300字符修订原因。';
  if(start===null)errors.start='开始时刻需为有效日期并带时区。';
  if(end===null||start!==null&&(end<=start||end-start>366*86400000))errors.end='结束需晚于开始、带时区，绝对窗口不超过366天。';
  if(!timezones.includes(rule.timezone))errors.timezone='选择已登记的业务时区。';
  if(!rule.weekdays.length||new Set(rule.weekdays).size!==rule.weekdays.length||rule.weekdays.some(day=>!Number.isInteger(day)||day<0||day>6))errors.weekdays='至少选择一个有效且不重复的星期。';
  if(!['all_day','window'].includes(rule.dailyMode)||rule.dailyMode==='window'&&(clock(rule.dailyStart)===null||clock(rule.dailyEnd)===null||clock(rule.dailyStart)===clock(rule.dailyEnd)))errors.dailyStart='日内起止需为不同的HH:mm；全天请明确选择全天。';
  if(!['any','US','CA','GB'].includes(rule.country))errors.country='选择已登记的事件国家/地区或不限。';
  if(!['product_view','cart_abandoned','offer_question'].includes(rule.context))errors.context='选择已登记情境。';
  if(!['any','camp-table','trail-pack','storage-bag','camp-lamp'].includes(rule.productId))errors.productId='选择已登记商品或不限。';
  if(!rule.tag.trim()||rule.tag.length>60)errors.tag='选择画像标签或不限。';
  if(!['local','google_ads','shopify','zendesk'].includes(rule.channel))errors.channel='选择已登记的渠道。';
  if(!/^\d+$/.test(rule.cooldownMinutes)||+rule.cooldownMinutes>43200)errors.cooldownMinutes='再次触发间隔为0–43200经过分钟。';
  if(!/^\d+$/.test(rule.maxAgeMinutes)||+rule.maxAgeMinutes<1||+rule.maxAgeMinutes>43200)errors.maxAgeMinutes='事件时效为1–43200经过分钟。';
  if(!rule.headline.trim()||rule.headline.length>80)errors.headline='填写1–80字符内容标题。';
  if(!rule.body.trim()||rule.body.length>1000)errors.body='填写1–1000字符待核对广告内容。';
  return errors;
}
export function confirmScenarioInput(state:ScenarioState,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,ack:boolean,at:string){
  if(state.access!=='allowed'||!profilesCurrent||!ack||input.version!==state.eventVersion||state.eventVersion!==state.latestEventVersion||input.namespace!=='demo-consumers'||input.origin!=='fictional_fixture'||timestamp(input.asOf)===null||timestamp(at)===null||timestamp(input.asOf)!>timestamp(at)!||!input.events.length||input.events.length>500||!profiles.profiles.length||!profileAsOfValid(profiles,at))return{state,error:'先核对当前可见的最新虚构事件、画像来源、身份范围和数据截至，历史输入不能恢复当前依据。'};
  return{state:{...state,confirmedInputKey:scenarioSourcesKey(input,profiles)},error:null};
}
export function saveScenarioPolicy(state:ScenarioState,id:string,at:string){
  const rule=state.drafts[state.selectedPolicyId]||state.policies.find(item=>item.id===state.selectedPolicyId)!.rule,errors=validateScenarioRule(rule);
  if(state.policies.length>=20||state.policies.some(item=>item.id===id))errors.policy='已到20个版本上限或ID重复，不能覆盖旧版本。';
  if(Object.keys(errors).length)return{state,errors};
  const policy:ScenarioPolicy=structuredClone({id,version:state.policies.length+1,rule,at});
  return{state:{...state,policies:[...state.policies,policy],selectedPolicyId:id,drafts:{...state.drafts,[id]:structuredClone(rule)}},errors};
}
function activeInputs(state:ScenarioState,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,at:string){
  const policy=state.policies.find(item=>item.id===state.selectedPolicyId);
  if(state.access!=='allowed'||!profilesCurrent||!policy||policy.id!==state.policies.at(-1)?.id||JSON.stringify(state.drafts[policy.id]||policy.rule)!==JSON.stringify(policy.rule)||state.eventVersion!==state.latestEventVersion||input.version!==state.eventVersion||state.confirmedInputKey!==scenarioSourcesKey(input,profiles)||timestamp(at)===null||timestamp(input.asOf)===null||timestamp(input.asOf)!>timestamp(at)!||!profileAsOfValid(profiles,at)||Object.keys(validateScenarioRule(policy.rule)).length)return null;
  return{policy,key:JSON.stringify({scenarioId:state.scenarioId,policy,input,profiles})};
}
const receiptKey=(state:ScenarioState,rule:ScenarioDraft,input:ScenarioInput,event:ScenarioEvent)=>JSON.stringify([state.scenarioId,rule.channel,input.namespace,event.instance,event.id]);
function localClock(at:number,zone:string){
  const parts=new Intl.DateTimeFormat('en-CA',{timeZone:zone,year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hourCycle:'h23'}).formatToParts(at),get=(type:string)=>Number(parts.find(part=>part.type===type)?.value);
  const y=get('year'),m=get('month'),d=get('day'),h=get('hour'),minute=get('minute');
  return{minutes:h*60+minute,weekday:new Date(Date.UTC(y,m-1,d)).getUTCDay(),previousWeekday:new Date(Date.UTC(y,m-1,d-1)).getUTCDay(),display:`${y}-${String(m).padStart(2,'0')}-${String(d).padStart(2,'0')} ${String(h).padStart(2,'0')}:${String(minute).padStart(2,'0')} ${zone}`};
}
function timeGate(event:ScenarioEvent,input:ScenarioInput,rule:ScenarioDraft,at:string):{gate:ScenarioGate;display:string}{
  const time=timestamp(event.at),now=timestamp(at)!;
  if(time===null||time>timestamp(input.asOf)!||time>now)return{gate:{value:null,reason:'事件时间未知、无效或晚于数据截至/处理时刻'},display:'时间待核实'};
  const local=localClock(time,rule.timezone);
  if(time<timestamp(rule.start)!||time>=timestamp(rule.end)!)return{gate:{value:false,reason:'不在绝对半开窗口内'},display:local.display};
  if(now-time>+rule.maxAgeMinutes*60000)return{gate:{value:false,reason:'事件已超过本规则时效，不能补发旧触发'},display:local.display};
  let weekday=local.weekday,inWindow=true;
  if(rule.dailyMode==='window'){
    const start=clock(rule.dailyStart)!,end=clock(rule.dailyEnd)!;
    inWindow=start<end?local.minutes>=start&&local.minutes<end:local.minutes>=start||local.minutes<end;
    if(start>end&&local.minutes<end)weekday=local.previousWeekday;
  }
  return{gate:{value:inWindow&&rule.weekdays.includes(weekday),reason:inWindow&&rule.weekdays.includes(weekday)?'业务时区、日内窗口及窗口起始日星期均满足':'不在业务时区的日内窗口或所选星期；跨午夜归起始日'},display:local.display};
}
function groups<T>(items:T[],key:(item:T)=>string){const result=new Map<string,T[]>();for(const item of items)result.set(key(item),[...(result.get(key(item))||[]),item]);return[...result.entries()].map(([id,rows])=>({id,variants:[...new Map(rows.map(row=>[JSON.stringify(row),row])).values()],duplicates:rows.length-new Set(rows.map(row=>JSON.stringify(row))).size}));}
function evaluateRows(state:ScenarioState,policy:ScenarioPolicy,input:ScenarioInput,profiles:AudienceSource,at:string){
  const rule=policy.rule,events=groups(input.events,event=>JSON.stringify([event.instance,event.id])),people=groups(profiles.profiles,profile=>profile.id);
  const rows:ScenarioRow[]=events.map(group=>{
    const event=group.variants[0],identity=people.find(person=>person.id===event.personId),invalid=group.variants.length!==1||!event.id.trim()||!event.instance.trim()||!/^DEMO-[A-Z0-9-]{1,40}$/.test(event.personId)||!!identity&&identity.variants.length!==1;
    const profile=identity?.variants.length===1?identity.variants[0]:null,time=timeGate(event,input,rule,at),tag=profile?rule.tag==='any'?true:evaluateRule({id:'scenario-tag',field:'tag',op:'eq',value:rule.tag,negate:false},profile):null;
    const context=event.context===null||!['product_view','cart_abandoned','offer_question'].includes(event.context)?null:event.context===rule.context?(rule.productId==='any'?true:event.productId===null?null:event.productId===rule.productId):false;
    const gates={time:time.gate,space:{value:rule.country==='any'?true:event.country===null?null:event.country===rule.country,reason:`使用事件位置${event.country||'未知'}；不采用画像国家补齐`},context:{value:context,reason:`事件情境${event.context||'未知'} / 商品${event.productId||'未知'}`},profile:{value:tag,reason:profile?rule.tag==='any'?'本规则未限制画像标签':`标签${rule.tag}：未计算或缺失保持未知`:'事件ID无法对应当前画像，不能跨范围猜测身份'},consent:{value:profile?.advertisingConsent??null,reason:'广告用途许可单独核对，否或未知都不能分发'}};
    const condition=combineTruth([gates.time.value,gates.space.value,gates.context.value,gates.profile.value],'all');
    const status=invalid?'invalid':condition===false?'excluded':condition===null?'unknown':gates.consent.value!==true?'no_consent':'eligible';
    return{key:receiptKey(state,rule,input,event),event:structuredClone(event),profile:invalid?null:structuredClone(profile),status,gates,localTime:time.display,reasons:[invalid?'同ID来源冲突或身份无效，全部版本隔离':status==='eligible'?'各维度和用途许可满足，待核对渠道及处理':status==='no_consent'?'用途许可不足，不作为分发对象':status==='unknown'?'输入不足，不能推测触发':'至少一个约定条件明确不满足'],eventVariants:group.variants.length>1?structuredClone(group.variants):[],profileVariants:identity&&identity.variants.length>1?structuredClone(identity.variants):[]};
  });
  rows.sort((a,b)=>(timestamp(a.event.at)??Infinity)-(timestamp(b.event.at)??Infinity)||(a.key<b.key?-1:1));
  const selected=new Set<string>();
  for(const row of rows){if(row.status!=='eligible')continue;
    const previous=[...state.receipts].reverse().find(receipt=>receipt.key===row.key&&receipt.status!=='cancelled');
    if(previous){row.status=previous.status==='confirmed'?'already_confirmed':previous.status==='unknown'?'receipt_unknown':'prior_failed';row.reasons=[previous.status==='confirmed'?'同场景/渠道/来源事件已有本地确认记录，不重复触发':previous.status==='unknown'?'原回执未知，先核对，不能直接重试':'原明确失败保留，先同源重试或明确终止失败预演'];continue;}
    const history=state.receipts.filter(receipt=>receipt.scenarioId===state.scenarioId&&receipt.personId===row.event.personId&&receipt.frozen.policy.rule.channel===rule.channel);
    if(history.some(receipt=>receipt.status==='unknown'||receipt.status==='confirmed'&&(timestamp(receipt.confirmedAt)===null||timestamp(receipt.confirmedAt)!>timestamp(at)!))){row.status='receipt_unknown';row.reasons=['该消费者有未知回执或回执时间待核实，暂不触发其他事件'];continue;}
    if(history.some(receipt=>receipt.status==='confirmed'&&timestamp(at)!-timestamp(receipt.confirmedAt)!<+rule.cooldownMinutes*60000)){row.status='cooldown';row.reasons=['距本地回执确认观察时刻尚未达到再次触发间隔'];continue;}
    if(selected.has(row.event.personId)){row.status='batch_duplicate';row.reasons=['本批已有同消费者更早的合格事件，只保留一条触发'];continue;}selected.add(row.event.personId);
  }
  return{rows,duplicatesIgnored:events.reduce((sum,group)=>sum+group.duplicates,0)+people.reduce((sum,group)=>sum+group.duplicates,0)};
}
export function previewScenario(state:ScenarioState,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,id:string,at:string){
  const active=activeInputs(state,input,profiles,profilesCurrent,at);
  if(!active||state.previews.some(preview=>preview.id===id))return{state,error:'先核对最新事件及当前画像，保存规则修改；历史规则/来源、未确认或重复ID不能生成当前预览。'};
  const preview:ScenarioPreview=structuredClone({id,version:Math.max(0,...state.previews.map(item=>item.version))+1,at,contextKey:JSON.stringify({inputs:active.key,receipts:state.receipts}),inputKey:active.key,policy:active.policy,input,profiles,...evaluateRows(state,active.policy,input,profiles,at),algorithm:'demo-scenario-gates-v1'});
  return{state:{...state,previews:[...state.previews,preview].slice(-20),selectedPreviewId:id},error:null};
}
export function scenarioPreviewCurrent(state:ScenarioState,preview:ScenarioPreview,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,at:string){const active=activeInputs(state,input,profiles,profilesCurrent,at);return!!active&&state.previews.at(-1)?.id===preview.id&&preview.contextKey===JSON.stringify({inputs:active.key,receipts:state.receipts})&&JSON.stringify(state.previews.find(item=>item.id===preview.id))===JSON.stringify(preview);}
const eligibleKeys=(rows:ScenarioRow[])=>JSON.stringify(rows.filter(row=>row.status==='eligible').map(row=>row.key));
export function prepareScenarioDispatch(state:ScenarioState,preview:ScenarioPreview,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,id:string,at:string):{prepared:PreparedScenario|null;error:string|null}{
  if(!scenarioPreviewCurrent(state,preview,input,profiles,profilesCurrent,at))return{prepared:null,error:'预览已过期或不是最新完整快照，请重新核对输入后预览。'};
  const capability=scenarioCapability(preview.policy.rule.channel);if(!capability.allowed)return{prepared:null,error:capability.reason};
  const targets=preview.rows.filter(row=>row.status==='eligible');
  if(!targets.length||state.receipts.length+targets.length>100)return{prepared:null,error:'没有可核对对象或已达100条本地记录上限；不能删除幂等历史后继续。'};
  if(eligibleKeys(evaluateRows(state,preview.policy,input,profiles,at).rows)!==eligibleKeys(preview.rows))return{prepared:null,error:'事件时效或频控已改变，重新预览后再核对对象。'};
  return{prepared:structuredClone({id,previewId:preview.id,contextKey:preview.contextKey,reviewedAt:at,targets,headline:preview.policy.rule.headline,body:preview.policy.rule.body,channel:preview.policy.rule.channel}),error:null};
}
export function dispatchScenario(state:ScenarioState,prepared:PreparedScenario,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,ack:boolean,at:string,outcome:'confirmed'|'failed'|'unknown'|'mixed'){
  if(!ack)return{state,error:'先核对对象、内容、用途许可和仅本地预演范围。'};
  if(state.receipts.some(receipt=>receipt.preparedId===prepared.id))return{state,error:'该预演已记录，不能重复提交。'};
  const preview=state.previews.find(item=>item.id===prepared.previewId);
  if(!preview)return{state,error:'预览不存在，重新预览后核对。'};
  const canonical=prepareScenarioDispatch(state,preview,input,profiles,profilesCurrent,prepared.id,prepared.reviewedAt);
  if(!canonical.prepared||JSON.stringify(canonical.prepared)!==JSON.stringify(prepared))return{state,error:canonical.error||'核对内容已改变，不能使用被改写的对象或内容。'};
  const fresh=prepareScenarioDispatch(state,preview,input,profiles,profilesCurrent,prepared.id,at);if(fresh.error)return{state,error:fresh.error};
  if(timestamp(at)!<timestamp(prepared.reviewedAt)!)return{state,error:'处理时刻早于核对时刻，不能记录预演。'};
  const receipts:ScenarioReceipt[]=prepared.targets.map((row,index)=>{const status=outcome==='mixed'?(['confirmed','failed','unknown'] as const)[index%3]:outcome;return structuredClone({id:prepared.id+':'+(index+1),preparedId:prepared.id,key:row.key,scenarioId:state.scenarioId,personId:row.event.personId,transport:'local_simulation',status,confirmedAt:status==='confirmed'?at:null,inputKey:preview.inputKey,frozen:{policy:preview.policy,input,profiles,row},attempts:[{id:prepared.id+':'+(index+1)+':attempt-1',at,outcome:status,reason:status==='confirmed'?'本地模拟回执已确认，无真实渠道发送':status==='failed'?'本地模拟明确失败，未确认触达':'本地模拟回执未知，先核对而非重试'}],queries:[]});});
  return{state:{...state,receipts:[...state.receipts,...receipts]},error:null};
}
function receiptClock(receipt:ScenarioReceipt){const times=[...receipt.attempts,...receipt.queries].map(item=>timestamp(item.at));return times.some(time=>time===null)?null:Math.max(...times as number[]);}
export function retryScenarioReceipt(state:ScenarioState,receiptId:string,input:ScenarioInput,profiles:AudienceSource,profilesCurrent:boolean,attemptId:string,at:string,outcome:'confirmed'|'failed'|'unknown'){
  const receipt=state.receipts.find(item=>item.id===receiptId),active=activeInputs(state,input,profiles,profilesCurrent,at);
  if(!receipt||receipt.transport!=='local_simulation'||receipt.status!=='failed'||!active||active.key!==receipt.inputKey||receipt.attempts.some(attempt=>attempt.id===attemptId)||receiptClock(receipt)===null||timestamp(at)!<receiptClock(receipt)!)return{state,error:'只有明确失败、原输入/规则/画像未变且时间有效的本地记录可重试；未知先核对，资料变化可终止旧失败后重做预览。'};
  const rest={...state,receipts:state.receipts.filter(item=>item.id!==receipt.id)},fresh=evaluateRows(rest,active.policy,input,profiles,at).rows.find(row=>row.key===receipt.key);
  if(fresh?.status!=='eligible')return{state,error:'原事件已过期、许可或频控不满足，不能重试旧触发。'};
  const next:ScenarioReceipt={...receipt,status:outcome,confirmedAt:outcome==='confirmed'?at:null,attempts:[...receipt.attempts,{id:attemptId,at,outcome,reason:outcome==='confirmed'?'本地同源重试已确认，无真实发送':outcome==='failed'?'本地同源重试仍明确失败':'本地重试回执未知，先核对'}]};
  return{state:{...state,receipts:state.receipts.map(item=>item.id===receipt.id?next:item)},error:null};
}
export function resolveScenarioReceipt(state:ScenarioState,receiptId:string,queryId:string,at:string,outcome:'confirmed'|'failed'|'unknown'){
  const receipt=state.receipts.find(item=>item.id===receiptId);
  if(state.access!=='allowed'||!receipt||receipt.transport!=='local_simulation'||receipt.status!=='unknown'||timestamp(at)===null||receiptClock(receipt)===null||timestamp(at)!<receiptClock(receipt)!||receipt.queries.some(query=>query.id===queryId))return{state,error:'只有当前可见的本地未知回执可核对；核对不会创建新的发送尝试。'};
  const next:ScenarioReceipt={...receipt,status:outcome,confirmedAt:outcome==='confirmed'?at:null,queries:[...receipt.queries,{id:queryId,at,outcome,reason:outcome==='confirmed'?'本地查询场景确认原回执；观察时刻不等于厂商实际送达时间':outcome==='failed'?'本地查询场景确认原处理失败':'本地查询仍未知，不允许直接重试'}]};
  return{state:{...state,receipts:state.receipts.map(item=>item.id===receipt.id?next:item)},error:null};
}
export function cancelFailedScenarioReceipt(state:ScenarioState,receiptId:string,operationId:string,at:string,ack:boolean){
  const receipt=state.receipts.find(item=>item.id===receiptId);
  if(!ack||state.access!=='allowed'||!receipt||receipt.transport!=='local_simulation'||receipt.status!=='failed'||timestamp(at)===null||receiptClock(receipt)===null||timestamp(at)!<receiptClock(receipt)!||receipt.queries.some(query=>query.id===operationId))return{state,error:'只可在核对后终止明确失败的本地预演；未知或已确认记录不能以取消释放。'};
  const next:ScenarioReceipt={...receipt,status:'cancelled',queries:[...receipt.queries,{id:operationId,at,outcome:'cancelled',reason:'已核对终止明确失败的本地预演，保留原尝试；未回滚外部动作'}]};
  return{state:{...state,receipts:state.receipts.map(item=>item.id===receipt.id?next:item)},error:null};
}
