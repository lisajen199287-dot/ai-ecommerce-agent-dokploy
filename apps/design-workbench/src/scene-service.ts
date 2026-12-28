import {localRequest,command,type Page,type Version} from './local-api';
import {verifiedArtifactBytes} from './local-images';
import type {Context} from './integration-service';
import {targetingService,type SavedTarget} from './targeting-service';
import type {ScenarioDelivery,ScenarioEvaluation,ScenarioEvents,ScenarioJob,ScenarioReport,ScenarioRule,ScenarioSetup,ScenarioSummary} from './local-scenarios';
import type {LookSource} from './local-lookalike';
import {sameDefinition} from './local-versioned';
import {definition,sceneName,type Draft,type Event,type Rule,type Row} from './scene-model';

export type Notice=ScenarioDelivery&{scheduled_at?:string};
export type Preview={rule:Rule;value:ScenarioEvaluation;report:Omit<ScenarioReport,'rows'>&{rows:Row[]};events:Event[]};
export type Inventory={setup:ScenarioSetup;sources:LookSource[];targets:SavedTarget[];rules:Rule[];history:ScenarioSummary[];notices:Notice[]};
export function scenarioService({workspace,session}:Context,check:()=>void,status:(text:string)=>void){
  const token=session.token,root='/local/workspaces/'+workspace+'/scenarios',api='/v1/workspaces/'+workspace;
  const targeting=targetingService({workspace,session},check,status);
  async function guard<T>(fn:()=>Promise<T>){
    check();const value=await fn();check();return value;
  }
  const get=<T>(path:string)=>guard(()=>localRequest<T>(path,token));
  const post=<T>(path:string,data:unknown,key?:string)=>guard(()=>command<T>(path,token,data,'POST',key));
  async function all<T>(name:string){
    const items:T[]=[],seen=new Set<string>();
    let cursor:string|null=null;
    do{
      const page:Page<T>=await get<Page<T>>(root+'/'+name+'?limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      items.push(...page.items);
      cursor=page.page.has_more?page.page.next_cursor:null;
      if(cursor&&seen.has(cursor))throw new Error('列表已变化，请重新加载。');
      if(cursor)seen.add(cursor);
    }while(cursor);
    return items;
  }
  async function inventory():Promise<Inventory>{
    const [setup,sources,targets,rules,history,notices]=await Promise.all([
      get<ScenarioSetup>(root+'/setup'),all<LookSource>('sources'),targeting.list(),
      all<ScenarioRule>('rules'),all<ScenarioSummary>('evaluations'),all<Notice>('deliveries')]);
    const guided=rules.filter((r):r is Rule=>'scene' in r.definition);
    const ids=new Set(guided.map(r=>r.scenario_id));
    return {setup,sources,targets,rules:guided,history:history.filter(h=>ids.has(h.scenario_id)),notices};
  }
  async function audience(id:string,source:LookSource){
    const item=await targeting.detail(id);
    const def=item.rule.definition;
    if(!item.rule.current||def.profile_version.id!==source.version.id||def.consumer_namespace!==source.consumer_namespace)throw new Error('定向条件和用户画像不一致，请重新选择。');
    return {audience:'package:'+id,audienceName:item.saved.name,filter:def.rules};
  }
  async function save(d:Draft,source:LookSource,setup:ScenarioSetup,submissions:Map<string,string>,prior?:Rule){
    const def=definition(d);
    def.scene.profile_version=source.version;
    if(d.audience.startsWith('package:')){
      const fresh=await audience(d.audience.slice(8),source);
      if(!sameDefinition(fresh.filter,d.filter))throw new Error('定向条件已变更，请重新选择。');
    }
    if(prior&&sceneName(d)===prior.name&&sameDefinition(prior.definition,def)&&sameDefinition(setup.processing_version,prior.processing_version)&&sameDefinition(setup.usage_policy_ref,prior.usage_policy_ref))return prior;
    const request={scenario_id:prior?.scenario_id??null,expected_version:prior?.version??null,name:sceneName(d),
      definition:def,reason:'根据会员画像和近期行为测试场景广告',processing_version:setup.processing_version,usage_policy_ref:setup.usage_policy_ref};
    // Retries of one draft share a key. Two separate drafts can start with the same template.
    const config=JSON.stringify(request);
    if(!prior&&!submissions.has(config))submissions.set(config,crypto.randomUUID());
    const value=await post<Rule>(root+'/rules',request,prior?undefined:submissions.get(config));
    const current=await get<Rule>(root+'/rules/'+value.version.id);
    if(!current.current)throw new Error('这条场景已有新版，请在「我的场景」里打开最新设置。');
    return current;
  }
  async function open(id:string):Promise<Preview>{
    const value=await get<ScenarioEvaluation>(root+'/evaluations/'+encodeURIComponent(id));
    if(value.version.id!==id||value.request.context_sources.length!==1)throw new Error('请在高级管理中查看该记录。');
    const [rule,batch,bytes]=await Promise.all([
      get<Rule>(root+'/rules/'+value.request.rule_version.id),
      get<ScenarioEvents>(root+'/events/'+value.request.context_sources[0].id),
      guard(()=>verifiedArtifactBytes(workspace,token,value.report))
    ]);
    const report:Preview['report']=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
    const matches=report.rows.filter(r=>r.disposition==='matched');
    if(!rule.definition.scene||rule.version.id!==value.request.rule_version.id||value.matched_count!==matches.length||
      !matches.every(row=>value.targets.some(t=>t.event_key===row.event_key&&sameDefinition(t.identity,row.identity))))throw new Error('预览与推送对象不一致，请重新测试。');
    return {rule,value,report,events:batch.events};
  }
  async function preview(rule:Rule,source:LookSource,events:Event[],setup:ScenarioSetup){
    if(!events.length||events.length>500)throw new Error('请提供 1 至 500 条虚拟行为。');
    const now=new Date().toISOString();
    const batch=await post<ScenarioEvents>(root+'/events',{name:rule.name.slice(0,90)+' · 测试行为',consumer_namespace:source.consumer_namespace,
      stream_id:'scene-workbench',as_of:now,events,declaration:'fictional_local_analysis',usage_policy_ref:setup.usage_policy_ref});
    status('正在核对会员画像、行为时间和推送间隔…');
    let job=await post<ScenarioJob>(api+'/scenarios:evaluate',{rule_version:rule.version,profile_version:source.version,
      context_sources:[batch.version],observed_at:now,calculation_mode:'evaluation',purpose:'analytics',
      usage_policy_ref:setup.usage_policy_ref,receiver_version:setup.receiver_version});
    const path=api+'/jobs/'+job.id,until=Date.now()+90000;
    while(['queued','running'].includes(job.state)){
      if(Date.now()>until)throw new Error('仍在处理，请稍后在「测试记录」中查看。');
      await new Promise(resolve=>setTimeout(resolve,370));
      job=await get<ScenarioJob>(path);
    }
    if(job.state!=='succeeded')throw new Error(job.problems[0]?.detail||'本次测试未完成，请核对场景设置。');
    const receipt=await get<{data:{evaluation_version:Version}}>(path+'/result');
    if(!job.output_version||receipt.data.evaluation_version.id!==job.output_version.id)throw new Error('未取得本次测试的结果，请刷新记录。');
    return open(job.output_version.id);
  }
  async function send(value:ScenarioEvaluation){
    if(!value.transport_capability.available||value.transport_capability.channel!=='local_receiver'||!value.targets.length)throw new Error('暂无可测试的对象或本机收件箱未启动。');
    return (await post<{items:Notice[]}>(root+'/dispatches',{evaluation_version:value.version,payload_sha256:value.payload_sha256,confirmed:true})).items;
  }
  async function control(item:Notice,action:'cancel'|'query'){
    await post(root+'/deliveries/'+item.id+':control',{expected_revision:item.revision,action});
    return all<Notice>('deliveries');
  }
  return {inventory,audience,profile:targeting.profile,save,preview,open,send,control,notices:()=>all<Notice>('deliveries')};
}
export type SceneService=ReturnType<typeof scenarioService>;

