import type { ScenarioInput, ScenarioEvent } from './scenario-model';
export function scenarioInputFixture(version:1|2):ScenarioInput {
  const event=(id:string,personId:string,minute:string)=>({instance:'demo-storefront',id,personId,at:`2026-10-29T16:${minute}:00Z`,country:'US',context:'product_view' as const,productId:'camp-table'});
  const events:ScenarioEvent[]=[event('E01','DEMO-U01','00'),event('E02','DEMO-U02','05'),event('E03','DEMO-U03','06'),{...event('E04','DEMO-U04','07'),productId:'storage-bag'},event('E05','DEMO-U05','08'),{...event('E06','DEMO-U06','09'),at:null,country:null,context:null},event('E07','DEMO-U07','10'),{...event('E08','DEMO-U08','11'),context:'offer_question' as const},event('E09','DEMO-U01','15'),event('E10','DEMO-NOT-IN-PROFILES','16'),event('CONFLICT','DEMO-U02','17'),{...event('CONFLICT','DEMO-U02','17'),country:'CA'},{...event('E11','DEMO-U02','18'),at:null}];
  events.push(structuredClone(events[0]));
  if(version===2){events[0]={...events[0],context:'offer_question'};events[events.length-1]=structuredClone(events[0]);}
  return structuredClone({id:`scenario-input-${version}`,version,namespace:'demo-consumers',asOf:version===1?'2026-10-30T02:00:00+08:00':'2026-10-30T02:30:00+08:00',origin:'fictional_fixture',events});
}
