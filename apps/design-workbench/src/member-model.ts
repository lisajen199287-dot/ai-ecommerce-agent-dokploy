import type { Field, Snapshot, DataRecord } from './local-api.ts';
import { operatorName, type RuleSet, type Condition } from './local-conditions.ts';
import type { TagDefinition } from './local-tagging.ts';
export type MemberRule = TagDefinition['tags'][number];
export type CustomerData = { snapshot: Snapshot; rows: DataRecord[]; keys: string[] };
export type Member = { id:string; values:Record<string,string|null>; matches:string[]; pending:string[] };
export type RuleGroup = RuleSet['groups'][number];
export const sourceName = (name:string) => name.replace(/(\s*\/\s*(标准化|消费者标签|消费者画像))+$/g,'');
export const localTime = (timestamp?:string|null) => timestamp ? new Date(timestamp).toLocaleString('zh-CN',{hour12:false}) : '—';
export const isAmount = (f:Field) => /^(累计消费金额|累计消费|累计金额|total_spent|lifetime_spend|消费总额)$/i.test(f.label);
export const isNum = (f:Field) => ['decimal','integer'].includes(f.type);
export function customers(data:CustomerData): Member[] {
  return data.rows.map(row=>{
    const values=Object.fromEntries(row.cells.map(c=>[c.field_id,c.cell.state==='known'&&c.cell.value!=null?String(c.cell.value):null]));
    return {id:data.keys.map(k=>values[k]??'—').join(' / '),values,matches:[],pending:[]};
  });
}
export function oneRule(key:string,label:string,field:string,value:string,operator:Condition['operator']='eq'): MemberRule {
  return {key,label,conditions:{combine:'and',missing:'unknown',groups:[{combine:'and',conditions:[{field,value,operator,negated:false}]}]}};
}
export function valuesFor(people:Member[],field:string) {
  return [...new Set(people.map(p=>p.values[field]).filter((v):v is string=>typeof v==='string' && !!v.trim() && v.length<=100))];
}
const isLevel=(f:Field)=>/^(会员等级|会员级别|会员类型|会员层级|用户等级|会员级别名称|level|tier|member_level|membership_level)$/i.test(f.label);
const isCurrency=(f:Field)=>/^(币种|currency|currency_code)$/i.test(f.label);
export function autoLabel(rule:MemberRule,fields:Field[],people:Member[]){
  const group=rule.conditions.groups[0];
  if(rule.conditions.groups.length!==1||group.conditions.length!==1)return describe(rule,fields);
  const c=group.conditions[0],f=fields.find(x=>x.id===c.field),value=String(c.value);
  if(!f||!value.trim())return '';
  if(isAmount(f)&&c.operator==='gte'){
    const currency=fields.find(isCurrency),units=currency?valuesFor(people,currency.id):[];
    const unit=units.length===1?' '+(units[0]==='CNY'?'元':units[0]):'';
    return '累计消费满 '+value+unit;
  }
  if(isLevel(f)&&c.operator==='eq')return value.includes('会员')?value:value+'会员';
  if(c.operator==='eq'&&f.type==='text')return f.label+'为'+value;
  return describe(rule,fields);
}
export function currencyWarning(rule:MemberRule,fields:Field[],people:Member[]){
  const currency=fields.find(isCurrency);
  if(!currency||valuesFor(people,currency.id).length===1&&people.every(p=>p.values[currency.id]))return '';
  for(const group of rule.conditions.groups){
    if(group.conditions.some(c=>fields.some(f=>f.id===c.field&&isAmount(f)))&&
      (group.combine!=='and'||!group.conditions.some(c=>c.field===currency.id&&c.operator==='eq'&&!c.negated))){
      return '这批资料的币种不一致或有缺失。请添加「币种等于指定货币」条件，并选择同时满足。';
    }
  }
  return '';
}
export function suggestions(data:CustomerData):MemberRule[] {
  const fields=data.snapshot.fields.filter(f=>!data.keys.includes(f.id));
  const people=customers(data);
  const rules:MemberRule[]=[];
  const level=fields.find(isLevel);
  const money=fields.find(f=>isAmount(f)&&isNum(f));
  const currency=fields.find(isCurrency);
  const units=currency?valuesFor(people,currency.id):[];
  const add=(label:string,f:Field,value:string,op:Condition['operator']='eq')=>{
    if(label.length<=100&&!rules.some(r=>r.label===label))rules.push(oneRule('member-'+(rules.length+1),label,f.id,value,op));
  };
  if (level) for (const value of valuesFor(people,level.id).filter(v=>!['未知','未填写'].includes(v)).slice(0,4)) {
    add(value.includes('会员')?value:value+'会员',level,value);
  }
  if(money && (!currency || (units.length===1 && people.every(p=>p.values[currency.id]===units[0])))){
    const amounts=people.map(p=>p.values[money.id]).filter((v):v is string=>!!v).map(Number).filter(v=>Number.isFinite(v)&&v>0).sort((a,b)=>a-b);
    if(amounts.length){
      const mid=amounts[Math.floor(amounts.length/2)];
      const step=10**Math.floor(Math.log10(mid));
      const value=String(Math.max(1,Math.round(mid/step)*step));
      if(!value.includes('e') && amounts.at(-1)!>=Number(value)){
        const unit=units[0]==='CNY'?' 元':units[0]?' '+units[0]:'';
        add('累计消费满 '+value+unit,money,value,'gte');
      }
    }
  }
  if(!rules.length){
    const category=fields.find(f=>/^(城市|地区|渠道|city|region|channel|会员状态|省份)$/i.test(f.label));
    if(category) for(const v of valuesFor(people,category.id).filter(v=>!['未知','未填写'].includes(v)).slice(0,4))
      add(category.label+'为'+v,category,v);
  }
  return rules;
}
export function describe(rule:MemberRule,fields:Field[]) {
  const join=(operator:string)=>operator==='and'?' 且 ':' 或 ';
  return rule.conditions.groups.map(g=>g.conditions.map(c=>{
    const f=fields.find(field=>field.id===c.field);
    const val=Array.isArray(c.value)?c.value.join('、'):typeof c.value==='boolean'?(c.value?'是':'否'):String(c.value);
    return (c.negated?'不满足「':'')+(f?.label || '原字段')+' '+operatorName(c.operator,f?.type || 'text')+' '+val+(c.negated?'」':'');
  }).join(join(g.combine))).join(join(rule.conditions.combine));
}
export function validateRule(rule:MemberRule, fields:Field[], all:MemberRule[]) {
  if (!rule.label.trim() || rule.label.length>100) return '请填写标签名称，最多 100 个字符。';
  if (all.some(r=>r.key!==rule.key && r.label.trim()===rule.label.trim())) return '标签名称已使用，请换一个名称。';
  for (const group of rule.conditions.groups) for(const c of group.conditions){
    const field=fields.find(f=>f.id===c.field);
    if(!field || !String(c.value).trim())return '请选好判断条件，并填写比较值。';
    const values=Array.isArray(c.value)?c.value.map(String):[String(c.value)];
    if(isNum(field)&&values.some(v=>!/^[+-]?\d+(\.\d+)?$/.test(v)||v.length>100))return field.label+' 应填写数字，例如 200。';
    if(field.type==='timestamp' && values.some(v=>!Number.isFinite(Date.parse(v)))) return '请选择日期和时间。';
  }
  return '';
}
// Compare numeric strings without rounding money or long identifiers through floating point.
function compareNumber(a:string,b:string){
  if(![a,b].every(n=>/^[+-]?\d+(\.\d+)?$/.test(n)))return NaN;
  const [x,dx='']=a.split('.'),[y,dy='']=b.split('.');
  const n=Math.max(dx.length,dy.length);
  const v=BigInt(x+dx.padEnd(n,'0')),w=BigInt(y+dy.padEnd(n,'0'));
  return v>w?1:v<w?-1:0;
}
function testValue(c:Condition,person:Member,fields:Field[]) {
  const field=fields.find(f=>f.id===c.field),v=person.values[c.field],expected=String(c.value);
  if(!field || v==null)return null;
  const compare=(value:string)=>isNum(field)?compareNumber(v,value):field.type==='timestamp'?Date.parse(v)-Date.parse(value):v===value?0:1;
  if(isNum(field)&&Number.isNaN(compareNumber(v,'0')))return null;
  const hit=c.operator==='contains'?v.includes(expected):c.operator==='in' && Array.isArray(c.value)?c.value.some(s=>compare(s)===0):
    c.operator==='gte'?compare(expected)>=0:c.operator==='lte'?compare(expected)<=0:compare(expected)===0;
  return c.negated?!hit:hit;
}
function combine(values:(boolean|null)[],mode:'and'|'or') {
  const decisive=mode==='or';
  return values.includes(decisive)?decisive:values.includes(null)?null:!decisive;
}
export function matchRule(rules:RuleSet,p:Member,fields:Field[]){
  return combine(rules.groups.map(g=>combine(g.conditions.map(c=>testValue(c,p,fields)),g.combine)),rules.combine);
}
export function estimate(rule:MemberRule,people:Member[],fields:Field[]) {
  return people.filter(p=>matchRule(rule.conditions,p,fields)===true);
}
export function memberRoute(workspace:string,source:string,view='new',result=''){
  const params=new URLSearchParams({run:'local',workspace});
  if(source)params.set('source',source);
  if(view!=='new')params.set('view',view);
  if(result)params.set('result',result);
  return '#/ads/profiles?'+params;
}
