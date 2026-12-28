import type { BudgetInput, BudgetUnit, BidRequest } from './budget-model';
import type { BudgetState } from './budget-state';
export function budgetInputFixture(version:1|2,scenario:BudgetState['sourceScenario']='valid'):BudgetInput{
 const unit=(id:string,name:string,currentMinor:number,spendMinor:number|null,conversions:number|null,revenueMinor:number|null,patch:Partial<BudgetUnit>={}):BudgetUnit=>({id,name,accountId:'DEMO-ADS-ACCOUNT',currency:'USD',budgetKind:'planning_share',currentMinor,spendMinor,conversions,revenueMinor,enabled:true,planningAllowed:true,...patch});
 const units=[unit('DEMO-A','新客探索',5000,10000,20,60000),unit('DEMO-B','回访人群',3000,5000,15,40000,{planningAllowed:version===1}),unit('DEMO-C','新广告组',1000,null,null,null),unit('DEMO-D','暂停活动',0,8000,0,0,{enabled:false}),unit('DEMO-E','人工保留',1000,10000,5,10000)];
 units.push(structuredClone(units[0]));
 if(scenario==='conflict')units.push({...units[1],currentMinor:4500});
 if(scenario==='mixed')units[1]={...units[1],currency:'EUR'};
 return{id:`budget-fictional-${scenario}`,version,namespace:'demo-budget',origin:'fictional_fixture',accountId:'DEMO-ADS-ACCOUNT',currency:'USD',start:'2026-10-01T00:00:00+08:00',end:'2026-10-30T00:00:00+08:00',asOf:'2026-10-30T02:00:00+08:00',units:scenario==='empty'?[]:units};
}
export function bidRequestFixtures():BidRequest[]{
 const base:BidRequest={id:'DEMO-R1',impressionId:'DEMO-I1',instance:'demo-exchange',origin:'fictional_replay',receivedAt:'2026-10-30T02:00:00+08:00',currency:'USD',floorMicros:500000,tmaxMs:100,pCTRppm:20000,pCVRppm:50000,advertisingAllowed:true,remainingMinor:10};
 return [base,{...base,id:'DEMO-R2',impressionId:'DEMO-I2',floorMicros:12000000},{...base,id:'DEMO-R3',impressionId:'DEMO-I3',pCTRppm:null},{...base,id:'DEMO-R4',impressionId:'DEMO-I4',advertisingAllowed:null},{...base,id:'DEMO-R5',impressionId:'DEMO-I5',tmaxMs:50},{...base,id:'DEMO-R6',impressionId:'DEMO-I6',currency:'EUR'},{...base,id:'DEMO-R7',impressionId:'DEMO-I7',tmaxMs:null},{...base,id:'DEMO-R8',impressionId:'DEMO-I8',remainingMinor:0},{...base,id:'DEMO-R9',impressionId:'DEMO-I9',pCTRppm:0}];
}
