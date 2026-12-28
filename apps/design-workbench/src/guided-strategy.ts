import type { Version } from './local-api.ts';
import type { CsvDocument } from './data-preparation.ts';
import { csvText } from './growth-model.ts';

export const flows = ['launch','harvest','repurchase','winback'] as const;
export type Flow = typeof flows[number];
export type Draft = {
  kind:Flow; product:string; market:string; currency:string; asOf:string; params:Record<string,string>;
  profile:Version|null; tag:string; tables:string[][][]; example:boolean
};
export type Sheet = {name:string;columns:string[];rows:string[][]};
export type Result = {
  version?:Version;created_at:string;input:Draft;
  report:{title:string;metrics:string[][];actions:string[][];tables:Sheet[];notes:string[]}
};
type Field = [key:string,label:string,placeholder:string,initial?:string];
type Spec = {
  name:string; goal:string; result:string;
  fields:Field[]; sheets:{name:string;columns:string[];help:string}[]
};
export const specs:Record<Flow,Spec>={
  launch:{name:'新品引爆策略',goal:'为新品争取曝光和互动',result:'新品引爆方案',
    fields:[['audience','目标人群','例如，常带孩子露营的家庭'],['selling','核心卖点','例如，一分钟展开，便于携带'],
      ['previous','上期需求量','例如，上周搜索次数'],['recent','本期需求量','例如，本周搜索次数']],
    sheets:[{name:'创意和渠道',columns:['渠道','广告位','创意','曝光次数','互动次数','花费'],
      help:'填写同一市场、同一周期的投放记录。互动按发生过互动的曝光计数。全新创意的三项数据都填 0。'}]},
  harvest:{name:'爆款收割策略',goal:'控制成交成本，调整预算',result:'效果提升诊断报告',
    fields:[['budget','下一轮预算','例如 5000'],['cpa','目标每单成本','例如 45'],['margin','商品毛利率（%）','例如 40'],['window','意向有效期（天）','1 至 90 天','7']],
    sheets:[{name:'广告效果',columns:['渠道','广告位','创意','花费','点击量','成交订单','成交金额'],
      help:'同一周期内，每个渠道、广告位和创意组合填一行。订单按点击归因，成交金额扣除退款。'},
      {name:'会员最近行为',columns:['用户ID','最近行为','行为日期','可营销'],
      help:'只填这个商品的最新状态，每人一行。行为可填浏览、收藏、加购、进入结算、已付款或退订。可营销填是、否或未知。'}]},
  repurchase:{name:'会员复购策略',goal:'判断何时提醒补货、推荐什么',result:'会员复购机会洞察',
    fields:[['lead','提前提醒（天）','0 至 90 天','3'],['coupon','优惠上限（%）','0 表示不发券','10']],
    sheets:[{name:'历史订单',columns:['订单编号','用户ID','下单日期','商品','实付金额','订单状态','可营销'],
      help:'一张订单里的不同商品分行填写，金额按商品分摊。保留其他商品，方便分析搭配。可营销填当前许可，填是、否或未知。'}]},
  winback:{name:'流失召回策略',goal:'找回久未访问和购买的会员',result:'潜在流失用户清单',
    fields:[['idle','未活跃多少天开始召回','例如 30','30'],['priority','未活跃多少天重点召回','例如 60','60'],['coupon','回归券优惠上限（%）','0 表示仅用会员福利','20']],
    sheets:[{name:'会员活跃记录',columns:['用户ID','最近访问日期','最近购买日期','累计消费','短信许可','推送许可'],
      help:'每位会员一行。没有的日期可留空，两个日期都缺失时不判断。许可按渠道分别填是、否或未知。'}]}
};
export const options:Record<string,string[]>={
  '最近行为':['浏览','收藏','加购','进入结算','已付款','退订'],
  '订单状态':['已付款','已完成','已退款','已取消','未付款'],
  '可营销':['是','否','未知'],'短信许可':['是','否','未知'],'推送许可':['是','否','未知']
};
export function today(now=new Date()){
  return new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,10);
}
export const emptyRow=(columns:string[])=>columns.map(()=>'');
export function ready(d:Draft):Draft{
  const product=d.kind==='winback'&&!d.product.trim()?'本店':d.product.trim();
  if(d.kind!=='launch')return {...d,product};
  // A new creative has no previous delivery. Only an entirely blank set of metrics means untested.
  const rows=d.tables[0].map(row=>row[2]?.trim()&&row.slice(3).every(v=>!v.trim())?[...row.slice(0,3),'0','0','0']:row);
  return {...d,product,tables:[rows]};
}
export const orderProducts=(rows:string[][])=>Array.from(new Set(rows.map(r=>r[3].trim()).filter(Boolean)));

