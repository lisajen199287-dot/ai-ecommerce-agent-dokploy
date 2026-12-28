import type { SalesSource } from './forecast-model';
export function salesFixture(version:1|2=1,scenario:'valid'|'missing'|'conflict'|'empty'='valid'):SalesSource{
 const points:SalesSource['points']=[];let day=Date.parse('2026-06-01T00:00:00Z');const end=Date.parse('2026-10-29T00:00:00Z');let i=0;for(;day<end;day+=86400000,i++){const date=new Date(day).toISOString().slice(0,10);points.push({date,units:date==='2026-10-26'?0:10+i%7*2+(i>=140?3:0),analysisAllowed:version===2&&date==='2026-10-28'?false:true});}
 points.push({...points[10]});if(scenario==='missing')points.find(p=>p.date==='2026-10-27')!.units=null;if(scenario==='conflict')points.push({...points.at(-10)!,units:999});
 return {id:'sales-fictional-'+scenario,version,origin:'fictional_fixture',account:'DEMO-STORE',category:'虚构旅行收纳',market:'DEMO-US',timeZone:'UTC',start:'2026-06-01',end:'2026-10-29',asOf:'2026-10-30T02:00:00+08:00',points:scenario==='empty'?[]:points};
}
export function ugcFixtureText(){const rows=[
{id:'U01',namespace:'demo-ugc',createdAt:'2026-10-16T10:00:00Z',text:'A quiet zipper matters when I pack at night.',analysisAllowed:true},
{id:'U02',namespace:'demo-ugc',createdAt:'2026-10-18T10:00:00Z',text:'I like 轻量收纳 for small bags.',analysisAllowed:true},
{id:'U03',namespace:'demo-ugc',createdAt:'2026-10-21T10:00:00Z',text:'A simple travel pouch.',analysisAllowed:true},
{id:'U04',namespace:'demo-ugc',createdAt:'2026-10-22T00:00:00Z',text:'Modular packing makes travel easier. Modular packing for me.',analysisAllowed:true},
{id:'U05',namespace:'demo-ugc',createdAt:'2026-10-23T10:00:00Z',text:'I want modular packing and a quiet zipper.',analysisAllowed:true},
{id:'U06',namespace:'demo-ugc',createdAt:'2026-10-25T10:00:00Z',text:'轻量收纳 fits my everyday bag.',analysisAllowed:true},
{id:'U07',namespace:'demo-ugc',createdAt:'2026-10-26T10:00:00Z',text:'Modular packing plus 轻量收纳 is my wish.',analysisAllowed:true},
{id:'U08',namespace:'demo-ugc',createdAt:'2026-10-29T00:00:00Z',text:'modular packing after the window.',analysisAllowed:true},
{id:'U09',namespace:'demo-ugc',createdAt:'2026-10-24T10:00:00Z',text:'modular packing but purpose is unknown.',analysisAllowed:null},
{id:'U10',namespace:'demo-ugc',createdAt:null,text:'modular packing without a date.',analysisAllowed:true},
{id:'U11',namespace:'demo-ugc',createdAt:'2026-10-24T10:00:00Z',text:'modular packing conflict A',analysisAllowed:true},
{id:'U11',namespace:'demo-ugc',createdAt:'2026-10-24T10:00:00Z',text:'modular packing conflict B',analysisAllowed:true}
];rows.push({...rows[3]});return JSON.stringify(rows,null,2);}
