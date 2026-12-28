import type { ReportSource,MetricKey } from './report-model';
export { metricCatalog } from './report-catalog.ts';
export function reportSource(version:1|2,scenario:'standard'|'partial'|'empty'='standard'):ReportSource{
 const rows:Record<MetricKey,(number|null)[]>={sales:[19,21,23,25,0,15,version===1?17:20],price:[2999,2999,2999,2799,2799,2499,version===1?2499:2399],stock:[18,17,15,14,12,10,8],themes:[2,5,3]};
 return {id:`DEMO-REPORT-SOURCE-${version}-${scenario}`,version,scenario,origin:'fictional_fixture',scope:'DEMO-US-POUCH',asOf:version===1?'2026-10-29T08:00:00Z':'2026-10-29T16:00:00Z',window:{start:'2026-10-22T00:00:00Z',end:'2026-10-29T00:00:00Z'},metrics:(Object.keys(rows) as MetricKey[]).map(key=>({key,definition:`${key}-definition-v1`,sourceRef:`https://demo-shop.example/report-sources/${key}/v${version}`,allowed:true,points:rows[key].map((value,i)=>({label:key==='themes'?['便携','拉链','尺寸'][i]:`2026-10-${22+i}`,at:key==='themes'?null:`2026-10-${22+i}T00:00:00Z`,value:scenario==='empty'||scenario==='partial'&&key==='sales'&&i===5?null:value}))}))};
}
