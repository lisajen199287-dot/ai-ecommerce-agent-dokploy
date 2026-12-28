import {command,localRequest,type DataRecord,type Page,type Snapshot,type Summary,type Job,type Version} from './local-api';
import type {Context,HistoryItem} from './integration-service';
import type {ProfileInput,ProfilePlan,ProfileQuality,ProfileSchedule} from './local-profiles';
import type {TagKnowledge,TagRetrieval} from './local-tag-knowledge';
import {customers,sourceName,type MemberRule,type CustomerData} from './member-model';

type Header=Snapshot & {input_versions:Version[];provenance:{as_of:string}};
type Quality=ProfileQuality & {tag_knowledge_version?:Version};
const evaluation={purpose:'analytics',calculation_mode:'evaluation'} as const;
export const rulesOf=(value:TagKnowledge):MemberRule[]=>value.knowledge.catalogue.map(({label,key,conditions})=>({key,label,conditions:conditions as MemberRule['conditions']}));
export const currentLibrary=(value:TagKnowledge)=>!value.head.archived && value.head.current_version.id===value.knowledge.version.id;
export function memberService({session:{token},workspace}:Context,check:()=>void,status:(message:string)=>void){
  const base='/v1/workspaces/'+workspace,local='/local/workspaces/'+workspace;
  const kb=local+'/tag-knowledge',plans=local+'/profiles/plans';
  async function read<T>(path:string){
    check();
    const data=await localRequest<T>(path,token);
    check();
    return data;
  }
  async function save<T>(path:string,payload:unknown,method:'POST'|'PUT'='POST',key?:string){
    check();
    const data=await command<T>(path,token,payload,method,key);
    check();
    return data;
  }
  async function header(id:string){
    return (await read<{snapshot:Header}>(base+'/datasets/'+encodeURIComponent(id)+'?purpose=analytics')).snapshot;
  }
  async function batches(kind:'sources'|'history',cursor=''):Promise<Page<HistoryItem>>{
    const page=await read<Page<Summary>>(local+(kind==='sources'?'/tags':'/audiences')+'/sources?purpose=analytics&limit=10'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
    const items=await Promise.all(page.items.map(async item=>({...item,asOf:(await header(item.version.id)).provenance.as_of})));
    return {...page,items};
  }
  async function records(id:string){
    const rows:DataRecord[]=[];
    let cursor:string|null=null;
    do {
      const page:Page<DataRecord>=await read<Page<DataRecord>>(base+'/datasets/'+encodeURIComponent(id)+'/records?purpose=analytics&limit=100'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      rows.push(...page.items);
      cursor=page.page.next_cursor;
    }while(cursor);
    return rows;
  }
  async function source(id:string):Promise<CustomerData>{
    const snapshot=await header(id);
    if(snapshot.kind!=='standardized'||snapshot.base_kind!=='consumer'||snapshot.state==='quarantined')throw new Error('请选择多维数据整合中已处理好的用户资料。');
    if(snapshot.accepted_count.value>500)throw new Error('本地测试每次最多生成 500 人的画像，请分批导入。');
    const [identity,rows]=await Promise.all([read<{identity_fields:string[]}>(local+'/datasets/'+encodeURIComponent(id)+'/identity?purpose=analytics'),records(id)]);
    return {snapshot,rows,keys:identity.identity_fields};
  }
  async function wait(job:Job){
    const path=base+'/jobs/'+job.id;
    for(let i=0;i<240;i++){
      if(job.state==='succeeded')return (await read<{data:{tag_snapshot?:Version;profile_snapshot?:Version}}>(path+'/result')).data;
      if(['failed','cancelled','canceled'].includes(job.state))throw new Error(job.problems?.[0]?.detail||'这次处理未完成，请检查所选资料和标签条件。');
      await new Promise(resolve=>setTimeout(resolve,400));
      job=await read<Job>(path);
    }
    throw new Error('处理时间较长，请稍后到画像记录查看结果。');
  }
  async function policy(name:string,definition:object){
    const data=await save<{definition:{version:Version}}>(base+'/business-policies',{name:name.slice(0,100),purpose:'analytics',definition});
    return data.definition.version;
  }
  const library=(id:string)=>read<TagKnowledge>(kb+'/versions/'+encodeURIComponent(id));
  async function publish(data:CustomerData,rules:MemberRule[],id:string,previous?:TagKnowledge){
    const name=sourceName(data.snapshot.name).slice(0,80)+' · 会员标签';
    status('正在按所选条件给用户打标签…');
    const tag_rule_version=await policy(name,{kind:'tagging',tags:rules,unknown_behavior:'retain_unknown'});
    const tags=await wait(await save<Job>(base+'/profiles/tags:calculate',{profile_input_versions:[data.snapshot.version],tag_rule_version,...evaluation}));
    if(!tags.tag_snapshot)throw new Error('未能读取标签，请检查用户资料。');
    status('正在将用户资料和标签保存到标签知识库…');
    return save<TagKnowledge>(kb+'/'+(previous?.head.id||id)+'/versions',{
      name:previous?.knowledge.name||name,description:previous?.knowledge.description||'根据用户资料和所选条件生成的业务标签',
      snapshot_version:tags.tag_snapshot,expected_version:previous?.knowledge.version||null,...evaluation,confirmed_public_or_fictional:true
    },'PUT');
  }
  async function generate(value:TagKnowledge){
    status('正在根据标签知识库生成每位用户的画像…');
    const k=value.knowledge,tagged=await header(k.snapshot_version.id);
    const profile_rule_version=await policy(sourceName(tagged.name).slice(0,80)+' · 用户画像',{
      kind:'profile',profile_mode:'members',consumer_namespace:'members-'+tagged.input_versions[0].id,
      tag_fields:tagged.fields,tag_identity_fields:k.identity_fields
    });
    const payload:ProfileInput={tag_versions:[tagged.version],behavior_versions:[],profile_rule_version,tag_knowledge_version:k.version,
      schedule:{frequency:'manual',time_zone:'Asia/Shanghai'},...evaluation};
    const job=await save<Job>(base+'/profiles:refresh',payload);
    const result=await wait(job);
    if(!result.profile_snapshot)throw new Error('请在画像记录中查看本次结果。');
    return result.profile_snapshot.id;
  }
  async function report(id:string){
    const snapshot=await header(id);
    if(snapshot.kind!=='profile')throw new Error('请选择已生成的用户画像。');
    const q=await read<Quality>(base+'/artifacts/'+snapshot.quality_artifact.version.id+'/content');
    if(q.algorithm!=='member-profile-v1'||!q.tag_knowledge_version)return null;
    const [value,rows]=await Promise.all([library(q.tag_knowledge_version.id),records(id)]);
    const tagged=await header(value.knowledge.snapshot_version.id);
    const map=new Map(q.rows.map(row=>[row.record_id,row]));
    const members=customers({snapshot,rows,keys:value.knowledge.identity_fields}).map((p,i)=>{
      const row=map.get(rows[i].record_id);
      if(!row)throw new Error('无法核对画像明细，请刷新后重试。');
      return {...p,matches:row.matched_tags,pending:row.unknown_tags};
    });
    const fields=snapshot.fields.filter(f=>!value.knowledge.catalogue.some(c=>c.field_id===f.id));
    const input:ProfileInput={tag_versions:[tagged.version],behavior_versions:[],tag_knowledge_version:value.knowledge.version,profile_rule_version:q.profile_rule_version,
      schedule:{frequency:'manual',time_zone:'Asia/Shanghai'},...evaluation};
    return {snapshot,members,fields,quality:q,value,input,sourceId:tagged.input_versions[0].id};
  }
  async function retrieve(value:TagKnowledge,text:string){
    const result:TagRetrieval['items']=[];
    let cursor:string|null=null;
    do{
      const page:TagRetrieval=await read<TagRetrieval>(kb+'/versions/'+value.knowledge.version.id+'/retrieve?q='+encodeURIComponent(text)+'&limit=20'+(cursor?'&cursor='+encodeURIComponent(cursor):''));
      result.push(...page.items);
      cursor=page.page.next_cursor;
    }while(cursor);
    return result;
  }
  async function control(plan:ProfilePlan,action:'revise'|'pause'|'resume',input?:ProfileInput){
    return save<ProfilePlan>(plans+'/'+plan.id+':'+action,{expected_version:plan.control_version,...(input?{input}:{})});
  }
  async function schedule(input:ProfileInput,schedule:ProfileSchedule,key:string,plan?:ProfilePlan){
    const payload={...input,schedule};
    if(plan)return control(plan,'revise',payload);
    return save<Job>(base+'/profiles:refresh',payload,'POST',key);
  }
  return {header,records,batches,source,report,publish,generate,library,control,schedule,retrieve,
    libraries:(cursor='')=>read<Page<TagKnowledge>>(kb+'?limit=20'+(cursor?'&cursor='+encodeURIComponent(cursor):'')),
    plans:async()=>(await read<{items:ProfilePlan[]}>(plans+'?purpose=analytics')).items,
    original:async(value:TagKnowledge)=>{
      const tagged=await header(value.knowledge.snapshot_version.id);
      if(tagged.input_versions.length!==2)throw new Error('多份资料合并的标签请在高级工具中修改。');
      return source(tagged.input_versions[0].id);
    },
    archive:(value:TagKnowledge)=>save<TagKnowledge>(kb+'/'+value.head.id+'/maintain',{expected_head:value.head.version,archived:!value.head.archived})
  };
}
export type MemberService=ReturnType<typeof memberService>;
export type MemberReport=NonNullable<Awaited<ReturnType<MemberService['report']>>>;