export function blank(kind:Flow,asOf=today()):Draft{
  return {kind,product:kind==='winback'?'本店':'',market:kind==='launch'?'中国':'全部市场',currency:'CNY',asOf,profile:null,tag:'',example:false,
    params:Object.fromEntries(specs[kind].fields.map(([k,,,v])=>[k,v||''])),
    tables:specs[kind].sheets.map(s=>[emptyRow(s.columns)])};
}
export function sample(kind:Flow,asOf=today()):Draft{
  const d=blank(kind,asOf);
  const ago=(days:number)=>new Date(Date.parse(asOf+'T00:00:00Z')-days*86400000).toISOString().slice(0,10);
  d.example=true;
  d.market='美国';d.currency='USD';
  d.product='轻量折叠露营桌';
  if(kind==='launch'){
    Object.assign(d.params,{audience:'周末自驾露营的家庭',selling:'一分钟展开，后备箱也放得下',previous:'8000',recent:'10400'});
    d.tables=[[
      ['TikTok','信息流','一分钟搭好露营桌','20000','1800','160'],
      ['TikTok','信息流','收纳前后对比','15000','900','135'],
      ['自有商城','首页推荐','亲子露营实景','6000','300','36'],
      ['TikTok','短视频','三种使用场景','0','0','0']]];
  }else if(kind==='harvest'){
    Object.assign(d.params,{budget:'3000',cpa:'25',margin:'45'});
    d.tables=[[
      ['TikTok','信息流','展开实测','600','1800','40','3200'],
      ['TikTok','信息流','材质特写','400','800','8','640'],
      ['自有商城','首页推荐','露营套装','200','550','10','800']],[
      ['U001','进入结算',ago(1),'是'],['U002','加购',ago(2),'是'],['U003','已付款',ago(1),'是'],
      ['U004','加购',ago(9),'是'],['U005','进入结算',ago(2),'否']]];
  }else if(kind==='repurchase'){
    d.product='手冲咖啡豆';
    const order=(n:number,u:string,days:number,cost:string,sku=d.product,state='已完成',allow='是')=>['O'+n,u,ago(days),sku,cost,state,allow];
    d.tables=[[order(1,'U001',88,'25'),order(2,'U001',58,'25'),order(3,'U001',28,'25'),
      order(4,'U002',72,'30'),order(5,'U002',42,'30'),order(6,'U002',41,'6','咖啡滤纸'),
      order(7,'U003',8,'20'),order(8,'U003',7,'6','咖啡滤纸'),
      order(9,'U004',2,'25',d.product,'已退款'),order(10,'U005',38,'25',d.product,'已付款','否')]];
  }else{
    d.product='山野生活馆';
    d.tables=[[['U001',ago(92),ago(100),'1580','是','是'],['U002',ago(36),ago(60),'280','否','是'],
      ['U003',ago(5),ago(90),'360','是','否'],['U004',ago(71),'','0','否','未知'],['U005','','','0','是','是']]];
  }
  return d;
}
export function settingsProblem(d:Draft){
  if(!d.product.trim())return d.kind==='winback'?'请填写店铺名称。':d.kind==='repurchase'?'请先导入订单，再选择要分析的商品。':'请填写商品名称。';
  if(!d.market.trim()||!d.asOf||d.asOf>today()||d.asOf<'1900-01-01')return '请填写市场，分析日期不能晚于今天。';
  for(const [k,label] of specs[d.kind].fields){
    const raw=d.params[k]?.trim();
    if(d.kind==='launch'&&(k==='recent'||k==='previous')&&!d.params.previous.trim()&&!d.params.recent.trim())continue;
    if(!raw)return '请填写'+label+'。';
    if(k==='audience'||k==='selling')continue;
    const ranges:Record<string,number[]>={budget:[1,1e8],cpa:[0.01,1e8],margin:[0.01,100],lead:[0,90],coupon:[0,80],window:[1,90],idle:[1,3650],priority:[1,3650]};
    const [min,max]=ranges[k]||[0,1e8];
    if(!(['budget','cpa','margin'].includes(k)?/^\d+(\.\d{1,2})?$/:/^\d+$/).test(raw)||+raw<min||+raw>max)
      return label+'请填 '+min+' 至 '+max+' 之间的'+(['budget','cpa','margin'].includes(k)?'数字，最多两位小数。':'整数。');
  }
  if(d.kind==='winback'&&+d.params.priority<=+d.params.idle)return '重点召回天数须大于开始召回天数。';
  return '';
}
export function dataProblem(d:Draft){
  for(const [i,s] of specs[d.kind].sheets.entries()){
    if(!d.tables[i].some(row=>row.some(v=>v.trim())))return '请上传或填写'+s.name+'。';
    for(const [j,row] of d.tables[i].entries()){
      for(const [m,col] of s.columns.entries()){
        if(!row[m].trim()&&!(d.kind==='winback'&&col.endsWith('日期')))return s.name+'第 '+(j+1)+' 行缺少'+col+'。';
        if(col.endsWith('日期')&&row[m]&&(!/^\d{4}-\d{2}-\d{2}$/.test(row[m])||!Number.isFinite(Date.parse(row[m]))||new Date(row[m]).toISOString().slice(0,10)!==row[m]))return s.name+'第 '+(j+1)+' 行的'+col+'请按 YYYY-MM-DD 填写。';
        if(options[col]&&!options[col].includes(row[m]))return s.name+'第 '+(j+1)+' 行的'+col+'无效。';
      }
    }
  }
  if(d.kind==='repurchase'&&!d.tables[0].some(r=>r[3].trim()===d.product.trim()))return '订单中找不到「'+d.product+'」，请核对商品名称。';
  return '';
}
export function importSheet(doc:CsvDocument,columns:string[]){
  if(doc.records.length>500)throw new Error('每张表最多 500 行，请拆分后导入。');
  const index=columns.map(k=>{
    const hits=doc.headers.flatMap((v,i)=>v.trim().replace('用户 ID','用户ID').replace('会员ID','用户ID')===k?[i]:[]);
    if(hits.length!==1)throw new Error('请按模板保留唯一的「'+k+'」列。');
    return hits[0];
  });
  return doc.records.map(r=>index.map(i=>(r.cells[i]||'').trim().replace(/^'(?=0\d+$|\d{15,}$|[=+@-])/,'') ));
}
export const toCSV=(sheet:Sheet)=>'\ufeff'+csvText([sheet.columns,...sheet.rows],true);
const escape=(v:string)=>v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;');
export function printable({report:r,input:d,created_at}:Result){
  const entries=(list:string[][])=>list.map(([k,v])=>'<p><b>'+escape(k)+'</b>　'+escape(v)+'</p>').join('');
  const row=(values:string[],tag:string)=>'<tr>'+values.map(v=>'<'+tag+'>'+escape(v)+'</'+tag+'>').join('')+'</tr>';
  return '<!DOCTYPE html><html lang="zh-CN"><meta charset="UTF-8"><title>'+escape(r.title)+'</title><style>body{font:15px/1.7 system-ui;margin:3% auto;max-width:1080px;padding:18px;color:#152b41}h2,b{color:#076b60}table{border-collapse:collapse;width:100%;font-size:13px}td,th{border:1px solid #cbd5df;padding:7px;text-align:left;overflow-wrap:anywhere}th{background:#f2f7f7}tr{break-inside:avoid}h2{break-after:avoid}small{color:#4e647a}@page{size:A4 landscape;margin:12mm}</style><body><h1>'+
    escape(d.product)+' · '+escape(r.title)+'</h1><p>'+escape([d.market,d.currency,'分析日 '+d.asOf,d.example?'含示例数据':'自有数据','本地规则测算，尚未执行'].join('　'))+'</p>'+
    entries(r.metrics)+'<h2>行动建议</h2>'+entries(r.actions)+r.tables.map(s=>'<h2>'+escape(s.name)+'</h2>'+(s.rows.length?'<table><thead>'+row(s.columns,'th')+'</thead><tbody>'+s.rows.map(v=>row(v,'td')).join('')+'</tbody></table>':'本次无符合记录')).join('')+
    '<h2>计算依据</h2>'+entries(specs[d.kind].fields.filter(([key])=>d.params[key]).map(([key,label])=>[label,d.params[key]]))+r.notes.map(n=>'<p>'+escape(n)+'</p>').join('')+'<small>生成时间 '+escape(created_at)+'</small></body></html>';
}
