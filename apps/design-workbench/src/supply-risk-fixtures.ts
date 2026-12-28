import type { RiskNews,RiskSource,SupplyRiskState } from './supply-risk-state.ts';
export function supplyRiskSource(version:1|2,scenario:SupplyRiskState['scenario']='standard'):RiskSource{
 const item=(id:string,incidentId:string,revision:number,hour:number,change:Partial<RiskNews>={}):RiskNews=>({id,incidentId,revision,provider:'DEMO-NEWS-PROVIDER',title:'虚构西岸港口节点作业提示',quote:'本段为独立虚构资讯：西岸节点存在待核对作业延误。',sourceRef:`https://risk-news.example/notices/${id}/${revision}`,location:'虚构资讯第1段',destination:'US',route:'CN-US-WEST',kind:'port',severity:'high',condition:'active',publishedAt:`2026-10-28T${String(hour).padStart(2,'0')}:00:00Z`,collectedAt:`2026-10-28T${String(hour).padStart(2,'0')}:10:00Z`,impactStart:'2026-10-29T06:00:00Z',...change});
 const first=item('PORT-NOTICE','INCIDENT-PORT-1',1,10),other=item('WEATHER-EAST','INCIDENT-WEATHER-2',1,11,{title:'虚构东岸天气提示',route:'CN-US-EAST',kind:'weather',severity:'medium'}),low=item('PORT-LOW','INCIDENT-LOW-3',1,12,{severity:'low'}),unknown=item('PORT-UNKNOWN','INCIDENT-UNKNOWN-4',1,13,{severity:null,condition:'unknown',title:'虚构影响程度待核验资讯'}),future=item('FUTURE','INCIDENT-FUTURE',1,14,{collectedAt:'2026-10-30T00:00:00Z'});
 const news:RiskNews[]=[first,structuredClone(first),other,low,unknown,future];
 if(version===2||scenario==='reopened'){news.push(item('PORT-NOTICE','INCIDENT-PORT-1',2,18,{title:'虚构西岸节点进展',quote:'本段为独立虚构后续资讯：作业延误仍需继续核对。'}),item('PORT-NOTICE','INCIDENT-PORT-1',3,22,{title:'虚构西岸节点解除提示',quote:'本段为独立虚构解除资讯：原事故作业限制已明确解除。',condition:'cleared',severity:null}));}
 if(scenario==='missing')news.push(item('PORT-NOTICE','INCIDENT-PORT-1',5,23,{condition:'unknown',severity:null,title:'虚构西岸状态待核验',quote:'本段为独立虚构资讯：当前风险状态未知，不能确认已解除。'}));
 if(scenario==='reopened')news.push(item('PORT-NOTICE','INCIDENT-PORT-1',4,23,{title:'虚构西岸节点再次受限',quote:'本段为独立虚构后续资讯：同一事故再次出现作业限制。'}));
 if(scenario==='conflict')news.push({...first,quote:'同一资讯修订的冲突正文，须整组隔离。'});
 return{id:`DEMO-RISK-SOURCE-${version}-${scenario}`,version,scope:'DEMO-LOGISTICS-US',start:'2026-10-28T00:00:00Z',end:'2026-10-29T00:00:00Z',asOf:version===1?'2026-10-29T16:00:00Z':'2026-10-29T20:00:00Z',origin:'fictional_news_fixture',news:scenario==='empty'?[]:news};
}
