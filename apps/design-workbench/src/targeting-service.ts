import type {Context} from './integration-service';
import {command,localRequest,type Job,type Version} from './local-api';
import {type AudienceDefinitionRead,type AudiencePreview,supportsObservedProfile} from './local-audiences';
import {type PackageValue,type PackageSetup,packageInput,packageIdentityKey,packagePermissionInput} from './local-packages';
import {currentLibrary,memberService} from './member-service';
import {customers} from './member-model';
import type {RuleSet} from './local-conditions';
import type {TargetSource} from './targeting-model';
import {verifiedArtifactBytes} from './local-images';

export type OutputFormat='csv'|'json';
export type SavedTarget={name:string;version:Version;profile_id:string;profile_name:string;created_at:string;matched:number|null;outputs:Partial<Record<OutputFormat,string>>};
export type TargetDetail={saved:SavedTarget;rule:AudienceDefinitionRead};
const evaluation={purpose:'analytics',calculation_mode:'evaluation'} as const;
export const apiPath=(workspace:string,id:string)=>'/v1/workspaces/'+encodeURIComponent(workspace)+'/audience-packages/'+encodeURIComponent(id);
export function targetingService(ctx:Context,check:()=>void,status:(s:string)=>void){
  const {session:{token},workspace}=ctx;
  const local='/local/workspaces/'+workspace,base='/v1/workspaces/'+workspace;
  const members=memberService(ctx,check,status);
  async function read<T>(path:string){
    check();
    const value=await localRequest<T>(path,token);
    check();
    return value;
  }
  async function write<T>(path:string,data:unknown,method:'PUT'|'POST'='POST',key?:string){
    check();
    const value=await command<T>(path,token,data,method,key);
    check();
    return value;
  }
  async function profile(id:string):Promise<TargetSource>{
    const snapshot=await members.header(id);
    if(snapshot.kind!=='profile'||snapshot.base_kind!=='consumer'||snapshot.state==='quarantined')throw new Error('请重新选择一批用户画像。');
    if(snapshot.accepted_count.value>500)throw new Error('每次最多支持 500 人，请先分批生成画像。');
    const [q,rows,identity]=await Promise.all([
      read<{algorithm:string;processed_at:string;tag_knowledge_version?:Version}>(base+'/artifacts/'+snapshot.quality_artifact.version.id+'/content'),
      members.records(id),read<{identity_fields:string[]}>(local+'/datasets/'+encodeURIComponent(id)+'/identity?purpose=analytics')]);
    if(!supportsObservedProfile(q.algorithm))throw new Error('请使用用户画像建模中已生成的画像。');
    const keys=identity.identity_fields;
    const library=q.tag_knowledge_version?await members.library(q.tag_knowledge_version.id):null;
    const fields=snapshot.fields;
    const tags=fields.filter(f=>f.type==='boolean'&&(library?library.knowledge.catalogue.some(t=>t.field_id===f.id):f.id.startsWith('tag:')));
    const people=customers({snapshot,rows,keys});
    for(const person of people){
      person.matches=tags.filter(t=>person.values[t.id]==='true').map(t=>t.label);
      person.pending=tags.filter(t=>person.values[t.id]==null).map(t=>t.label);
    }
    return {snapshot,keys,fields,tags,people,when:q.processed_at,knowledge:q.tag_knowledge_version,current:!library||currentLibrary(library)};
  }
  async function setup(id:string){
    try{return await read<PackageSetup>(local+'/audience-packages/setup?profile='+encodeURIComponent(id));}
    catch(error){
      if((error as {status:number}).status===403)return null;
      throw error;
    }
  }
  const list=async()=> (await read<{items:SavedTarget[]}>(local+'/audience-packages/saved')).items;
  async function detail(version:string):Promise<TargetDetail>{
    const [items,rule]=await Promise.all([list(),read<AudienceDefinitionRead>(local+'/audiences/versions/'+encodeURIComponent(version)+'?purpose=analytics')]);
    const saved=items.find(item=>item.version.id===version);
    if(!saved||!rule.current)throw new Error('此定向包已有新版，请在「我的定向包」打开最新记录。');
    return {rule,saved};
  }
  async function save(id:string,name:string,source:TargetSource,rules:RuleSet){
    status('正在保存筛选条件…');
    return (await write<{audience_version:Version}>(base+'/audiences/'+id+'/versions',{
      name:name.trim(),rules,profile_version:source.snapshot.version,expected_version:null,...evaluation
    },'PUT')).audience_version;
  }
  async function verify(version:Version,source:TargetSource,expected:string[],unknown:number){
    status('正在逐人核对筛选结果…');
    const {data}=await write<{data:AudiencePreview}>(base+'/audiences:preview',{...evaluation,audience_version:version});
    const rows=await members.records(data.preview_snapshot.id);
    const ids=customers({snapshot:source.snapshot,rows,keys:source.keys}).map(p=>JSON.stringify(source.keys.map(k=>p.values[k])));
    if(data.matched.value!==expected.length||data.unknown.value!==unknown||JSON.stringify(ids.sort())!==JSON.stringify([...expected].sort()))
      throw new Error('后台名单和预览有差异，已停止导出。请在高级工具中核对资料和条件。');
  }
  async function permitDemo(before:PackageSetup){
    if(!before.fixture_only||before.scope!=='local_synthetic_fixture_only'||before.permission?.decisions.some(d=>d.state!=='allow'))
      throw new Error('请先核对用户的导出权限。');
    status('正在核对内置样例的导出范围…');
    const decisions=Object.fromEntries(before.identities.map(identity=>[packageIdentityKey(identity),'allow' as const]));
    const payload=packagePermissionInput(before,decisions,new Date(Date.now()+86400000).toISOString());
    return write<{permission_version:Version}>(base+'/audience-package-permissions',payload);
  }
  async function output(id:string,version:Version){
    const pkg=await read<PackageValue>(apiPath(workspace,id));
    if(pkg.audience_version.id!==version.id||pkg.version.id!==id)throw new Error('文件与定向包不匹配，请重新打开。');
    return pkg;
  }
  async function prepare(version:Version,profileId:string,fmt:OutputFormat,permission:Version,priorId?:string){
    status('正在核对导出权限…');
    const info=await setup(profileId);
    if(!info||info.permission?.version.id!==permission.id)throw new Error('导出权限已变化，请重新打开定向包。');
    const payload=packageInput(info,version.id,fmt);
    if(priorId){
      try{
        const previous=await output(priorId,version);
        if(previous.format===fmt&&previous.permission_version.id===permission.id)return previous;
      }catch(e){if((e as {status?:number}).status!==409)throw e;}
    }
    status('正在生成 '+fmt.toUpperCase()+' 定向包…');
    const key='target-'+version.id+'-'+permission.id+'-'+fmt;
    let job=await write<Job>(base+'/audience-packages',payload,'POST',key);
    const path=base+'/jobs/'+job.id;
    for(let i=0;i<150;i++){
      if(job.state==='succeeded'){
        const result=await read<{data:{package_version:Version}}>(path+'/result');
        return output(result.data.package_version.id,version);
      }
      if(['failed','cancelled','canceled'].includes(job.state))throw new Error(job.problems?.[0]?.detail||'文件生成失败，请检查导出权限或改用 JSON。');
      await new Promise(resolve=>setTimeout(resolve,400));
      job=await read<Job>(path);
    }
    throw new Error('定向包仍在生成，请稍后到「我的定向包」查看。');
  }
  async function download(pkg:PackageValue,name:string){
    const bytes=await verifiedArtifactBytes(workspace,token,pkg.artifact);
    check();
    const url=URL.createObjectURL(new Blob([bytes],{type:pkg.artifact.media_type}));
    const link=document.createElement('a');
    link.href=url;
    link.download=(pkg.fixture_only?'测试-':'')+name.replace(/[\\/:*?"<>|]/g,'_').slice(0,80)+'.'+pkg.format;
    document.body.appendChild(link);link.click();link.remove();
    window.setTimeout(()=>URL.revokeObjectURL(url),30000);
  }
  return {batches:(cursor='')=>members.batches('history',cursor),profile,setup,list,detail,save,verify,permitDemo,output,prepare,download};
}
export type TargetingService=ReturnType<typeof targetingService>;
