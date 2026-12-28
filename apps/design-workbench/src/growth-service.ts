import {command,localRequest,type Page,type Version} from './local-api';
import type {Context} from './integration-service';
import {verifiedArtifactBytes,type Artifact} from './local-images';
import {seedMappingDefinition,type SeedSetup,type SeedBase,type SeedMapping,type SeedSummary,type SeedCollection,type SeedJob} from './local-seeds';
import type {LookAlgorithm,LookFeature,LookJob,LookReport,LookResult,LookSetup,LookSource,LookSummary} from './local-lookalike';
import {targetingService,type SavedTarget} from './targeting-service';
import {compatible,sameUsers,csvText,selectedRows,type Choice} from './growth-model';

export type Catalog={sources:LookSource[];targets:SavedTarget[];bases:SeedBase[];results:LookSummary[]};
export type Result={result:LookResult;report:LookReport;libraryId:string};
export function downloadFile(name:string,body:BlobPart,media='text/csv;charset=utf-8'){
  const url=URL.createObjectURL(new Blob([body],{type:media}));
  const a=document.createElement('a');
  a.href=url;a.download=name;a.click();
  setTimeout(()=>URL.revokeObjectURL(url),2000);
}
export function growthService(ctx:Context,check:()=>void,status:(s:string)=>void){
  const {session:{token},workspace}=ctx;
  const local='/local/workspaces/'+workspace,base='/v1/workspaces/'+workspace;
  const seeds=local+'/seeds',looks=local+'/lookalikes';
  const target=targetingService(ctx,check,status);
  async function guard<T>(fn:()=>Promise<T>){
    check();
    const value=await fn();
    check();
    return value;
  }
  const get=<T>(path:string)=>guard(()=>localRequest<T>(path,token));
  const post=<T>(path:string,value:unknown)=>guard(()=>command<T>(path,token,value));
  async function all<T>(path:string){
    let cursor:string|null=null;
    const seen=new Set<string>(),items:T[]=[];
    do{
      const page:Page<T>=await get<Page<T>>(path+'?limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      items.push(...page.items);
      cursor=page.page.has_more?page.page.next_cursor:null;
      if(cursor&&seen.has(cursor))throw new Error('读取列表失败，请刷新后重试。');
      if(cursor)seen.add(cursor);
    }while(cursor);
    return items;
  }
  async function catalog():Promise<Catalog>{
    const [sources,targets,bases,results]=await Promise.all([
      all<LookSource>(looks+'/sources'),target.list(),all<SeedBase>(seeds+'/knowledge-bases'),all<LookSummary>(looks+'/results')
    ]);
    return {sources,targets:targets.filter(i=>i.outputs.csv||i.outputs.json),bases,results};
  }
  async function fromTarget(item:SavedTarget){
    const id=item.outputs.csv||item.outputs.json;
    if(!id)throw new Error('请先到核心受众定向生成可导出的名单。');
    await target.detail(item.version.id);
    const pkg=await target.output(id,item.version);
    if(pkg.profile_snapshot.id!==item.profile_id||!pkg.eligible||pkg.members.length!==pkg.eligible)
      throw new Error('这份定向包没有可用名单，请回到核心受众定向核对导出权限。');
    return pkg.members.map(m=>m.identity);
  }
  async function finish(job:SeedJob|LookJob,key:'seed_version'|'expansion_version'){
    const path=base+'/jobs/'+job.id;
    const end=Date.now()+90000;
    while(job.state==='queued'||job.state==='running'){
      if(Date.now()>end)throw new Error('任务仍在处理，请稍后刷新种子库或扩展记录。');
      await new Promise(resolve=>setTimeout(resolve,400));
      job=await get<SeedJob|LookJob>(path);
    }
    if(job.state!=='succeeded')throw new Error(job.problems?.[0]?.detail||'任务未完成，请检查名单和画像后重试。');
    const receipt=await get<{data:Record<typeof key,Version>}>(path+'/result');
    const id=receipt.data[key]?.id;
    if(!id||job.output_version?.id!==id)throw new Error('结果与本次任务不一致，请刷新后查看。');
    return id;
  }
  async function save(source:LookSource,matched:string[][],name:string,existing?:SeedBase){
    const keys=source.identity_fields;
    if(!matched.length||matched.length>500||!name.trim()||existing&&!sameUsers(source,existing))throw new Error('请检查种子库和已匹配的名单。');
    status('正在将匹配到的用户 ID 保存到种子库…');
    const setup=await get<SeedSetup>(seeds+'/setup');
    const definition=seedMappingDefinition(keys.map(key=>({source:key,target:key})));
    const mapping=await post<{definition:SeedMapping}>(base+'/business-policies',{name:'种子用户标识',purpose:'analytics',definition});
    const library=existing||await post<SeedBase>(seeds+'/knowledge-bases',{name:name.trim(),consumer_namespace:source.consumer_namespace,identity_fields:keys,usage_policy_ref:setup.usage_policy_ref});
    const form=new FormData();
    form.append('purpose','seed');
    form.append('file',new Blob([csvText([keys,...matched])],{type:'text/csv'}),'seed-identifiers.csv');
    const file=await guard(()=>localRequest<Artifact>(base+'/artifacts',token,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()},body:form}));
    const job=await post<SeedJob>(base+'/seed-imports',{file,knowledge_base_version:library.version,mapping_version:mapping.definition.version,
      usage_policy_ref:setup.usage_policy_ref,processing_version:setup.processing_version,calculation_mode:'evaluation',purpose:'analytics'});
    const id=await finish(job,'seed_version');
    const seed=await get<SeedCollection>(seeds+'/versions/'+id);
    if(seed.job_id!==job.id||seed.valid!==matched.length||seed.rejected||seed.duplicates)throw new Error('入库数量与预览不一致，请核对种子库。');
    return {library,seed};
  }
  async function open(id:string):Promise<Result>{
    const result=await get<LookResult>(looks+'/results/'+id);
    const bytes=await guard(()=>verifiedArtifactBytes(workspace,token,result.validation_artifact));
    const report:LookReport=JSON.parse(new TextDecoder('utf-8',{fatal:true}).decode(bytes));
    if(result.version.id!==id||result.selected_count!==selectedRows(report).length)throw new Error('名单与结果不一致，请刷新记录。');
    const original=await get<SeedCollection>(seeds+'/versions/'+result.seed_version.id);
    return {result,report,libraryId:original.knowledge_base_version.id};
  }
  async function expand(seed:SeedCollection,source:LookSource,pool:LookSource,choices:Choice[],threshold:number,maximum:number){
    if(!compatible(source,pool)||!sameUsers(source,seed))throw new Error('请选择使用同一套用户 ID 的画像。');
    const features=choices.filter(f=>f.enabled).map(({field_id,weight,range_min,range_max})=>({field_id,weight,range_min,range_max}));
    if(!features.length||features.length>20||!Number.isInteger(threshold)||threshold<1||threshold>100||!Number.isInteger(maximum)||maximum<1||maximum>500)throw new Error('请选择 1 至 20 个比较项，检查相似度和人数。');
    const setup=await get<LookSetup>(looks+'/setup');
    const feature=await post<LookFeature>(looks+'/features',{name:'自有会员 · '+choices.filter(c=>c.enabled).map(c=>c.label).join('、').slice(0,65),
      seed_profile_version:source.version,candidate_pool:pool.version,features});
    const algorithm=await post<LookAlgorithm>(looks+'/algorithms',{name:'相似度至少 '+threshold+'%',minimum_similarity:String(threshold/100),minimum_coverage:'0.5',processing_version:setup.processing_version});
    status('正在逐一比较用户，排除种子并按相似度排名…');
    const job=await post<LookJob>(base+'/lookalikes:expand',{seed_version:seed.version,candidate_pool:feature.candidate_pool,feature_version:feature.version,
      algorithm_version:algorithm.version,maximum_count:maximum,exclude_seed:true,usage_policy_ref:setup.usage_policy_ref,calculation_mode:'evaluation',purpose:'analytics'});
    return open(await finish(job,'expansion_version'));
  }
  async function download(result:LookResult){
    const bytes=await guard(()=>verifiedArtifactBytes(workspace,token,result.artifact));
    downloadFile('自有数据-相似人群分析包.json',bytes,result.artifact.media_type);
  }
  async function batch(source:LookSource){
    const data=await target.profile(source.version.id);
    if(!data.current)throw new Error('这批画像的标签已更新，请选用最新画像。');
    return data.people;
  }
  return {catalog,fromTarget,save,open,expand,batch,download,
    imports:(library:SeedBase)=>all<SeedSummary>(seeds+'/knowledge-bases/'+library.version.id+'/imports'),
    seed:(id:string)=>get<SeedCollection>(seeds+'/versions/'+id)};
}
export type Growth=ReturnType<typeof growthService>;

