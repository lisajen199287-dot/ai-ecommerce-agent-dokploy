import type {Version} from './local-api.ts';
import type {ScenarioDefinition,ScenarioEvent,ScenarioReport,ScenarioRule} from './local-scenarios.ts';
import type {RuleSet} from './local-conditions.ts';
import type {CsvDocument} from './data-preparation.ts';
import {csvText} from './growth-model.ts';

export const strategies={
  cart:{name:'加购未付款',trigger:'cart_abandoned',hint:'提醒完成结账',wait:15,life:120},
  browse:{name:'多次浏览',trigger:'repeat_view',hint:'帮助比较商品',wait:5,life:180},
  rain:{name:'雨天通勤',trigger:'rain_commute',hint:'推荐雨天用品',wait:0,life:60},
  custom:{name:'自定义情境',trigger:'',hint:'填写其他行为',wait:0,life:120}
};
export type Kind=keyof typeof strategies;
export const contexts:Record<string,string>={cart_abandoned:'加购未付款',repeat_view:'多次浏览',rain_commute:'雨天通勤',paid:'已付款',removed_cart:'移出购物车',opt_out:'退订'};
export const regions:Record<string,string>={CN:'中国',US:'美国',GB:'英国',JP:'日本',KR:'韩国',CA:'加拿大',AU:'澳大利亚',SG:'新加坡',MY:'马来西亚',TH:'泰国',VN:'越南',ID:'印度尼西亚',PH:'菲律宾',DE:'德国',FR:'法国',ES:'西班牙',IT:'意大利',BR:'巴西',MX:'墨西哥'};
export const zones:Record<string,string>={'Asia/Shanghai':'北京时间','America/New_York':'纽约时间',UTC:'世界标准时间'};
export type Scene={profile_version?:Version;kind:Kind;product_name:string;place:string;delay_seconds:number;need:string;audience_name:string};
export type Definition=ScenarioDefinition&{scene:Scene};
export type Rule=ScenarioRule&{definition:Definition;created_at:string};
export type Event=ScenarioEvent&{place?:string|null};
export type Row=ScenarioReport['rows'][number]&{event:Event;insight?:{
  tags:string[];need:string|null;age_minutes?:number;scheduled_at:string|null;expires_at:string|null;profile_time:string|null;
}};
export type Draft={
  name:string;kind:Kind;product:string;sku:string;custom:string;need:string;country:string;place:string;
  audience:string;filter:RuleSet|null;audienceName:string;zone:string;start:string;end:string;
  days:number[];hours:boolean;from:string;to:string;delay:string;life:string;cooldown:string;headline:string;body:string
};
export const exampleProduct=(kind:Kind)=>kind==='rain'?{product:'便携折叠伞',sku:'UMBRELLA-01'}:{product:'轻量折叠露营桌',sku:'DESK-01'};
export const behavior=(d:Draft)=>d.kind==='custom'?d.custom.trim():strategies[d.kind].trigger;
export const productId=(d:Draft)=>d.sku.trim()||d.product.trim();
export const sceneName=(d:Draft)=>d.name.trim()||d.product.trim()+' · '+(d.kind==='custom'?d.custom.trim():strategies[d.kind].name).slice(0,28);
export const showCountry=(code:string|null)=>code?regions[code]||code:'未提供地区';
export const contextName=(key:string|null)=>key?(Object.hasOwn(contexts,key)?contexts[key]:key):'未提供行为';
export const everyDay=[1,2,3,4,5,6,0];
export const dayNames=['日','一','二','三','四','五','六'];
export const duration=(minutes:number)=>minutes===0?'立即':minutes%1440===0?minutes/1440+' 天':minutes%60===0?minutes/60+' 小时':minutes+' 分钟';
const formatters=new Map<string,Intl.DateTimeFormat>();
export function localStamp(value:string|number,zone:string){
  if(!formatters.has(zone))formatters.set(zone,new Intl.DateTimeFormat('en-CA',{timeZone:zone,hourCycle:'h23',year:'numeric',month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',second:'2-digit'}));
  const p=Object.fromEntries(formatters.get(zone)!.formatToParts(new Date(value)).map(v=>[v.type,v.value]));
  return p.year+'-'+p.month+'-'+p.day+'T'+p.hour+':'+p.minute+':'+p.second;
}
export const momentText=(value:string|null|undefined,zone:string)=>value&&Number.isFinite(Date.parse(value))?localStamp(value,zone).slice(5,16).replace('T',' '):'时间未知';
export function parseTime(raw:string,zone:string,now=Date.now()):string{
  const text=raw.trim();
  const offset=/^(\d{1,5})\s*分钟前$/.exec(text);
  if(offset)return new Date(now-Number(offset[1])*60000).toISOString();
  const iso=text.replace(' ','T');
  const parts=/^(\d{4}-\d\d-\d\d)T(\d\d:\d\d)(:\d\d)?(\.\d{1,3})?(Z|[+-]\d\d:\d\d)?$/i.exec(iso);
  if(!parts)throw new Error('时间请填写年月日和时分，或填「20分钟前」。');
  const stamp=parts[1]+'T'+parts[2]+(parts[3]||':00');
  const local=Date.parse(stamp+'Z');
  if(!Number.isFinite(local)||new Date(local).toISOString().slice(0,19)!==stamp)throw new Error('日期或时间无效。');
  if(parts[5]&&Number.isFinite(Date.parse(iso)))return new Date(iso).toISOString();
  const offsets=zone==='UTC'?[0]:zone==='Asia/Shanghai'?[8]:[-5,-4];
  const valid=offsets.map(h=>local-h*3600000).filter(time=>localStamp(time,zone)===stamp);
  if(valid.length!==1||parts[5])throw new Error('当地时间不存在或有歧义，请使用含时区偏移的时间。');
  return new Date(valid[0]+Math.round(Number('0'+(parts[4]||''))*1000)).toISOString();
}
export function shiftDay(day:string,n:number){
  return new Date(Date.parse(day+'T00:00:00Z')+n*86400000).toISOString().slice(0,10);
}
export function newDraft(now=Date.now()):Draft{
  const zone='Asia/Shanghai',today=localStamp(now,zone).slice(0,10);
  return {name:'',kind:'cart',product:'',sku:'',custom:'',need:'',country:'CN',place:'',audience:'',filter:null,audienceName:'全部会员',
    zone,start:shiftDay(today,-1),end:shiftDay(today,28),days:everyDay,hours:false,from:'09:00',to:'21:00',delay:'15',life:'120',cooldown:'24',headline:'',body:''};
}
export function suggestion(d:Draft){
  const product=d.product.trim();
  switch(d.kind){
    case 'cart':return {headline:product+'，还在你的购物车里',body:'还在考虑吗？回到购物车，查看商品详情、结算金额和预计送达时间。'};
    case 'browse':return {headline:product+'，哪一款适合你？',body:'再看看商品的规格和使用场景，挑选适合自己的款式。'};
    case 'rain':return {headline:'雨天出门，带上'+product,body:'通勤前先备好雨具。看看这款'+product+'，为今天的出行做准备。'};
    case 'custom':return {headline:product+' · 根据你的需要挑选',body:'了解'+product+'的细节，看看是否适合你。'};
  }
}
export function problem(d:Draft,copy=false):string{
  if(!d.product.trim())return '请先填写要推广的商品。';
  if(d.kind==='custom'&&(!d.custom.trim()||!d.need.trim()))return '请填写情境和你预判的需求。';
  if(d.kind==='custom'&&[...Object.keys(contexts),...Object.values(contexts)].includes(d.custom.trim()))return '该情境已内置或属于停止提醒的行为，请选择其他情境。';
  if(!d.delay||!d.life||!d.cooldown||![d.delay,d.life,d.cooldown].every(v=>Number.isInteger(+v)&&+v>=0)||+d.life>43200||+d.cooldown>720)return '请输入非负整数，行为有效期和重复提醒间隔最长 30 天。';
  if(+d.delay>=+d.life)return '等待时间要短于行为有效期。';
  if(!d.days.length)return '请至少选择一天。';
  if(d.hours&&(!d.from||!d.to||d.from===d.to))return '请设置不同的起止时间，或关闭时段限制。';
  if(!d.start||!d.end||d.end<d.start)return '请检查活动开始和结束日期。';
  if(d.country&&!/^[A-Z]{2}$/.test(d.country))return '请选择适用的投放地区。';
  try{
    const span=Date.parse(parseTime(shiftDay(d.end,1)+'T00:00',d.zone))-Date.parse(parseTime(d.start+'T00:00',d.zone));
    if(span>366*86400000)return '活动时间最长为 366 天。';
  }catch{return '请检查活动日期。';}
  if(copy&&(!d.headline.trim()||!d.body.trim()))return '请填写广告标题和正文。';
  if(copy&&(d.headline.length>80||d.body.length>1000))return '标题最多 80 字，正文最多 1,000 字。';
  return '';
}
export function definition(d:Draft):Definition{
  const invalid=problem(d,true);if(invalid)throw new Error(invalid);
  return {scene:{kind:d.kind,product_name:d.product.trim(),place:d.place.trim(),need:d.kind==='custom'?d.need.trim():'',delay_seconds:+d.delay*60,audience_name:d.audienceName},
    start:parseTime(d.start+'T00:00',d.zone),end:parseTime(shiftDay(d.end,1)+'T00:00',d.zone),timezone:d.zone,weekdays:d.days,
    daily_start:d.hours?d.from:null,daily_end:d.hours?d.to:null,countries:d.country?[d.country]:[],contexts:[behavior(d)],product_ids:[productId(d)],profile_rules:d.filter,
    cooldown_seconds:+d.cooldown*3600,maximum_event_age_seconds:+d.life*60,maximum_profile_age_seconds:2592000,
    headline:d.headline.trim(),body:d.body.trim(),channel:'local_receiver',content_origin:'operator_declared_fictional'};
}
export function fromRule(r:Rule):Draft{
  const f=r.definition,s=f.scene;
  return {name:r.name,kind:s.kind,product:s.product_name,sku:f.product_ids[0],custom:s.kind==='custom'?f.contexts[0]:'',need:s.need,country:f.countries[0]||'',place:s.place,
    audience:f.profile_rules?'saved':'',filter:f.profile_rules,audienceName:s.audience_name,zone:f.timezone,
    start:localStamp(f.start,f.timezone).slice(0,10),end:shiftDay(localStamp(f.end,f.timezone).slice(0,10),-1),days:f.weekdays,
    hours:!!f.daily_start,from:f.daily_start||'09:00',to:f.daily_end||'21:00',delay:String(s.delay_seconds/60),life:String(f.maximum_event_age_seconds/60),cooldown:String(f.cooldown_seconds/3600),
    headline:f.headline,body:f.body};
}
export function exampleEvents(d:Draft,people:string[][],now=Date.now()):Event[]{
  if(!people.length)return [];
  const age=Math.min(+d.delay+5,+d.life-0.2),code=d.country||'CN',stamp=String(now);
  const row=(n:number,minutes:number,context=behavior(d)):Event=>({
    event_id:'sample-'+stamp+'-'+n+'-'+context,consumer_identity:people[n],occurred_at:new Date(now-minutes*60000).toISOString(),
    country:code,context,place:d.place.trim()||null,product_id:productId(d)
  });
  const events=[row(0,age)];
  if(people[1])events.push(row(1,age),row(1,Math.min(1,age/2),'paid'));
  if(people[2])events.push(d.country?{...row(2,age),country:code==='US'?'CN':'US'}:row(2,age,'removed_cart'));
  if(people[3])events.push(row(3,+d.life+10));
  if(people[4])events.push(row(4,0));
  return events;
}
export function makeTemplate(headers:string[],d:Draft,people:string[][]){
  const now=Date.now(),rows=exampleEvents(d,people,now);
  return '\ufeff'+csvText([['事件编号',...headers,'发生时间','国家或地区','地点','情境','商品编号'],...rows.map((r,i)=>['sample-'+(i+1),...r.consumer_identity,
    Math.floor((now-Date.parse(r.occurred_at!))/60000)+'分钟前',r.country||'',r.place||'',contextName(r.context),r.product_id||''])],true);
}
export function readEvents(doc:CsvDocument,keys:string[],headers:string[],zone:string,now=Date.now()):Event[]{
  if(doc.records.length>500)throw new Error('每批最多导入 500 条行为，请拆分文件。');
  const col=(...labels:string[])=>{
    const index=doc.headers.findIndex(h=>labels.includes(h));
    if(index<0)throw new Error('文件缺少「'+labels[0]+'」列，请按示例文件填写。');
    return index;
  };
  const who=keys.map((k,i)=>col(headers[i],k,...(keys.length===1?['用户ID','用户 ID','会员ID']:[])));
  const id=col('事件编号','event_id'),when=col('发生时间','occurred_at'),country=col('国家或地区','国家','country');
  const place=doc.headers.findIndex(h=>['地点','place'].includes(h)),type=col('情境','行为','context'),sku=col('商品编号','product_id');
  if(new Set(who).size!==keys.length)throw new Error('会员标识列不能重复。');
  return doc.records.map(({cells,startLine})=>{
    const text=(i:number)=>(cells[i]||'').trim().replace(/^'(?=0\d+$|\d{15,}$|[=+@-])/,'');
    const region=text(country),code=Object.keys(regions).find(k=>regions[k]===region)||region.toUpperCase();
    const ctx=text(type),context=Object.keys(contexts).find(k=>contexts[k]===ctx)||ctx;
    try{
      if(code&&!/^[A-Z]{2}$/.test(code))throw new Error('国家或地区请使用两位字母代码或列表中的中文名称。');
      if(!text(id)||text(id).length>200||who.some(k=>!text(k)||text(k).length>256))throw new Error('请填写事件编号和会员 ID。');
      if(text(place).length>80||context.length>100||text(sku).length>200)throw new Error('地点、情境或商品编号过长。');
      const at=parseTime(text(when),zone,now);
      if(Date.parse(at)>now)throw new Error('行为发生时间不能晚于现在。');
      return {event_id:text(id),consumer_identity:who.map(text),occurred_at:at,country:code||null,place:text(place)||null,context:context||null,product_id:text(sku)||null};
    }catch(e){throw new Error('第 '+startLine+' 行，'+(e as Error).message);}
  });
}
export function explanation(row:Row,rule:Definition){
  const g=row.gates;
  switch(row.disposition){
    case 'matched':return row.insight?.need||'符合推送条件';
    case 'invalid':return '事件编号重复且内容冲突，或会员 ID 不唯一';
    case 'cooldown':return '距离上次测试推送太近';
    case 'batch_duplicate':return '同一会员本批只提醒一次';
    case 'already_received':return '这条行为已收到测试回执';
    case 'queued':return '已有提醒等待发送';
    case 'receipt_unknown':return '上次推送结果待确认';
    case 'prior_failed':return '上次发送失败，请查看测试收件箱';
  }
  const reasons:string[]=[];
  if(g.time?.value!==true)reasons.push(({event_expired:'行为已过期',outside_absolute_window:'行为不在活动日期内',outside_local_clock:'行为不在指定时段内',local_window_start_weekday:'当天不在选定的星期内'} as Record<string,string>)[g.time?.reason]||'行为时间无效或晚于当前时间');
  if(g.send_time?.value===false)reasons.push('推送时已超出允许时段');
  if(g.space?.value!==true)reasons.push(row.event.country?'国家或地区不符':'缺少所在地区');
  if(g.place&&g.place.value!==true)reasons.push(row.event.place?'地点不符':'缺少地点');
  if(row.event.context==='paid'||row.event.context==='removed_cart'||row.event.context==='opt_out')return contextName(row.event.context)+'，停止提醒';
  if(!rule.contexts.includes(row.event.context||''))reasons.push('行为不符');
  if(!rule.product_ids.includes(row.event.product_id||''))reasons.push('商品不符');
  if(g.interest?.value===false)reasons.push('后续状态为'+contextName(g.interest.reason));
  if(g.profile?.value!==true)reasons.push(({profile_not_observed:'找不到会员画像',profile_future_or_expired:'画像超过 30 天或时间异常，请重新生成',profile_as_of_unknown:'缺少画像更新时间'} as Record<string,string>)[g.profile?.reason]||'不符合所选人群条件或缺少标签');
  return reasons.join('、')||'资料不足';
}
