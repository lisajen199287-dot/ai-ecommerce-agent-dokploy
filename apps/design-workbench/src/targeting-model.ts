import type {Condition,RuleSet} from './local-conditions.ts';
import type {Field,Snapshot,Version} from './local-api.ts';
import type {PackageSetup} from './local-packages.ts';
import {packageIdentityKey} from './local-packages.ts';
import {currencyWarning,describe,matchRule,validateRule,type Member,type RuleGroup} from './member-model.ts';

export type TargetSource={
  snapshot:Snapshot;people:Member[];keys:string[];fields:Field[];tags:Field[];
  when:string;knowledge?:Version;current:boolean;
};
export type Selection={groups:RuleGroup[];excluded:string[]};
export const blankGroup=():RuleGroup=>({combine:'and',conditions:[]});
export const emptySelection=():Selection=>({groups:[blankGroup()],excluded:[]});
export const tagCondition=(id:string,negated=false):Condition=>({field:id,operator:'eq',value:true,negated});
export function toRules(value:Selection):RuleSet{
  const groups=value.groups.filter(g=>g.conditions.length);
  if(value.excluded.length)groups.push({combine:'and',conditions:value.excluded.map(id=>tagCondition(id,true))});
  return {combine:'and',missing:'unknown',groups};
}
// Only convert a saved rule when the simple editor can express it without changing its meaning.
export function fromRules(rules:RuleSet,tags:Field[]):Selection|null{
  if(rules.combine==='or'&&rules.groups.length>1)return null;
  const selected:Selection={groups:[],excluded:[]};
  for(const group of rules.groups){
    const isTag=(c:Condition)=>tags.some(f=>f.id===c.field);
    if(group.combine==='and'&&group.conditions.every(c=>isTag(c)&&c.negated&&c.operator==='eq'&&c.value===true)){
      selected.excluded.push(...group.conditions.map(c=>c.field));continue;
    }
    if(group.conditions.some(c=>isTag(c)&&(c.value!==true||c.operator!=='eq'||c.negated)||c.operator==='in'))return null;
    selected.groups.push(structuredClone(group));
  }
  if(!selected.groups.length)selected.groups.push(blankGroup());
  return selected;
}
export function selectionError(value:Selection,source:TargetSource){
  const rules=toRules(value);
  if(!rules.groups.length)return '请选择标签或添加资料条件。';
  if(rules.groups.length>5||rules.groups.some(g=>g.conditions.length>8))return '最多 5 组条件，每组最多 8 项。排除标签单独占一组。';
  if(value.groups.length>1&&value.groups.some(g=>!g.conditions.length))return '请为每一组选择条件，或移除空白组。';
  if(value.groups.some(g=>g.conditions.some(c=>value.excluded.includes(c.field))))return '同一标签不能同时包含和排除。';
  const rule={key:'audience',label:'选定人群',conditions:rules};
  return validateRule(rule,source.fields,[])||currencyWarning(rule,source.fields,source.people);
}
export function selectionSummary(rules:RuleSet,source:TargetSource){
  const groups=rules.groups.map(g=>{
    const lines=g.conditions.map(c=>{
      const tag=source.tags.find(t=>t.id===c.field);
      if(tag&&c.operator==='eq'&&typeof c.value==='boolean')return (c.negated===c.value?'排除':'')+tag.label;
      return describe({key:'condition',label:'条件',conditions:{combine:'and',missing:'unknown',groups:[{combine:'and',conditions:[c]}]}},source.fields);
    });
    const summary=lines.join(g.combine==='and'?' 且 ':' 或 ');
    return lines.length>1&&rules.groups.length>1?'（'+summary+'）':summary;
  });
  return groups.join(rules.combine==='and'?' 且 ':' 或 ');
}
export function screen(source:TargetSource,rules:RuleSet){
  const matched:Member[]=[],unknown:Member[]=[];
  if(rules.groups.length){
    for(const person of source.people){
      const decision=matchRule(rules,person,source.fields);
      if(decision===true)matched.push(person);
      else if(decision===null)unknown.push(person);
    }
  }
  return {matched,unknown};
}
export function permittedMembers(setup:PackageSetup,people:Member[],keys:string[]){
  const states=new Map(setup.permission?.decisions.map(d=>[packageIdentityKey(d.identity),d.state]));
  const allowed:Member[]=[],excluded:Member[]=[],pending:Member[]=[];
  for(const person of people){
    const state=states.get(packageIdentityKey(keys.map(key=>person.values[key]??'')));
    if(!state||state==='unknown')pending.push(person);
    else if(state==='allow')allowed.push(person);
    else excluded.push(person);
  }
  return {allowed,excluded,pending};
}
export function decision(setup:PackageSetup|null,people:Member[],keys:string[],now=Date.now()){
  if(!setup)return {state:'blocked',count:0,reason:'这批画像尚未取得导出权限。可以保存筛选方案，授权后再导出。'} as const;
  const valid=setup.permission&&setup.permission.basis_version.sha256===setup.basis_version.sha256&&Date.parse(setup.permission.expires_at)>now;
  const demo=setup.fixture_only&&setup.scope==='local_synthetic_fixture_only';
  if(!valid){
    if(demo&&(!setup.permission||setup.permission.decisions.every(d=>d.state==='allow')))
      return {state:'demo',count:people.length,reason:'这批资料是内置虚构样例。确认后仅允许这批样例在本地导出，有效期 24 小时，不会投放广告。'} as const;
    return {state:'review',count:0,reason:'请先核对这批用户的导出权限，未授权前只能保存筛选方案。'} as const;
  }
  const {allowed,pending}=permittedMembers(setup,people,keys);
  if(pending.length)return {state:'review',count:0,reason:'部分用户的导出权限还未确认，请先核对。'} as const;
  const count=allowed.length;
  return {state:'ready',count,reason:count===people.length?
    (demo?'仅限本地测试，不会向广告平台发送数据。':'仅导出已获准的用户，不会自动投放广告。'):
    '符合条件的用户中有 '+(people.length-count)+' 人没有导出权限，将从文件和接口中排除。'} as const;
}
export function targetRoute(workspace:string,profile='',view='new',version=''){
  const params=new URLSearchParams({run:'local',workspace});
  if(profile)params.set('profile',profile);
  if(view!=='new')params.set('view',view);
  if(version)params.set('version',version);
  return '#/ads/audiences?'+params;
}
