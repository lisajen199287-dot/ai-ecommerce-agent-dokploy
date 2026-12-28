import type {Field} from './local-api.ts';
export type ConditionOperator='eq'|'contains'|'gte'|'lte'|'in';
export type Condition={field:string;operator:ConditionOperator;value:string|number|boolean|string[];negated:boolean};
export type RuleSet={combine:'and'|'or';missing:'unknown';groups:{combine:'and'|'or';conditions:Condition[]}[]};
export type ConditionDraft={field:string;operator:ConditionOperator;valueText:string;negated:boolean};
export type ConditionSetDraft={combine:'and'|'or';groups:{combine:'and'|'or';conditions:ConditionDraft[]}[]};
export const operatorName=(op:ConditionOperator,type:string)=>({eq:'等于',contains:'包含',gte:type==='timestamp'?'不早于':'至少',lte:type==='timestamp'?'不晚于':'至多',in:'属于列表'})[op];
export const valueText=(value:unknown)=>Array.isArray(value)?value.map(String).join('、'):typeof value==='boolean'?(value?'是':'否'):value===''?'空文字':String(value);
export function operators(type:string):ConditionOperator[]{return type==='boolean'?['eq']:type==='string_list'?['contains']:['decimal','integer','timestamp'].includes(type)?['eq','gte','lte','in']:['text','identifier'].includes(type)?['eq','contains','in']:[];}
const characters=(value:string)=>Array.from(value).length;
export function conditionDefinition(draft:ConditionSetDraft,fields:Field[]):RuleSet{
  if(!draft.groups.length||draft.groups.length>5)throw new Error('规则需要1至5组条件。');
  return {combine:draft.combine,missing:'unknown',groups:draft.groups.map(group=>{
    if(!group.conditions.length||group.conditions.length>8)throw new Error('每组需要1至8个条件。');
    return {combine:group.combine,conditions:group.conditions.map(c=>{
      const field=fields.find(f=>f.id===c.field);if(!field||!operators(field.type).includes(c.operator))throw new Error('选择来源中存在的字段及适用比较方式。');
      let value:Condition['value']=c.valueText;
      if(c.operator==='in'){value=c.valueText.split('\n').filter(v=>v!=='');if(!value.length||value.length>100)throw new Error('属于列表需要1至100项，每行一项；空行不会保存。');}
      else if(field.type==='boolean'){if(!['true','false'].includes(c.valueText))throw new Error('布尔字段需要选择是或否。');value=c.valueText==='true';}
      else if(['decimal','integer','timestamp'].includes(field.type)&&!c.valueText)throw new Error(field.label+'需要明确的比较值。');
      if(typeof value==='string'&&characters(value)>500||Array.isArray(value)&&value.some(v=>characters(v)>500))throw new Error('每个比较值最多500字符。');
      return {field:c.field,operator:c.operator,value,negated:c.negated};
    })};
  })};
}
export const draftFromConditions=(rules:RuleSet):ConditionSetDraft=>({combine:rules.combine,groups:rules.groups.map(g=>({combine:g.combine,conditions:g.conditions.map(c=>({field:c.field,operator:c.operator,valueText:Array.isArray(c.value)?c.value.join('\n'):String(c.value),negated:c.negated}))}))});
export const newConditions=(field=''):ConditionSetDraft=>({combine:'and',groups:[{combine:'and',conditions:[{field,operator:'eq',valueText:'',negated:false}]}]});
export function restoreConditions(value:unknown):ConditionSetDraft|null{
  try{const v=value as ConditionSetDraft;if(!v||!['and','or'].includes(v.combine)||!Array.isArray(v.groups)||!v.groups.length||v.groups.length>5)return null;
    return {combine:v.combine,groups:v.groups.map(g=>{
      if(!g||!['and','or'].includes(g.combine)||!Array.isArray(g.conditions)||!g.conditions.length||g.conditions.length>8)throw new Error('Invalid group');
      return {combine:g.combine,conditions:g.conditions.map(c=>{if(!c||typeof c.field!=='string'||Array.from(c.field).length>100||!['eq','contains','gte','lte','in'].includes(c.operator)||typeof c.valueText!=='string'||c.valueText.length>51000||typeof c.negated!=='boolean')throw new Error('Invalid condition');return {field:c.field,operator:c.operator,valueText:c.valueText,negated:c.negated};})};
    })};
  }catch{return null;}
}
