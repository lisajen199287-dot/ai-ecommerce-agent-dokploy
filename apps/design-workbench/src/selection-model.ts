import { instantValue } from './strict-time.ts';
import { selectionKey, selectionVisible, selectionCurrent, selectionEditFor, type SelectionState, type SelectionSource, type SelectionFlow, type SelectionRun, type SelectionEvidence, type ScoreDimension, type DifferenceResult, type SelectionPain } from './selection-state.ts';
const copy=<T>(v:T):T=>structuredClone(v),clamp=(n:number)=>Math.max(0,Math.min(100,n));
export const selectionCash=(v:string,zero=false)=>{if(!/^\d+(?:\.\d{1,2})?$/.test(v.trim()))return null;const n=Math.round(Number(v)*100);return Number.isSafeInteger(n)&&(zero?n>=0:n>0)&&n<=100_000_000?n:null;};
const integer=(v:string,lo:number,hi:number)=>/^\d+$/.test(v.trim())&&Number(v)>=lo&&Number(v)<=hi;
const percentage=(v:string,positive=false)=>/^\d+(?:\.\d{1,2})?$/.test(v.trim())&&Number(v)>=(positive?0.01:0)&&Number(v)<=100;
const citation=(value:string)=>{try{const url=new URL(value);return url.protocol==='https:'&&!!url.hostname&&!url.username&&!url.password;}catch{return false;}};
const currency=(n:number|null)=>n===null?'未知':`USD ${(n/100).toFixed(2)}`;
export function validateSelection(s:SelectionState,flow:SelectionFlow,source:SelectionSource){
 const d=s.drafts[flow],errors:Record<string,string>={};
 if(!selectionVisible(s))errors.scope='当前来源不可见或用途已撤回。';
 if(d.category!==source.category||source.category!=='outdoor'||source.country!=='US'||source.scope!=='DEMO-US-OUTDOOR')errors.category='没有匹配此类目与市场的研究来源，不能借用户外样本。';
 if(!['compact-table','daypack','camp-lamp'].includes(d.niche))errors.niche='请明确选择获准研究的细分市场。';
 const start=instantValue(d.start),end=instantValue(d.end),asOf=instantValue(source.asOf);
 if(start===null||end===null||end<=start||asOf===null||end>asOf||d.start!==source.start||d.end!==source.end)errors.start='窗口需带时区、开始早于结束，且与来源实际覆盖一致。';
 if(source.id!==`DEMO-SELECTION-${s.sourceVersion}-${s.scenario}`||source.version!==s.sourceVersion)errors.source='来源身份或版本不匹配。';
 if(source.demandUnit!=='search_observations'||source.supplyUnit!=='listing_observations')errors.source='不能把相对热度指数当搜索次数或混用供需单位。';
 if(new Set(source.niches.map(n=>n.id)).size!==source.niches.length||source.niches.some(n=>!n.id||n.category!==source.category||n.country!==source.country||n.start!==source.start||n.end!==source.end||n.currency!=='USD'||[n.search,n.previous,n.listings,n.leadDays,n.landedCents].some(v=>v!==null&&(!Number.isSafeInteger(v)||v<0))))errors.source='细分市场身份、范围、窗口、币种或数值存在冲突。';
 if(flow==='supply'){if(!integer(d.minSearch,0,1_000_000))errors.minSearch='最低搜索候选需为0–1000000整数。';if(!integer(d.maxListings,0,100000))errors.maxListings='最高商品候选需为0–100000整数。';}
 if(flow!=='supply'){
  if(!d.name.trim()||d.name.trim().length>100)errors.name='请填写1–100字新品名称。';
  if(!d.sku.trim()||d.sku.trim().length>80)errors.sku='请填写1–80字新品研究标识。';
 }
 if(flow==='score'){
  if(selectionCash(d.price)===null)errors.price='售价须为正数USD，最多两位小数。';
  if(!percentage(d.fee))errors.fee='平台费候选须为0–100，最多两位小数。';
  for(const key of ['advertising','tax']as const)if(selectionCash(d[key],true)===null)errors[key]='请明确填写非负USD成本，未知不能填作0。';
  const weights=['trendWeight','competitionWeight','supplyWeight','costWeight']as const;
  if(weights.some(k=>!integer(d[k],1,100))||weights.reduce((n,k)=>n+Number(d[k]),0)!==100)errors.trendWeight='四维人工权重须为正整数，合计100；不能静默重分权重。';
  if(!integer(d.listingCap,1,100000))errors.listingCap='商品数人工上界须为正整数。';
  if(!integer(d.leadCap,1,730))errors.leadCap='交期人工上界须为1–730天整数。';
  if(!percentage(d.marginTarget,true))errors.marginTarget='人工目标利润率须大于0且不超过100。';
 }
 return errors;
}
function uniqueFacts<T extends SelectionPain>(rows:T[],exclusions:string[]){
 const groups=new Map<string,T[]>();for(const r of rows){const group=groups.get(r.id)||[];group.push(r);groups.set(r.id,group);}
 const result:T[]=[];for(const[id,group]of groups){if(!id||new Set(group.map(r=>JSON.stringify(r))).size>1){exclusions.push(`${id||'缺身份'}：同ID事实冲突，整组隔离`);continue;}if(group.length>1)exclusions.push(`${id}：重复事实仅计一次`);result.push(group[0]);}return result;
}
export function inspectSelection(s:SelectionState,flow:SelectionFlow,source:SelectionSource){
 const d=s.drafts[flow],evidence:SelectionEvidence[]=[],exclusions:string[]=[],gaps=['真实供需/潜力评分及策略模型未接入；当前为人工候选规则验证。','独立虚构样本不代表全市场覆盖、预测概率或经营效果。'];
 const ref=(id:string,label:string,value:string,known=true,sourceRef=`https://selection.example/snapshot/${source.id}/${id}`)=>{const key=source.id+':'+id;if(evidence.some(e=>e.id===key))return key;evidence.push({id:key,label,value,known,sourceRef});if(!known)gaps.push(label+'缺少可用事实。');return key;};
 const supply=(flow==='supply'?source.niches:[]).map(n=>{const a=ref(n.id+'-search',n.name+'搜索观察',n.search===null?'未知':`${n.search}次`,n.search!==null),b=ref(n.id+'-listings',n.name+'商品观察',n.listings===null?'未知':`${n.listings}件`,n.listings!==null);const ratio=n.search!==null&&n.listings!==null&&n.listings>0?n.search/n.listings:null,candidate=n.search===null||n.listings===null||n.listings===0?null:n.search>=Number(d.minSearch)&&n.listings<=Number(d.maxListings);return{id:n.id,name:n.name,search:n.search,listings:n.listings,ratio,candidate,reason:n.listings===0?'零供给需核验，未计算比值或称蓝海':candidate===null?'事实缺失，不能判定':candidate?'命中人工高搜索/低商品候选，未证明真实蓝海':'未命中当前人工候选',refs:[a,b]};});
 const row=source.niches.find(n=>n.id===d.niche),dimensions:ScoreDimension[]=[];let profit:SelectionRun['profit']=null;
 if(flow==='score'){
  const trendWindowValid=!!row&&instantValue(row.previousStart)!==null&&instantValue(row.previousEnd)!==null&&instantValue(row.previousEnd)===instantValue(row.start)&&(instantValue(row.previousEnd)! - instantValue(row.previousStart)!) === (instantValue(row.end)! - instantValue(row.start)!);
  const growth=row?.search!==null&&row?.search!==undefined&&row.previous!==null&&row.previous>0&&trendWindowValid?(row.search-row.previous)/row.previous*100:null;
  if(!trendWindowValid)gaps.push('前期趋势窗口不连续或长度不一致，不比较增长。');
  const trendRef=ref('trend','同口径前期趋势',row?`本期${row.search??'未知'} / 前期${row.previous??'未知'}；[${row.previousStart}, ${row.previousEnd})`:'暂无细分市场事实',growth!==null);
  const compRef=ref('competition','竞品商品观察',row?.listings===null||row?.listings===undefined?'未知':String(row.listings),row?.listings!==null&&row?.listings!==undefined);
  const supplyRef=ref('lead','供应链交期',row?.leadDays===null||row?.leadDays===undefined?'未知':`${row.leadDays}天`,row?.leadDays!==null&&row?.leadDays!==undefined);
  const price=selectionCash(d.price),advertising=selectionCash(d.advertising,true),tax=selectionCash(d.tax,true);
  if(row?.landedCents!==null&&row?.landedCents!==undefined&&price!==null&&advertising!==null&&tax!==null){const platformFee=Math.round(price*Number(d.fee)/100),net=price-row.landedCents-platformFee-advertising-tax;profit={price,landed:row.landedCents,platformFee,advertising,tax,net,margin:net/price*100};}
  const costRef=ref('cost','新品成本候选',profit?`售价${currency(profit.price)}；到岸${currency(profit.landed)}；平台费${currency(profit.platformFee)}；投放${currency(profit.advertising)}；税费${currency(profit.tax)}；净额${currency(profit.net)}；利润率${profit.margin.toFixed(4)}%`:'成本缺口，未计算利润率',profit!==null);
  const add=(id:string,name:string,raw:string,formula:string,value:number|null,weight:string,refs:string[])=>{const w=Number(weight);dimensions.push({id,name,raw,formula,value,weight:w,contribution:value===null?null:value*w/100,refs});};
  add('trend','趋势',growth===null?'未知':`${growth.toFixed(2)}%`,'clamp(50 + 等长前期增长百分点, 0, 100)',growth===null?null:clamp(50+growth),d.trendWeight,[trendRef]);
  add('competition','竞争',row?.listings===null||row?.listings===undefined?'未知':`${row.listings}件`,`clamp(100 × (1 - 商品数 / ${d.listingCap}), 0, 100)`,row?.listings===null||row?.listings===undefined?null:clamp(100*(1-row.listings/Number(d.listingCap))),d.competitionWeight,[compRef]);
  add('supply','供应链',row?.leadDays===null||row?.leadDays===undefined?'未知':`${row.leadDays}天`,`clamp(100 × (1 - 交期 / ${d.leadCap}), 0, 100)`,row?.leadDays===null||row?.leadDays===undefined?null:clamp(100*(1-row.leadDays/Number(d.leadCap))),d.supplyWeight,[supplyRef]);
  add('cost','成本',profit?`${profit.margin.toFixed(4)}%`:'未知',`clamp(100 × 利润率 / ${d.marginTarget}, 0, 100)`,profit?clamp(100*profit.margin/Number(d.marginTarget)):null,d.costWeight,[costRef]);
 }
 const directions:DifferenceResult[]=[];
 if(flow==='difference'){
  const before=(p:SelectionPain,kind:'pain'|'case')=>{const time=instantValue(p.observedAt),validUrl=citation(p.sourceRef);const okay=p.country===source.country&&p.category===source.category&&p.niche===d.niche&&time!==null&&time<instantValue(source.end)!&&(kind==='case'||time>=instantValue(source.start)!)&&p.quote.trim()&&p.problem.trim()&&p.location.trim()&&validUrl;if(!okay)exclusions.push(`${p.id}：范围、时间或原文引用不符合当前研究`);return !!okay;};
  const pains=uniqueFacts(source.pains,exclusions).filter(p=>before(p,'pain')),cases=uniqueFacts(source.cases,exclusions).filter(p=>before(p,'case'));
  for(const pain of pains){const p=ref('pain-'+pain.id,'竞品痛点 '+pain.id,pain.quote,true,pain.sourceRef),matches=cases.filter(c=>c.problem===pain.problem&&c.direction.trim());if(!matches.length){gaps.push(`${pain.id}没有同范围同问题标签案例，保留缺口。`);continue;}for(const example of matches){const c=ref('case-'+example.id,'研发案例 '+example.id,example.quote,true,example.sourceRef);directions.push({id:pain.id+'+'+example.id,pain:copy(pain),example:copy(example),proposal:`围绕“${pain.quote}”，将“${example.direction}”作为人工开发假设；适用规格、成本及验证结果仍待核对。`,refs:[p,c]});}}
  if(!pains.length)gaps.push('没有当前窗口和范围内的可引用竞品痛点。');
 }
 const score=flow==='score'&&dimensions.length===4&&dimensions.every(d=>d.value!==null)?dimensions.reduce((n,d)=>n+d.contribution!,0):null;
 if(flow==='score'&&score===null)gaps.push('维度不完整，保留已知贡献但不输出总分，也不重分缺失权重。');
 if(!source.niches.length)gaps.push('当前来源无细分市场观察。');
 const algorithm=flow==='supply'?'DEMO-SUPPLY-CANDIDATE-v1':flow==='score'?'DEMO-FOUR-DIMENSIONS-v1':'DEMO-EXACT-PROBLEM-PAIR-v1';
 const defaultSummary=flow==='supply'?`供需人工候选${supply.filter(r=>r.candidate===true).length}项；仅覆盖固定虚构样本，未证明蓝海。`:flow==='score'?score===null?'新品维度不完整，暂不形成总分；保留已知依据与缺口。':`新品人工候选分${score.toFixed(1)} / 100；非预测概率或经验证的爆款潜力分。`:`痛点与案例成对人工假设${directions.length}项；模型未接入，适用性仍待验证。`;
 return{algorithm,supply,dimensions,score,profit,directions,evidence,exclusions,gaps:[...new Set(gaps)],defaultSummary};
}
export function selectSelectionRun(s:SelectionState,flow:SelectionFlow,id:string):SelectionState{const r=s.runs.find(r=>r.id===id&&r.flow===flow);if(!r)return s;const saved=s.briefs.filter(b=>b.runId===id).at(-1);return{...s,selected:{...s.selected,[flow]:id},edits:{...s.edits,[flow]:saved?{runId:id,summary:saved.summary,reason:saved.reason,checked:saved.checked}:selectionEditFor(r)}};}
export function runSelection(s:SelectionState,flow:SelectionFlow,id:string,at:string,source:SelectionSource,retry=false):{state:SelectionState;error:string|null}{
 const fail=(error:string)=>({state:s,error});if(s.view!==flow)return fail('当前显示的研究流程已变化。');const errors=validateSelection(s,flow,source);if(Object.keys(errors).length)return fail(Object.values(errors)[0]);const time=instantValue(at);if(time===null||time<instantValue(source.asOf)!)return fail('处理时间无效或早于来源可知时刻。');const key=selectionKey(s,flow),request=s.requests[flow].trim();if(!request||request.length>100)return fail('请求标识须为1–100字。');
 const old=s.jobs.find(j=>j.request===request);if(old){if(old.flow!==flow||old.key!==key||JSON.stringify(old.source)!==JSON.stringify(source))return fail('原请求已固定其他依据，修改条件后请使用新请求。');if(!retry){const runId=old.attempts.at(-1)!.runId;return{state:runId&&s.edits[flow].runId!==runId?selectSelectionRun(s,flow,runId):{...s,selected:{...s.selected,[flow]:runId||s.selected[flow]}},error:null};}if(old.attempts.at(-1)!.status!=='failed')return fail('只可重试失败的原任务。');}else if(retry)return fail('没有可重试的原任务。');
 if(s.jobs.filter(j=>j.flow===flow).some(j=>j.attempts.some(a=>time<=instantValue(a.at)!)))return fail('处理时间须晚于此类研究已有尝试。');
 if(!id.trim()||s.runs.some(r=>r.id===id)||s.jobs.some(j=>j.id===id+'-job'))return fail('方案或任务身份冲突。');
 if((s.jobs.length>=40&&!old)||s.runs.length>=40)return fail('本地任务/方案已达40条，原内容保留。');
 const run:SelectionRun|null=s.outcome==='success'?{id,version:s.runs.filter(r=>r.flow===flow).length+1,flow,at,key,policyRevision:s.policyRevision,draft:copy(s.drafts[flow]),source:copy(source),...copy(inspectSelection(s,flow,source)),model:'not_connected'}:null;
 const attempt={at,status:run?'success'as const:'failed'as const,runId:run?.id||null},job=old?{...old,attempts:[...old.attempts,attempt]}:{id:id+'-job',request,flow,key,policyRevision:s.policyRevision,source:copy(source),draft:copy(s.drafts[flow]),attempts:[attempt]};
 return{state:{...s,jobs:old?s.jobs.map(j=>j.id===old.id?job:j):[...s.jobs,job],runs:run?[...s.runs,run]:s.runs,selected:run?{...s.selected,[flow]:id}:s.selected,edits:run?{...s.edits,[flow]:selectionEditFor(run)}:s.edits},error:null};
}
export function saveSelectionBrief(s:SelectionState,flow:SelectionFlow,id:string,at:string):{state:SelectionState;error:string|null}{
 const fail=(error:string)=>({state:s,error}),edit=s.edits[flow],run=s.runs.find(r=>r.id===edit.runId);if(s.view!==flow||!run||!selectionCurrent(s,run))return fail('当前依据或所选流程已变化，不能沿用旧研究核对。');const time=instantValue(at);if(time===null||time<instantValue(run.at)!)return fail('核对时间不能早于方案。');
 if(!edit.checked||!edit.summary.trim()||edit.summary.length>2000||edit.reason.length>500||edit.summary!==run.defaultSummary&&!edit.reason.trim())return fail('请核对摘要及缺口；改写摘要需保留理由，长度须有效。');
 const old=s.briefs.find(b=>b.runId===run.id&&b.summary===edit.summary&&b.reason===edit.reason&&b.checked===edit.checked);if(old)return{state:s,error:null};
 if(!id.trim()||s.briefs.some(b=>b.id===id)||s.briefs.some(b=>b.runId===run.id&&time<=instantValue(b.at)!))return fail('核对身份冲突或时间未晚于已有版本。');if(s.briefs.length>=60)return fail('本地研究记录已达60条。');
 return{state:{...s,briefs:[...s.briefs,{...copy(edit),id,version:s.briefs.filter(b=>b.runId===run.id).length+1,at,flow,key:run.key,policyRevision:s.policyRevision}]},error:null};
}
