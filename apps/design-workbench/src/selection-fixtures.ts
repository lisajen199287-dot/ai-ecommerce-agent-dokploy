import type { SelectionSource, SelectionPain } from './selection-state.ts';
export function selectionSource(version: 1 | 2, scenario: 'standard' | 'partial' | 'empty' = 'standard'): SelectionSource {
 const start='2026-10-22T00:00:00Z',end='2026-10-29T00:00:00Z',asOf=version===1?'2026-10-29T18:00:00Z':'2026-10-29T20:00:00Z';
 const base={category:'outdoor',country:'US',start,end,previousStart:'2026-10-15T00:00:00Z',previousEnd:start,currency:'USD'};
 const pain=(id:string,problem:string,quote:string):SelectionPain=>({id,niche:'compact-table',category:'outdoor',country:'US',problem,quote,location:'虚构原资料第1段',observedAt:'2026-10-28T12:00:00Z',sourceRef:'https://selection.example/research/'+id});
 const s:SelectionSource={id:`DEMO-SELECTION-${version}-${scenario}`,version,scope:'DEMO-US-OUTDOOR',country:'US',category:'outdoor',start,end,asOf,demandUnit:'search_observations',supplyUnit:'listing_observations',niches:[
 {...base,id:'compact-table',name:'轻量营地桌',search:version===1?1200:1400,previous:1000,listings:40,leadDays:12,landedCents:2400},
 {...base,id:'daypack',name:'日用徒步包',search:600,previous:800,listings:100,leadDays:20,landedCents:1850},
 {...base,id:'camp-lamp',name:'营地照明',search:0,previous:0,listings:0,leadDays:null,landedCents:null}],
 pains:[pain('PAIN-PACK','packing','收纳后仍然占用较大车内空间。'),pain('PAIN-STABLE','stability','在不平整地面上需要重新核对稳定性。')],
 cases:[{...pain('CASE-PACK','packing','某虚构研发案例使用可拆桌腿收纳结构。'),direction:'可拆桌腿与独立收纳袋，先验证装配时间和包装尺寸'}, { ...pain('CASE-STABLE','stability','某虚构案例使用可调脚垫作为设计尝试。'),direction:'可调脚垫作为稳定性假设，先验证承重和不平地面测试'}, {...pain('CASE-OTHER','packing','家用橱柜的可拆结构案例。'),category:'home',direction:'家用橱柜结构'}]};
 if(scenario==='partial'){s.niches[0].leadDays=null;s.niches[1].search=null;s.cases=s.cases.filter(c=>c.problem!=='stability');}
 if(scenario==='empty'){s.niches=[];s.pains=[];s.cases=[];}
 return s;
}
